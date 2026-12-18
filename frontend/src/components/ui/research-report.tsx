"use client"

// From chatcn, chat, voice and agent UI for shadcn: https://chatcn.dev

import * as React from "react"
import { forwardRef, createElement, type SVGAttributes, type ForwardRefExoticComponent, type RefAttributes } from "react"
import { cn } from "@/lib/utils"
import { PreviewCard } from "@base-ui/react/preview-card"

/** chatcn theme variables and utilities aligned with CRED-inspired monochrome obsidian palette. */
const CHATCN_CSS = ":root,[data-slot=\"research-report\"],[data-slot=\"citation-card\"]{--chatcn-accent:#FFFFFF;--chatcn-alpha-500:rgba(255,255,255,0.18);--chatcn-alpha-600:rgba(255,255,255,0.34);--chatcn-bg:#000000;--chatcn-border:#222222;--chatcn-border-strong:#333333;--chatcn-card:#0D0D0D;--chatcn-ease-out:cubic-bezier(0.22,1,0.36,1);--chatcn-ease-out-soft:cubic-bezier(0.25,0.46,0.45,0.94);--chatcn-ease-standard:ease;--chatcn-fg:#F5F5F5;--chatcn-fg-faint:#7A7A7A;--chatcn-fg-muted:#B5B5B5;--chatcn-fg-subtle:#999999;--chatcn-fill:#141414;--chatcn-fill-active:#242424;--chatcn-fill-hover:#1C1C1C;--chatcn-press-scale:0.97;--chatcn-press-scale-icon:0.94;--chatcn-primary:#FFFFFF;--chatcn-primary-fg:#000000;--chatcn-primary-hover:#E5E5E5;--chatcn-radius-lg:12px;--chatcn-radius-md:8px;--chatcn-radius-sm:6px;--chatcn-radius-xl:16px;--chatcn-radius-xs:4px;--chatcn-scrollbar:var(--chatcn-alpha-500);--chatcn-scrollbar-hover:var(--chatcn-alpha-600);--chatcn-shadow-md:0 0 0 1px rgba(255,255,255,0.12),0 4px 10px -2px rgba(0,0,0,0.75),0 14px 28px -6px rgba(0,0,0,0.9);--chatcn-shadow-sm:0 0 0 1px rgba(255,255,255,0.1),0 2px 6px -1px rgba(0,0,0,0.7);--chatcn-shadow-xs:0 0 0 1px rgba(255,255,255,0.12),0 1px 2px rgba(0,0,0,0.55);--chatcn-surface:#141414}@keyframes chatcn-caret-blink{0%,49%{opacity:1}50%,100%{opacity:0}}.chatcn-focus:focus-visible{outline:2px solid var(--chatcn-accent);outline-offset:2px}.chatcn-scroll{scrollbar-width:thin;scrollbar-color:var(--chatcn-scrollbar) transparent}.chatcn-scroll:hover{scrollbar-color:var(--chatcn-scrollbar-hover) transparent}.chatcn-scroll::-webkit-scrollbar{width:10px;height:10px}.chatcn-scroll::-webkit-scrollbar-track,.chatcn-scroll::-webkit-scrollbar-corner{background:transparent}.chatcn-scroll::-webkit-scrollbar-thumb{background-color:var(--chatcn-scrollbar);background-clip:content-box;border:3px solid transparent;border-radius:9999px}.chatcn-scroll::-webkit-scrollbar-thumb:hover{background-color:var(--chatcn-scrollbar-hover)}@media (prefers-reduced-motion:reduce){:root{--chatcn-press-scale:1;--chatcn-press-scale-icon:1}}"
if (typeof document !== "undefined" && !document.getElementById("chatcn-research-report")) {
  const style = document.createElement("style")
  style.id = "chatcn-research-report"
  style.textContent = CHATCN_CSS
  document.head.appendChild(style)
}

/* -------------------------------------------------------------------------------------------------
 * Types
 * -----------------------------------------------------------------------------------------------*/

/**
 * Inline text supports `[1]` and `[1, 3]` citations, `**bold**`, `*italic*`, `` `code` `` and
 * `[links](https://...)`. Citations number into `sources`, starting at 1.
 */
export type ResearchReportInline = string

export type ResearchReportBlock =
  | ResearchReportInline
  | { type: "p"; text: ResearchReportInline }
  | { type: "h3"; text: string }
  | { type: "list"; items: ResearchReportInline[]; ordered?: boolean }
  | { type: "quote"; text: ResearchReportInline; cite?: ResearchReportInline }
  | { type: "table"; head: string[]; rows: ResearchReportInline[][]; caption?: string }
  /** Anything custom, such as a chart. `markdown` is what exports get instead. */
  | { type: "node"; node: React.ReactNode; markdown?: string }

export interface ResearchReportSection {
  id: string
  title: string
  blocks: ResearchReportBlock[]
}

/* -------------------------------------------------------------------------------------------------
 * Types and helpers
 * -----------------------------------------------------------------------------------------------*/

interface Source {
  /** Stable id, for example the AI SDK `sourceId`. Defaults to the URL. */
  id?: string
  url: string
  title?: string
  snippet?: string
  /** Defaults to the URL host without `www.`. */
  domain?: string
  /** Optional favicon URL. Falls back to a monochrome letter tile when missing or broken. */
  favicon?: string
}

interface CitationSource extends Source {
  /** The exact passage that supports the claim. Highlighted inside `snippet` when found there. */
  quote?: string
}

export interface ResearchReportSource extends CitationSource {
  /** Author and year, or the publisher, shown under the title in the sources list. */
  byline?: string
}

export interface ResearchReportProps extends Omit<React.ComponentProps<"article">, "title"> {
  title: string
  /** One or two sentences under the title. */
  dek?: ResearchReportInline
  sections: ResearchReportSection[]
  sources: ResearchReportSource[]
  /** Shown in the meta line, for example "Oct 21, 2026". */
  date?: string
  /** Sources read during the run, when more than the ones cited. */
  sourcesRead?: number
  /** The report is still being written: the last block gets the caret and the TOC fills in. */
  streaming?: boolean
  /** `comfortable` sets prose at 16/26, `default` at 15/24. */
  density?: "default" | "comfortable"
  /** Show the sticky table of contents when there is room. On by default. */
  toc?: boolean
  /** Extra actions after Copy and Download. */
  actions?: React.ReactNode
  /** Download file name. Defaults to the title as a slug. */
  filename?: string
  /** Replace the built-in copy. Receives the Markdown. */
  onCopyMarkdown?: (markdown: string) => void
  /** Replace the built-in download. Receives the Markdown. */
  onDownload?: (markdown: string) => void
  /** Optional callback fired when an inline citation number is clicked. */
  onCiteClick?: (index: number) => void
  /** Words per minute for the reading time. Defaults to 230. */
  wordsPerMinute?: number
}

