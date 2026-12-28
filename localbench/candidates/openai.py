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
import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator

from ..ports import Chunk, Refused, Request, SettingsError

TIMEOUT_SECONDS = 3600
THINKING_FIELDS = ("reasoning_content", "reasoning")  # where a server puts what the model thought, in a piece of answer
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key and the documents go to the address the person gave and nowhere else: a redirection is
    not followed (urllib would carry the key to the new address), it comes back as an error."""

    def redirect_request(self, *_, **__):
        return None


def thinking_in(line: bytes) -> int:
    """How many characters of thinking one line of an answer carries (a line of a stream, or a whole answer)."""
    if b'"reasoning' not in line:
        return 0
    try:
        answer = json.loads(line.removeprefix(b"data:"))
        parts = [choice.get("delta") or choice.get("message") or {} for choice in answer.get("choices") or []]
    except (ValueError, AttributeError):
        return 0
    return sum(len(part[field]) for part in parts for field in THINKING_FIELDS if isinstance(part.get(field), str))


class OpenAICompatible:
    def __init__(self, settings: dict):
        self.base = settings["url"].rstrip("/").removesuffix("/v1")
        self.model = settings.get("model") or ""
        self.key_env = settings.get("key_env") or ""
        self.thinking = settings.get("thinking") or {}
        self.extra = settings.get("extra") or {}
        self.thinking_seen = 0  # characters of thinking in the answers passed to an agent tool, see thought()
        address = urllib.parse.urlsplit(self.base)
        if address.scheme not in ("http", "https") or not address.hostname:  # urllib would also open file:// and ftp://
            raise SettingsError(f"'{settings['url']}' is not an http:// or https:// address")
        self.encrypted, self.local = address.scheme == "https", address.hostname in LOCAL_HOSTS
        # A server on this computer is reached directly: a proxy set for the system would receive the key
        # and the documents, and could not reach 127.0.0.1 anyway. Another computer is reached as the system says.
        self.opener = urllib.request.build_opener(*[NoRedirect()] + ([urllib.request.ProxyHandler({})] if self.local else []))

    def key(self) -> str:
        key = os.environ.get(self.key_env, "").strip() if self.key_env else ""
        if any(letter.isspace() or not letter.isprintable() for letter in key):  # said without showing the key
            raise SettingsError(f"the key in {self.key_env} holds a space or a line break: set this variable again")
        return key

    def cautions(self) -> list[str]:
        return ["key_in_clear"] if self.key() and not self.encrypted and not self.local else []

    def open(self, path: str, body: dict | None = None):
        return self.send(path, json.dumps(body).encode() if body is not None else None)

    def forward(self, method: str, path: str, content_type: str, body: bytes,
                thinking: str | None = None) -> tuple[int, str, Iterator[bytes]]:
        if not path.startswith("/v1/"):  # the door leads to the API of the model, and to nothing else on that server
            return 404, "application/json", iter([b'{"error": {"message": "only /v1/ goes through the door"}}'])
        if method == "POST" and path.split("?")[0].endswith("/chat/completions"):
            body = self.with_settings(body, thinking)
        try:
            answer = self.send(path, body if method == "POST" else None, content_type or "application/json")
        except Refused as refused:
            return refused.status, "application/json", iter([refused.body.encode()])
        return answer.status, answer.headers.get("Content-Type") or "application/json", self.watched(iter(lambda: answer.read1(65536), b""))

    def watched(self, pieces: Iterator[bytes]) -> Iterator[bytes]:
        """The pieces of an answer, passed on untouched, while the thinking they carry is counted."""
        waiting = b""
        for piece in pieces:
            *lines, waiting = (waiting + piece).split(b"\n")
            self.thinking_seen += sum(thinking_in(line) for line in lines)
            yield piece
        self.thinking_seen += thinking_in(waiting)

    def thought(self) -> int:
        return self.thinking_seen

    def level(self, thinking: str | None) -> dict:
        """The fields that tell this server to think that much."""
        if thinking is None:
            return {}
        if thinking not in self.thinking:
            raise SettingsError(f"thinking level '{thinking}' is not in the [candidate.thinking] table")
        return self.thinking[thinking]

    def with_settings(self, body: bytes, thinking: str | None) -> bytes:
        """A question written by an agent tool, with what the settings of the candidate add to every question."""
        try:
            question = json.loads(body)
        except ValueError:
            return body
        if not isinstance(question, dict):
            return body
        return json.dumps({**question, **self.level(thinking), **self.extra}).encode()

    def send(self, path: str, data: bytes | None, content_type: str = "application/json"):
        headers = {"Content-Type": content_type}
        if self.key():
            headers["Authorization"] = "Bearer " + self.key()
        try:
            return self.opener.open(urllib.request.Request(self.base + path, data, headers), timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            if 300 <= error.code < 400:
                where = error.headers.get("Location") or "another address"
                raise Refused(error.code, f"the server redirects to {where}: if it is yours, give that address with --url") from None
            raise Refused(error.code, error.read().decode("utf-8", "replace")) from None
        except http.client.HTTPException as error:
            raise OSError(f"the server did not answer in HTTP ({error!r})") from None

    def model_name(self) -> str:
        if not self.model:
            with self.open("/v1/models") as answer:
                models = json.load(answer).get("data") or []
            self.model = str(models[0].get("id") or "") if models and isinstance(models[0], dict) else ""
        return self.model

    def describe(self) -> dict:
        return {"adapter": "openai", "model": self.model, "place": "local" if self.local else "remote"}

    def body(self, request: Request) -> dict:
        content: str | list = request.prompt
        if request.images:
            pictures = [{"type": "image_url", "image_url": {
                "url": f"data:{image.media_type};base64,{base64.b64encode(image.data).decode()}"}} for image in request.images]
            content = pictures + [{"type": "text", "text": request.prompt}]
        body = {"model": self.model_name(), "messages": [{"role": "user", "content": content}],
                "temperature": request.temperature, "max_tokens": request.max_tokens, "stream": True,
                "stream_options": {"include_usage": True}}
        body.update(self.level(request.thinking))
        body.update(self.extra)
        return body

    def stream(self, request: Request) -> Iterator[Chunk]:
        with self.open("/v1/chat/completions", self.body(request)) as answer:
            try:
                for raw in answer:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:") or line == "data: [DONE]":
                        continue
                    event = json.loads(line[5:])
                    if event.get("error"):  # an error sent in the middle of the answer is not an empty answer
                        error = event["error"] if isinstance(event["error"], dict) else {"message": event["error"]}
                        code = error.get("code")
                        raise Refused(code if isinstance(code, int) else 500, str(error.get("message") or error))
                    delta = (event.get("choices") or [{}])[0].get("delta") or {}
                    yield Chunk(text=delta.get("content") or "",
                                thinking=any(delta.get(field) for field in THINKING_FIELDS),
                                usage=event.get("usage") or {})
            except http.client.HTTPException as error:
                raise OSError(f"the answer was cut ({error!r})") from None


def create(settings: dict) -> OpenAICompatible:
    return OpenAICompatible(settings)
