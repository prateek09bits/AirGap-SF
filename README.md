# AirGap-SF

An offline AI auditor for Salesforce code. No cloud LLMs, no servers, no databases. Your code never leaves your PC.

**Read-only.** It reports problems and suggests fixes; it never changes your source.

## How it works

- **One source of truth: Salesforce's own skills.** `skills/salesforce/` holds an unmodified copy of
  skills from [forcedotcom/sf-skills](https://github.com/forcedotcom/sf-skills) (Apache-2.0, see
  `skills/salesforce/SOURCE.md`). AirGap-SF has no best practices of its own, so you are never
  auditing against an opinion. Every finding names the Salesforce skill and rule it comes from.
- **Mode 1 - No AI (default).** Deterministic checks, plain Python, nothing to download.
- **Mode 2 - Your own AI (optional).** Point it at a model you already run (Ollama, LM Studio,
  llama.cpp, vLLM...). The model is given the Salesforce guidance and audits against it.
  AirGap-SF never downloads or bundles a model.

## Quick start (needs only Python 3.9+)

```
git clone https://github.com/prateek09bits/AirGap-SF
cd AirGap-SF
python app.py            # starts the app and opens http://127.0.0.1:8765 in your browser
```
The page is plain HTML/CSS/JS (`web/`). It talks to a small Python server (`app.py`) that runs the
audit in the background, so you see live progress and can press **Stop**. If your browser does not open
by itself, go to `http://127.0.0.1:8765` (use `127.0.0.1`, not `localhost`: on Windows `localhost`
can stall for several seconds while it tries IPv6 first).
or from the command line:

```
python audit.py --path "C:\work\my-salesforce-repo"
```
Reports (HTML, Markdown, JSON) are written to `reports/`.

### With your own AI

```
python audit.py --check-ai ollama --model qwen2.5-coder:3b          # test the connection
python audit.py --path ... --ai ollama --model qwen2.5-coder:3b
python audit.py --path ... --ai ollama --ai-scope flagged           # faster: AI reviews only files the rules flagged
python audit.py --path ... --ai openai --base-url http://localhost:1234/v1 --model my-model
```

## Privacy, enforced in code

- The no-AI path imports no networking code.
- AI endpoints must be on `localhost`. A remote endpoint is refused unless you pass `--allow-remote`
  (then your code leaves your machine; that is your explicit choice).
- Ollama cloud models (`:cloud` / `-cloud`) are always refused.
- The web app listens on `127.0.0.1` only and rejects foreign Host/Origin headers.
- API keys are read from an environment variable you name (`--api-key-env`), never stored.

## Trust the AI less than the rules

AI findings are labelled `AI`. Each must quote the exact code line; if the quoted code is not in
the file the finding is **discarded** (counted in the report as "unverifiable"). Small local models
still miss things and can misjudge, so treat AI output as suggestions.

## What is checked (no AI)

| ID | Check | Salesforce source |
|---|---|---|
| APEX-001/002 | SOQL / DML inside a loop | platform-apex-generate, Hard-Stop Constraints |
| APEX-003/009 | Missing sharing keyword / `without sharing` | platform-apex-generate, Hard-Stop + Security |
| APEX-004 | Hardcoded record IDs | platform-apex-generate, Hard-Stop Constraints |
| APEX-005 | Dynamic SOQL by concatenation | platform-apex-generate, Hard-Stop Constraints |
| APEX-006/007/008 | Empty catch, `System.debug`, `@future` | platform-apex-generate, Hard-Stop Constraints |
| APEX-010 | SOQL without `WITH USER_MODE` (skipped for API 67.0+) | platform-apex-generate, Security |
| APEX-011 | Hardcoded credentials | platform-apex-generate, Security |
| APEX-012/013 | Class > 500 lines, logic in a trigger | platform-apex-generate, Code Structure |
| TEST-001/002/003 | Legacy `System.assert`, no assertions, `SeeAllData=true` | platform-apex-test-generate |
| LWC-001/002/003 | `eval`, `document.write`, `innerHTML` | experience-lwc-security-validate |

Limits: the rule checks are pattern based (for example a query inside a *method called* from a loop
is not seen). Flow is not audited yet because Salesforce's Flow skill is a generator, not an audit guide.
AI mode covers Apex, Apex tests and LWC against the full Salesforce guidance.

## Add your own standards

Put extra skills (same `SKILL.md` format) in any folder and pass `--skills ./my-standards`.
Do not edit `skills/salesforce/`; refresh it from upstream instead.

## Tests

```
python -m unittest discover -s tests -v
```
`tests/sample_sf_project/` contains deliberately bad code used by the tests.
