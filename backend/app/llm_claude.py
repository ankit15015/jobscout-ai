"""Anthropic Claude provider (paid; recommended once real users upload resumes)."""
import base64
import json
import os

import anthropic

from .llm_errors import LLMError
from .resume import ResumeInput

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _resume_block(resume: ResumeInput) -> dict:
    if resume.kind == "pdf":
        source = {"type": "base64", "media_type": "application/pdf",
                  "data": base64.standard_b64encode(resume.pdf_bytes).decode("ascii")}
    else:
        source = {"type": "text", "media_type": "text/plain", "data": resume.text}
    return {"type": "document", "source": source, "title": "Candidate resume"}


def generate_json(system: str, schema: dict, text: str, resume: ResumeInput | None = None,
                  max_tokens: int = 16000, timeout_s: int = 120) -> dict:
    content = ([_resume_block(resume)] if resume is not None else []) + [{"type": "text", "text": text}]
    try:
        response = _get_client().with_options(timeout=timeout_s).beta.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
            max_tokens=max_tokens,
            system=system,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            # If a safety classifier declines, retry on a fallback model automatically.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.RateLimitError as exc:
        raise LLMError("The AI service is busy. Please try again in a minute.") from exc
    except anthropic.BadRequestError as exc:
        raise LLMError("The AI could not process this request. Try another file format.") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"AI service error ({exc.status_code}). Please try again.") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("Could not reach the AI service. Please try again.") from exc

    if response.stop_reason == "refusal":
        raise LLMError("The AI declined to process this request.")
    if response.stop_reason == "max_tokens":
        raise LLMError("The AI response was cut off. Please try again.")
    try:
        return json.loads("".join(b.text for b in response.content if b.type == "text"))
    except json.JSONDecodeError as exc:
        raise LLMError("The AI returned an unexpected response. Please try again.") from exc
