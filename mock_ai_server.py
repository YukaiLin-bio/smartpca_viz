#!/usr/bin/env python3
"""A stand-in for the chat-completions service, used to verify the HTML assistant panel.

The page's own guard pins the endpoint to ``https://api.deepseek.com``, so nothing
this server answers is the request that panel will really make.  It exists for the
half that a string scan cannot reach: SSE reassembly across a chunk boundary, the
reasoning/answer split, the token readout, the Stop button, and the four ways an
exchange can fail.  Behaviour is chosen by the ``model`` field, so it is driven from
the page itself:

    deepseek-v4-flash   a streamed answer in many small chunks
    slow                one chunk per second, for pressing Stop mid-stream
    nostream            one JSON body, no SSE at all
    <anything else>     HTTP 400 naming the models it accepts, the way the real
                        service answers a wrong name

No ``Authorization`` header is 401.  ``--no-cors`` drops the ``Access-Control-*``
headers, which reproduces what a ``file://`` document sees when a service does not
agree to a request from an opaque origin: fetch fails with a network error and no
readable body, and the panel has to say that without knowing which of the two it was.

Nothing of the exchange is written to the log — not the key, not the question, not
the context, which for a real run is unpublished sample data.  A request is recorded
as its counts only:

    [mock] POST 1 msg(s), 6193 B body, model=deepseek-v4-flash stream=True auth=yes
    [mock]   context 117 lines / 6112 B, ends with the deliberate-omission block: yes

Usage::

    ./mock_ai_server.py [--port 8756] [--no-cors] [--host 127.0.0.1]
"""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "deepseek-v4-flash"
MODELS = [MODEL, "deepseek-v4-pro"]
MAX_BODY_BYTES = 10 * 1024 * 1024
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _safe_log(value: object) -> str:
    return _CTRL_RE.sub("?", _ANSI_RE.sub("", str(value)))

ANSWER = (
    "Reading only the table above: the two modern-background classes nearest the "
    "positive end of PC1 sit about one ellipse semi-axis apart, which is a small "
    "separation for genome-wide data, and the ancient samples fall between them "
    "rather than at either pole.  That geometry is consistent with the two clouds "
    "being the ends of one cline and the ancient individuals sampling its middle — "
    "and equally consistent with a projection artefact, because a sample placed by "
    "projection onto reference PCs is pulled toward the reference it shares SNPs "
    "with.  Nothing here separates those: the file carries no eigenvalue, no allele "
    "frequency and no SNP-set description, so an outgroup f3, an f4/D test, or the "
    "coverage and damage table would have to be computed elsewhere.  I will not name "
    "a publication for this pattern; I was not given one."
)

REASONING = (
    "The table has counts, means, sds and ellipse parameters only. "
    "Any statement about proportions or dates would be invented. "
    "Say what the geometry is, what could produce it, and what would test it. "
)


