"""
Report Exporter
===============
Converts a Markdown research report into PDF, DOCX, Markdown, and TXT formats
with support for citation styling (APA, MLA, Harvard), structured tables,
and rich styling.
"""

import os
import re
import sys
from pathlib import Path
from typing import Dict, Optional, Tuple, List
from urllib.parse import urlparse

from rich.console import Console

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

console = Console()


# ─── Citation Styling ─────────────────────────────────────────────────────────

def apply_citation_style(markdown_text: str, style: str = "apa") -> str:
    """
    Apply APA, MLA, or Harvard citation styling to references in the research report.
    Never invents missing authors or publication details.
    """
    style = (style or "apa").lower().strip()
    if style not in ("apa", "mla", "harvard"):
        style = "apa"

    lines = markdown_text.splitlines()
    output_lines = []
    in_ref_section = False
    has_existing_section = False

    for l in lines:
        if re.match(r"^#{1,3}\s+.*(?:References|Sources|Citations|Bibliography)", l, re.IGNORECASE):
            has_existing_section = True
            break

    for line in lines:
        if re.match(r"^#{1,3}\s+.*(?:References|Sources|Citations|Bibliography)", line, re.IGNORECASE):
            in_ref_section = True
            output_lines.append(line)
            output_lines.append(f"\n*Citations formatted in {style.upper()} style.*\n")
            continue
        elif in_ref_section and re.match(r"^#{1,3}\s+", line):
            in_ref_section = False

        if in_ref_section:
            # Match list item with link: * [text](url) — notes or * [text](url)
            m = re.match(r"^\s*([*\-+]|\d+\.)\s+\[([^\]]+)\]\((https?://[^\s)]+)\)(?:\s*[-—–]\s*(.*))?$", line)
            if m:
                bullet = m.group(1)
                text = m.group(2).strip()
                url = m.group(3).strip()
                desc = (m.group(4) or "").strip()
                domain = urlparse(url).netloc.replace("www.", "")

                # Extract year if present in parentheses or text
                year_match = re.search(r"\b(19\d\d|20\d\d)\b", f"{text} {desc}")
                year = year_match.group(1) if year_match else "n.d."

                # Clean source / author and title
                source = re.sub(r"\s*\(\d{4}\)", "", text).strip()
                clean_desc = re.sub(r"^\*+|\*+$", "", desc).strip().rstrip(".")
                title = clean_desc if clean_desc else source
                author = source if source != title else domain

                if style == "mla":
                    formatted = f'"{title}." *{domain}*, {year}, {url}.'
                elif style == "harvard":
                    formatted = f'{author} ({year}) *{title}*. Available at: <{url}>.'
                else:  # APA
                    formatted = f'{author}. ({year}). *{title}*. {url}'

                output_lines.append(f"* {formatted}")
                continue

        output_lines.append(line)

    # If no references section existed, but links exist in the document, append one
    if not has_existing_section:
        found_links = []
        seen = set()
        for l in lines:
            for lm in re.finditer(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", l):
                lt, lu = lm.group(1).strip(), lm.group(2).strip()
                if lu not in seen:
                    seen.add(lu)
                    found_links.append((lt, lu))

        if found_links:
            output_lines.append(f"\n\n## References\n\n*Citations formatted in {style.upper()} style.*\n")
            for lt, lu in found_links:
                dom = urlparse(lu).netloc.replace("www.", "")
                yr_m = re.search(r"\b(19\d\d|20\d\d)\b", lt)
                yr = yr_m.group(1) if yr_m else "n.d."
                src = re.sub(r"\s*\(\d{4}\)", "", lt).strip() or dom
                if style == "mla":
                    output_lines.append(f'* "{src}." *{dom}*, {yr}, {lu}.')
                elif style == "harvard":
                    output_lines.append(f'* {src} ({yr}) *{src}*. Available at: <{lu}>.')
                else:
                    output_lines.append(f'* {src}. ({yr}). {lu}')

    return "\n".join(output_lines)


# ─── Table Parsing Helper ───────────────────────────────────────────────────

def _parse_markdown_table(lines: List[str]) -> Tuple[List[str], List[List[str]]]:
    """
    Parse consecutive markdown table lines into (headers, rows).
    """
    headers: List[str] = []
    rows: List[List[str]] = []
    if not lines:
        return headers, rows

    def split_row(row_str: str) -> List[str]:
        s = row_str.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|") and not s.endswith("\\|"):
            s = s[:-1]
        return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", s)]

    first_cells = split_row(lines[0])
    if len(lines) > 1:
        second_cells = split_row(lines[1])
        is_divider = all(re.match(r"^:?-+:?$", c) for c in second_cells if c)
        if is_divider:
            headers = first_cells
            for l in lines[2:]:
                rows.append(split_row(l))
            return headers, rows

    for l in lines:
        rows.append(split_row(l))
    return headers, rows


# ─── Frontmatter & Academic Paper Metadata Helper ───────────────────────────

def _extract_frontmatter_and_title(markdown_text: str) -> Tuple[Dict[str, str], str, str]:
    """Separate optional YAML frontmatter and leading H1 into ``(meta, title, body_md)``."""
    lines = markdown_text.replace("\r\n", "\n").splitlines()
    meta: Dict[str, str] = {}
    idx = 0

    if lines and lines[0].strip() == "---":
        idx = 1
        while idx < len(lines):
            cur = lines[idx]
            idx += 1
            if cur.strip() == "---":
                break
            if ":" in cur:
                k, _, v = cur.partition(":")
                meta[k.strip().lower()] = v.strip().strip('"').strip("'")

    # Skip blank lines before checking for a leading # Title
    while idx < len(lines) and not lines[idx].strip():
        idx += 1

    title = meta.get("title", "").strip()
    if idx < len(lines) and lines[idx].startswith("# "):
        h1_title = lines[idx][2:].strip()
        if not title:
            title = h1_title
        idx += 1
        while idx < len(lines) and not lines[idx].strip():
            idx += 1

    if not title:
        title = "Synthesized Research Paper"

    body_md = "\n".join(lines[idx:])
    return meta, title, body_md


def _format_paper_subtitle(meta: Dict[str, str]) -> str:
    """Build a concise academic byline/metadata summary from frontmatter fields."""
    parts: List[str] = ["Quest Research AI"]
    gen_at = meta.get("generated_at", "").strip()
    if gen_at:
        parts.append(gen_at[:10])
    src_cnt = meta.get("sources_analyzed", "").strip()
    if src_cnt and src_cnt != "0":
        parts.append(f"{src_cnt} Sources Analyzed")
    c_ver = meta.get("citations_verified", "").strip()
    c_chk = meta.get("citations_checked", "").strip()
    if c_ver and c_chk and c_chk != "0":
        parts.append(f"Citations Verified: {c_ver}/{c_chk}")
    score = meta.get("critic_score", "").strip()
    if score and not score.startswith("N/A"):
        parts.append(f"Review Score: {score}")
    return "   |   ".join(parts)


# ─── DOCX Export ─────────────────────────────────────────────────────────────

def _export_docx(markdown_text: str, output_path: Path) -> Path:
    """
    Convert *markdown_text* into an academic research-paper styled .docx at *output_path*.
    """
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    meta, paper_title, body_md = _extract_frontmatter_and_title(markdown_text)
    subtitle_line = _format_paper_subtitle(meta)

    doc = Document()

    # ── Academic typography defaults ───────────────────────────────
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Georgia"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    normal_style.paragraph_format.line_spacing = 1.18
    normal_style.paragraph_format.space_after = Pt(5)

    # ── Page margins + running headers/footers (Pages 2+) ──────────
    def _append_field(run, field_name: str) -> None:
        fldChar1 = OxmlElement("w:fldChar")
        fldChar1.set(qn("w:fldCharType"), "begin")
        instrText = OxmlElement("w:instrText")
        instrText.set(qn("xml:space"), "preserve")
        instrText.text = f" {field_name} "
        fldChar2 = OxmlElement("w:fldChar")
        fldChar2.set(qn("w:fldCharType"), "separate")
        fldChar3 = OxmlElement("w:fldChar")
        fldChar3.set(qn("w:fldCharType"), "end")
        run._r.append(fldChar1)
        run._r.append(instrText)
        run._r.append(fldChar2)
        run._r.append(fldChar3)

    short_header = (paper_title[:62] + "...") if len(paper_title) > 65 else paper_title
    for section in doc.sections:
        section.top_margin = Inches(0.95)
        section.bottom_margin = Inches(0.95)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.different_first_page_header_footer = True

        # Pages 2+ header
        hdr = section.header
        hp = hdr.paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hr = hp.add_run(f"{short_header}   |   Quest Research Paper")
        hr.font.name = "Georgia"
        hr.font.size = Pt(8.5)
        hr.font.italic = True
        hr.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

        # Page 1 and Pages 2+ footers with dynamic page number
        for ftr in (section.first_page_footer, section.footer):
            fp = ftr.paragraphs[0]
            fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            fr1 = fp.add_run("Quest Research AI   ·   Page ")
            fr1.font.name = "Georgia"
            fr1.font.size = Pt(8.5)
            fr1.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            fr_num = fp.add_run()
            fr_num.font.name = "Georgia"
            fr_num.font.size = Pt(8.5)
            fr_num.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            _append_field(fr_num, "PAGE")
            fr2 = fp.add_run(" of ")
            fr2.font.name = "Georgia"
            fr2.font.size = Pt(8.5)
            fr2.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            fr_tot = fp.add_run()
            fr_tot.font.name = "Georgia"
            fr_tot.font.size = Pt(8.5)
            fr_tot.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            _append_field(fr_tot, "NUMPAGES")

    # ── Custom style helpers ──────────────────────────────────────
    def _set_para_border(p, *, left_hex: Optional[str] = None, bottom_hex: Optional[str] = None, fill_hex: Optional[str] = None) -> None:
        pPr = p._p.get_or_add_pPr()
        if left_hex or bottom_hex:
            pBdr = OxmlElement("w:pBdr")
            if left_hex:
                left = OxmlElement("w:left")
                left.set(qn("w:val"), "single")
                left.set(qn("w:sz"), "18")
                left.set(qn("w:space"), "10")
                left.set(qn("w:color"), left_hex)
                pBdr.append(left)
            if bottom_hex:
                bot = OxmlElement("w:bottom")
                bot.set(qn("w:val"), "single")
                bot.set(qn("w:sz"), "8")
                bot.set(qn("w:space"), "4")
                bot.set(qn("w:color"), bottom_hex)
                pBdr.append(bot)
            pPr.append(pBdr)
        if fill_hex:
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), fill_hex)
            pPr.append(shd)

    def _add_title_block() -> None:
        kicker_p = doc.add_paragraph()
        kicker_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        kicker_p.paragraph_format.space_before = Pt(4)
        kicker_p.paragraph_format.space_after = Pt(4)
        kr = kicker_p.add_run("RESEARCH PAPER  ·  VERIFIED SYNTHESIS")
        kr.font.name = "Georgia"
        kr.font.size = Pt(8.5)
        kr.font.bold = True
        kr.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

        title_p = doc.add_paragraph()
        title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title_p.paragraph_format.space_before = Pt(2)
        title_p.paragraph_format.space_after = Pt(6)
        tr = title_p.add_run(paper_title)
        tr.font.name = "Georgia"
        tr.font.size = Pt(19)
        tr.font.bold = True
        tr.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

        meta_p = doc.add_paragraph()
        meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        meta_p.paragraph_format.space_after = Pt(10)
        mr = meta_p.add_run(subtitle_line)
        mr.font.name = "Georgia"
        mr.font.size = Pt(9)
        mr.font.italic = True
        mr.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
        _set_para_border(meta_p, bottom_hex="14284B")

    def _add_heading(text: str, level: int) -> None:
        h = doc.add_heading(level=level)
        h.paragraph_format.keep_with_next = True
        h.paragraph_format.space_before = Pt(14 if level <= 2 else 10)
        h.paragraph_format.space_after = Pt(4)
        r = h.add_run(text.strip())
        r.font.name = "Georgia"
        r.font.bold = True
        if level == 1:
            r.font.size = Pt(15)
            r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
            _set_para_border(h, bottom_hex="CBD5E1")
        elif level == 2:
            r.font.size = Pt(13)
            r.font.color.rgb = RGBColor(0x14, 0x28, 0x4B)
            _set_para_border(h, bottom_hex="E2E8F0")
        else:
            r.font.size = Pt(11)
            r.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

    def _add_inline_runs(p, text: str, *, italic_base: bool = False) -> None:
        token_re = re.compile(r"(\[[^\]]+\]\(https?://[^\s)]+\)|\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)")
        pos = 0
        for m in token_re.finditer(text):
            if m.start() > pos:
                r = p.add_run(text[pos:m.start()])
                r.italic = italic_base
            tok = m.group(0)
            if tok.startswith("[") and "](" in tok:
                link_m = re.match(r"^\[([^\]]+)\]\((https?://[^\s)]+)\)$", tok)
                if link_m:
                    lr = p.add_run(link_m.group(1))
                    lr.font.color.rgb = RGBColor(0x1D, 0x4E, 0xD8)
                    lr.underline = True
                    ur = p.add_run(f" ({link_m.group(2)})")
                    ur.font.size = Pt(8.5)
                    ur.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
                else:
                    p.add_run(tok)
            elif tok.startswith("**") and tok.endswith("**"):
                r = p.add_run(tok[2:-2])
                r.bold = True
                r.italic = italic_base
            elif tok.startswith("`") and tok.endswith("`"):
                r = p.add_run(tok[1:-1])
                r.font.name = "Courier New"
                r.font.size = Pt(9)
                r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
            elif tok.startswith("*") and tok.endswith("*"):
                r = p.add_run(tok[1:-1])
                r.italic = True
            pos = m.end()
        if pos < len(text):
            r = p.add_run(text[pos:])
            r.italic = italic_base

    def _add_paragraph(
        text: str,
        style: str = "Normal",
        *,
        justify: bool = True,
        blockquote: bool = False,
        abstract_box: bool = False,
    ) -> None:
        p = doc.add_paragraph(style=style)
        if justify and style == "Normal":
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if blockquote or abstract_box:
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.right_indent = Inches(0.2)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            _set_para_border(p, left_hex="14284B", fill_hex="F8FAFC")
        _add_inline_runs(p, text, italic_base=blockquote)

    def _add_code_block(code: str) -> None:
        p = doc.add_paragraph(style="Normal")
        p.paragraph_format.left_indent = Inches(0.2)
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(6)
        run = p.add_run(code)
        run.font.name = "Courier New"
        run.font.size = Pt(8.5)
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
        _set_para_border(p, left_hex="94A3B8", fill_hex="F1F5F9")

    def _add_horizontal_rule() -> None:
        p = doc.add_paragraph(style="Normal")
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(6)
        _set_para_border(p, bottom_hex="CBD5E1")

    def _add_docx_table(headers: List[str], rows: List[List[str]]) -> None:
        num_cols = max(len(headers), max((len(r) for r in rows), default=0))
        if num_cols == 0:
            return
        table = doc.add_table(rows=0, cols=num_cols)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER

        if headers:
            hdr_row = table.add_row()
            trPr = hdr_row._tr.get_or_add_trPr()
            trPr.append(OxmlElement("w:tblHeader"))
            for j in range(num_cols):
                h_text = headers[j] if j < len(headers) else ""
                cell = hdr_row.cells[j]
                cell.text = h_text
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "14284B")
                cell._tc.get_or_add_tcPr().append(shd)
                for p in cell.paragraphs:
                    p.paragraph_format.space_after = Pt(2)
                    for run in p.runs:
                        run.font.name = "Georgia"
                        run.font.bold = True
                        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                        run.font.size = Pt(9)

        for row_idx, r_data in enumerate(rows):
            row = table.add_row()
            is_even = (row_idx % 2 == 1)
            for j in range(num_cols):
                val = r_data[j] if j < len(r_data) else ""
                cell = row.cells[j]
                cell.text = val
                if is_even:
                    shd = OxmlElement("w:shd")
                    shd.set(qn("w:val"), "clear")
                    shd.set(qn("w:color"), "auto")
                    shd.set(qn("w:fill"), "F8FAFC")
                    cell._tc.get_or_add_tcPr().append(shd)
                for p in cell.paragraphs:
                    p.paragraph_format.space_after = Pt(2)
                    for run in p.runs:
                        run.font.name = "Georgia"
                        run.font.size = Pt(8.5)
                        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

        doc.add_paragraph()

    # ── Render Paper Title Header & Body ───────────────────────────
    _add_title_block()

    lines = body_md.splitlines()
    i = 0
    in_code_block = False
    code_lines: List[str] = []
    in_abstract = False

    while i < len(lines):
        line = lines[i]

        # Fenced code blocks
        if line.strip().startswith("```"):
            if not in_code_block:
                in_code_block = True
                code_lines = []
            else:
                _add_code_block("\n".join(code_lines))
                in_code_block = False
                code_lines = []
            i += 1
            continue
        if in_code_block:
            code_lines.append(line)
            i += 1
            continue

        # Markdown tables
        if line.strip().startswith("|") and line.strip().endswith("|"):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            headers, rows = _parse_markdown_table(tbl_lines)
            _add_docx_table(headers, rows)
            continue

        # Headings
        if re.match(r"^#{4,6}\s+", line):
            in_abstract = False
            _add_heading(re.sub(r"^#{4,6}\s+", "", line), 4)
        elif line.startswith("### "):
            in_abstract = False
            _add_heading(line[4:], 3)
        elif line.startswith("## "):
            heading_txt = line[3:].strip()
            in_abstract = heading_txt.lower() in ("abstract", "executive summary")
            _add_heading(heading_txt, 2)
        elif line.startswith("# "):
            in_abstract = False
            _add_heading(line[2:], 1)

        # Horizontal rule
        elif re.match(r"^-{3,}$", line.strip()) or re.match(r"^={3,}$", line.strip()):
            _add_horizontal_rule()

        # Bullet list
        elif re.match(r"^[\-\*\+]\s+", line):
            _add_paragraph(re.sub(r"^[\-\*\+]\s+", "", line), style="List Bullet", justify=False)

        # Numbered list
        elif re.match(r"^\d+\.\s+", line):
            _add_paragraph(re.sub(r"^\d+\.\s+", "", line), style="List Number", justify=False)

        # Blockquote
        elif line.startswith("> "):
            _add_paragraph(line[2:], style="Normal", justify=False, blockquote=True)

        # Blank line — skip
        elif line.strip() == "":
            pass

        # Regular paragraph
        else:
            _add_paragraph(line, abstract_box=in_abstract)

        i += 1

    doc.save(str(output_path))
    return output_path


