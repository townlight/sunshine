"""Talk to the model program on the town's own computer. No other address is ever used."""
from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

import httpx

from townlight_records.config import settings

from .finder import Question

SEARCH_WORDS = ("Instruct: Given a public records request, retrieve requests that ask for "
                "the same records\nQuery:")
ANSWER_SECONDS = 900.0
KEEP_LOADED = "5m"
# The model that answers leaves soon after the last question. If it stays, another model or
# another memory size waits for that whole time. It must be shorter than runner.BREAK.
KEEP_CHAT = 2


@dataclass(frozen=True)
class Model:
    """A model with one job. Only this exact version passed our tests."""

    name: str
    digest: str
    size: int


NEAR_MODEL = Model(
    "qwen3-embedding:0.6b",
    "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d", 639_150_858)
READ_MODEL = Model(
    "gemma4:e4b",
    "dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c", 6_583_656_505)
MODELS = (NEAR_MODEL, READ_MODEL)


class NotReachable(Exception):
    """The model program does not answer."""


class ModelFailed(Exception):
    """The model program answers, but this one question failed."""


class LocalAI:
    def __init__(self, base_url: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(
            base_url=(base_url or settings.ollama_base_url).rstrip("/"), transport=transport,
            timeout=httpx.Timeout(ANSWER_SECONDS, connect=10.0), trust_env=False)

    async def close(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            reply = await self._http.request(method, path, json=body)
        except httpx.TimeoutException as error:
            raise ModelFailed("The model took too long.") from error
        except httpx.TransportError as error:
            raise NotReachable(str(error)) from error
        if reply.status_code != 200:
            raise ModelFailed(f"The model program answered {reply.status_code}.")
        return reply.json()

    async def missing(self) -> list[Model]:
        """Models that are not on this computer in the tested version."""
        listed = (await self._call("GET", "/api/tags")).get("models") or []
        here = {(item.get("name"), item.get("digest")) for item in listed}
        return [model for model in MODELS if (model.name, model.digest) not in here]

    async def download(self, model: Model) -> AsyncIterator[int]:
        """Fetch one model. Gives the number of bytes that are here so far."""
        parts: dict[str, int] = {}
        try:
            async with self._http.stream(
                "POST", "/api/pull", json={"model": model.name, "stream": True},
                timeout=httpx.Timeout(ANSWER_SECONDS, connect=10.0),
            ) as reply:
                if reply.status_code != 200:
                    raise ModelFailed(f"The model program answered {reply.status_code}.")
                async for line in reply.aiter_lines():
                    if not line.strip():
                        continue
                    news = json.loads(line)
                    if news.get("error"):
                        raise ModelFailed(str(news["error"])[:300])
                    if news.get("digest"):
                        parts[news["digest"]] = int(news.get("completed") or 0)
                        yield sum(parts.values())
        except httpx.TimeoutException as error:
            raise ModelFailed("The download stopped.") from error
        except httpx.TransportError as error:
            raise NotReachable(str(error)) from error

    async def others_in_use(self) -> frozenset[tuple[str, str]]:
        """Other loaded models with the time they will be unloaded. That time moves at each use."""
        loaded = (await self._call("GET", "/api/ps")).get("models") or []
        ours = {model.name for model in MODELS}
        return frozenset((str(item.get("name")), str(item.get("expires_at")))
                         for item in loaded if item.get("name") not in ours)

    async def vectors(self, texts: Sequence[str]) -> list[list[float]]:
        reply = await self._call("POST", "/api/embed", {
            "model": NEAR_MODEL.name, "input": [SEARCH_WORDS + text for text in texts],
            "keep_alive": KEEP_LOADED})
        found = reply.get("embeddings") or []
        if len(found) != len(texts):
            raise ModelFailed("The model gave no usable answer.")
        return found

    async def ask(self, question: Question) -> str:
        """One of the allowed answers. A reply without one is a failure, so it is asked again."""
        reply = await self._call("POST", "/api/chat", {
            "model": READ_MODEL.name, "stream": False, "think": question.think,
            "keep_alive": KEEP_CHAT,
            # Another num_ctx makes the program load the model again, so all questions use one.
            "options": {"temperature": 0, "seed": 7, "num_ctx": 8192,
                        "num_predict": 3000 if question.think else 200},
            "messages": [{"role": "system", "content": question.prompt},
                         {"role": "user", "content": question.text}]})
        said = str((reply.get("message") or {}).get("content") or "")
        found = re.findall(rf"ANSWER:\W*({'|'.join(question.answers)})", said)
        if not found:
            raise ModelFailed("The model gave no usable answer.")
        return found[-1]
