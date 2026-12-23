"""Command line, text output and the terminal browser."""

import curses
import json
import runpy
import sys
from pathlib import Path

import pytest

from rebootlens import cli, engine, output, tui
from rebootlens.model import Finding, Snapshot, Unit, Verdict

RISK = Finding("a", Verdict.BOOT_RISK, "first thing", "e", "w", "do this")
NOTE = Finding("b", Verdict.OK, "second thing", "e", "w")


def report(*findings: Finding, **extra: object) -> engine.Report:
    fields: dict[str, object] = {"errors": [], "is_root": False, "desktop_apps": []}
    fields.update(extra)
    return engine.Report("h", list(findings), ["unit x"], [], checked=[], **fields)  # type: ignore[arg-type]


def test_text_report_shows_everything_it_must() -> None:
    full = report(RISK, NOTE, NOTE, errors=[["ports", "no ss"]], desktop_apps=["tcp/1 app", "tcp/2 app"])
    full.accepted = [(NOTE, "fine")]
    text = output.human(full)
    for part in (
        "fix:        do this",
        "2 ports held by desktop apps (app)",
        "2 OK notes hidden",
        "accepted: b (fine)",
        "Checked: nothing",
        "COULD NOT READ ports: no ss",
        "Run without root",
        "1 temporary items ignored",
    ):
        assert part in text
    verbose = output.human(full, verbose=True)
    assert "  tcp/1 app" in verbose and "ignored: unit x" in verbose


def test_empty_root_report() -> None:
    text = output.human(report(is_root=True, desktop_apps=["udp/5 app"]))
    assert "does not mean a reboot is safe" in text and "1 port held" in text
    assert "Run without root" not in text
    assert json.loads(output.as_json(report(RISK)))["findings"][0]["verdict"] == "BOOT RISK"


def snapshot_file(tmp_path: Path) -> Path:
    snap = Snapshot(default_target="default.target", units={"default.target": Unit("default.target")})
    path = tmp_path / "s.json"
    path.write_text(json.dumps(snap.to_dict()))
    return path


def test_collect_save_and_refuse_to_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "collect", lambda: Snapshot(errors=[["services", "boom"]]))
    saved = tmp_path / "out.json"
    assert cli.main(["--save", str(saved)]) == 2
    assert saved.stat().st_mode & 0o777 == 0o600
    assert cli.main(["--save", str(saved)]) == 2
    assert "rebootlens:" in capsys.readouterr().err


def test_tui_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(tui, "run", lambda report, verbose: seen.append(verbose))
    assert cli.main(["--replay", str(snapshot_file(tmp_path)), "--tui", "-v"]) == 0
    assert seen == [True]


def test_module_entry_point(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["rebootlens", "--version"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("rebootlens", run_name="__main__")
    assert stop.value.code == 0 and capsys.readouterr().out.strip()


class Screen:
    def __init__(self, keys: list[int], size: tuple[int, int] = (20, 80)) -> None:
        self.keys, self.size = keys, size
        self.frames: list[dict[int, tuple[str, int]]] = []

    def erase(self) -> None:
        self.frames.append({})

    def getmaxyx(self) -> tuple[int, int]:
        return self.size

    def addnstr(self, row: int, col: int, text: str, width: int, attr: int) -> None:
        self.frames[-1][row] = (text[:width], attr)

    def getch(self) -> int:
        return self.keys.pop(0)

    def selected(self) -> str:
        return next(t for t, a in self.frames[-1].values() if a == curses.A_REVERSE)


def browse(monkeypatch: pytest.MonkeyPatch, screen: Screen, shown: engine.Report, verbose: bool) -> None:
    monkeypatch.setattr(curses, "curs_set", lambda value: None)
    monkeypatch.setattr(curses, "wrapper", lambda loop, data: loop(screen, data))
    tui.run(shown, verbose)


def test_tui_moves_and_stays_in_range(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = [ord("j"), curses.KEY_DOWN, ord("x"), ord("q")]
    screen = Screen(keys, size=(4, 80))  # room for one row, so the list scrolls
    browse(monkeypatch, screen, report(RISK, NOTE), verbose=True)
    assert "second thing" in screen.selected()
    screen = Screen([ord("j"), ord("k"), curses.KEY_UP, 27])
    browse(monkeypatch, screen, report(RISK, NOTE), verbose=True)
    assert "first thing" in screen.selected()


def test_tui_hides_ok_notes_and_copes_with_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    screen = Screen([ord("j"), ord("q")])
    browse(monkeypatch, screen, report(NOTE), verbose=False)
    assert any("No problems found" in text for text, _ in screen.frames[-1].values())
    tiny = Screen([ord("q")], size=(10, 1))
    browse(monkeypatch, tiny, report(RISK), verbose=False)
    assert tiny.frames == [{}]