# ─── TXT Export ──────────────────────────────────────────────────────────────

def _export_txt(markdown_text: str, output_path: Path) -> Path:
    """
    Convert *markdown_text* to a well-formatted plain text report at *output_path*.
    Maintains clean ASCII table alignment, structured section headings, and bullet points.
    """
    lines = markdown_text.splitlines()
    out = []
    i = 0
    in_code_block = False
    in_frontmatter = False

    while i < len(lines):
        line = lines[i]
        if i == 0 and line.strip() == "---":
            in_frontmatter = True
            i += 1
            continue
        if in_frontmatter:
            if line.strip() == "---":
                in_frontmatter = False
            else:
                out.append(line)
            i += 1
            continue

        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            out.append("------------------------------------------------------------")
            i += 1
            continue

        if in_code_block:
            out.append("    " + line)
            i += 1
            continue

        # Headings
        if line.startswith("# "):
            title = line[2:].strip().upper()
            out.append("\n" + "=" * len(title))
            out.append(title)
            out.append("=" * len(title) + "\n")
            i += 1
            continue
        elif line.startswith("## "):
            title = line[3:].strip()
            out.append("\n" + "-" * len(title))
            out.append(title)
            out.append("-" * len(title) + "\n")
            i += 1
            continue
        elif line.startswith("### "):
            title = line[4:].strip()
            out.append("\n[ " + title + " ]\n")
            i += 1
            continue

        # Tables
        if line.strip().startswith("|") and line.strip().endswith("|"):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            headers, rows = _parse_markdown_table(tbl_lines)
            if headers or rows:
                all_rows = ([headers] if headers else []) + rows
                num_cols = max(len(r) for r in all_rows)
                col_widths = [0] * num_cols
                for r in all_rows:
                    for c_idx in range(num_cols):
                        val = r[c_idx] if c_idx < len(r) else ""
                        col_widths[c_idx] = max(col_widths[c_idx], min(len(val), 40))
                # Build ASCII table
                sep = "+" + "+".join("-" * (w + 2) for w in col_widths) + "+"
                out.append(sep)
                if headers:
                    hdr_line = "|" + "|".join(f" {headers[j][:col_widths[j]].ljust(col_widths[j])} " if j < len(headers) else " " * (col_widths[j] + 2) for j in range(num_cols)) + "|"
                    out.append(hdr_line)
                    out.append(sep)
                for r in rows:
                    r_line = "|" + "|".join(f" {r[j][:col_widths[j]].ljust(col_widths[j])} " if j < len(r) else " " * (col_widths[j] + 2) for j in range(num_cols)) + "|"
                    out.append(r_line)
                out.append(sep + "\n")
            continue

        # Bullet list
        if re.match(r"^[\-\*\+]\s+", line):
            content = re.sub(r"^[\-\*\+]\s+", "", line)
            content = re.sub(r"\*\*([^*]+)\*\*", r"\1", content)
            content = re.sub(r"\*([^*]+)\*", r"\1", content)
            out.append(f"  • {content}")
            i += 1
            continue

        # Numbered list
        if re.match(r"^\d+\.\s+", line):
            content = re.sub(r"^\d+\.\s+", "", line)
            m_num = re.match(r"^(\d+)\.", line)
            num = m_num.group(1) if m_num else "1"
            content = re.sub(r"\*\*([^*]+)\*\*", r"\1", content)
            out.append(f"  {num}. {content}")
            i += 1
            continue

        # Blockquote
        if line.startswith("> "):
            out.append("  | " + line[2:])
            i += 1
            continue

        # Regular paragraphs with inline markdown cleaned
        clean_line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
        clean_line = re.sub(r"\*([^*]+)\*", r"\1", clean_line)
        clean_line = re.sub(r"`([^`]+)`", r"\1", clean_line)
        clean_line = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1 (\2)", clean_line)
        out.append(clean_line)
        i += 1

    txt_content = "\n".join(out)
    output_path.write_text(txt_content, encoding="utf-8")
    return output_path


