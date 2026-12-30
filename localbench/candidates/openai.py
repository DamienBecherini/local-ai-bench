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
THROUGH_THE_DOOR = (("GET", "/v1/models"), ("POST", "/v1/chat/completions"))  # all a sandbox may ask, compared exactly
LINKED = ("image_url", "audio_url", "video_url", "file_url")  # parts of a question that a server would go and fetch
THINKING_FIELDS = ("reasoning_content", "reasoning")  # where a server puts what the model thought, in a piece of answer
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key and the documents go to the address the person gave and nowhere else: a redirection is
    not followed (urllib would carry the key to the new address), it comes back as an error."""

    def redirect_request(self, *_, **__):
        return None


def refusal(status: int, message: str) -> tuple[int, str, Iterator[bytes]]:
    return status, "application/json", iter([json.dumps({"error": {"message": message}}).encode()])


def elsewhere(value, depth: int = 0) -> bool:
    """Does a question name an image, a sound or a file by an address other than its own content (data:)?"""
    if depth > 20:
        return True  # nothing honest is nested that deep
    if isinstance(value, list):
        return any(elsewhere(item, depth + 1) for item in value)
    if not isinstance(value, dict):
        return False
    for name, item in value.items():
        if name in LINKED:
            address = item.get("url") if isinstance(item, dict) else item
            if not isinstance(address, str) or not address.startswith("data:"):
                return True
        elif elsewhere(item, depth + 1):
            return True
    return False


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
        """What a sandbox may ask, and nothing else: the list of models, and a chat question to the model of this
        candidate. The request is written by programs the model controls, so only its content is kept."""
        if (method, path) not in THROUGH_THE_DOOR:
            return refusal(403, "only GET /v1/models and POST /v1/chat/completions go through the door")
        data = None
        if method == "POST":
            try:
                question = json.loads(body)
            except (ValueError, RecursionError):
                question = None
            if not isinstance(question, dict):
                return refusal(400, "a chat question is a JSON object")
            if elsewhere(question):  # the server of the model would fetch that address itself: a way out of the sandbox
                return refusal(400, "an image is given in the question itself (a data: address), not by a link")
            data = json.dumps({**question, "model": self.model_name(), **self.level(thinking), **self.extra}).encode()
        try:
            answer = self.send(path, data)
        except Refused as refused:
            return refused.status, "application/json", iter([refused.body.encode()])
        return answer.status, answer.headers.get("Content-Type") or "application/json", self.watched(self.pieces(answer))

    @staticmethod
    def pieces(answer) -> Iterator[bytes]:
        """The answer of the server, piece by piece; closing this iterator hangs up on the server."""
        try:
            while piece := answer.read1(65536):
                yield piece
        finally:
            answer.close()

    def watched(self, pieces: Iterator[bytes]) -> Iterator[bytes]:
        """The pieces of an answer, passed on untouched, while the thinking they carry is counted."""
        waiting = b""
        try:
            for piece in pieces:
                *lines, waiting = (waiting + piece).split(b"\n")
                self.thinking_seen += sum(thinking_in(line) for line in lines)
                yield piece
            self.thinking_seen += thinking_in(waiting)
        finally:
            if hasattr(pieces, "close"):
                pieces.close()

    def thought(self) -> int:
        return self.thinking_seen

    def level(self, thinking: str | None) -> dict:
        """The fields that tell this server to think that much."""
        if thinking is None:
            return {}
        if thinking not in self.thinking:
            raise SettingsError(f"thinking level '{thinking}' is not in the [candidate.thinking] table")
        return self.thinking[thinking]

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

    def next_word(self, request: Request, most: int) -> list[tuple[str, float]]:
        """The same question without streaming, with the fields `logprobs` and `top_logprobs` of the OpenAI chat
        API: the answer then lists, for its first token, the likeliest ones and their probabilities. A server
        that does not know these fields answers without them: nothing is returned."""
        body = {**self.body(request), "stream": False, "logprobs": True, "top_logprobs": most}
        del body["stream_options"]  # some servers refuse it in a question that is not streamed
        with self.open("/v1/chat/completions", body) as answer:
            try:
                reply = json.load(answer)
            except http.client.HTTPException as error:
                raise OSError(f"the answer was cut ({error!r})") from None
        if isinstance(reply, dict) and reply.get("error"):
            error = reply["error"] if isinstance(reply["error"], dict) else {"message": reply["error"]}
            raise Refused(error.get("code") if isinstance(error.get("code"), int) else 500, str(error.get("message") or error))
        try:
            first = reply["choices"][0]["logprobs"]["content"][0]
            return [(str(item["token"]), float(item["logprob"])) for item in (first.get("top_logprobs") or [first])[:most]]
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            return []


def create(settings: dict) -> OpenAICompatible:
    return OpenAICompatible(settings)
