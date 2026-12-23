"""A small read-only curses browser over the same report."""

from __future__ import annotations

import curses
import textwrap
from dataclasses import replace

from .engine import NOT_CHECKED, Report
from .model import Verdict
from .output import desktop_note, safe


def details(report: Report, index: int, width: int) -> list[str]:
    if not report.findings:
        return ["No problems found in what was checked. This does not mean a reboot is safe."]
    f = report.findings[index]
    lines: list[str] = []
    for label, value in (
        ("what", f.what),
        ("evidence", f.evidence),
        ("why", f.why),
        ("fix", f.fix or "-"),
        ("confidence", f.confidence),
        ("id", f.id),
    ):
        lines += textwrap.wrap(f"{label}: {safe(value)}", max(width - 1, 20), subsequent_indent="  ")
    return lines


def _loop(screen: curses.window, report: Report) -> None:
    curses.curs_set(0)
    selected = top = 0
    while True:
        screen.erase()
        height, width = screen.getmaxyx()

        def put(row: int, text: str, attr: int = 0, height: int = height, width: int = width) -> None:
            if 0 <= row < height and width > 1:
                screen.addnstr(row, 0, text, width - 1, attr)

        put(
            0,
            f"rebootlens: {len(report.findings)} findings, {len(report.errors)} read errors"
            "   (up/down, q quits)",
            curses.A_BOLD,
        )
        rows = max((height - 2) // 2, 1)
        top = min(max(top, selected - rows + 1), selected)
        for row, f in enumerate(report.findings[top : top + rows]):
            put(
                row + 1,
                f"{f.verdict.value:16} {safe(f.what)}",
                curses.A_REVERSE if top + row == selected else 0,
            )
        for row, line in enumerate(details(report, selected, width)):
            put(rows + 2 + row, line)
        put(height - 2, desktop_note(report))
        put(height - 1, "Not checked: " + ", ".join(NOT_CHECKED), curses.A_DIM)
        key = screen.getch()
        if key in (ord("q"), 27):
            return
        if key in (curses.KEY_DOWN, ord("j")):
            selected = min(selected + 1, max(len(report.findings) - 1, 0))
        if key in (curses.KEY_UP, ord("k")):
            selected = max(selected - 1, 0)


def run(report: Report, verbose: bool = False) -> None:
    if not verbose:
        report = replace(report, findings=[f for f in report.findings if f.verdict is not Verdict.OK])
    curses.wrapper(_loop, report)
