"""Pick the configured AI provider (AI_PROVIDER in .env: gemini | claude)."""
import os

from .llm_errors import LLMError
from .resume import ResumeInput

KEYS = {"gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}


def provider_name() -> str:
    return os.getenv("AI_PROVIDER", "gemini").strip().lower()


def provider_configured() -> bool:
    key = KEYS.get(provider_name())
    return bool(key and os.getenv(key))


def generate_json(system: str, schema: dict, text: str, resume: ResumeInput | None = None,
                  max_tokens: int = 16000, timeout_s: int = 45) -> dict:
    name = provider_name()
    if name == "gemini":
        from .llm_gemini import generate_json as impl
    elif name == "claude":
        from .llm_claude import generate_json as impl
    else:
        raise LLMError(f"Unknown AI_PROVIDER '{name}'. Use 'gemini' or 'claude'.")
    if not provider_configured():
        raise LLMError("The AI service is not configured on this server.")
    return impl(system, schema, text, resume=resume, max_tokens=max_tokens, timeout_s=timeout_s)