# ─── PDF Export (Academic Research Paper styling via ReportLab) ────────────

_PDF_GLYPH_MAP = str.maketrans({
    "₹": "INR ",
    "→": "->",
    "←": "<-",
    "↔": "<->",
    "⇒": "=>",
    "≥": ">=",
    "≤": "<=",
    "≠": "!=",
    "≈": "~",
    "✓": "[v]",
    "✔": "[v]",
    "✅": "[v]",
    "✗": "[x]",
    "✘": "[x]",
    "❌": "[x]",
    "⚠": "[!]",
    "▪": "-",
    "▸": "-",
    "‣": "-",
    "…": "...",
    "−": "-",
    "\u00a0": " ",
})

_WINANSI_ALLOWED_PUNCT = set("–—‘’“”•·…€™®©°±×÷")


def _pdf_safe_text(text: str) -> str:
    """Normalize symbols and strip unsupported Unicode/emojis so Type1 Times-Roman never renders tofu squares."""
    if not text:
        return ""
    normalized = text.translate(_PDF_GLYPH_MAP)
    out_chars: List[str] = []
    for ch in normalized:
        code = ord(ch)
        if code <= 0x00FF or ch in _WINANSI_ALLOWED_PUNCT or ch in "\x00\n\r\t":
            out_chars.append(ch)
    cleaned = "".join(out_chars)
    return re.sub(r" {2,}", " ", cleaned)