/** Host of a URL without `www.`, or the input when it is not a URL. */
function getSourceDomain(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return url
  }
}

/** The report as GitHub-flavored Markdown with a numbered sources list. */
export function researchReportToMarkdown({
  title,
  dek,
  sections,
  sources,
}: Pick<ResearchReportProps, "title" | "dek" | "sections" | "sources">) {
  const lines: string[] = [`# ${title}`, ""]
  if (dek) lines.push(dek, "")
  for (const section of sections) {
    lines.push(`## ${section.title}`, "")
    for (const block of section.blocks) {
      if (typeof block === "string") lines.push(block, "")
      else if (block.type === "p") lines.push(block.text, "")
      else if (block.type === "h3") lines.push(`### ${block.text}`, "")
      else if (block.type === "quote")
        lines.push(`> ${block.text}${block.cite ? `\n>\n> ${block.cite}` : ""}`, "")
      else if (block.type === "list")
        lines.push(
          ...block.items.map((item, i) => `${block.ordered ? `${i + 1}.` : "-"} ${item}`),
          "",
        )
      else if (block.type === "table") {
        const row = (cells: string[]) =>
          `| ${cells.map((c) => c.replace(/\|/g, "\\|")).join(" | ")} |`
        lines.push(row(block.head), row(block.head.map(() => "---")), ...block.rows.map(row), "")
      } else if (block.markdown) lines.push(block.markdown, "")
    }
  }
  if (sources.length > 0) {
    lines.push("## Sources", "")
    sources.forEach((s, i) => {
      const label = s.title ?? getSourceDomain(s.url)
      lines.push(`${i + 1}. [${label}](${s.url})${s.byline ? `, ${s.byline}` : ""}`)
    })
    lines.push("")
  }
  return lines.join("\n")
}

interface UseChatcnResearchTocOptions {
  /** Section ids in document order. */
  ids: string[]
  /** Finds the element for an id. Defaults to `document.getElementById`. */
  getElement?: (id: string) => HTMLElement | null
  /**
   * Where the reading line sits, as a fraction of the scroll viewport from its top. A section is
   * active once its heading has passed this line. Defaults to 0.2.
   */
  offset?: number
  /** Turn tracking off, for example while the table of contents is hidden. */
  enabled?: boolean
}

interface UseChatcnResearchTocResult {
  /** The section the reader is in. */
  activeId: string | undefined
  /**
   * Mark a section active right away, for example after a table of contents click, so the
   * highlight does not lag behind a smooth scroll.
   */
  setActiveId: (id: string) => void
}

/** Nearest ancestor that scrolls vertically, or `null` for the window. */
function getChatcnScrollParent(el: HTMLElement | null): HTMLElement | null {
  let node = el?.parentElement ?? null
  while (node && node !== document.body && node !== document.documentElement) {
    const { overflowY } = getComputedStyle(node)
    if (overflowY === "auto" || overflowY === "scroll") return node
    node = node.parentElement
  }
  return null
}

/**
 * Scroll spy for a long report: returns the id of the section whose heading most recently passed
 * the reading line, in the window or in whichever ancestor scrolls.
 */
