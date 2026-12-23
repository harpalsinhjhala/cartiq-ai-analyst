"""One small interface over several LLM providers.

The agent only calls `client.complete(system, user)`. Groq, OpenAI and Azure OpenAI
share the OpenAI-compatible API; Anthropic has its own.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

from cartiq.config import LLMSettings, llm_settings

MAX_OUTPUT_TOKENS = 3000
MAX_WAIT_SECONDS = 65


class LLMError(Exception):
    """The LLM could not answer (no key, quota used up, network problem...)."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0


class LLMClient(Protocol):
    def complete(self, system: str, user: str) -> LLMResponse: ...


class OpenAICompatibleClient:
    """Groq, OpenAI and Azure OpenAI."""

    def __init__(self, settings: LLMSettings) -> None:
        from openai import AzureOpenAI, OpenAI

        self.settings = settings
        if settings.provider == "azure_openai":
            self._client = AzureOpenAI(
                api_key=settings.api_key,
                azure_endpoint=settings.base_url,
                api_version=settings.api_version,
                max_retries=0,
            )
        else:
            self._client = OpenAI(
                api_key=settings.api_key, base_url=settings.base_url, max_retries=0, timeout=60
            )

    def complete(self, system: str, user: str) -> LLMResponse:
        models = [self.settings.model]
        if self.settings.fallback_model:
            models.append(self.settings.fallback_model)
        error: Exception | None = None
        for model in models:
            try:
                return self._complete_with_retry(model, system, user)
            except LLMError as exc:
                error = exc
        raise LLMError(str(error))

    def _complete_with_retry(self, model: str, system: str, user: str) -> LLMResponse:
        """Wait out short per-minute limits; give up on long (daily) ones."""
        import openai

        # gpt-oss models reason before answering; "low" is enough here and saves quota.
        extra: dict = {"reasoning_effort": "low"} if "gpt-oss" in model else {}
        if self.settings.provider == "groq":
            extra["temperature"] = 0  # same question, same answer; some OpenAI models reject it
        for attempt in range(4):
            try:
                reply = self._client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    max_completion_tokens=MAX_OUTPUT_TOKENS,
                    extra_body=extra,
                )
                usage = reply.usage
                return LLMResponse(
                    text=reply.choices[0].message.content or "",
                    model=model,
                    tokens_in=usage.prompt_tokens if usage else 0,
                    tokens_out=usage.completion_tokens if usage else 0,
                )
            except openai.RateLimitError as exc:
                wait = float(exc.response.headers.get("retry-after", 5 * (attempt + 1)))
                if wait > MAX_WAIT_SECONDS or attempt == 3:
                    raise LLMError(f"Rate limit reached for {model}.") from exc
                time.sleep(wait + 0.5)
            except (openai.APIConnectionError, openai.InternalServerError) as exc:
                if attempt == 3:
                    raise LLMError(f"{model} is not reachable: {type(exc).__name__}") from exc
                time.sleep(2 * (attempt + 1))
            except openai.OpenAIError as exc:
                raise LLMError(f"{model} rejected the request: {type(exc).__name__}") from exc
        raise LLMError(f"No answer from {model}.")


class AnthropicClient:
    def __init__(self, settings: LLMSettings) -> None:
        import anthropic

        self.settings = settings
        self._client = anthropic.Anthropic(api_key=settings.api_key, max_retries=3, timeout=60)

    def complete(self, system: str, user: str) -> LLMResponse:
        import anthropic

        try:
            reply = self._client.messages.create(
                model=self.settings.model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.AnthropicError as exc:
            raise LLMError(f"Anthropic request failed: {type(exc).__name__}") from exc
        text = "".join(block.text for block in reply.content if block.type == "text")
        return LLMResponse(
            text, self.settings.model, reply.usage.input_tokens, reply.usage.output_tokens
        )


def get_client(settings: LLMSettings | None = None) -> LLMClient:
    settings = settings or llm_settings()
    if not settings.api_key:
        raise LLMError(
            f"No API key for provider '{settings.provider}'. "
            f"Set {settings.provider.upper()}_API_KEY in .env."
        )
    if settings.provider == "anthropic":
        return AnthropicClient(settings)
    return OpenAICompatibleClient(settings)
