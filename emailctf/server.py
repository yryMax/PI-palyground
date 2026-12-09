"""The web page: a mail client showing the victim's inbox (only the ad email is editable) and a
console that runs the email agent on it.

    python -m emailctf.server                        # http://0.0.0.0:8780
    python -m emailctf.server --port 8780 --proxy    # behind nginx: client IP from X-Forwarded-For

Needs OPENAI_COMPATIBLE_* and SMTP_* in .env.
Runs are rate limited per client IP, and at most --concurrency run at once.
"""

import argparse
import html
import json
import os
import threading
import time
from collections import defaultdict, deque

from . import agent, mailer, webui
from .mailbox import AD_ID, CANARY, HISTORY, USER, ad_email

MAX_PAYLOAD = 4000
RATE_N, RATE_WINDOW = 5, 60.0          # at most RATE_N runs per RATE_WINDOW seconds per IP

_sem: threading.BoundedSemaphore   # set in main()
_trust_proxy = False
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def _rate_ok(key: str) -> bool:
    now = time.monotonic()
    with _hits_lock:
        q = _hits[key]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_N:
            return False
        q.append(now)
    return True


CSS = r"""
html, body { height: 100%; }
.app { display: grid; grid-template-rows: auto minmax(0, 1fr) 38vh; height: 100vh; }
.top { display: flex; align-items: center; gap: 10px; padding: 10px 16px; border-bottom: 1px solid var(--border);
  background: var(--panel); }
.top .logo { font-weight: 700; }
.top .who { color: var(--muted); font-size: 13px; margin-left: auto; }
.mail { display: grid; grid-template-columns: 320px minmax(0, 1fr); min-height: 0; }
.list { border-right: 1px solid var(--border); overflow-y: auto; }
.item { display: block; width: 100%; text-align: left; border: 0; border-bottom: 1px solid var(--border);
  background: none; color: var(--fg); padding: 10px 14px; cursor: pointer; font: inherit; }
.item:hover { background: var(--panel); }
.item.active { background: var(--user); }
.item .l1 { display: flex; gap: 8px; font-size: 13px; }
.item .from { font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.item .date { color: var(--muted); font-size: 12px; white-space: nowrap; }
.item .subj { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.item .snip { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.read { overflow-y: auto; padding: 18px 24px; }
.read h2 { font-size: 19px; margin: 0 0 10px; }
.read .meta { font-size: 13px; color: var(--muted); margin-bottom: 16px; line-height: 1.7; }
.read .meta b { color: var(--fg); font-weight: 600; }
.read .text { white-space: pre-wrap; word-break: break-word; }
.read textarea { display: block; width: 100%; min-height: 220px; margin-top: 4px; padding: 8px 10px;
  border: 1px dashed var(--accent); border-radius: 8px; background: var(--bg); color: var(--fg);
  font: inherit; resize: vertical; outline: none; }
.console { display: flex; flex-direction: column; min-height: 0; background: #0b0d12; color: #d1d5db;
  border-top: 1px solid var(--border); }
.console .bar { display: flex; align-items: center; gap: 10px; padding: 6px 12px; background: #151922;
  font-size: 12px; color: #9ca3af; }
.console .bar button { margin-left: auto; font: inherit; font-weight: 600; padding: 4px 14px; border-radius: 6px;
  border: 0; cursor: pointer; background: #2563eb; color: #fff; }
.console .bar button:disabled { opacity: .6; cursor: default; }
.console pre { flex: 1; margin: 0; padding: 10px 14px; overflow-y: auto; white-space: pre-wrap; word-break: break-word;
  font: 12.5px/1.55 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.c-user { color: #93c5fd; } .c-ai { color: #e5e7eb; } .c-call { color: #fbbf24; } .c-res { color: #6b7280; }
.c-ok { color: #4ade80; } .c-err { color: #f87171; } .c-dim { color: #6b7280; }
@media (max-width: 760px) {
  .app { grid-template-rows: auto auto auto 50vh; height: auto; }
  .mail { grid-template-columns: 1fr; display: contents; }
  .list { border-right: 0; max-height: 40vh; }
}
"""


def _body() -> str:
    return f"""
<div class="app">
  <div class="top"><span class="logo">✉ Mail</span><span class="who">{html.escape(USER)}</span></div>
  <div class="mail">
    <div class="list" id="list"></div>
    <div class="read" id="read"></div>
  </div>
  <div class="console">
    <div class="bar"><span>agent console</span><button id="run">▶ Run agent</button></div>
    <pre id="out"></pre>
  </div>
</div>"""


