import json
from pathlib import Path

import pytest

from rebootlens import cli, engine, output
from rebootlens.collect import parse_fstab, parse_show, parse_ss, user_unit_of
from rebootlens.model import Finding, Snapshot, Unit, Verdict


def test_parse_show() -> None:
    units = parse_show(
        "Id=a.service\nWants=b.service c.service\nRequires=d.service\n"
        "Listen=[::]:22 (Stream)\nListen=0.0.0.0:22 (Stream)\n\nId=b.service\n"
    )
    assert units[0].pulls == ["b.service", "c.service", "d.service"]
    assert len(units[0].listen) == 2 and units[1].name == "b.service"


def test_parse_fstab_escapes_redacts_and_reports_errors() -> None:
    good, bad = parse_fstab("# c\n//h/s /mnt/a\\040b cifs password=hunter2,nofail 0 0\nbroken\n")
    assert good.target == "/mnt/a b" and "hunter2" not in str(good)
    assert bad.error


def test_parse_ss_and_cgroups() -> None:
    (item,) = parse_ss(
        'tcp LISTEN 0 1 [::]:22 [::]:* users:(("sshd",pid=1,fd=3)) cgroup:/system.slice/ssh.socket <->\n'
    )
    assert (item.port, item.address, item.processes) == (22, "::", ["sshd"])
    assert user_unit_of("/user.slice/user@5.service/app.slice/x.service") == (5, "x.service")
    assert user_unit_of("/system.slice/x.service") is None


def test_output_escapes_terminal_sequences() -> None:
    assert output.safe("a\x1b[31m\u202eb") == "a\\x1b[31m\\u202eb"


def test_ignore_needs_reason_and_matches_literally() -> None:
    with pytest.raises(ValueError):
        engine.parse_ignore("service:a\n")
    assert engine.matches("port:*", "port:tcp:1") and not engine.matches("a[1]", "a1")


def test_replay_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    snap = Snapshot(default_target="default.target", units={"default.target": Unit("default.target")})
    path = tmp_path / "s.json"
    path.write_text(json.dumps(snap.to_dict()))
    assert cli.main(["--replay", str(path), "--json"]) == 0
    snap.units["a.service"] = Unit("a.service", active_state="active")
    path.write_text(json.dumps(snap.to_dict()))
    assert cli.main(["--replay", str(path)]) == 1
    ignore = tmp_path / "ignore"
    ignore.write_text("service:a.service:not-at-boot started on purpose\n")
    assert cli.main(["--replay", str(path), "--ignore", str(ignore)]) == 0
    snap.errors = [["services", "boom"]]
    path.write_text(json.dumps(snap.to_dict()))
    assert cli.main(["--replay", str(path)]) == 2
    path.write_text("{}")
    assert cli.main(["--replay", str(path)]) == 2
    capsys.readouterr()


def test_ok_notes_are_hidden_unless_verbose() -> None:
    finding = Finding("x", Verdict.OK, "quiet-note", "e", "w")
    report = engine.Report("h", [finding], [], [], [], True, [])
    assert "quiet-note" not in output.human(report) and "1 OK note hidden" in output.human(report)
    assert "quiet-note" in output.human(report, verbose=True)


def test_help_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["help"]) == 0
    text = capsys.readouterr().out
    for word in ("--json", "--tui", "--verbose", "--ignore", "--save", "--replay", "exit codes"):
        assert word in text
