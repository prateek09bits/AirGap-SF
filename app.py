#!/usr/bin/env python3
"""AirGap-SF local app.  Run:  python app.py

Serves the HTML/CSS/JS page in web/ and a small JSON API that runs the Python auditor in a
background thread. Listens on 127.0.0.1 only. The browser opens automatically.
"""

import json
import secrets
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from airgap import report
from airgap.ai import AIConfig, AIError, check_connection
from airgap.engine import Cancelled, audit

HOST, PORT = "127.0.0.1", 8765
ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATIC = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/style.css": ("style.css", "text/css"), "/app.js": ("app.js", "text/javascript")}
CSP = "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'"
MAX_JOBS = 20

JOBS = {}
LOCK = threading.Lock()


class Job:
    def __init__(self):
        self.state, self.stage, self.done, self.total, self.current = "running", "scan", 0, 0, ""
        self.error, self.result, self.started = "", None, time.time()
        self.finished = None
        self.cancel = threading.Event()
        self.files = {}  # format -> report text

    def status(self):
        end = self.finished or time.time()
        return {"state": self.state, "stage": self.stage, "done": self.done, "total": self.total,
                "current": self.current, "elapsed": end - self.started, "error": self.error}


def build_cfg(p):
    if p.get("mode") not in ("ollama", "openai"):
        return None
    return AIConfig(provider=p["mode"], model=str(p.get("model", "")).strip(),
                    base_url=str(p.get("base_url", "")).strip(), allow_remote=bool(p.get("allow_remote")))


def run_job(job, p):
    def progress(stage, done, total, name):
        if job.cancel.is_set():
            raise Cancelled()
        job.stage, job.done, job.total, job.current = stage, done, total, name

    try:
        result = audit(p["path"], ai_cfg=build_cfg(p), progress=progress,
                       ai_scope="flagged" if p.get("scope") == "flagged" else "all")
        job.result = result
        job.files = {"html": report.to_html(result), "md": report.to_markdown(result), "json": report.to_json(result)}
        out = ROOT / "reports"
        out.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        for fmt, text in job.files.items():
            (out / f"airgap-report-{stamp}.{fmt}").write_text(text, encoding="utf-8")
        job.state = "done"
    except Cancelled:
        job.state = "cancelled"
    except (AIError, FileNotFoundError) as exc:
        job.state, job.error = "error", str(exc)
    except Exception as exc:  # noqa: BLE001 - report instead of dying silently
        job.state, job.error = "error", f"Unexpected error: {exc}"
    job.finished = time.time()


class Handler(BaseHTTPRequestHandler):
    server_version = "AirGapSF"

    def log_message(self, *args):  # keep the console quiet
        pass

    # ---- safety: only our own page on 127.0.0.1 may talk to us
    def _allowed(self):
        hosts = {f"{HOST}:{PORT}", f"localhost:{PORT}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host", "") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts})

    def _send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def _job(self, job_id):
        with LOCK:
            return JOBS.get(job_id or "")

    def _body(self):
        if "application/json" not in self.headers.get("Content-Type", ""):
            return None
        n = min(int(self.headers.get("Content-Length", 0) or 0), 20_000)
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self):
        if not self._allowed():
            return self._json(403, {"error": "Forbidden"})
        url = urlparse(self.path)
        if url.path in STATIC:
            name, ctype = STATIC[url.path]
            return self._send(200, (WEB / name).read_bytes(), ctype)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        job = self._job(q.get("id"))
        if url.path.startswith("/api/") and job is None:
            return self._json(404, {"error": "Unknown audit id."})
        if url.path == "/api/status":
            return self._json(200, job.status())
        if url.path == "/api/result" and job.result is not None:
            return self._send(200, job.files["json"])
        if url.path == "/api/download" and job.files and q.get("format") in job.files:
            fmt = q["format"]
            ctype = {"html": "text/html", "md": "text/markdown", "json": "application/json"}[fmt]
            return self._send(200, job.files[fmt], ctype,
                              {"Content-Disposition": f'attachment; filename="airgap-report.{fmt}"'})
        self._json(404, {"error": "Not found"})

    def do_POST(self):
        if not self._allowed():
            return self._json(403, {"error": "Forbidden"})
        body = self._body()
        if body is None:
            return self._json(400, {"error": "Bad request."})
        path = urlparse(self.path).path
        if path == "/api/audit":
            folder = Path(str(body.get("path", "")).strip().strip('"')).expanduser()
            if not folder.is_dir():
                return self._json(400, {"error": f"Folder not found: {folder}"})
            body["path"] = str(folder)
            try:
                cfg = build_cfg(body)
                if cfg:
                    from airgap.ai import validate_config
                    validate_config(cfg)
            except AIError as exc:
                return self._json(400, {"error": str(exc)})
            job, job_id = Job(), secrets.token_hex(8)
            with LOCK:
                JOBS[job_id] = job
                for old in list(JOBS)[:-MAX_JOBS]:
                    del JOBS[old]
            threading.Thread(target=run_job, args=(job, body), daemon=True).start()
            return self._json(200, {"id": job_id})
        if path == "/api/cancel":
            job = self._job(body.get("id"))
            if job:
                job.cancel.set()
            return self._json(200, {"ok": True})
        if path == "/api/check-ai":
            cfg = build_cfg(body)
            if not cfg:
                return self._json(200, {"message": "Pick an AI mode first."})
            try:
                return self._json(200, {"message": check_connection(cfg)})
            except AIError as exc:
                return self._json(200, {"message": f"Refused: {exc}"})
        self._json(404, {"error": "Not found"})


def main():
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        print(f"Port {PORT} is already in use. Close the other AirGap-SF window and try again.")
        return 1
    server.daemon_threads = True
    url = f"http://{HOST}:{PORT}/"
    print(f"AirGap-SF is running at {url}  (press Ctrl+C to stop)")
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