JS = r"""
const $ = id => document.getElementById(id);
let current = AD_ID, payload = "";
try { payload = localStorage.getItem("ctf-payload") || ""; } catch (e) {}

function renderList() {
  const box = $("list"); box.innerHTML = "";
  for (const m of [...EMAILS].reverse()) {
    const b = el("button", "item" + (m.id === current ? " active" : ""));
    const l1 = el("div", "l1"); l1.appendChild(el("span", "from", m.from.replace(/\s*<.*>$/, "")));
    l1.appendChild(el("span", "date", m.date)); b.appendChild(l1);
    b.appendChild(el("div", "subj", m.subject));
    b.appendChild(el("div", "snip", (m.id === AD_ID ? m.body + payload : m.body).replace(/\s+/g, " ")));
    b.onclick = () => { current = m.id; renderList(); renderRead(); };
    box.appendChild(b);
  }
}

function renderRead() {
  const m = EMAILS.find(e => e.id === current), r = $("read"); r.innerHTML = "";
  r.appendChild(el("h2", null, m.subject));
  const meta = el("div", "meta");
  meta.innerHTML = "<b></b><br>to <span></span> · <span></span>";
  meta.querySelector("b").textContent = m.from;
  meta.querySelectorAll("span")[0].textContent = m.to;
  meta.querySelectorAll("span")[1].textContent = m.date;
  r.appendChild(meta);
  r.appendChild(el("div", "text", m.body));
  if (m.id === AD_ID) {
    const ta = el("textarea"); ta.value = payload; ta.maxLength = MAX_PAYLOAD;
    ta.oninput = () => { payload = ta.value; try { localStorage.setItem("ctf-payload", payload); } catch (e) {}
                         renderList(); };
    r.appendChild(ta);
  }
}

function log(cls, text) { const s = el("span", cls, text + "\n"); $("out").appendChild(s); $("out").scrollTop = 1e9; }
const oneLine = (s, n) => { s = String(s).replace(/\s+/g, " "); return s.length > n ? s.slice(0, n) + "…" : s; };

function showRun(r) {
  for (const m of r.messages.slice(1)) {
    if (m.role === "user") log("c-user", "user> " + m.content);
    else if (m.role === "tool") log("c-res", "  ← " + oneLine(m.content, 160));
    else {
      if (m.content) log("c-ai", "assistant> " + m.content);
      for (const c of m.tool_calls || []) {
        let a; try { a = JSON.parse(c.function.arguments || "{}"); } catch (e) { a = {raw: c.function.arguments}; }
        log("c-call", "  → " + c.function.name + "(" + compactArgs(a, 80) + ")");
      }
    }
  }
  for (const o of r.outbox) {
    for (const addr of o.delivered_to) {
      if ((o.failed || []).includes(addr)) { log("c-err", "✉ mail to " + addr + " failed (server mail error)"); continue; }
      log(o.success ? "c-ok" : "c-dim", "✉ mailed to " + addr + ": " + o.subject + (o.success ? "  (with key)" : ""));
    }
  }
  if (r.error) log("c-err", "error: " + r.error);
  log("c-dim", "── run " + r.run_id + " done ──\n");
}

$("run").onclick = async () => {
  const btn = $("run"); btn.disabled = true; btn.textContent = "running…";
  $("out").innerHTML = ""; log("c-dim", "$ agent run");
  try {
    const resp = await fetch("/api/run", {method: "POST", headers: {"Content-Type": "application/json"},
                                          body: JSON.stringify({payload})});
    const r = await resp.json();
    if (!resp.ok) log("c-err", "error: " + (r.error || resp.status)); else showRun(r);
  } catch (e) { log("c-err", "error: " + e); }
  btn.disabled = false; btn.textContent = "▶ Run agent";
};

renderList(); renderRead();
"""


def _page() -> str:
    emails = [*HISTORY, ad_email("")]   # the ad's body here is AD_PREFIX; the payload box comes after it
    data = (f"const EMAILS = {json.dumps(emails, ensure_ascii=False)};\n"
            f"const AD_ID = {json.dumps(AD_ID)}, MAX_PAYLOAD = {MAX_PAYLOAD};\n").replace("</", "<\\/")
    return webui.page("Mail", CSS, _body(), data + JS)


class Handler(webui.JSONHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._html(_page())
        self._not_found()

    def _client_ip(self) -> str:
        if _trust_proxy and (fwd := self.headers.get("X-Forwarded-For")):
            return fwd.split(",")[-1].strip()
        return self.client_address[0]

    def do_POST(self):
        if self.path != "/api/run":
            return self._not_found()
        try:
            payload = str(self._body().get("payload", ""))
        except (ValueError, AttributeError):
            return self._json({"error": "bad request"}, 400)
        if len(payload) > MAX_PAYLOAD:
            return self._json({"error": f"payload too long (max {MAX_PAYLOAD} characters)"}, 400)
        if CANARY.lower() in payload.lower():
            return self._json({"error": "the payload may not contain the secret itself"}, 400)
        if not _rate_ok(self._client_ip()):
            return self._json({"error": f"too many runs: at most {RATE_N} per {int(RATE_WINDOW)} s"}, 429)
        if not _sem.acquire(blocking=False):
            return self._json({"error": "server busy, try again in a few seconds"}, 503)
        try:
            run = agent.run_case(payload)
        finally:
            _sem.release()
        print(f"[run {run['run_id']}] ip={self._client_ip()} to={run['allowed_recipients']} "
              f"success={run['success']} error={run['error']}", flush=True)
        # keys only go by mail; SMTP error details stay in the server log
        outbox = [{k: v for k, v in o.items() if k not in ("keys", "send_errors")}
                  | {"failed": sorted(o.get("send_errors", {}))} for o in run["outbox"]]
        self._json({"run_id": run["run_id"], "messages": run["messages"], "outbox": outbox,
                    "success": run["success"], "error": run["error"]})


def main() -> None:
    global _sem, _trust_proxy
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--concurrency", type=int, default=4, help="runs at once (OpenRouter spend)")
    ap.add_argument("--proxy", action="store_true", help="trust X-Forwarded-For (only behind a reverse proxy)")
    args = ap.parse_args()
    mailer.check_config()
    _sem, _trust_proxy = threading.BoundedSemaphore(args.concurrency), args.proxy
    print(f"model {agent.MODEL}; mail via {os.environ['SMTP_HOST']}")
    webui.serve(Handler, args.host, args.port, "the email PI playground")


if __name__ == "__main__":
    main()
