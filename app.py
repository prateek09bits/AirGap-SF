#!/usr/bin/env python3
"""AirGap-SF local web app.  Run:  python app.py   then open http://127.0.0.1:8765

Binds to 127.0.0.1 only. Pick a folder, choose "No AI" or your own model, press Audit.
"""

import html
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from airgap import report
from airgap.ai import AIConfig, AIError
from airgap.engine import audit

HOST, PORT = "127.0.0.1", 8765

FORM = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>AirGap-SF</title>
<style>
:root{--bg:#fff;--fg:#1c2330;--mut:#5b6678;--card:#f5f7fa;--bd:#dde3ec;--ac:#1b6ef3}
@media(prefers-color-scheme:dark){:root{--bg:#12161d;--fg:#e6eaf0;--mut:#9aa6b8;--card:#1b212b;--bd:#2c3442;--ac:#6ea8fe}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:28px 16px}
label{display:block;margin:14px 0 4px;font-weight:600}input,select{width:100%;box-sizing:border-box;padding:9px;border:1px solid var(--bd);border-radius:6px;background:var(--card);color:var(--fg);font:inherit}
button{margin-top:18px;padding:10px 18px;border:0;border-radius:6px;background:var(--ac);color:#fff;font:inherit;font-weight:600;cursor:pointer}
.n{color:var(--mut);font-size:13px}.err{background:var(--card);border:1px solid var(--bd);padding:10px;border-radius:6px;color:#c62828}
</style></head><body><main>
<h1>AirGap-SF</h1><p class=n>Offline, read-only audit of Salesforce code against Salesforce's own guidance. Nothing leaves this computer.</p>
{error}
<form method=post action=/audit>
<label>Project folder on this computer</label><input name=path required placeholder="C:\\work\\my-sf-repo  or  /home/me/my-sf-repo">
<label>Mode</label><select name=mode><option value=none>No AI (rules only)</option><option value=ollama>My own AI - Ollama</option><option value=openai>My own AI - OpenAI-compatible server</option></select>
<label>Model name (AI mode)</label><input name=model value="qwen2.5-coder:3b">
<label>Endpoint (optional, default is local)</label><input name=base_url placeholder="http://localhost:11434">
<label class=n><input type=checkbox name=allow_remote style="width:auto"> Allow a non-local endpoint (my code will leave this computer)</label>
<button>Run audit</button></form></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _ok_origin(self):
        host_ok = self.headers.get("Host", "") in (f"{HOST}:{PORT}", f"localhost:{PORT}")
        origin = self.headers.get("Origin")
        return host_ok and (origin is None or origin in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"))

    def _send(self, body, code=200):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._ok_origin():
            return self._send("Forbidden", 403)
        self._send(FORM.replace("{error}", ""))

    def do_POST(self):
        if not self._ok_origin() or self.path != "/audit":
            return self._send("Forbidden", 403)
        length = min(int(self.headers.get("Content-Length", 0) or 0), 10_000)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace")).items()}
        path = form.get("path", "").strip().strip('"')
        try:
            if not Path(path).is_dir():
                raise FileNotFoundError(f"Folder not found: {path}")
            cfg = None
            if form.get("mode") in ("ollama", "openai"):
                cfg = AIConfig(provider=form["mode"], model=form.get("model", "").strip(),
                               base_url=form.get("base_url", "").strip(), allow_remote=bool(form.get("allow_remote")))
            result = audit(path, ai_cfg=cfg)
            out = Path(__file__).parent / "reports"
            out.mkdir(exist_ok=True)
            (out / "latest.html").write_text(report.to_html(result), encoding="utf-8")
            self._send(report.to_html(result))
        except (AIError, FileNotFoundError) as exc:
            self._send(FORM.replace("{error}", f"<p class=err>{html.escape(str(exc))}</p>"), 400)


if __name__ == "__main__":
    print(f"AirGap-SF running at http://{HOST}:{PORT}  (Ctrl+C to stop)")
    try:
        HTTPServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