def _xml_escape(text: str) -> str:
    safe = _pdf_safe_text(text)
    return safe.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _format_inline_rl(text: str) -> str:
    """Format Markdown links, code, bold, italic, and bracketed citations for ReportLab."""
    placeholders: Dict[str, str] = {}

    def _stash_link(m: re.Match) -> str:
        tok = f"\x00L{len(placeholders)}\x00"
        label = _xml_escape(m.group(1))
        url = _xml_escape(m.group(2)).replace('"', "&quot;")
        placeholders[tok] = f'<a href="{url}" color="#1D4ED8"><u>{label}</u></a>'
        return tok

    def _stash_code(m: re.Match) -> str:
        tok = f"\x00C{len(placeholders)}\x00"
        code_txt = _xml_escape(m.group(1))
        placeholders[tok] = f'<font name="Courier" size="8.5" color="#0F172A">{code_txt}</font>'
        return tok

    working = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", _stash_link, text)
    working = re.sub(r"`([^`]+)`", _stash_code, working)
    working = _xml_escape(working)
    working = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", working)
    working = re.sub(r"\*([^*\n]+?)\*", r"<i>\1</i>", working)
    working = re.sub(
        r"\[(\d+(?:\s*,\s*\d+)*)\]",
        r'<super><font size="7" color="#1E3A5F">[\1]</font></super>',
        working,
    )
    for tok, replacement in placeholders.items():
        working = working.replace(tok, replacement)
    return working


