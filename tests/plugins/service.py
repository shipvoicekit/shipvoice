"""A vendor's HTTP API on localhost, so a plugin's tests run its real client.

Each test answers the requests it expects with `on`; any other request gets a
404, and every request is kept in `calls`, so a call the plugin makes to the
wrong path, with the wrong body, or for the wrong caller fails the test.
"""

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit


@dataclass
class Call:
    method: str
    path: str
    query: dict[str, list[str]]
    body: Any
    headers: dict[str, str]


# (status, JSON body) or (status, JSON body, extra response headers)
Answer = Callable[[Call], tuple[Any, ...]]


@dataclass
class Service:
    url: str = ""
    calls: list[Call] = field(default_factory=list)
    routes: dict[tuple[str, str], Answer] = field(default_factory=dict)

    def on(self, method: str, path: str, answer: Answer | Any, status: int = 200):
        """Answer METHOD path with `answer(call)`, or with this fixed JSON body."""
        if callable(answer):
            self.routes[(method, path)] = answer
        else:
            self.routes[(method, path)] = lambda _call: (status, answer)

    def made(self, method: str, path: str) -> list[Call]:
        return [c for c in self.calls if c.method == method and c.path == path]

    def unanswered(self) -> list[str]:
        return [
            f"{c.method} {c.path}"
            for c in self.calls
            if (c.method, c.path) not in self.routes
        ]


def start(service: Service) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _serve(self) -> None:
            parts = urlsplit(self.path)
            size = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(size) if size else b""
            try:
                body = json.loads(raw) if raw else None
            except ValueError:
                body = raw.decode()
            call = Call(
                self.command,
                parts.path,
                parse_qs(parts.query),
                body,
                {k.lower(): v for k, v in self.headers.items()},
            )
            service.calls.append(call)
            answer = service.routes.get((self.command, parts.path))
            status, payload, *extra = (
                answer(call)
                if answer
                else (404, {"message": f"no such route: {self.command} {parts.path}"})
            )
            data = json.dumps(payload).encode()
            self.send_response(status)
            for name, value in (extra[0] if extra else {}).items():
                self.send_header(name, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    service.url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def openai_embeddings(vector: list[float]) -> Answer:
    """OpenAI's POST /v1/embeddings: `vector` for every input, in the format asked."""
    import base64
    import struct

    def answer(call: Call) -> tuple[Any, ...]:
        if set(call.body) - {"model", "input", "encoding_format"}:
            return 400, {"error": {"message": f"unexpected fields: {call.body}"}}
        inputs = call.body["input"]
        if call.body.get("encoding_format") == "base64":
            packed = struct.pack(f"<{len(vector)}f", *vector)
            item: Any = base64.b64encode(packed).decode()
        else:
            item = vector
        data = [
            {"object": "embedding", "index": i, "embedding": item}
            for i in range(len(inputs))
        ]
        usage = {"prompt_tokens": len(inputs), "total_tokens": len(inputs)}
        return 200, {
            "object": "list",
            "model": call.body["model"],
            "data": data,
            "usage": usage,
        }

    return answer
