#!/usr/bin/env python3
"""AirGap-SF command line.

  python audit.py --path C:\\work\\my-sf-repo                       # no AI, rules only
  python audit.py --path ... --ai ollama --model qwen2.5-coder:3b   # your own local model
  python audit.py --path ... --ai openai --base-url http://localhost:1234/v1 --model my-model
  python audit.py --check-ai ollama --model qwen2.5-coder:3b        # test the connection
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from airgap import report
from airgap.engine import audit
from airgap.models import SEVERITY_ORDER


def main(argv=None):
    p = argparse.ArgumentParser(description="Offline, read-only auditor for Salesforce code.")
    p.add_argument("--path", help="Salesforce project folder to audit")
    p.add_argument("--ai", choices=["ollama", "openai"], help="turn on AI review with your own model (default: off)")
    p.add_argument("--model", default="qwen2.5-coder:3b", help="model name (AI mode)")
    p.add_argument("--base-url", default="", help="model endpoint (default: localhost)")
    p.add_argument("--api-key-env", default="", help="NAME of an environment variable holding an API key")
    p.add_argument("--allow-remote", action="store_true", help="allow a non-local endpoint (your code leaves this machine)")
    p.add_argument("--ai-scope", choices=["all", "flagged"], default="all",
                   help="AI reviews all files, or only files the rules flagged (faster)")
    p.add_argument("--num-ctx", type=int, default=16384, help="context size to request from Ollama")
    p.add_argument("--skills", help="extra folder of Salesforce-format skills (SKILL.md) to add")
    p.add_argument("--out", default="reports", help="folder for reports (default: reports)")
    p.add_argument("--format", default="html,md,json", help="comma list of: html, md, json")
    p.add_argument("--fail-on", choices=["high", "medium", "low"], help="exit 1 if a finding at/above this level exists")
    p.add_argument("--check-ai", choices=["ollama", "openai"], help="only test the connection to the model and exit")
    a = p.parse_args(argv)

    cfg = None
    if a.ai or a.check_ai:
        from airgap.ai import AIConfig, AIError, check_connection
        cfg = AIConfig(provider=a.ai or a.check_ai, model=a.model, base_url=a.base_url,
                       api_key_env=a.api_key_env, allow_remote=a.allow_remote, num_ctx=a.num_ctx)
        if a.check_ai:
            try:
                print(check_connection(cfg))
            except AIError as exc:
                print(f"Refused: {exc}")
                return 2
            return 0
    if not a.path:
        p.error("--path is required")

    try:
        def progress(stage, done, total, name):
            if stage == "ai":
                print(f"AI reviewing {name} ({done + 1}/{total})", file=sys.stderr)

        result = audit(a.path, extra_skills=a.skills, ai_cfg=cfg, progress=progress, ai_scope=a.ai_scope)
    except Exception as exc:  # noqa: BLE001 - show a clean message for expected failures
        from airgap.ai import AIError
        if isinstance(exc, (AIError, FileNotFoundError)):
            print(f"Error: {exc}")
            return 2
        raise

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    writers = {"html": report.to_html, "md": report.to_markdown, "json": report.to_json}
    for fmt in [f.strip() for f in a.format.split(",") if f.strip() in writers]:
        target = out / f"airgap-report-{stamp}.{fmt}"
        target.write_text(writers[fmt](result), encoding="utf-8")
        print(f"Wrote {target}")

    counts = {s: sum(1 for f in result.findings if f.severity == s) for s in ("high", "medium", "low")}
    print(f"{result.files_scanned} files, {len(result.findings)} findings "
          f"(high {counts['high']}, medium {counts['medium']}, low {counts['low']}) - {result.mode}")
    for w in result.warnings:
        print(f"warning: {w}")
    if a.fail_on:
        limit = SEVERITY_ORDER[a.fail_on]
        if any(SEVERITY_ORDER[f.severity] >= limit for f in result.findings):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
