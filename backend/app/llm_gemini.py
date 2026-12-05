"""Google Gemini provider (free tier available at aistudio.google.com)."""
import json
import os

from google import genai
from google.genai import errors, types

from .llm_errors import LLMError
from .resume import ResumeInput

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(
            api_key=os.environ["GEMINI_API_KEY"],
            # One quick retry, then move on to the next model instead of waiting minutes.
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1, max_delay=3),
            ),
        )
    return _client


def _models() -> list[str]:
    """Primary model first, then backups used when it is busy or out of free quota."""
    primary = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
    backups = os.getenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite")
    models = [primary] + [m.strip() for m in backups.split(",") if m.strip()]
    return list(dict.fromkeys(models))  # de-duplicate, keep order


def generate_json(system: str, schema: dict, text: str, resume: ResumeInput | None = None,
                  max_tokens: int = 16000, timeout_s: int = 45) -> dict:
    contents: list = []
    if resume is not None:
        if resume.kind == "pdf":
            contents.append(types.Part.from_bytes(data=resume.pdf_bytes, mime_type="application/pdf"))
        else:
            contents.append(types.Part.from_text(text=f"<resume>\n{resume.text}\n</resume>"))
    contents.append(text)

    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema,
        max_output_tokens=max_tokens,
        http_options=types.HttpOptions(timeout=timeout_s * 1000),
    )
    response = None
    last_exc: errors.APIError | None = None
    for model in _models():
        try:
            response = _get_client().models.generate_content(model=model, contents=contents, config=config)
            break
        except (errors.ServerError, errors.ClientError) as exc:
            last_exc = exc
            # Busy (5xx), out of free quota (429) or model unavailable (404): try the next model.
            if isinstance(exc, errors.ServerError) or exc.code in (404, 429):
                continue
            if exc.code in (401, 403):
                raise LLMError("The AI service key is invalid or missing permissions.") from exc
            raise LLMError("The AI could not process this request. Try another file format.") from exc
        except errors.APIError as exc:
            raise LLMError(f"AI service error ({exc.code}). Please try again.") from exc

    if response is None:
        if last_exc is not None and last_exc.code == 429:
            raise LLMError("Daily free AI limit reached. Please try again later.") from last_exc
        raise LLMError("The AI service is busy. Please try again in a minute.") from last_exc

    if response.prompt_feedback and response.prompt_feedback.block_reason:
        raise LLMError("The AI declined to process this request.")
    candidate = response.candidates[0] if response.candidates else None
    reason = candidate.finish_reason if candidate else None
    if reason == types.FinishReason.MAX_TOKENS:
        raise LLMError("The AI response was cut off. Please try again.")
    if reason not in (None, types.FinishReason.STOP):
        raise LLMError("The AI declined to process this request.")
    try:
        return json.loads(response.text or "")
    except json.JSONDecodeError as exc:
        raise LLMError("The AI returned an unexpected response. Please try again.") from exc
