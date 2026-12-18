"""Optional AI layer: bring your own model.

Supported providers (both speak plain HTTP and need no extra packages):
  ollama  - a model served by Ollama            (default http://localhost:11434)
  openai  - any OpenAI-compatible chat endpoint (LM Studio, llama.cpp server, vLLM, ...)

Privacy rules, enforced in validate_config():
  * Only localhost endpoints are allowed unless the user passes allow_remote=True.
    With a remote endpoint your code leaves your machine; that is the user's explicit choice.
  * Ollama cloud models (tags ending ':cloud' / '-cloud') are always refused.

The model is told to audit ONLY against Salesforce's published skills, and every answer is
verified: a finding whose quoted code cannot be found in the file is discarded.
"""

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from .checks import is_test
from .models import SEVERITY_ORDER, Finding
from .skills import extract_sections

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
CHUNK_LINES = 120

APEX_SECTIONS = [
    "Hard-Stop Constraints (Must Enforce)", "Bulkification & Governor Limits", "SOQL Optimization",
    "Security", "Security Verification", "Error Handling", "Null Safety", "Code Structure & Architecture",
]


class AIError(Exception):
    pass


@dataclass
class AIConfig:
    provider: str = "ollama"            # "ollama" | "openai"
    model: str = "qwen2.5-coder:3b"
    base_url: str = ""
    api_key_env: str = ""               # name of an env var holding the key (never the key itself)
    allow_remote: bool = False
    num_ctx: int = 16384
    timeout: int = 600

    def url(self):
        if self.base_url:
            return self.base_url.rstrip("/")
        return "http://localhost:11434" if self.provider == "ollama" else "http://localhost:1234/v1"


def is_local(url):
    return (urlparse(url).hostname or "").lower() in LOCAL_HOSTS


def validate_config(cfg):
    if cfg.provider not in ("ollama", "openai"):
        raise AIError(f"Unknown AI provider '{cfg.provider}' (use 'ollama' or 'openai').")
    if re.search(r"(:|-)cloud$", cfg.model.strip().lower()):
        raise AIError(f"Model '{cfg.model}' is a cloud model: it would send your code off this machine. Refused.")
    if not is_local(cfg.url()) and not cfg.allow_remote:
        raise AIError(
            f"{cfg.url()} is not a local address, so your code would leave this machine. "
            "Use a local model, or pass --allow-remote if you accept that.")


# ------------------------------------------------------------------ HTTP

def _post(cfg, path, payload):
    url = cfg.url() + path
    headers = {"Content-Type": "application/json"}
    if cfg.api_key_env:
        key = os.environ.get(cfg.api_key_env)
        if not key:
            raise AIError(f"Environment variable {cfg.api_key_env} is not set.")
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, json.dumps(payload).encode(), headers, method="POST")
    # Never route local traffic through an environment proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if is_local(url) else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=cfg.timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.URLError as exc:
        raise AIError(f"Could not reach the model at {url}: {exc.reason if hasattr(exc, 'reason') else exc}. "
                      "Is it running?") from exc
    except (json.JSONDecodeError, TimeoutError) as exc:
        raise AIError(f"Bad or slow response from {url}: {exc}") from exc