def _safe_paragraph(text: str, style):
    """Build a ReportLab Paragraph, falling back to plain escaped text if inline tags fail."""
    from reportlab.platypus import Paragraph

    rich = _format_inline_rl(text)
    try:
        return Paragraph(rich, style)
    except Exception:
        return Paragraph(_xml_escape(text), style)


def _build_pdf_table(headers: List[str], rows: List[List[str]], styles):
    from reportlab.platypus import Table, TableStyle, Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import cm

    head_style = ParagraphStyle(
        "TH",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11.5,
        textColor=colors.white,
        fontName="Times-Bold",
    )
    body_style = ParagraphStyle(
        "TD",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#1E293B"),
        fontName="Times-Roman",
    )

    data = []
    if headers:
        hdr_row = [_safe_paragraph(h, head_style) for h in headers]
        data.append(hdr_row)

    for row in rows:
        b_row = [_safe_paragraph(cell, body_style) for cell in row]
        data.append(b_row)

    if not data:
        return None

    num_cols = max(len(r) for r in data)
    for r in data:
        while len(r) < num_cols:
            r.append(Paragraph("", body_style))

    # A4 printable width: 21cm - 2 * 2.2cm = 16.6cm
    col_width = (16.6 / max(num_cols, 1)) * cm
    t = Table(data, colWidths=[col_width] * num_cols, repeatRows=1 if headers else 0)

    t_style = [
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.HexColor("#14284B")),
        ("LINEBELOW", (0, -1), (-1, -1), 1.0, colors.HexColor("#94A3B8")),
        ("INNERGRID", (0, 1), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
    ]
    if headers:
        t_style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14284B")))
        start_row = 1
    else:
        start_row = 0

    for r in range(start_row, len(data)):
        if r % 2 == 0:
            t_style.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#F8FAFC")))

    t.setStyle(TableStyle(t_style))
    return t