function useChatcnResearchToc({
  ids,
  getElement,
  offset = 0.2,
  enabled = true,
}: UseChatcnResearchTocOptions): UseChatcnResearchTocResult {
  const [activeId, setActive] = React.useState<string | undefined>(ids[0])
  const lock = React.useRef<{ id: string; until: number } | null>(null)
  const key = ids.join("\n")
  const getRef = React.useRef(getElement)
  getRef.current = getElement

  React.useEffect(() => {
    if (!enabled || ids.length === 0) return
    const find = (id: string) => getRef.current?.(id) ?? document.getElementById(id)
    const first = find(ids[0] as string)
    const root = getChatcnScrollParent(first)
    const target: HTMLElement | Window = root ?? window
    let frame = 0

    const measure = () => {
      frame = 0
      if (lock.current && performance.now() < lock.current.until) return
      lock.current = null
      const top = root ? root.getBoundingClientRect().top : 0
      const height = root ? root.clientHeight : window.innerHeight
      const line = top + height * offset
      const scrolled = root
        ? root.scrollTop + root.clientHeight >= root.scrollHeight - 2
        : window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2
      let next = ids[0]
      if (scrolled) next = ids[ids.length - 1]
      else {
        for (const id of ids) {
          const el = find(id)
          if (!el) continue
          if (el.getBoundingClientRect().top <= line) next = id
          else break
        }
      }
      setActive((prev) => (prev === next ? prev : next))
    }
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(measure)
    }
    measure()
    target.addEventListener("scroll", onScroll, { passive: true })
    window.addEventListener("resize", onScroll)
    return () => {
      target.removeEventListener("scroll", onScroll)
      window.removeEventListener("resize", onScroll)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [key, offset, enabled])

  const setActiveId = React.useCallback((id: string) => {
    lock.current = { id, until: performance.now() + 900 }
    setActive(id)
  }, [])

  return { activeId: activeId && ids.includes(activeId) ? activeId : ids[0], setActiveId }
}

/** Plain words of an inline string, for reading time and exports. */
function plainText(text: string) {
  return text
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, "$1")
    .replace(/\s*\[\d+(?:\s*,\s*\d+)*\]/g, "")
    .replace(/\*\*|`|\*/g, "")
}

/* -------------------------------------------------------------------------------------------------
 * Markdown export and reading time
 * -----------------------------------------------------------------------------------------------*/

function blockText(block: ResearchReportBlock): string {
  if (typeof block === "string") return plainText(block)
  switch (block.type) {
    case "p":
    case "h3":
      return plainText(block.text)
    case "quote":
      return plainText(`${block.text} ${block.cite ?? ""}`)
    case "list":
      return block.items.map(plainText).join(" ")
    case "table":
      return [...block.head, ...block.rows.flat()].map(plainText).join(" ")
    case "node":
      return block.markdown ?? ""
  }
}

function countWords(sections: ResearchReportSection[], extra = "") {
  const text = `${extra} ${sections.map((s) => `${s.title} ${s.blocks.map(blockText).join(" ")}`).join(" ")}`
  return text.split(/\s+/).filter(Boolean).length
}

interface InlineContext {
  sources: ResearchReportSource[]
  onCite: (index: number, event: React.MouseEvent<HTMLAnchorElement>) => void
}

type StreamingCaretStatus = "streaming" | "waiting" | "done"

interface StreamingCaretProps extends Omit<React.ComponentProps<"span">, "children"> {
  status?: StreamingCaretStatus
  activity?: unknown
  idleMs?: number
}

function StreamingCaret({
  status = "streaming",
  activity,
  idleMs = 600,
  className,
  ...props
}: StreamingCaretProps) {
  const [idle, setIdle] = React.useState(false)
  const tracking = activity !== undefined && status === "streaming"

  React.useEffect(() => {
    if (!tracking) return
    setIdle(false)
    const id = window.setTimeout(() => setIdle(true), idleMs)
    return () => window.clearTimeout(id)
  }, [activity, tracking, idleMs])

  if (status === "done") return null
  const blinking = status === "waiting" || (tracking && idle)

  return (
    <span
      aria-hidden="true"
      data-slot="streaming-caret"
      data-caret-state={blinking ? "waiting" : "streaming"}
      className={cn(
        "bg-[var(--chatcn-accent)] ms-0.5 inline-block size-[0.55em] translate-y-[0.04em] rounded-[0.12em] align-baseline forced-colors:bg-[CanvasText]",
        blinking &&
          "animate-[chatcn-caret-blink_1.2s_steps(1,end)_infinite] motion-reduce:animate-none",
        className,
      )}
      {...props}
    />
  )
}

/* -------------------------------------------------------------------------------------------------
 * Inline parsing
 * -----------------------------------------------------------------------------------------------*/

const INLINE =
  /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|((?:\s*\[\d+(?:\s*,\s*\d+)*\])+)|\*\*([^*]+)\*\*|`([^`]+)`|\*([^*\s][^*]*)\*/g

function citationNumbers(match: string) {
  return Array.from(match.matchAll(/\d+/g), (m) => Number(m[0]))
}

interface CitationProps extends Omit<React.ComponentPropsWithoutRef<"a">, "href" | "children"> {
  index: number
  source: CitationSource
  variant?: "inline" | "superscript"
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
}

function useCoarsePointer() {
  const [coarse, setCoarse] = React.useState(false)
  React.useEffect(() => {
    const mq = window.matchMedia("(pointer: coarse)")
    const update = () => setCoarse(mq.matches)
    update()
    mq.addEventListener("change", update)
    return () => mq.removeEventListener("change", update)
  }, [])
  return coarse
}

/* -------------------------------------------------------------------------------------------------
 * SourceTile
 * -----------------------------------------------------------------------------------------------*/

interface SourceTileProps extends React.ComponentProps<"span"> {
  source: Pick<Source, "url" | "domain" | "favicon">
}

function SourceTile({ source, className, ...props }: SourceTileProps) {
  const [broken, setBroken] = React.useState(false)
  const domain = source.domain ?? getSourceDomain(source.url)
  const letter =
    domain
      .replace(/^[^a-z0-9]+/i, "")
      .charAt(0)
      .toUpperCase() || "?"
  return (
    <span
      data-slot="source-tile"
      aria-hidden="true"
      className={cn(
        "bg-[var(--chatcn-fill-active)] text-[var(--chatcn-fg-muted)] rounded-[var(--chatcn-radius-xs)] relative grid size-[1.125rem] shrink-0 place-items-center overflow-hidden",
        "text-[0.75rem]/[1rem] leading-none font-medium select-none",
        className,
      )}
      {...props}
    >
      {source.favicon && !broken ? (
        <img
          src={source.favicon}
          alt=""
          width={18}
          height={18}
          loading="lazy"
          onError={() => setBroken(true)}
          className="size-full object-cover"
        />
      ) : (
        letter
      )}
    </span>
  )
}

/** Splits the snippet around the quote so the supporting passage can be highlighted. */
function highlight(snippet: string, quote?: string): React.ReactNode {
  if (!quote) return snippet
  const at = snippet.toLowerCase().indexOf(quote.toLowerCase())
  if (at < 0) return snippet
  return (
    <>
      {snippet.slice(0, at)}
      <mark className="bg-[var(--chatcn-fill-active)] text-[var(--chatcn-fg)] rounded-[var(--chatcn-radius-xs)] box-decoration-clone px-0.5 py-px">
        {snippet.slice(at, at + quote.length)}
      </mark>
      {snippet.slice(at + quote.length)}
    </>
  )
}

type ButtonVariant = "solid" | "outline" | "ghost" | "subtle"

type ButtonSize = "xs" | "sm" | "md" | "lg" | "icon-xs" | "icon-sm" | "icon-md" | "icon-lg"

const base = cn(
  "chatcn-focus inline-flex shrink-0 items-center justify-center gap-1.5 font-medium whitespace-nowrap select-none",
  "ease-[var(--chatcn-ease-standard)] transition-[background-color,color,box-shadow,transform] duration-150",
  "active:scale-[var(--chatcn-press-scale)] active:duration-100 disabled:pointer-events-none disabled:opacity-50",
  "[&_svg]:pointer-events-none [&_svg]:shrink-0",
)

const variants: Record<ButtonVariant, string> = {
  solid: "bg-[var(--chatcn-primary)] text-[var(--chatcn-primary-fg)] hover:bg-[var(--chatcn-primary-hover)]",
  outline: "bg-[var(--chatcn-card)] text-[var(--chatcn-fg)] shadow-[var(--chatcn-shadow-xs)] hover:bg-[var(--chatcn-fill-hover)]",
  ghost: "text-[var(--chatcn-fg-muted)] hover:bg-[var(--chatcn-fill-hover)] hover:text-[var(--chatcn-fg)]",
  subtle: "bg-[var(--chatcn-fill)] text-[var(--chatcn-fg)] hover:bg-[var(--chatcn-fill-hover)]",
}

const sizes: Record<ButtonSize, string> = {
  xs: "h-6 rounded-[var(--chatcn-radius-sm)] px-2 text-[0.75rem]/[1rem] [&_svg]:size-3.5",
  sm: "h-7 rounded-[var(--chatcn-radius-sm)] px-2.5 text-[0.8125rem]/[1.25rem] [&_svg]:size-3.5",
  md: "h-8 rounded-[var(--chatcn-radius-md)] px-3 text-[0.875rem]/[1.25rem] tracking-[-0.003em] [&_svg]:size-4",
  lg: "h-9 rounded-[var(--chatcn-radius-md)] px-3.5 text-[0.875rem]/[1.25rem] tracking-[-0.003em] [&_svg]:size-4",
  "icon-xs": "size-6 rounded-[var(--chatcn-radius-sm)] active:scale-[var(--chatcn-press-scale-icon)] [&_svg]:size-3.5",
  "icon-sm": "size-7 rounded-[var(--chatcn-radius-sm)] active:scale-[var(--chatcn-press-scale-icon)] [&_svg]:size-3.5",
  "icon-md": "size-8 rounded-[var(--chatcn-radius-md)] active:scale-[var(--chatcn-press-scale-icon)] [&_svg]:size-4",
  "icon-lg": "size-9 rounded-[var(--chatcn-radius-md)] active:scale-[var(--chatcn-press-scale-icon)] [&_svg]:size-4",
}

function buttonVariants({
  variant = "ghost",
  size = "md",
}: {
  variant?: ButtonVariant
  size?: ButtonSize
} = {}) {
  return cn(base, variants[variant], sizes[size])
}

interface IconProps extends SVGAttributes<SVGSVGElement> {
  size?: number | string
  strokeWidth?: number | string
  absoluteStrokeWidth?: boolean
  color?: string
  title?: string
}

type Icon = ForwardRefExoticComponent<IconProps & RefAttributes<SVGSVGElement>>
type IconElement = "path" | "circle" | "rect" | "ellipse" | "line" | "polyline" | "polygon"
type IconNode = ReadonlyArray<readonly [IconElement, Readonly<Record<string, string>>]>

const toPascal = (name: string): string =>
  name
    .split("-")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join("")

function createIcon(name: string, iconNode: IconNode): Icon {
  const Component = forwardRef<SVGSVGElement, IconProps>(function ChatcnIcon(
    {
      size = 24,
      strokeWidth = 1.5,
      absoluteStrokeWidth = false,
      color = "currentColor",
      title,
      className,
      children,
      ...rest
    },
    ref,
  ) {
    const stroke = absoluteStrokeWidth
      ? (Number(strokeWidth) * 24) / Number.parseFloat(String(size))
      : strokeWidth
    const labelled = Boolean(title || rest["aria-label"] || rest["aria-labelledby"])
    return createElement(
      "svg",
      {
        ref,
        xmlns: "http://www.w3.org/2000/svg",
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: color,
        strokeWidth: stroke,
        strokeLinecap: "round",
        strokeLinejoin: "round",
        "data-slot": "icon",
        className: className
          ? `chatcn-icon chatcn-icon-${name} ${className}`
          : `chatcn-icon chatcn-icon-${name}`,
        ...(labelled ? { role: "img" } : { "aria-hidden": true }),
        ...rest,
      },
      title ? createElement("title", null, title) : null,
      ...iconNode.map(([tag, attrs], i) => createElement(tag, { key: i, ...attrs })),
      children,
    )
  })
  Component.displayName = `${toPascal(name)}Icon`
  return Component
}

const iconNode: IconNode = [
  ["path", { d: "M10.5 6.5h-4a3 3 0 0 0-3 3v8a3 3 0 0 0 3 3h8a3 3 0 0 0 3-3v-4" }],
  ["path", { d: "M14.5 3.5H18A2.5 2.5 0 0 1 20.5 6v3.5" }],
  ["path", { d: "m10.5 13.5 6.46-6.46" }],
]

const ExternalLinkIcon: Icon = /* @__PURE__ */ createIcon("external-link", iconNode)

interface ButtonProps extends React.ComponentProps<"button"> {
  variant?: ButtonVariant
  size?: ButtonSize
}

interface CopyButtonProps extends Omit<ButtonProps, "value" | "onCopy"> {
  value: string | (() => string)
  label?: string
  onCopy?: (value: string) => void
}

function Button({
  variant = "ghost",
  size = "md",
  type = "button",
  className,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      data-slot="button"
      data-variant={variant}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  )
}

const iconNode2: IconNode = [
  ["path", { d: "M11.5 9h7a2.5 2.5 0 0 1 2.5 2.5v7a2.5 2.5 0 0 1-2.5 2.5h-7A2.5 2.5 0 0 1 9 18.5v-7A2.5 2.5 0 0 1 11.5 9" }],
  ["path", { d: "M6 15h-.5A2.5 2.5 0 0 1 3 12.5v-7A2.5 2.5 0 0 1 5.5 3h7A2.5 2.5 0 0 1 15 5.5V6" }],
]

const CopyIcon: Icon = /* @__PURE__ */ createIcon("copy", iconNode2)

const iconNode3: IconNode = [
  ["path", { d: "m4.5 12.75 3.23 3.23a2.5 2.5 0 0 0 3.54 0l8.48-8.48" }],
]

const CheckIcon: Icon = /* @__PURE__ */ createIcon("check", iconNode3)

function CopyButton({
  value,
  label = "Copy",
  onCopy,
  onClick,
  children,
  size = "icon-sm",
  className,
  ...props
}: CopyButtonProps) {
  const [copies, setCopies] = React.useState(0)
  const [copied, setCopied] = React.useState(false)
  React.useEffect(() => {
    if (!copies) return
    setCopied(true)
    const id = window.setTimeout(() => setCopied(false), 1500)
    return () => window.clearTimeout(id)
  }, [copies])

  const layer = cn(
    "ease-[var(--chatcn-ease-out)] absolute transition-[opacity,transform,filter] duration-150",
    "motion-reduce:scale-100 motion-reduce:blur-none motion-reduce:transition-opacity",
  )
  return (
    <Button
      {...props}
      size={size}
      aria-label={children ? undefined : copied ? "Copied" : label}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented) return
        const text = typeof value === "function" ? value() : value
        navigator.clipboard
          ?.writeText(text)
          .then(() => {
            setCopies((n) => n + 1)
            onCopy?.(text)
          })
          .catch(() => {})
      }}
      className={cn("relative", className)}
    >
      {children ? (
        <>
          <span className="relative grid size-3.5 place-items-center">
            <CopyIcon
              className={cn(
                layer,
                copied ? "scale-75 opacity-0 blur-[2px]" : "scale-100 opacity-100",
              )}
            />
            <CheckIcon
              className={cn(
                layer,
                copied ? "scale-100 opacity-100" : "scale-75 opacity-0 blur-[2px]",
              )}
            />
          </span>
          {children}
        </>
      ) : (
        <>
          <CopyIcon
            className={cn(
              layer,
              copied ? "scale-75 opacity-0 blur-[2px]" : "scale-100 opacity-100",
            )}
          />
          <CheckIcon
            className={cn(
              layer,
              copied ? "scale-100 opacity-100" : "scale-75 opacity-0 blur-[2px]",
            )}
          />
        </>
      )}
      <span aria-live="polite" className="sr-only">
        {copied ? "Copied" : ""}
      </span>
    </Button>
  )
}

function Citation({
  index,
  source,
  variant = "inline",
  open: openProp,
  defaultOpen = false,
  onOpenChange,
  className,
  onClick,
  ...props
}: CitationProps) {
  const [openState, setOpenState] = React.useState(defaultOpen)
  const open = openProp ?? openState
  const setOpen = (next: boolean) => {
    if (openProp === undefined) setOpenState(next)
    onOpenChange?.(next)
  }
  const coarse = useCoarsePointer()
  const domain = source.domain ?? getSourceDomain(source.url)
  const title = source.title ?? domain

  const trigger = (
    <PreviewCard.Trigger
      href={source.url}
      target="_blank"
      rel="noreferrer"
      delay={200}
      closeDelay={100}
      aria-label={`Source ${index}: ${title}`}
      data-slot="citation"
      data-variant={variant}
      onClick={(event) => {
        onClick?.(event)
        if (coarse && !open) {
          event.preventDefault()
          setOpen(true)
        }
      }}
      className={cn(
        "chatcn-focus relative tabular-nums no-underline select-none",
        "ease-[var(--chatcn-ease-standard)] transition-[color,background-color] duration-150",
        "after:absolute after:-inset-1 after:content-['']",
        variant === "inline"
          ? cn(
              "rounded-[var(--chatcn-radius-xs)] bg-[var(--chatcn-fill)] text-[var(--chatcn-fg-muted)] ms-1 inline-flex h-[1.125rem] min-w-[1.125rem] items-center justify-center px-1",
              "text-[0.75rem]/[1rem] relative -top-px align-baseline leading-none font-medium",
              "hover:bg-[var(--chatcn-fill-active)] hover:text-[var(--chatcn-fg)] data-[popup-open]:bg-[var(--chatcn-fill-active)] data-[popup-open]:text-[var(--chatcn-fg)]",
            )
          : cn(
              "rounded-[var(--chatcn-radius-xs)] text-[0.75rem]/[1rem] text-[var(--chatcn-accent)] ms-px px-0.5 leading-none font-semibold",
              "hover:text-[var(--chatcn-primary-hover)] data-[popup-open]:text-[var(--chatcn-primary-hover)]",
            ),
        className,
      )}
      {...props}
    >
      {index}
    </PreviewCard.Trigger>
  )

  return (
    <PreviewCard.Root open={open} onOpenChange={setOpen}>
      {variant === "superscript" ? <sup className="top-[-0.4em]">{trigger}</sup> : trigger}
      <PreviewCard.Portal>
        <PreviewCard.Positioner side="top" sideOffset={6} collisionPadding={8} className="z-50">
          <PreviewCard.Popup
            data-slot="citation-card"
            className={cn(
              "rounded-[var(--chatcn-radius-lg)] bg-[var(--chatcn-surface)] shadow-[var(--chatcn-shadow-md)] w-80 max-w-[calc(100vw-1rem)] origin-[var(--transform-origin)] p-3",
              "ease-[var(--chatcn-ease-out)] transition-[opacity,transform] duration-[180ms]",
              "data-[starting-style]:scale-[0.96] data-[starting-style]:opacity-0",
              "data-[ending-style]:scale-[0.98] data-[ending-style]:opacity-0 data-[ending-style]:duration-[140ms]",
              "data-[instant]:transition-none motion-reduce:transition-opacity",
            )}
          >
            <div className="flex min-w-0 items-center gap-2">
              <SourceTile source={source} className="size-4" />
              <span className="text-[0.75rem]/[1rem] text-[var(--chatcn-fg-subtle)] min-w-0 flex-1 truncate">
                {domain}
              </span>
              <span className="text-[0.75rem]/[1rem] text-[var(--chatcn-accent)] font-medium tabular-nums">
                [{index}]
              </span>
            </div>
            <p className="text-[0.875rem]/[1.25rem] tracking-[-0.003em] text-[var(--chatcn-fg)] mt-2 line-clamp-2 font-medium text-balance">
              {title}
            </p>
            {source.snippet ? (
              <p className="text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg-muted)] mt-1 line-clamp-4 text-pretty">
                {highlight(source.snippet, source.quote)}
              </p>
            ) : null}
            <div className="border-[var(--chatcn-border)] -mx-1.5 mt-3 -mb-1.5 flex items-center gap-1 border-t pt-1.5">
              <a
                href={source.url}
                target="_blank"
                rel="noreferrer"
                className={cn(buttonVariants({ variant: "ghost", size: "xs" }), "me-auto")}
              >
                <ExternalLinkIcon />
                Open source
              </a>
              <CopyButton value={source.url} label="Copy link" size="icon-xs" />
            </div>
          </PreviewCard.Popup>
        </PreviewCard.Positioner>
      </PreviewCard.Portal>
    </PreviewCard.Root>
  )
}

function renderInline(text: string, ctx: InlineContext): React.ReactNode[] {
  const out: React.ReactNode[] = []
  let last = 0
  let key = 0
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0
    if (at > last) out.push(text.slice(last, at))
    last = at + m[0].length
    const [, linkText, linkUrl, cites, bold, code, em] = m
    if (linkText && linkUrl) {
      out.push(
        <a
          key={key++}
          href={linkUrl}
          target="_blank"
          rel="noreferrer"
          className={cn(
            "break-words [overflow-wrap:anywhere] text-[var(--chatcn-fg)] decoration-[var(--chatcn-border-strong)] underline decoration-1 underline-offset-[0.22em]",
            "ease-[var(--chatcn-ease-standard)] hover:decoration-[var(--chatcn-accent)] chatcn-focus rounded-[2px] transition-[text-decoration-color] duration-150",
          )}
        >
          {linkText}
        </a>,
      )
    } else if (cites) {
      const nums = citationNumbers(cites)
      out.push(
        <span key={key++} className="whitespace-nowrap">
          {nums.map((n, i) => {
            const source = ctx.sources[n - 1]
            const comma =
              i > 0 ? (
                <sup
                  aria-hidden="true"
                  className="text-[0.75rem]/[1rem] text-[var(--chatcn-fg-subtle)] top-[-0.4em]"
                >
                  ,
                </sup>
              ) : null
            if (!source)
              return (
                <React.Fragment key={n}>
                  {comma}
                  <sup className="text-[var(--chatcn-accent)] font-semibold">{n}</sup>
                </React.Fragment>
              )
            return (
              <React.Fragment key={n}>
                {comma}
                <Citation
                  index={n}
                  source={source}
                  variant="superscript"
                  onClick={(event) => ctx.onCite(n, event)}
                />
              </React.Fragment>
            )
          })}
        </span>,
      )
    } else if (bold) {
      out.push(
        <strong key={key++} className="text-[var(--chatcn-fg)] font-semibold">
          {bold}
        </strong>,
      )
    } else if (code) {
      out.push(
        <code
          key={key++}
          className="bg-[var(--chatcn-fill)] text-[var(--chatcn-primary-hover)] rounded-[var(--chatcn-radius-xs)] px-1 py-px font-mono text-[0.875em] break-words [overflow-wrap:anywhere]"
        >
          {code}
        </code>,
      )
    } else if (em) {
      out.push(<em key={key++}>{em}</em>)
    }
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

/* -------------------------------------------------------------------------------------------------
 * Actions
 * -----------------------------------------------------------------------------------------------*/

function CopyMarkdownButton({
  getValue,
  onCopy,
}: {
  getValue: () => string
  onCopy?: (v: string) => void
}) {
  const [copied, setCopied] = React.useState(false)
  React.useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 1500)
    return () => window.clearTimeout(id)
  }, [copied])
  const layer = "absolute transition-[opacity,transform,filter] duration-150 ease-[var(--chatcn-ease-out)]"
  return (
    <Button
      size="sm"
      variant="outline"
      onClick={() => {
        const value = getValue()
        if (onCopy) {
          onCopy(value)
          setCopied(true)
          return
        }
        void navigator.clipboard?.writeText(value).then(() => setCopied(true))
      }}
    >
      <span className="relative grid size-3.5 place-items-center">
        <CopyIcon
          className={cn(layer, copied ? "scale-75 opacity-0 blur-[2px]" : "scale-100 opacity-100")}
        />
        <CheckIcon
          className={cn(layer, copied ? "scale-100 opacity-100" : "scale-75 opacity-0 blur-[2px]")}
        />
      </span>
      Copy as Markdown
      <span aria-live="polite" className="sr-only">
        {copied ? "Copied" : ""}
      </span>
    </Button>
  )
}

