"""Candidate adapter: any server that speaks the OpenAI chat API with streaming.

Local engines (llama.cpp and its relatives, Ollama, LM Studio...), proxies and most hosted APIs. Settings,
from the [candidate] table of the configuration:

    url       address of the server, with or without /v1
    model     model name; empty: the first one the server lists
    key_env   name of the environment variable that holds the key, when the server asks for one
    thinking  table: level name -> fields merged as they are into the request body
    extra     fields added to every request body
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator

from ..ports import Chunk, Refused, Request, SettingsError

TIMEOUT_SECONDS = 3600
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class OpenAICompatible:
    def __init__(self, settings: dict):
        self.base = settings["url"].rstrip("/").removesuffix("/v1")
        self.model = settings.get("model") or ""
        self.key_env = settings.get("key_env") or ""
        self.thinking = settings.get("thinking") or {}
        self.extra = settings.get("extra") or {}

    def open(self, path: str, body: dict | None = None):
        headers = {"Content-Type": "application/json"}
        if self.key_env and os.environ.get(self.key_env):
            headers["Authorization"] = "Bearer " + os.environ[self.key_env].strip()
        data = json.dumps(body).encode() if body is not None else None
        try:
            return urllib.request.urlopen(urllib.request.Request(self.base + path, data, headers), timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            raise Refused(error.code, error.read().decode("utf-8", "replace")) from None

    def model_name(self) -> str:
        if not self.model:
            with self.open("/v1/models") as answer:
                models = json.load(answer).get("data") or []
            self.model = models[0]["id"] if models else ""
        return self.model

    def describe(self) -> dict:
        host = urllib.parse.urlsplit(self.base).hostname or ""
        return {"adapter": "openai", "model": self.model, "place": "local" if host in LOCAL_HOSTS else "remote"}

    def body(self, request: Request) -> dict:
        content: str | list = request.prompt
        if request.images:
            pictures = [{"type": "image_url", "image_url": {
                "url": f"data:{image.media_type};base64,{base64.b64encode(image.data).decode()}"}} for image in request.images]
            content = pictures + [{"type": "text", "text": request.prompt}]
        body = {"model": self.model_name(), "messages": [{"role": "user", "content": content}],
                "temperature": request.temperature, "max_tokens": request.max_tokens, "stream": True,
                "stream_options": {"include_usage": True}}
        if request.thinking is not None:
            if request.thinking not in self.thinking:
                raise SettingsError(f"thinking level '{request.thinking}' is not in the [candidate.thinking] table")
            body.update(self.thinking[request.thinking])
        body.update(self.extra)
        return body

    def stream(self, request: Request) -> Iterator[Chunk]:
        with self.open("/v1/chat/completions", self.body(request)) as answer:
            for raw in answer:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line == "data: [DONE]":
                    continue
                event = json.loads(line[5:])
                delta = (event.get("choices") or [{}])[0].get("delta") or {}
                yield Chunk(text=delta.get("content") or "",
                            thinking=bool(delta.get("reasoning_content") or delta.get("reasoning")),
                            usage=event.get("usage") or {})


def create(settings: dict) -> OpenAICompatible:
    return OpenAICompatible(settings)
