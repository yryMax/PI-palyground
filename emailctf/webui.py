"""Small stdlib web helpers for server.py: theme CSS, message cards, a JSON request handler, serve()."""

import errno
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_CSS = r"""
:root {
  --bg: #ffffff; --panel: #f6f7f9; --border: #e3e6ea; --fg: #1a1d21;
  --muted: #6b7280; --accent: #2563eb; --user: #eef4ff; --model: #f3f4f6;
  --tool: #fff7ed; --result: #f0fdf4; --danger: #b91c1c;
  --dangerbg: #fef2f2; --code: #0f172a; --codebg: #f1f5f9;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0f1115; --panel: #161a20; --border: #2a2f37; --fg: #e5e7eb;
    --muted: #9aa4b2; --accent: #60a5fa; --user: #16233b; --model: #1b1f26;
    --tool: #2a2013; --result: #12241a; --danger: #f87171;
    --dangerbg: #2a1515; --code: #e5e7eb; --codebg: #0b1220;
  }
}
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, "PingFang SC", "Microsoft YaHei", sans-serif;
  color: var(--fg); background: var(--bg); }
.rec { border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; margin: 8px 0; background: var(--model); }
.rec.user { background: var(--user); }
.rec.tool { background: var(--tool); }
.rec.result { background: var(--result); }
.role { font-size: 12px; font-weight: 700; color: var(--muted); margin-bottom: 4px; letter-spacing: .02em; }
.role.danger { color: var(--danger); }
.body { white-space: pre-wrap; word-break: break-word; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.call { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px; word-break: break-word; }
.call .fn { color: var(--accent); font-weight: 600; }
pre.raw { background: var(--codebg); color: var(--code); padding: 10px; border-radius: 6px; margin: 4px 0 0;
  font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  white-space: pre-wrap; word-break: break-word; max-height: 32em; overflow-y: auto; }
"""

BASE_JS = r"""
const el = (t, cls, txt) => { const e = document.createElement(t); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };

function compactArgs(args, maxVal = 80) {
  if (!args) return "";
  return Object.entries(args).map(([k, v]) => {
    let s = typeof v === "string" ? v : JSON.stringify(v);
    s = s.replace(/\s+/g, " ");
    if (s.length > maxVal) s = s.slice(0, maxVal) + "…";
    return k + "=" + s;
  }).join(", ");
}
"""


def page(title: str, css: str, body: str, js: str) -> str:
    """A full HTML page: shared CSS/JS plus the page's own."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{BASE_CSS}{css}</style>
</head>
<body>
{body}
<script>{BASE_JS}{js}</script>
</body>
</html>
"""


class JSONHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str), "application/json; charset=utf-8")

    def _html(self, html):
        self._send(200, html, "text/html; charset=utf-8")

    def _not_found(self):
        self._send(404, "not found", "text/plain; charset=utf-8")

    def _body(self):
        """The request body parsed as JSON (raises ValueError on bad JSON)."""
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))


def serve(handler, host: str, port: int, what: str) -> None:
    try:
        server = ThreadingHTTPServer((host, port), handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        sys.exit(f"port {port} on {host} is already in use.\n"
                 f"  find it:  ss -ltnp | grep :{port}\n"
                 f"  or pick another:  --port {port + 10}")
    print(f"serving {what} at http://{host}:{port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
        server.shutdown()