def _export_pdf_reportlab(markdown_text: str, output_path: Path) -> Path:
    """Academic research-paper styled PDF generation via pure-Python ReportLab."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.lib import colors
    from reportlab.platypus import (
        HRFlowable,
        Paragraph,
        Preformatted,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    meta, paper_title, body_md = _extract_frontmatter_and_title(markdown_text)
    subtitle_line = _format_paper_subtitle(meta)

    styles = getSampleStyleSheet()
    kicker_style = ParagraphStyle(
        "PaperKicker",
        fontName="Times-Bold",
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1E3A5F"),
        spaceAfter=4,
    )
    title_style = ParagraphStyle(
        "PaperTitle",
        fontName="Times-Bold",
        fontSize=19,
        leading=24,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "PaperMeta",
        fontName="Times-Italic",
        fontSize=9,
        leading=13,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    h1_style = ParagraphStyle(
        "PaperH1",
        parent=styles["Heading1"],
        fontName="Times-Bold",
        fontSize=14.5,
        leading=19,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=12,
        spaceAfter=4,
        keepWithNext=True,
    )
    h2_style = ParagraphStyle(
        "PaperH2",
        parent=styles["Heading2"],
        fontName="Times-Bold",
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#14284B"),
        spaceBefore=12,
        spaceAfter=4,
        keepWithNext=True,
    )
    h3_style = ParagraphStyle(
        "PaperH3",
        parent=styles["Heading3"],
        fontName="Times-Bold",
        fontSize=11,
        leading=15,
        textColor=colors.HexColor("#1E3A5F"),
        spaceBefore=9,
        spaceAfter=3,
        keepWithNext=True,
    )
    h4_style = ParagraphStyle(
        "PaperH4",
        parent=styles["Heading4"],
        fontName="Times-BoldItalic",
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#334155"),
        spaceBefore=7,
        spaceAfter=2,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "PaperBody",
        parent=styles["Normal"],
        fontName="Times-Roman",
        fontSize=10.5,
        leading=15.5,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=6,
    )
    list_style = ParagraphStyle(
        "PaperList",
        parent=body_style,
        alignment=TA_LEFT,
        leftIndent=14,
        firstLineIndent=-9,
        spaceAfter=3.5,
    )
    ref_style = ParagraphStyle(
        "PaperRef",
        parent=body_style,
        fontSize=9.5,
        leading=13.5,
        alignment=TA_LEFT,
        leftIndent=18,
        firstLineIndent=-18,
        spaceAfter=4,
    )
    quote_style = ParagraphStyle(
        "PaperQuote",
        parent=body_style,
        fontName="Times-Italic",
        fontSize=10,
        leading=14.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#334155"),
        spaceAfter=0,
    )
    abstract_style = ParagraphStyle(
        "PaperAbstract",
        parent=body_style,
        fontSize=10,
        leading=14.5,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=2,
    )
    code_style = ParagraphStyle(
        "PaperCode",
        parent=styles["Code"],
        fontName="Courier",
        fontSize=8.2,
        leading=11.2,
        textColor=colors.HexColor("#0F172A"),
        backColor=colors.HexColor("#F1F5F9"),
        leftIndent=8,
        rightIndent=8,
        spaceBefore=4,
        spaceAfter=6,
    )

    page_w, page_h = A4
    margin_x = 2.2 * cm
    margin_y = 2.4 * cm
    safe_title = _pdf_safe_text(paper_title)
    short_header = (safe_title[:68] + "...") if len(safe_title) > 70 else safe_title

    def _draw_chrome(canvas, doc_obj, *, first_page: bool) -> None:
        canvas.saveState()
        if not first_page:
            canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
            canvas.setLineWidth(0.5)
            header_y = page_h - 1.55 * cm
            canvas.line(margin_x, header_y - 4, page_w - margin_x, header_y - 4)
            canvas.setFont("Times-Italic", 8.5)
            canvas.setFillColor(colors.HexColor("#64748B"))
            canvas.drawString(margin_x, header_y, short_header)
            canvas.setFont("Times-Bold", 8)
            canvas.drawRightString(page_w - margin_x, header_y, "QUEST RESEARCH PAPER")

        # Footer on all pages
        footer_y = 1.45 * cm
        canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
        canvas.setLineWidth(0.5)
        canvas.line(margin_x, footer_y + 10, page_w - margin_x, footer_y + 10)
        canvas.setFont("Times-Italic", 8.5)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(margin_x, footer_y, "Generated by Quest Research AI")
        canvas.setFont("Times-Roman", 8.5)
        canvas.drawRightString(page_w - margin_x, footer_y, f"Page {doc_obj.page}")
        canvas.restoreState()

    def _callout_box(flowable) -> Table:
        box = Table([[flowable]], colWidths=[16.6 * cm])
        box.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("LINEBEFORE", (0, 0), (0, -1), 2.5, colors.HexColor("#14284B")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ])
        )
        return box

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=margin_x,
        rightMargin=margin_x,
        topMargin=margin_y,
        bottomMargin=margin_y,
        title=paper_title,
    )

    story: List[Any] = [
        Paragraph("RESEARCH PAPER  ·  VERIFIED SYNTHESIS", kicker_style),
        _safe_paragraph(paper_title, title_style),
        Paragraph(_xml_escape(subtitle_line), meta_style),
        HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#14284B")),
        Spacer(1, 0.35 * cm),
    ]

    lines = body_md.splitlines()
    i = 0
    in_code_block = False
    code_acc: List[str] = []
    in_references = False
    in_abstract = False

    while i < len(lines):
        line = lines[i]

        if line.strip().startswith("```"):
            if not in_code_block:
                in_code_block = True
                code_acc = []
            else:
                story.append(Preformatted("\n".join(code_acc), code_style))
                story.append(Spacer(1, 0.15 * cm))
                in_code_block = False
                code_acc = []
            i += 1
            continue
        if in_code_block:
            code_acc.append(line)
            i += 1
            continue

        # Markdown tables
        if line.strip().startswith("|") and line.strip().endswith("|"):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                tbl_lines.append(lines[i])
                i += 1
            headers, rows = _parse_markdown_table(tbl_lines)
            tbl = _build_pdf_table(headers, rows, styles)
            if tbl:
                story.append(Spacer(1, 0.15 * cm))
                story.append(tbl)
                story.append(Spacer(1, 0.25 * cm))
            continue

        # Headings
        if re.match(r"^#{4,6}\s+", line):
            in_abstract = False
            in_references = False
            story.append(_safe_paragraph(re.sub(r"^#{4,6}\s+", "", line), h4_style))
        elif line.startswith("### "):
            in_abstract = False
            in_references = False
            story.append(_safe_paragraph(line[4:], h3_style))
        elif line.startswith("## "):
            heading_txt = line[3:].strip()
            lower_h = heading_txt.lower()
            in_abstract = lower_h in ("abstract", "executive summary")
            in_references = any(k in lower_h for k in ("references", "sources", "bibliography", "citations"))
            story.append(_safe_paragraph(heading_txt, h2_style))
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#CBD5E1")))
            story.append(Spacer(1, 0.15 * cm))
        elif line.startswith("# "):
            in_abstract = False
            in_references = False
            story.append(_safe_paragraph(line[2:], h1_style))
            story.append(HRFlowable(width="100%", thickness=1.0, color=colors.HexColor("#1E3A5F")))
            story.append(Spacer(1, 0.15 * cm))
        elif re.match(r"^-{3,}$", line.strip()) or re.match(r"^={3,}$", line.strip()):
            story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#CBD5E1")))
            story.append(Spacer(1, 0.15 * cm))
        elif line.startswith("> "):
            story.append(_callout_box(_safe_paragraph(line[2:], quote_style)))
            story.append(Spacer(1, 0.15 * cm))
        elif re.match(r"^[\-\*•]\s+", line):
            bullet_text = re.sub(r"^[\-\*•]\s+", "", line)
            target_style = ref_style if in_references else list_style
            story.append(_safe_paragraph("• " + bullet_text, target_style))
        elif re.match(r"^\d+[.)]\s+", line):
            target_style = ref_style if in_references else list_style
            story.append(_safe_paragraph(line, target_style))
        elif line.strip() == "":
            story.append(Spacer(1, 0.12 * cm))
        else:
            if in_abstract:
                story.append(_callout_box(_safe_paragraph(line, abstract_style)))
                story.append(Spacer(1, 0.12 * cm))
            else:
                story.append(_safe_paragraph(line, ref_style if in_references else body_style))

        i += 1

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_chrome(c, d, first_page=True),
        onLaterPages=lambda c, d: _draw_chrome(c, d, first_page=False),
    )
    return output_path


def _export_pdf(markdown_text: str, output_path: Path) -> Tuple[Path, str]:
    """
    Export PDF via pure-Python ReportLab by default so headless or low-memory
    containers never hang inside WeasyPrint/Cairo/Pango. Set ENABLE_WEASYPRINT=1
    to opt into WeasyPrint when desired.
    """
    if os.getenv("ENABLE_WEASYPRINT", "").strip().lower() in ("1", "true", "yes"):
        try:
            from weasyprint import HTML  # type: ignore
            import markdown as md  # type: ignore

            body = md.markdown(markdown_text, extensions=["tables", "fenced_code", "toc", "nl2br"])
            html = f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>{body}</body></html>"
            HTML(string=html).write_pdf(str(output_path))
            return output_path, "weasyprint"
        except Exception:
            pass

    _export_pdf_reportlab(markdown_text, output_path)
    return output_path, "reportlab"


# ─── Main Exporter Class ─────────────────────────────────────────────────────

class ReportExporter:
    """
    Multi-format report exporter: Markdown → PDF, DOCX, Markdown, TXT.
    """

    def __init__(self, skip_pdf: bool = False, skip_docx: bool = False) -> None:
        self.skip_pdf = skip_pdf
        self.skip_docx = skip_docx

    def export_single(
        self,
        markdown_text: str,
        fmt: str,
        output_path: Path,
        citation_style: str = "apa",
    ) -> Path:
        """
        Export markdown_text to a single requested format (pdf, docx, md, txt),
        applying the selected citation style.
        """
        fmt_clean = (fmt or "pdf").lower().strip().lstrip(".")
        styled_md = apply_citation_style(markdown_text, style=citation_style)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if fmt_clean == "docx":
            return _export_docx(styled_md, output_path.with_suffix(".docx"))
        elif fmt_clean == "pdf":
            saved, _ = _export_pdf(styled_md, output_path.with_suffix(".pdf"))
            return saved
        elif fmt_clean == "txt":
            return _export_txt(styled_md, output_path.with_suffix(".txt"))
        elif fmt_clean == "md":
            target = output_path.with_suffix(".md")
            target.write_text(styled_md, encoding="utf-8")
            return target
        else:
            raise ValueError(f"Unsupported export format: {fmt}")

    def export_all(
        self,
        markdown_text: str,
        base_path: Path,
        citation_style: str = "apa",
    ) -> Dict[str, Optional[Path]]:
        """
        Save the report in all supported formats (md, docx, pdf, txt).
        """
        styled_md = apply_citation_style(markdown_text, style=citation_style)
        paths: Dict[str, Optional[Path]] = {}

        # ── MD ───────────────────────────────────────────────────
        md_path = base_path.with_suffix(".md")
        try:
            md_path.write_text(styled_md, encoding="utf-8")
            paths["md"] = md_path.resolve()
        except Exception:
            paths["md"] = None

        # ── TXT ──────────────────────────────────────────────────
        txt_path = base_path.with_suffix(".txt")
        try:
            _export_txt(styled_md, txt_path)
            paths["txt"] = txt_path.resolve()
        except Exception:
            paths["txt"] = None

        # ── DOCX ─────────────────────────────────────────────────
        if not self.skip_docx:
            docx_path = base_path.with_suffix(".docx")
            try:
                _export_docx(styled_md, docx_path)
                paths["docx"] = docx_path.resolve()
            except Exception as exc:
                console.print(f"  [dim red]⚠ DOCX export failed: {exc}[/dim red]")
                paths["docx"] = None
        else:
            paths["docx"] = None

        # ── PDF ──────────────────────────────────────────────────
        if not self.skip_pdf:
            pdf_path = base_path.with_suffix(".pdf")
            try:
                saved_path, engine = _export_pdf(styled_md, pdf_path)
                paths["pdf"] = saved_path.resolve()
            except Exception as exc:
                console.print(f"  [dim red]⚠ PDF export failed: {exc}[/dim red]")
                paths["pdf"] = None
        else:
            paths["pdf"] = None

        return paths