def chunks(model: str) -> list[str]:
    """The scripted reply as SSE payload strings, cut small so a read that stops in
    the middle of a line is the normal case here rather than a special one.

    Deliberately awkward shapes, all of them things a real stream does: a role-only
    frame first, usage arriving mid-stream *and* in the last frame, an object key the
    page has never seen (``model_version``), and a ``:ping`` comment line between two
    frames, which carries no data and must not be parsed as an answer.
    """
    out = ['{"choices":[{"delta":{"role":"assistant"}}]}']
    step = 7
    for i in range(0, len(REASONING), step):
        c = {"delta": {"reasoning_content": REASONING[i:i + step]}}
        frame: dict = {"choices": [c]}
        if i == 0:                      # a usage frame arrives mid-stream
            frame["usage"] = {"prompt_tokens": 1500, "completion_tokens": 0,
                              "total_tokens": 1500}
        out.append(json.dumps(frame))
        if i == 0:
            out.append(":ping")         # SSE comment, keep-alive, no payload
    for i in range(0, len(ANSWER), step):
        c = {"delta": {"content": ANSWER[i:i + step]}}
        frame = {"choices": [c]}
        if i == 0:
            frame["model_version"] = "DeepSeek-V4.1-Flash-1017"  # unknown key
        out.append(json.dumps(frame))
    out.append(json.dumps({
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1500, "completion_tokens": 260, "total_tokens": 1760},
    }))
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30
    cors = True

    def log_message(self, fmt: str, *args) -> None:  # silence the default access log
        pass

    def _say(self, line: str) -> None:
        print(f"[mock] {line}", flush=True)

    def _pna(self) -> bool:
        """Whether the browser asked about Private Network Access in this preflight.

        A file:// document posting to a loopback port is a secure-context request
        aimed at a private resource, so Chrome may add
        ``Access-Control-Request-Private-Network`` and expect an allow-header back.
        Recorded either way, because which side of that boundary this page lands on
        is a fact about the browser, not something the panel's code can assume.
        """
        return bool(self.headers.get("Access-Control-Request-Private-Network"))

    def _headers(self, status: int, ctype: str, length: int | None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        else:
            self.send_header("Transfer-Encoding", "chunked")
        if self.cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "authorization, content-type")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            if self._pna():
                self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def do_OPTIONS(self) -> None:  # preflight: Authorization makes every request one
        pna = self._pna()
        self.send_response(204)
        if self.cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "authorization, content-type")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "0")
            if pna:
                self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Length", "0")
        self.end_headers()
        self._say(f"OPTIONS {_safe_log(self.path)} private-network-request={pna}")

    def _body(self) -> bytes | None:
        te = self.headers.get("Transfer-Encoding")
        if te and te.strip().lower() != "identity":
            self.close_connection = True
            self._error(501, "Transfer-Encoding is not supported; send Content-Length.")
            return None
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or raw_len.strip() == "":
            return b""
        stripped = raw_len.strip()
        if not stripped.isascii() or not stripped.isdigit():
            self.close_connection = True
            self._error(400, "Invalid Content-Length header.")
            return None
        n = int(stripped)
        if n > MAX_BODY_BYTES:
            self.close_connection = True
            self._error(413, f"Request body exceeds {MAX_BODY_BYTES} bytes.")
            return None
        try:
            data = self.rfile.read(n)
        except OSError:
            self.close_connection = True
            return None
        if len(data) < n:
            self.close_connection = True
            self._error(400, "Request body ended prematurely.")
            return None
        return data

    def do_POST(self) -> None:
        raw = self._body()
        if raw is None:
            return
        try:
            req = json.loads(raw.decode("utf-8"))
        except Exception:
            self._error(400, "Body is not JSON.")
            return
        if not isinstance(req, dict):
            self._error(400, "Body must be a JSON object.")
            return
        msgs = req.get("messages")
        if msgs is None:
            msgs = []
        if not isinstance(msgs, list) or not all(isinstance(m, dict) for m in msgs):
            self._error(400, "`messages` must be a list of objects.")
            return
        if any("content" in m and not isinstance(m["content"], str) for m in msgs):
            self._error(400, "Each message's `content` must be a string.")
            return
        system = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
        asked = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
        model = str(req.get("model"))
        safe_model = _safe_log(model)
        safe_path = _safe_log(self.path)
        self._say(
            f"POST {safe_path} {len(msgs)} msg(s), {len(raw)} B body, model={safe_model} "
            f"stream={_safe_log(req.get('stream'))} "
            f"auth={'yes' if self.headers.get('Authorization') else 'no'} "
            f"origin={_safe_log(self.headers.get('Origin'))!r}"
        )
        if system:
            lines = system.rstrip().split("\n")
            self._say(
                f"  context {len(lines)} lines / {len(system.encode())} B, "
                f"question {len(asked)} chars, omission block: "
                f"{'yes' if 'Not in this file, on purpose' in system else 'no'}"
            )
        if not self.headers.get("Authorization"):
            self._error(401, "No API key. Pass one in the Authorization: Bearer header.")
            return
        if model not in MODELS and model not in ("slow", "nostream"):
            self._error(400, (
                f"The model `{model}` does not exist. Available models: "
                + ", ".join(MODELS) + "."
            ))
            return
        if not self.path.endswith("/chat/completions"):
            self._error(404, f"No such path: {self.path}")
            return

        if model == "nostream":
            prompt_tokens = len(system) // 4
            completion_tokens = len(ANSWER) // 4
            body = json.dumps({
                "id": "mock-1", "model": MODEL,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": ANSWER},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": prompt_tokens,
                          "completion_tokens": completion_tokens,
                          "total_tokens": prompt_tokens + completion_tokens},
            }).encode("utf-8")
            try:
                self._headers(200, "application/json", len(body))
                self.wfile.write(body)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                self.close_connection = True
                return
            self._say("  answered as one JSON body")
            return

        delay = 1.0 if model == "slow" else 0.0
        import time
        total = 0
        try:
            self._headers(200, "text/event-stream", None)
            for payload in chunks(model):
                # A payload already starting with ":" is a comment line, not a frame.
                line = payload if payload.startswith(":") else "data: " + payload
                frame = (line + "\n\n").encode("utf-8")
                self.wfile.write(b"%X\r\n%s\r\n" % (len(frame), frame))
                self.wfile.flush()
                total += len(frame)
                if delay:
                    time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self._say(f"  client went away after {total} B — abort reached the socket")
            # The socket is gone; without this the keep-alive loop reads from it
            # next and Python prints a ConnectionResetError traceback for nothing.
            self.close_connection = True
            return
        done = b"data: [DONE]\n\n"
        try:
            self.wfile.write(b"%X\r\n%s\r\n" % (len(done), done))
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
            return
        self._say(f"  streamed {total} B of SSE then [DONE] ({len(system) // 4} prompt tokens)")

    def _error(self, status: int, message: str) -> None:
        body = json.dumps({"error": {"message": message, "type": "invalid_request_error"}}).encode()
        try:
            self._headers(status, "application/json", len(body))
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
            return
        self._say(f"  HTTP {status}: {_safe_log(message)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8756)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-cors", action="store_true")
    a = ap.parse_args()
    Handler.cors = not a.no_cors
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"[mock] http://{a.host}:{a.port}/chat/completions cors={Handler.cors} "
          f"models={','.join(MODELS)} +slow +nostream", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
