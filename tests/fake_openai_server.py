"""Fake OpenAI-compatible server for REAL end-to-end tests of LocForge.

Serves the two endpoints LocForge uses:
- GET  /v1/models
- POST /v1/chat/completions

The completion handler parses LocForge's numbered prompt ("[1] text") and
answers with the same numbering, preserving __LF_PH_N__ protection tokens
exactly like a real model must. Run standalone:

    python tests/fake_openai_server.py 8765
"""

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LINE_RE = re.compile(r"^\[(\d+)\]\s*(.*)$")
TOKEN_RE = re.compile(r"__LF_PH_\d+__")


def fake_translate(text: str, index: int) -> str:
    """Deterministic Persian 'translation' that keeps protection tokens."""
    tokens = TOKEN_RE.findall(text)
    body = "ترجمه_فارسی_" + str(index)
    if tokens:
        body += " " + " ".join(tokens)
    return body


class Handler(BaseHTTPRequestHandler):
    api_key_seen = []
    request_count = 0
    delay_seconds = 0.0  # set from outside for cancel tests

    def log_message(self, fmt, *args):  # silence request logging
        pass

    def _json(self, payload, status=200):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._json({
                "object": "list",
                "data": [
                    {"id": "fake-model-small", "object": "model"},
                    {"id": "fake-model-large", "object": "model"},
                ],
            })
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        auth = self.headers.get("Authorization", "")
        Handler.api_key_seen.append(auth)
        Handler.request_count += 1

        if Handler.delay_seconds:
            time.sleep(Handler.delay_seconds)

        if self.path.rstrip("/").endswith("/chat/completions"):
            try:
                request = json.loads(raw)
            except json.JSONDecodeError:
                self._json({"error": "bad json"}, 400)
                return

            user_content = ""
            for message in request.get("messages", []):
                if message.get("role") == "user":
                    user_content = message.get("content", "")

            out_lines = []
            for line in user_content.splitlines():
                match = LINE_RE.match(line.strip())
                if match:
                    index, text = match.groups()
                    out_lines.append(f"[{index}] {fake_translate(text, index)}")

            if not out_lines:
                # connection-test request ("Reply with exactly: OK")
                out_lines = ["OK"]

            self._json({
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "model": request.get("model", "fake"),
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": "\n".join(out_lines)},
                    "finish_reason": "stop",
                }],
            })
        else:
            self._json({"error": "not found"}, 404)


def serve(port=8765):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Fake OpenAI server on http://127.0.0.1:{port}/v1")
    serve(port)
    try:
        while True:
            threading.Event().wait(3600)
    except KeyboardInterrupt:
        pass