def chat(cfg, system, user):
    if cfg.provider == "ollama":
        data = _post(cfg, "/api/chat", {
            "model": cfg.model, "stream": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": cfg.num_ctx},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return data.get("message", {}).get("content", "")
    data = _post(cfg, "/chat/completions", {
        "model": cfg.model, "temperature": 0,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    return (data.get("choices") or [{}])[0].get("message", {}).get("content", "")


def check_connection(cfg):
    """Return a short human-readable status line (used by --check-ai)."""
    validate_config(cfg)
    try:
        if cfg.provider == "ollama":
            req = urllib.request.Request(cfg.url() + "/api/tags")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=15) as r:
                names = [m["name"] for m in json.loads(r.read()).get("models", [])]
            if cfg.model not in names:
                return f"Ollama is running, but model '{cfg.model}' is not installed. Installed: {', '.join(names) or 'none'}"
            return f"Ollama is running and model '{cfg.model}' is installed."
        chat(cfg, "Reply with OK.", "ping")
        return f"Endpoint {cfg.url()} answered for model '{cfg.model}'."
    except urllib.error.URLError:
        return f"FAILED: could not reach {cfg.url()}. Is {cfg.provider} running? (AI mode is optional; the audit also works without it.)"
    except AIError as exc:
        return f"FAILED: {exc}"


# ------------------------------------------------------------------ guidance from Salesforce skills

def guidance_for(src, skills):
    """Build the Salesforce guidance text for one file (empty string if none available)."""
    parts = []
    if src.kind in ("cls", "trigger"):
        if is_test(src):
            s = skills.get("platform-apex-test-generate")
            if s:
                parts.append(s.body)
        else:
            s = skills.get("platform-apex-generate")
            if s:
                titles = APEX_SECTIONS + (["Trigger", "Trigger Action (TAF)"] if src.kind == "trigger" else [])
                parts.append(extract_sections(s.body, titles))
    elif src.kind in ("js", "html"):
        s = skills.get("experience-lwc-security-validate")
        if s:
            ref = s.folder / "references" / "security-analysis.md"
            if ref.is_file():
                parts.append(ref.read_text(encoding="utf-8", errors="replace"))
    return "\n\n".join(p for p in parts if p).strip()


SYSTEM = (
    "You are a read-only Salesforce code auditor. Audit the code ONLY against the Salesforce "
    "guidelines provided; do not use other rules or personal opinion. Never rewrite the code.\n"
    "Respond with JSON only, in this exact shape:\n"
    '{"findings":[{"guideline":"<exact guideline text that is violated>","line":<number>,'
    '"evidence":"<exact code copied from that line>","explanation":"<one sentence>",'
    '"suggested_fix":"<one sentence>","severity":"high|medium|low"}]}\n'
    'If nothing violates the guidelines, answer {"findings":[]}. Only report violations you can '
    "see in the code shown. Line numbers are the numbers printed before each line."
)


def _chunks(lines):
    for start in range(0, max(len(lines), 1), CHUNK_LINES):
        yield start, lines[start:start + CHUNK_LINES]


def _parse(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    items = data.get("findings", []) if isinstance(data, dict) else []
    return [d for d in items if isinstance(d, dict)]


def _norm(s):
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def _locate(src, evidence, line):
    """Find the real line number of the quoted evidence (nearest to the reported line)."""
    ev = _norm(evidence)
    if len(ev) < 4:
        return None
    hits = [i for i, l in enumerate(src.lines, 1) if ev in _norm(l)]
    if not hits:
        return None
    return min(hits, key=lambda i: abs(i - (line if isinstance(line, int) else i)))


def review_file(cfg, src, guidance, existing):
    """Ask the model about one file. Returns (findings, discarded_count)."""
    found, discarded = [], 0
    for start, chunk in _chunks(src.lines):
        if not any(l.strip() for l in chunk):
            continue
        numbered = "\n".join(f"{start + i + 1}: {l}" for i, l in enumerate(chunk))
        user = (f"SALESFORCE GUIDELINES\n=====\n{guidance}\n=====\n\n"
                f"FILE: {src.rel}\n=====\n{numbered}\n=====\nList violations as JSON.")
        for item in _parse(chat(cfg, SYSTEM, user)):
            line = item.get("line")
            real = _locate(src, item.get("evidence", ""), line)
            if real is None or not (start < real <= start + len(chunk)):
                discarded += 1  # the quoted code is not in this file: treat as a hallucination
                continue
            if any(f.file == src.rel and abs(f.line - real) <= 1 and f.source == "rule" for f in existing):
                continue        # already reported by a deterministic check
            if any(f.file == src.rel and f.line == real and f.source == "ai" for f in found):
                continue
            sev = str(item.get("severity", "medium")).lower()
            found.append(Finding(
                check_id="AI", title=str(item.get("guideline", "Guideline violation"))[:120],
                severity=sev if sev in SEVERITY_ORDER else "medium",
                file=src.rel, line=real, snippet=src.lines[real - 1].strip()[:300],
                message=str(item.get("explanation", ""))[:400],
                sf_ref="Salesforce guideline cited by the model (verify): " + str(item.get("guideline", ""))[:200],
                fix=str(item.get("suggested_fix", ""))[:400], source="ai"))
    return found, discarded
