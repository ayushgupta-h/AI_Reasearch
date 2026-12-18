"""Unit tests for backend/openrouter_provider.py (offline, mocked httpx)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from openrouter_provider import OpenRouterChatModel, get_openrouter_llm


class TestOpenRouterProvider:
    def test_invoke_sends_openai_payload_and_headers(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "Synthesized answer from OpenRouter."}}]
        }

        with patch("openrouter_provider.httpx.post", return_value=mock_resp) as post_mock:
            llm = get_openrouter_llm(
                model="meta-llama/llama-3.3-70b-instruct:free",
                api_key=' "sk-or-v1-test123" ',
                temperature=0.2,
            )
            result = llm.invoke(
                [
                    SystemMessage(content="You are Quest."),
                    HumanMessage(content="What changed?"),
                    AIMessage(content="Prior turn"),
                ]
            )

        assert result.content == "Synthesized answer from OpenRouter."
        call_args = post_mock.call_args
        assert call_args.args[0] == "https://openrouter.ai/api/v1/chat/completions"
        headers = call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bearer sk-or-v1-test123"
        assert headers["X-Title"] == "Quest Research AI"
        payload = call_args.kwargs["json"]
        assert payload["model"] == "meta-llama/llama-3.3-70b-instruct:free"
        assert payload["messages"] == [
            {"role": "system", "content": "You are Quest."},
            {"role": "user", "content": "What changed?"},
            {"role": "assistant", "content": "Prior turn"},
        ]

    def test_lcel_prompt_pipe_works(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": [{"text": "LCEL output"}]}}]
        }
        llm = OpenRouterChatModel(model="openrouter/auto", api_key="sk-or-v1-abc")
        chain = ChatPromptTemplate.from_messages([("system", "Brief."), ("human", "{q}")]) | llm | StrOutputParser()

        with patch("openrouter_provider.httpx.post", return_value=mock_resp):
            out = chain.invoke({"q": "Hello"})

        assert out == "LCEL output"

    @pytest.mark.parametrize("status_code", [401, 429])
    def test_http_errors_raise_runtime_error(self, status_code: int) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = status_code
        mock_resp.text = "rate limit or auth failure"
        llm = OpenRouterChatModel(model="openrouter/auto", api_key="sk-or-v1-abc")

        with patch("openrouter_provider.httpx.post", return_value=mock_resp):
            with pytest.raises(RuntimeError, match=f"OpenRouter error {status_code}"):
                llm.invoke([HumanMessage(content="Hi")])
