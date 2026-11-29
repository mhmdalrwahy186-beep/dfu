"""Configurable LLM providers with strict schema-validated JSON output.

Language models are used ONLY for unstructured analysis (news interpretation,
sentiment nuance, critical review, explanations). They never compute prices,
position sizes, risk checks or consensus, and they cannot place orders.
Every response is validated against a Pydantic schema; anything invalid raises
LLMError and the calling agent fails closed (ERROR -> NO TRADE).
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Anthropic prices from the official price list;
# other providers are estimates - verify against your provider's current pricing.
PRICING = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "gpt-4.1-mini": (0.40, 1.60),
    "gemini-2.0-flash": (0.10, 0.40),
}


class LLMError(RuntimeError):
    pass


@dataclass
class LLMUsage:
    provider: str
    model: str
    tokens_in: int
    tokens_out: int

    @property
    def cost_usd(self) -> float:
        pin, pout = PRICING.get(self.model, (0.0, 0.0))
        return (self.tokens_in * pin + self.tokens_out * pout) / 1_000_000


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    async def complete_json(self, system: str, user: str, schema: type[BaseModel],
                            max_tokens: int = 2000) -> tuple[BaseModel, LLMUsage]: ...


def _validate(schema: type[BaseModel], text: str) -> BaseModel:
    try:
        start, end = text.find("{"), text.rfind("}")
        return schema.model_validate_json(text[start:end + 1] if start >= 0 else text)
    except (ValidationError, ValueError) as exc:
        raise LLMError(f"LLM output failed schema validation: {exc}") from exc


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=60.0, max_retries=2)
        self.model = model

    async def complete_json(self, system, user, schema, max_tokens=2000):
        a = self._anthropic
        try:
            resp = await self.client.beta.messages.parse(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except a.RateLimitError as exc:
            raise LLMError("Anthropic rate limited") from exc
        except a.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}") from exc
        except a.APIConnectionError as exc:
            raise LLMError("Anthropic connection error") from exc
        if resp.stop_reason == "refusal":
            raise LLMError("model declined the request")
        if resp.parsed_output is None:
            raise LLMError("no structured output returned")
        usage = LLMUsage(self.name, self.model, resp.usage.input_tokens, resp.usage.output_tokens)
        return schema.model_validate(resp.parsed_output.model_dump()), usage


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1"):
        self.api_key, self.model, self.base_url = api_key, model, base_url

    async def complete_json(self, system, user, schema, max_tokens=2000):
        body = {
            "model": self.model, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": schema.__name__, "schema": schema.model_json_schema()}},
        }
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(f"{self.base_url}/chat/completions", json=body,
                                 headers={"Authorization": f"Bearer {self.api_key}"})
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"OpenAI request failed: {type(exc).__name__}") from exc
        text = data["choices"][0]["message"].get("content") or ""
        u = data.get("usage", {})
        return _validate(schema, text), LLMUsage(self.name, self.model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        self.api_key, self.model = api_key, model

    async def complete_json(self, system, user, schema, max_tokens=2000):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens}}
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(url, json=body, headers={"x-goog-api-key": self.api_key})
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"Gemini request failed: {type(exc).__name__}") from exc
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise LLMError("Gemini returned no content") from exc
        u = data.get("usageMetadata", {})
        return _validate(schema, text), LLMUsage(self.name, self.model, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0))


class LocalProvider(LLMProvider):
    """Ollama-compatible local model server."""

    name = "local"

    def __init__(self, base_url: str, model: str):
        self.base_url, self.model = base_url.rstrip("/"), model

    async def complete_json(self, system, user, schema, max_tokens=2000):
        body = {"model": self.model, "stream": False, "format": schema.model_json_schema(),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"num_predict": max_tokens}}
        try:
            async with httpx.AsyncClient(timeout=120) as c:
                r = await c.post(f"{self.base_url}/api/chat", json=body)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"local LLM request failed: {type(exc).__name__}") from exc
        text = data.get("message", {}).get("content", "")
        return _validate(schema, text), LLMUsage(self.name, self.model, data.get("prompt_eval_count", 0), data.get("eval_count", 0))


def build_providers(settings) -> dict[str, LLMProvider]:
    providers: dict[str, LLMProvider] = {}
    if settings.anthropic_api_key:
        providers["anthropic"] = AnthropicProvider(settings.anthropic_api_key, settings.anthropic_model)
    if settings.openai_api_key:
        providers["openai"] = OpenAIProvider(settings.openai_api_key, settings.openai_model)
    if settings.gemini_api_key:
        providers["gemini"] = GeminiProvider(settings.gemini_api_key, settings.gemini_model)
    if settings.local_llm_url:
        providers["local"] = LocalProvider(settings.local_llm_url, settings.local_llm_model)
    return providers


__all__ = ["LLMProvider", "LLMError", "LLMUsage", "build_providers", "PRICING", "json"]
