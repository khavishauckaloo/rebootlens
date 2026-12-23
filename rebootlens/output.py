"""Human and JSON output. Text from the system is untrusted and escaped."""

from __future__ import annotations

import json
from dataclasses import asdict

from . import __version__
from .engine import NOT_CHECKED, Report
from .model import Finding, Verdict

REPORT_SCHEMA = 2


def safe(text: str) -> str:
    """Escape control and other unprintable characters (terminal injection, bidi tricks)."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)


def desktop_note(report: Report) -> str:
    count = len(report.desktop_apps)
    if not count:
        return ""
    names = sorted({entry.split(" ", 1)[1] for entry in report.desktop_apps})
    return (
        f"Note: {count} port{'s' if count != 1 else ''} held by desktop apps ({safe(', '.join(names))}). "
        "They close at reboot and reopen when the app starts."
    )


def human(report: Report, verbose: bool = False) -> str:
    lines = [f"rebootlens {__version__} on {safe(report.host)}", ""]
    shown = [f for f in report.findings if verbose or f.verdict is not Verdict.OK]
    hidden = len(report.findings) - len(shown)
    for f in shown:
        lines += [
            f"{f.verdict.value}: {safe(f.what)}",
            f"  evidence:   {safe(f.evidence)}",
            f"  why:        {safe(f.why)}",
        ]
        if f.fix:
            lines.append(f"  fix:        {safe(f.fix)}")
        lines += [f"  confidence: {f.confidence}", f"  id:         {safe(f.id)}", ""]
    if all(f.verdict is Verdict.OK for f in report.findings):
        lines += ["No problems found in what was checked. This does not mean a reboot is safe.", ""]
    if desktop_note(report):
        lines.append(desktop_note(report))
        if verbose:
            lines += [f"  {safe(entry)}" for entry in report.desktop_apps]
    if hidden:
        lines.append(f"{hidden} OK note{'s' if hidden != 1 else ''} hidden (--verbose shows them).")
    for finding, reason in report.accepted:
        lines.append(f"accepted: {safe(finding.id)} ({safe(reason)})")
    lines.append(f"Checked: {', '.join(report.checked) or 'nothing'}")
    lines.append(f"Not checked: {', '.join(NOT_CHECKED)}")
    for section, message in report.errors:
        lines.append(f"COULD NOT READ {section}: {safe(message)}")
    if not report.is_root:
        lines.append(
            "Run without root: sudo would add the names of other users' processes and "
            "settings in unreadable home directories."
        )
    if verbose:
        lines += [f"ignored: {safe(item)}" for item in report.ignored_temporary]
    else:
        lines.append(f"{len(report.ignored_temporary)} temporary items ignored (--verbose lists them).")
    return "\n".join(lines) + "\n"


def as_json(report: Report) -> str:
    def finding(f: Finding) -> dict[str, str]:
        return {**asdict(f), "verdict": f.verdict.value}

    return (
        json.dumps(
            {
                "schema_version": REPORT_SCHEMA,
                "tool_version": __version__,
                "host": report.host,
                "root": report.is_root,
                "exit_code": report.exit_code,
                "findings": [finding(f) for f in report.findings],
                "accepted": [{**finding(f), "reason": r} for f, r in report.accepted],
                "desktop_apps": report.desktop_apps,
                "checked": report.checked,
                "not_checked": NOT_CHECKED,
                "errors": [{"section": s, "message": m} for s, m in report.errors],
                "ignored_temporary": report.ignored_temporary,
            },
            indent=2,
        )
        + "\n"
    )
