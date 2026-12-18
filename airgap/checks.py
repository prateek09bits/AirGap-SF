"""Deterministic checks (no AI, no network).

Every check implements ONE rule that Salesforce itself publishes in its skills
(skills/salesforce/...). `sf_ref` says exactly which skill and rule, so a finding is
never "our opinion": it always points at Salesforce guidance.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

APEX = ("cls", "trigger")
APEX_GEN = "platform-apex-generate"
APEX_TEST = "platform-apex-test-generate"
LWC_SEC = "experience-lwc-security-validate"


@dataclass
class Check:
    id: str
    title: str
    severity: str
    kinds: tuple
    fn: Callable
    sf_ref: str
    fix: str


# ---------------------------------------------------------------- helpers

def mask_code(text):
    """Blank out comments and string contents, keeping offsets and newlines."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
        elif c == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n and not (text[i] == "*" and i + 1 < n and text[i + 1] == "/"):
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("  ")
                i += 2
        elif c == "'":
            out.append("'")
            i += 1
            while i < n and text[i] != "'":
                if text[i] == "\\" and i + 1 < n:
                    out.append("  ")
                    i += 2
                    continue
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("'")
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def match_close(s, open_idx, open_ch, close_ch):
    depth = 0
    for i in range(open_idx, len(s)):
        if s[i] == open_ch:
            depth += 1
        elif s[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(s)


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def is_test(src):
    return src.kind == "cls" and re.search(r"@isTest", src.text, re.I) is not None


def masked(src):
    if not hasattr(src, "_masked"):
        src._masked = mask_code(src.text)
    return src._masked


def api_version(src):
    meta = Path(src.path + "-meta.xml")
    try:
        m = re.search(r"<apiVersion>\s*([\d.]+)", meta.read_text(errors="replace"))
        return float(m.group(1)) if m else None
    except OSError:
        return None


_LOOP_RE = re.compile(r"\b(?:for|while)\s*\(|\bdo\s*\{")


def loop_ranges(m):
    ranges = []
    for mt in _LOOP_RE.finditer(m):
        if mt.group(0).startswith("do"):
            o = mt.end() - 1
            ranges.append((o, match_close(m, o, "{", "}")))
        else:
            po = mt.end() - 1
            pc = match_close(m, po, "(", ")")
            j = pc + 1
            while j < len(m) and m[j].isspace():
                j += 1
            if j < len(m) and m[j] == "{":
                ranges.append((j, match_close(m, j, "{", "}")))
            else:
                end = m.find(";", j)
                ranges.append((j, end if end != -1 else len(m)))
    return ranges


def _in_loop(ranges, off):
    return any(s < off < e for s, e in ranges)


def _is_comment(line):
    s = line.strip()
    return s.startswith(("//", "*", "/*"))


# ---------------------------------------------------------------- Apex checks

_SOQL = re.compile(r"\[\s*SELECT\b|\bDatabase\s*\.\s*(?:query|countQuery)\s*\(", re.I)
_DML = re.compile(
    r"(?m)(?:^|(?<=[;{}]))\s*(insert|update|delete|upsert|undelete)\b\s+(?:as\s+\w+\s+)?[\w\[\(]"
    r"|\bDatabase\s*\.\s*(?:insert|update|delete|upsert|undelete|merge)\s*\(", re.I)


def soql_in_loop(src):
    m = masked(src)
    ranges = loop_ranges(m)
    return [(line_of(m, mt.start()), "SOQL query runs inside a loop (limit: 100 queries per transaction).")
            for mt in _SOQL.finditer(m) if _in_loop(ranges, mt.start())]


def dml_in_loop(src):
    m = masked(src)
    ranges = loop_ranges(m)
    out = []
    for mt in _DML.finditer(m):
        off = mt.start(1) if mt.lastindex else mt.start()
        if _in_loop(ranges, off):
            out.append((line_of(m, off), "DML statement runs inside a loop (limit: 150 DML statements per transaction)."))
    return out


_CLASS = re.compile(
    r"(?m)^[ \t]*((?:@\w+(?:\([^)]*\))?\s+)*)((?:(?:public|global|private|virtual|abstract|with sharing|without sharing|inherited sharing)\s+)*)class\s+(\w+)")


def missing_sharing(src):
    m, out = masked(src), []
    for mt in _CLASS.finditer(m):
        depth = m.count("{", 0, mt.start()) - m.count("}", 0, mt.start())
        if depth != 0 or re.search(r"@isTest", mt.group(1), re.I):
            continue
        if not re.search(r"sharing", mt.group(2)):
            out.append((line_of(m, mt.start(3)), f"Class '{mt.group(3)}' has no sharing keyword (with / without / inherited sharing)."))
    return out


def without_sharing(src):
    m = masked(src)
    return [(line_of(m, mt.start()), "Class runs 'without sharing': record access rules are bypassed. Justify it and isolate it.")
            for mt in re.finditer(r"\bwithout\s+sharing\b", m, re.I)]


_ID = re.compile(
    r"(?<=['\">])((?:001|003|005|006|00D|00e|00Q|012|015|01t|0Hh|500|701|a0[0-9A-Za-z])[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?)(?=['\"<])")


def hardcoded_ids(src):
    out = []
    for i, line in enumerate(src.lines, 1):
        if _is_comment(line):
            continue
        for mt in _ID.finditer(line):
            if any(ch.isdigit() for ch in mt.group(1)):
                out.append((i, f"Hardcoded Salesforce record ID '{mt.group(1)}'."))
    return out


def dynamic_soql(src):
    m, lines, seen = masked(src), set(), []
    for mt in re.finditer(r"Database\s*\.\s*(?:query|countQuery)\s*\(", m):
        o = mt.end() - 1
        c = match_close(m, o, "(", ")")
        if "+" in m[o:c] and "escapeSingleQuotes" not in src.text[o:c]:
            lines.add(line_of(m, o))
    for i, line in enumerate(src.lines, 1):
        if _is_comment(line) or "escapeSingleQuotes" in line:
            continue
        if re.search(r"(?i)'\s*select\b[^;]*'\s*\+\s*[^'\s]", line):
            lines.add(i)
    return [(n, "Dynamic SOQL is built by string concatenation; use bind variables (:var) instead.") for n in sorted(lines)]


def empty_catch(src):
    m = masked(src)
    return [(line_of(m, mt.start()), "Empty catch block swallows the exception silently.")
            for mt in re.finditer(r"catch\s*\([^)]*\)\s*\{\s*\}", m)]


def system_debug(src):
    if is_test(src):
        return []
    m = masked(src)
    return [(line_of(m, mt.start()), "System.debug() left in main code path.")
            for mt in re.finditer(r"\bSystem\s*\.\s*debug\s*\(", m, re.I)]


def future_method(src):
    m = masked(src)
    return [(line_of(m, mt.start()), "@future method found; use Queueable with System.Finalizer instead.")
            for mt in re.finditer(r"@future\b", m, re.I)]


def no_user_mode(src):
    if is_test(src):
        return []
    ver = api_version(src)
    if ver is not None and ver >= 67.0:
        return []  # USER_MODE is the default from API 67.0 (per the Salesforce skill)
    m, out = masked(src), []
    for mt in re.finditer(r"\[\s*SELECT\b", m, re.I):
        close = match_close(m, mt.start(), "[", "]")
        span = m[mt.start():close]
        if re.search(r"\bFROM\s+\w+__mdt\b", span, re.I):
            continue
        if not re.search(r"\bWITH\s+(?:USER_MODE|SYSTEM_MODE)\b", span, re.I):
            out.append((line_of(m, mt.start()), "SOQL query has no 'WITH USER_MODE' (CRUD/FLS not enforced)."))
    return out


_CRED = re.compile(r"(?i)\b(?:password|passwd|secret|api[_-]?key|client[_-]?secret|token)\w*\s*=\s*'[^'\s]{6,}'")


def hardcoded_credentials(src):
    return [(i, "Possible hardcoded credential or secret; use a Named Credential.")
            for i, line in enumerate(src.lines, 1) if not _is_comment(line) and _CRED.search(line)]


def class_too_long(src):
    n = sum(1 for l in src.lines if l.strip())
    return [(1, f"Class is {n} non-blank lines; Salesforce guidance is max 500 lines per class.")] if n > 500 else []


def trigger_logic(src):
    m = masked(src)
    non_blank = sum(1 for l in m.splitlines() if l.strip())
    if _SOQL.search(m) or _DML.search(m) or non_blank > 40:
        return [(1, "Trigger contains logic (SOQL/DML or >40 lines); triggers should only route events to a handler.")]
    return []


# ---------------------------------------------------------------- Apex test checks

def legacy_asserts(src):
    if not is_test(src):
        return []
    m = masked(src)
    return [(line_of(m, mt.start()), "Legacy System.assert* used; use the Assert class (Assert.areEqual, ...).")
            for mt in re.finditer(r"\bSystem\s*\.\s*assert\w*\s*\(", m, re.I)]


def test_no_assertions(src):
    if not is_test(src):
        return []
    m = masked(src)
    if re.search(r"\bAssert\s*\.\s*\w+\s*\(|\bSystem\s*\.\s*assert\w*\s*\(", m, re.I):
        return []
    mt = re.search(r"@isTest", src.text, re.I)
    return [(line_of(src.text, mt.start()), "Test class has no assertions; tests must assert exact expected values.")]


def see_all_data(src):
    if not is_test(src):
        return []
    m = masked(src)
    return [(line_of(m, mt.start()), "SeeAllData=true makes tests depend on org data.")
            for mt in re.finditer(r"seeAllData\s*=\s*true", m, re.I)]


# ---------------------------------------------------------------- LWC checks

def _line_patterns(pattern, message):
    rx = re.compile(pattern)

    def fn(src):
        return [(i, message) for i, line in enumerate(src.lines, 1)
                if not _is_comment(line) and rx.search(line)]
    return fn


lwc_eval = _line_patterns(r"\beval\s*\(|\bnew\s+Function\s*\(", "eval() / new Function() enables arbitrary code execution.")
lwc_doc_write = _line_patterns(r"\bdocument\s*\.\s*write(?:ln)?\s*\(", "document.write() enables XSS and violates Lightning Web Security.")
lwc_inner_html = _line_patterns(r"\.\s*(?:innerHTML|outerHTML)\s*=|insertAdjacentHTML\s*\(",
                                "Direct HTML assignment can inject scripts (XSS); use template markup or textContent.")


# ---------------------------------------------------------------- registry

CHECKS = [
    Check("APEX-001", "SOQL query inside a loop", "high", APEX, soql_in_loop,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Place all SOQL outside loops'",
          "Query once before the loop into a Map/List and read from it inside the loop."),
    Check("APEX-002", "DML inside a loop", "high", APEX, dml_in_loop,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Place all DML outside loops'",
          "Collect records in a List inside the loop and run one DML statement after it."),
    Check("APEX-003", "Class without a sharing keyword", "medium", ("cls",), missing_sharing,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Declare a sharing keyword on every class'",
          "Declare 'with sharing' (default) or justify 'inherited sharing' / 'without sharing'."),
    Check("APEX-004", "Hardcoded record ID", "medium", APEX + ("js", "html"), hardcoded_ids,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Use Custom Metadata/Labels/describe calls instead of hardcoded IDs'",
          "Move the ID to Custom Metadata, a Custom Label, or look it up by DeveloperName."),
    Check("APEX-005", "Dynamic SOQL built by concatenation", "high", APEX, dynamic_soql,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Use bind variables for all dynamic SOQL with user input'",
          "Use bind variables (:value) or Database.queryWithBinds; never concatenate input."),
    Check("APEX-006", "Empty catch block", "medium", APEX, empty_catch,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Always handle exceptions (log, rethrow, or recover)'",
          "Log, rethrow (preserve the cause) or recover explicitly."),
    Check("APEX-007", "System.debug in main code", "low", APEX, system_debug,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Avoid System.debug() in main code paths'",
          "Remove it, or use a logging framework."),
    Check("APEX-008", "@future method", "medium", APEX, future_method,
          f"{APEX_GEN} > Hard-Stop Constraints: 'Never use @future methods'",
          "Replace with Queueable plus System.Finalizer."),
    Check("APEX-009", "Class runs without sharing", "medium", ("cls",), without_sharing,
          f"{APEX_GEN} > Security: 'Default to with sharing; document justification for without sharing'",
          "Use 'with sharing'; isolate any needed elevated logic in a small helper class."),
    Check("APEX-010", "SOQL without WITH USER_MODE", "medium", APEX, no_user_mode,
          f"{APEX_GEN} > Security: 'WITH USER_MODE in SOQL ... for CRUD/FLS enforcement'",
          "Add WITH USER_MODE to the query (and AccessLevel.USER_MODE to Database DML)."),
    Check("APEX-011", "Hardcoded credential", "high", APEX + ("js",), hardcoded_credentials,
          f"{APEX_GEN} > Security: 'Named Credentials for all external credentials/API keys'",
          "Store secrets in a Named Credential or External Credential."),
    Check("APEX-012", "Class longer than 500 lines", "low", ("cls",), class_too_long,
          f"{APEX_GEN} > Code Structure & Architecture: 'Single responsibility per class; max 500 lines'",
          "Split the class by responsibility."),
    Check("APEX-013", "Logic inside a trigger", "medium", ("trigger",), trigger_logic,
          f"{APEX_GEN} > Code Structure & Architecture: Trigger layer 'Event routing only'",
          "Move the logic to a handler/service class and call it from the trigger."),
    Check("TEST-001", "Legacy System.assert in test", "low", ("cls",), legacy_asserts,
          f"{APEX_TEST} > 'Use Assert class only'",
          "Use Assert.areEqual / Assert.isTrue with a failure message."),
    Check("TEST-002", "Test class without assertions", "medium", ("cls",), test_no_assertions,
          f"{APEX_TEST} > 'Assert meaningfully'",
          "Assert exact expected values computed from your test data."),
    Check("TEST-003", "Test uses SeeAllData=true", "medium", ("cls",), see_all_data,
          f"{APEX_TEST} > 'Never rely on org data (SeeAllData=false)'",
          "Create test data in @TestSetup through a TestDataFactory."),
    Check("LWC-001", "eval() / new Function()", "high", ("js",), lwc_eval,
          f"{LWC_SEC} > rule lws-005 (arbitrary code execution)",
          "Remove dynamic code execution."),
    Check("LWC-002", "document.write()", "high", ("js",), lwc_doc_write,
          f"{LWC_SEC} > rule lws-004 (document.write/writeln)",
          "Render with template markup instead."),
    Check("LWC-003", "Direct innerHTML assignment", "medium", ("js",), lwc_inner_html,
          f"{LWC_SEC} > security-analysis.md: 'innerHTML assignments'",
          "Use template markup or textContent; sanitize if HTML is unavoidable."),
]
