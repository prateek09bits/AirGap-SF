"""Turn an audit Result into Markdown, HTML or JSON."""

import html
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime

ORDER = ["high", "medium", "low", "info"]


def _counts(result):
    c = Counter(f.severity for f in result.findings)
    return {s: c.get(s, 0) for s in ORDER}


def to_json(result):
    return json.dumps({
        "root": result.root, "mode": result.mode, "files_scanned": result.files_scanned,
        "counts": _counts(result), "skills_loaded": result.skills_loaded,
        "ai_findings_discarded_as_unverifiable": result.ai_discarded,
        "warnings": result.warnings, "findings": [asdict(f) for f in result.findings],
    }, indent=2)


def to_markdown(result):
    c = _counts(result)
    out = [
        "# AirGap-SF audit report", "",
        f"- **Project:** `{result.root}`",
        f"- **Date:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- **Mode:** {result.mode}",
        f"- **Files scanned:** {result.files_scanned}",
        f"- **Findings:** {len(result.findings)} (high {c['high']}, medium {c['medium']}, low {c['low']})",
        f"- **Guidance source:** Salesforce skills ({', '.join(result.skills_loaded) or 'none loaded'})",
    ]
    if result.mode.startswith("rules + AI"):
        out.append(f"- **AI:** reviewed {result.ai_files_reviewed} files; "
                   f"{result.ai_discarded} AI claims discarded because the quoted code was not in the file")
    out += ["", "> Read-only audit: no source file was changed. AI findings are suggestions; verify them.", ""]
    if result.warnings:
        out += ["## Warnings", ""] + [f"- {w}" for w in result.warnings] + [""]
    for sev in ORDER:
        group = [f for f in result.findings if f.severity == sev]
        if not group:
            continue
        out += [f"## {sev.capitalize()} ({len(group)})", ""]
        for f in group:
            out += [f"### [{f.check_id}] {f.title}", "",
                    f"- **Where:** `{f.file}:{f.line}`  ({'AI' if f.source == 'ai' else 'rule'})",
                    f"- **Why:** {f.message}",
                    f"- **Salesforce guidance:** {f.sf_ref}"]
            if f.fix:
                out.append(f"- **Fix:** {f.fix}")
            out += ["- **Evidence:**", "", "```", f.snippet, "```", ""]
    if not result.findings:
        out.append("No findings. The checks that ran found nothing to report.")
    return "\n".join(out) + "\n"


_CSS = """
:root{--bg:#fff;--fg:#1c2330;--mut:#5b6678;--card:#f5f7fa;--bd:#dde3ec;--hi:#c62828;--me:#b26a00;--lo:#2e6fbd}
@media(prefers-color-scheme:dark){:root{--bg:#12161d;--fg:#e6eaf0;--mut:#9aa6b8;--card:#1b212b;--bd:#2c3442;--hi:#ff6b6b;--me:#ffb454;--lo:#6ea8fe}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:900px;margin:0 auto;padding:24px 16px}
h1{margin:0 0 4px}.meta{color:var(--mut);font-size:13px}
.sum{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}
.sum div{background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:10px 16px}
.sum b{display:block;font-size:22px}
.f{background:var(--card);border:1px solid var(--bd);border-left:4px solid var(--lo);border-radius:8px;padding:12px 14px;margin:12px 0}
.f.high{border-left-color:var(--hi)}.f.medium{border-left-color:var(--me)}
.f h3{margin:0 0 6px;font-size:15px}.tag{font-size:11px;text-transform:uppercase;color:var(--mut);margin-left:6px}
pre{background:var(--bg);border:1px solid var(--bd);border-radius:6px;padding:8px;overflow-x:auto;margin:8px 0 0}
code{font-family:ui-monospace,monospace;font-size:13px}.k{color:var(--mut)}
"""


def to_html(result):
    e = html.escape
    c = _counts(result)
    parts = [f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
             f"<title>AirGap-SF audit report</title><style>{_CSS}</style></head><body><main>",
             "<h1>AirGap-SF audit report</h1>",
             f"<div class=meta>{e(result.root)} · {e(result.mode)} · {result.files_scanned} files · "
             f"{datetime.now().strftime('%Y-%m-%d %H:%M')}</div>",
             f"<div class=meta>Guidance: Salesforce skills ({e(', '.join(result.skills_loaded) or 'none')}) · read-only audit</div>",
             "<div class=sum>" + "".join(f"<div><b>{c[s]}</b>{s}</div>" for s in ORDER[:3]) + "</div>"]
    if result.mode.startswith("rules + AI"):
        parts.append(f"<p class=meta>AI reviewed {result.ai_files_reviewed} files; {result.ai_discarded} claims discarded "
                     "(quoted code not found in the file). AI findings are suggestions: verify them.</p>")
    for w in result.warnings:
        parts.append(f"<p class=meta>⚠ {e(w)}</p>")
    for f in result.findings:
        parts.append(
            f"<div class='f {e(f.severity)}'><h3>{e(f.title)}<span class=tag>{e(f.severity)} · {e(f.check_id)} · "
            f"{'AI' if f.source == 'ai' else 'rule'}</span></h3>"
            f"<div><code>{e(f.file)}:{f.line}</code></div><div>{e(f.message)}</div>"
            f"<div class=k>Salesforce guidance: {e(f.sf_ref)}</div>"
            + (f"<div><b>Fix:</b> {e(f.fix)}</div>" if f.fix else "")
            + f"<pre><code>{e(f.snippet)}</code></pre></div>")
    if not result.findings:
        parts.append("<p>No findings. The checks that ran found nothing to report.</p>")
    parts.append("</main></body></html>")
    return "".join(parts)
