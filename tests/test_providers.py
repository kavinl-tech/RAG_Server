from __future__ import annotations

from types import SimpleNamespace

import pytest

from rag_server.providers import ProviderResponseError, _chat_response_text


def test_extracts_standard_chat_completion_content():
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content="standard answer"))
        ]
    )

    assert _chat_response_text(response) == "standard answer"


def test_accepts_plain_text_gateway_response():
    assert _chat_response_text("plain gateway answer") == "plain gateway answer"


def test_accepts_json_encoded_gateway_response():
    response = (
        '{"choices":[{"message":{"content":"encoded answer"}}]}'
    )

    assert _chat_response_text(response) == "encoded answer"


def test_joins_multimodal_text_content_blocks():
    response = {
        "choices": [
            {
                "message": {
                    "content": [
                        {"type": "text", "text": "first"},
                        {"type": "text", "text": "second"},
                    ]
                }
            }
        ]
    }

    assert _chat_response_text(response) == "first\nsecond"


def test_rejects_gateway_html_instead_of_displaying_it_as_an_answer():
    response = """<!doctype html>
    <html><head><title>AI API Gateway</title></head><body></body></html>
    """

    with pytest.raises(ProviderResponseError, match="/v1"):
        _chat_response_text(response)