function slugify(s: string) {
  return (
    s
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64) || "report"
  )
}

const iconNode4: IconNode = [
  ["path", { d: "M3.5 15v2.5a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3V15" }],
  ["path", { d: "m7.5 10.5 3.09 3.09a2 2 0 0 0 2.82 0l3.09-3.09" }],
  ["path", { d: "M12 3.5v7" }],
]

const DownloadIcon: Icon = /* @__PURE__ */ createIcon("download", iconNode4)

/* -------------------------------------------------------------------------------------------------
 * Blocks
 * -----------------------------------------------------------------------------------------------*/

function ReportBlock({
  block,
  ctx,
  caret,
}: {
  block: ResearchReportBlock
  ctx: InlineContext
  caret: React.ReactNode
}) {
  if (typeof block === "string" || block.type === "p") {
    const text = typeof block === "string" ? block : block.text
    return (
      <p className="min-w-0 break-words [overflow-wrap:anywhere] text-[var(--chatcn-fg-muted)] text-pretty">
        {renderInline(text, ctx)}
        {caret}
      </p>
    )
  }
  switch (block.type) {
    case "h3":
      return (
        <h3 className="min-w-0 break-words [overflow-wrap:anywhere] text-[1.0625rem]/[1.5rem] tracking-[-0.01em] text-[var(--chatcn-fg)] mt-6 font-semibold text-balance">
          {block.text}
          {caret}
        </h3>
      )
    case "list": {
      const List = block.ordered ? "ol" : "ul"
      return (
        <List
          className={cn(
            "min-w-0 break-words [overflow-wrap:anywhere] text-[var(--chatcn-fg-muted)] flex flex-col gap-2 ps-6",
            block.ordered
              ? "marker:text-[var(--chatcn-fg-subtle)] list-decimal marker:tabular-nums"
              : "marker:text-[var(--chatcn-accent)] list-disc",
          )}
        >
          {block.items.map((item, i) => (
            <li key={i} className="min-w-0 ps-1 break-words [overflow-wrap:anywhere] text-pretty">
              {renderInline(item, ctx)}
              {i === block.items.length - 1 ? caret : null}
            </li>
          ))}
        </List>
      )
    }
    case "quote":
      return (
        <figure className="min-w-0 border-[var(--chatcn-accent)] border-s-2 ps-5">
          <blockquote className="min-w-0 break-words [overflow-wrap:anywhere] text-[var(--chatcn-fg)] italic text-pretty [hanging-punctuation:first]">
            {renderInline(block.text, ctx)}
            {block.cite ? null : caret}
          </blockquote>
          {block.cite ? (
            <figcaption className="min-w-0 break-words [overflow-wrap:anywhere] text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg-subtle)] mt-2">
              {renderInline(block.cite, ctx)}
              {caret}
            </figcaption>
          ) : null}
        </figure>
      )
    case "table":
      return (
        <figure className="chatcn-scroll -mx-1 overflow-x-auto px-1">
          <table className="text-[0.875rem]/[1.25rem] tracking-[-0.003em] w-full border-collapse text-start tabular-nums">
            {block.caption ? (
              <caption className="text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg-subtle)] mb-2 text-start">
                {block.caption}
              </caption>
            ) : null}
            <thead>
              <tr className="border-[var(--chatcn-border-strong)] border-b">
                {block.head.map((h, idx) => (
                  <th
                    key={`${h}-${idx}`}
                    scope="col"
                    className="text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg)] py-2 pe-4 text-start align-bottom font-medium last:pe-0"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r} className="border-[var(--chatcn-border)] border-b last:border-b-0">
                  {row.map((cell, c) => (
                    <td
                      key={c}
                      className={cn(
                        "py-2.5 pe-4 align-top break-words [overflow-wrap:anywhere] text-pretty last:pe-0",
                        c === 0 ? "text-[var(--chatcn-fg)] font-medium" : "text-[var(--chatcn-fg-muted)]",
                      )}
                    >
                      {renderInline(cell, ctx)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {caret}
        </figure>
      )
    case "node":
      return <div>{block.node}</div>
  }
}

/* -------------------------------------------------------------------------------------------------
 * ResearchReport
 * -----------------------------------------------------------------------------------------------*/

export function ResearchReport({
  title,
  dek,
  sections,
  sources,
  date,
  sourcesRead,
  streaming = false,
  density = "comfortable",
  toc = true,
  actions,
  filename,
  onCopyMarkdown,
  onDownload,
  onCiteClick,
  wordsPerMinute = 230,
  className,
  ...props
}: ResearchReportProps) {
  const uid = React.useId().replace(/:/g, "")
  const rootRef = React.useRef<HTMLElement>(null)
  const sectionDomId = (id: string) => `${uid}-${id}`
  const sourcesId = `${uid}-sources`
  const ids = React.useMemo(
    () => [
      ...sections.map((s) => s.id),
      ...(sources.length > 0 && !streaming ? ["__sources"] : []),
    ],
    [sections, sources.length, streaming],
  )
  const getElement = React.useCallback(
    (id: string) => document.getElementById(id === "__sources" ? sourcesId : sectionDomId(id)),
    [uid, sourcesId],
  )
  const { activeId, setActiveId } = useChatcnResearchToc({ ids, getElement, enabled: toc })
  const [flash, setFlash] = React.useState<number>()

  React.useEffect(() => {
    if (flash === undefined) return
    const id = window.setTimeout(() => setFlash(undefined), 1600)
    return () => window.clearTimeout(id)
  }, [flash])

  const words = React.useMemo(() => countWords(sections, dek), [sections, dek])
  const minutes = Math.max(1, Math.round(words / wordsPerMinute))
  const markdown = () => researchReportToMarkdown({ title, dek, sections, sources })

  const reduced = () =>
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches

  const jumpTo = (el: HTMLElement | null, keyboard: boolean) => {
    if (!el) return
    const behavior: ScrollBehavior = keyboard || reduced() ? "auto" : "smooth"
    const parent = getChatcnScrollParent(el)
    if (parent) {
      const parentRect = parent.getBoundingClientRect()
      const elRect = el.getBoundingClientRect()
      const targetTop = Math.max(0, parent.scrollTop + (elRect.top - parentRect.top) - 24)
      parent.scrollTo({ top: targetTop, behavior })
    } else {
      el.scrollIntoView({ behavior, block: "nearest" })
    }
    el.focus({ preventScroll: true })
  }

  const ctx: InlineContext = {
    sources,
    onCite: (index, event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return
      event.preventDefault()
      onCiteClick?.(index)
      const el = document.getElementById(`${uid}-source-${index}`)
      jumpTo(el, event.detail === 0)
      setFlash(index)
    },
  }

  const lastSection = sections.length - 1
  const caretFor = (s: number, b: number, count: number) =>
    streaming && s === lastSection && b === count - 1 ? (
      <StreamingCaret activity={sections} />
    ) : null

  const prose =
    density === "comfortable"
      ? "text-[1rem]/[1.625rem] tracking-[-0.01em]"
      : "text-[0.9375rem]/[1.5rem] tracking-[-0.006em]"

  const tocItems = [
    ...sections.map((s) => ({ id: s.id, title: s.title })),
    ...(sources.length > 0 && !streaming ? [{ id: "__sources", title: "Sources" }] : []),
  ]

  return (
    <article
      ref={rootRef}
      data-slot="research-report"
      data-streaming={streaming || undefined}
      aria-busy={streaming || undefined}
      className={cn("text-[var(--chatcn-fg)] min-w-0", className)}
      {...props}
    >
      <div
        className={cn(
          "grid min-w-0 grid-cols-1 gap-x-7",
          toc && "xl:grid-cols-[10.5rem_minmax(0,1fr)]",
        )}
      >
        {toc ? (
          <nav
            aria-label="Contents"
            data-slot="research-report-toc"
            className="sticky top-8 hidden self-start xl:block"
          >
            <p className="text-[0.75rem]/[1rem] text-[var(--chatcn-fg-subtle)] mb-3 font-medium">Contents</p>
            <ol className="flex flex-col">
              {tocItems.map((item) => {
                const active = item.id === activeId
                return (
                  <li
                    key={item.id}
                    className="ease-[var(--chatcn-ease-out-soft)] transition-opacity duration-150"
                  >
                    <a
                      href={`#${item.id === "__sources" ? sourcesId : sectionDomId(item.id)}`}
                      aria-current={active ? "location" : undefined}
                      onClick={(event) => {
                        event.preventDefault()
                        setActiveId(item.id)
                        jumpTo(getElement(item.id), event.detail === 0)
                      }}
                      className={cn(
                        "chatcn-focus text-[0.8125rem]/[1.25rem] -ms-px block border-s py-1.5 ps-3 text-pretty",
                        "ease-[var(--chatcn-ease-standard)] transition-[color,border-color] duration-150",
                        active
                          ? "border-[var(--chatcn-accent)] text-[var(--chatcn-fg)] font-medium"
                          : "border-[var(--chatcn-border)] text-[var(--chatcn-fg-subtle)] hover:text-[var(--chatcn-fg-muted)] hover:border-[var(--chatcn-border-strong)]",
                      )}
                    >
                      {item.title}
                    </a>
                  </li>
                )
              })}
            </ol>
          </nav>
        ) : null}

        <div className="w-full min-w-0 max-w-full break-words [overflow-wrap:anywhere]">
          <header className="flex min-w-0 flex-col gap-4 pb-2">
            <h1 className="break-words [overflow-wrap:anywhere] font-serif text-[2rem]/[2.5rem] tracking-[-0.028em] text-[var(--chatcn-fg)] font-semibold text-balance">
              {title}
            </h1>
            {dek ? (
              <p className="break-words [overflow-wrap:anywhere] text-[1.125rem]/[1.625rem] tracking-[-0.015em] text-[var(--chatcn-fg-muted)] text-pretty">
                {renderInline(dek, ctx)}
              </p>
            ) : null}
            <div className="border-[var(--chatcn-border)] mt-2 flex flex-wrap items-center gap-x-4 gap-y-3 border-y py-3">
              <p className="text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg-subtle)] me-auto flex flex-wrap gap-x-1.5 tabular-nums">
                <span>{streaming ? "Writing" : `${minutes} min read`}</span>
                <span aria-hidden="true">·</span>
                <span>
                  {sources.length} {sources.length === 1 ? "source" : "sources"} cited
                  {sourcesRead && sourcesRead > sources.length ? ` of ${sourcesRead} read` : ""}
                </span>
                {date ? (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>{date}</span>
                  </>
                ) : null}
              </p>
              <div className="flex flex-wrap items-center gap-1.5">
                <CopyMarkdownButton getValue={markdown} onCopy={onCopyMarkdown} />
                <Button
                  size="sm"
                  variant="outline"
                  disabled={streaming}
                  onClick={() => {
                    const md = markdown()
                    if (onDownload) return onDownload(md)
                    const url = URL.createObjectURL(new Blob([md], { type: "text/markdown" }))
                    const a = document.createElement("a")
                    a.href = url
                    a.download = `${filename ?? slugify(title)}.md`
                    a.click()
                    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
                  }}
                >
                  <DownloadIcon />
                  Download
                </Button>
                {actions}
              </div>
            </div>
          </header>

          <div className={cn(prose, "text-[var(--chatcn-fg)]")}>
            {sections.map((section, s) => (
              <section
                key={section.id}
                aria-labelledby={sectionDomId(section.id)}
                className="ease-[var(--chatcn-ease-out-soft)] transition-opacity duration-150"
              >
                  <h2
                    id={sectionDomId(section.id)}
                    tabIndex={-1}
                    className="break-words [overflow-wrap:anywhere] font-serif text-[1.375rem]/[1.75rem] tracking-[-0.018em] text-[var(--chatcn-fg)] mt-10 mb-4 scroll-mt-8 font-semibold text-balance outline-none"
                  >
                    {section.title}
                  </h2>
                  <div className="flex min-w-0 flex-col gap-5">
                  {section.blocks.map((block, b) => (
                    <ReportBlock
                      key={b}
                      block={block}
                      ctx={ctx}
                      caret={caretFor(s, b, section.blocks.length)}
                    />
                  ))}
                  {streaming && s === lastSection && section.blocks.length === 0 ? (
                    <p>
                      <StreamingCaret status="waiting" />
                    </p>
                  ) : null}
                </div>
              </section>
            ))}
          </div>

          {sources.length > 0 && !streaming ? (
            <section aria-labelledby={sourcesId} className="mt-12 border-t border-[var(--chatcn-border)] pt-8">
              <h2
                id={sourcesId}
                tabIndex={-1}
                className="font-serif text-[1.375rem]/[1.75rem] tracking-[-0.018em] text-[var(--chatcn-fg)] mb-3 scroll-mt-8 font-semibold outline-none"
              >
                Sources
              </h2>
              <ol className="flex flex-col">
                {sources.map((source, i) => {
                  const n = i + 1
                  const domain = source.domain ?? getSourceDomain(source.url)
                  return (
                    <li key={source.id ?? `${source.url}-${n}`}>
                      <a
                        id={`${uid}-source-${n}`}
                        href={source.url}
                        target="_blank"
                        rel="noreferrer"
                        data-flash={flash === n || undefined}
                        className={cn(
                          "chatcn-focus rounded-[var(--chatcn-radius-md)] -mx-2 grid min-w-0 overflow-hidden scroll-mt-8 grid-cols-[1.5rem_minmax(0,1fr)] gap-x-2 px-2 py-2.5",
                          "ease-[var(--chatcn-ease-standard)] transition-colors duration-150",
                          "hover:bg-[var(--chatcn-fill-hover)] data-[flash]:bg-[var(--chatcn-fill-active)]",
                        )}
                      >
                        <span className="text-[0.8125rem]/[1.25rem] text-[var(--chatcn-fg-subtle)] pt-px text-end font-medium tabular-nums">
                          {n}
                        </span>
                        <span className="flex min-w-0 flex-col gap-0.5">
                          <span className="break-words [overflow-wrap:anywhere] text-[0.875rem]/[1.25rem] tracking-[-0.003em] text-[var(--chatcn-fg)] font-medium text-pretty">
                            {source.title ?? domain}
                          </span>
                          <span className="flex min-w-0 items-center gap-1.5">
                            <SourceTile source={source} className="size-4" />
                            <span className="text-[0.75rem]/[1rem] text-[var(--chatcn-fg-subtle)] truncate">
                              {source.byline ? `${source.byline} · ${domain}` : domain}
                            </span>
                          </span>
                        </span>
                      </a>
                    </li>
                  )
                })}
              </ol>
            </section>
          ) : null}
        </div>
      </div>
    </article>
  )
}

export default ResearchReport
