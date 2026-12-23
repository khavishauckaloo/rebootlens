"""Collectors, run against a fake filesystem and fake commands. Nothing real is read."""

import pathlib
import subprocess
from types import SimpleNamespace

import pytest

from rebootlens import collect
from rebootlens.model import FstabEntry, Listener, Snapshot, Unit

Commands = list[list[str]]


@pytest.fixture
def root(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """Every absolute path the collector opens through Path() lands under tmp_path."""

    def fake(*parts: str) -> pathlib.Path:
        joined = pathlib.PurePosixPath(*parts)
        inside = str(joined).startswith(str(tmp_path))
        return pathlib.Path(joined) if inside else tmp_path / str(joined).lstrip("/")

    # runtime_edges builds "" + "/etc/...", so it is covered by the same mapping.
    monkeypatch.setattr(collect, "Path", fake)
    return tmp_path


def write(root: pathlib.Path, path: str, text: str = "") -> pathlib.Path:
    target = root / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return target


def done(stdout: str = "", stderr: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, stdout, stderr)


def test_run_uses_a_clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LD_PRELOAD", "/tmp/evil.so")
    out = collect.run(["env"]).stdout
    assert "LD_PRELOAD" not in out and "LC_ALL=C" in out


def test_run_reports_failures() -> None:
    with pytest.raises(collect.CollectError, match="exited 1"):
        collect.run(["false"])
    assert collect.run(["false"], check=False).returncode == 1
    with pytest.raises(collect.CollectError):
        collect.run(["/no/such/program"])
    with pytest.raises(collect.CollectError):
        collect.run(["sleep", "5"], timeout=0)


def test_parse_show_skips_blocks_without_id() -> None:
    assert collect.parse_show("Wants=a.service\nnoise\n") == []


def test_show_asks_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: Commands = []

    def fake(argv: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return done("\n\n".join(f"Id={n}" for n in argv[argv.index("--") + 1 :]))

    monkeypatch.setattr(collect, "run", fake)
    assert len(collect.show([f"u{i}.service" for i in range(150)])) == 150 and len(calls) == 2


def test_collect_units_follows_dependencies(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(root, "/proc/cmdline", "quiet systemd.unit=rescue.target\n")

    def fake(argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[1] == "get-default":
            return done("default.target\n")
        if argv[1] == "list-units":
            return done("a.service loaded\n\ngetty@.service x\n")
        if argv[1] == "list-unit-files":
            return done("a.service enabled\n")
        names = argv[argv.index("--") + 1 :]
        blocks = {"a.service": "Id=a.service\nWants=b.service\nTriggers=nodot\n"}
        return done("\n\n".join(blocks.get(n, f"Id={n}\n") for n in names))

    monkeypatch.setattr(collect, "run", fake)
    snap = Snapshot()
    collect.collect_units(snap)
    assert set(snap.units) == {"default.target", "a.service", "b.service"}
    assert snap.cmdline_target == "rescue.target"


def test_runtime_edges_ignores_persistent_links(root: pathlib.Path) -> None:
    write(root, "/run/systemd/system/multi-user.target.wants/a.service")
    write(root, "/run/systemd/system/x.service.requires/b.service")
    write(root, "/etc/systemd/system/x.service.requires/b.service")
    assert collect.runtime_edges() == [["multi-user.target", "a.service"]]


def test_verify_only_local_units(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(argv: list[str], check: bool) -> subprocess.CompletedProcess[str]:
        return done(stderr="other\nbad.service:3: broken\n" if "bad" in argv[-1] else "")

    monkeypatch.setattr(collect, "run", fake)
    snap = Snapshot(
        units={
            name: Unit(name, fragment=path)
            for name, path in (
                ("bad.service", "/etc/systemd/system/bad.service"),
                ("ok.service", "/etc/systemd/system/ok.service"),
                ("vendor.service", "/usr/lib/systemd/system/vendor.service"),
            )
        }
    )
    collect.verify_units(snap)
    assert [u.verify_error for u in snap.units.values()] == ["bad.service:3: broken", "", ""]


def test_collect_bus(root: pathlib.Path) -> None:
    write(root, "/usr/share/dbus-1/system-services/x.service", "[D-BUS Service]\nSystemdService= x.service\n")
    snap = Snapshot()
    collect.collect_bus(snap)
    assert snap.bus_services == ["x.service"]


@pytest.mark.parametrize(
    ("spec", "path"),
    [
        ('UUID="ab"', "/dev/disk/by-uuid/ab"),
        ("LABEL=data", "/dev/disk/by-label/data"),
        ("PARTUUID=1", "/dev/disk/by-partuuid/1"),
        ("PARTLABEL=p", "/dev/disk/by-partlabel/p"),
        ("/dev/sda1", "/dev/sda1"),
        ("server:/export", ""),
    ],
)
def test_resolve_spec(spec: str, path: str) -> None:
    assert collect.resolve_spec(spec) == path


def test_no_fstab(root: pathlib.Path) -> None:
    snap = Snapshot()
    collect.collect_fstab(snap)
    assert snap.fstab == []


def test_fstab_devices(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(
        root,
        "/etc/fstab",
        "tmpfs /t tmpfs defaults\n/dev/gone /g ext4 defaults\n/dev/locked /l ext4 defaults\n"
        "/dev/link /d ext4 defaults\n/srv/file /f none bind\n",
    )

    def stat(path: str) -> None:
        if path == "/dev/gone":
            raise FileNotFoundError
        if path == "/dev/locked":
            raise PermissionError

    fake_os = SimpleNamespace(
        stat=stat, path=SimpleNamespace(realpath=lambda p: "/dev/sda1" if p == "/dev/link" else p)
    )
    monkeypatch.setattr(collect, "os", fake_os)
    monkeypatch.setattr(collect, "run", lambda argv, check: done("ext4\n"))
    snap = Snapshot()
    collect.collect_fstab(snap)
    seen = {e.target: (e.device, e.device_exists, e.device_fstype) for e in snap.fstab}
    assert seen == {
        "/t": ("", None, ""),
        "/g": ("/dev/gone", False, ""),
        "/l": ("/dev/locked", None, ""),
        "/d": ("/dev/sda1", True, "ext4"),
        "/f": ("/srv/file", True, ""),
    }


def test_short_bad_fstab_line() -> None:
    (entry,) = collect.parse_fstab("lonely\n")
    assert entry == FstabEntry(1, "lonely", "", "", error=entry.error)


def test_mounts_and_swaps(root: pathlib.Path) -> None:
    write(
        root,
        "/proc/self/mountinfo",
        "1 0 8:1 / / rw - ext4 /dev/root rw\n2 1 8:2 / /a\\040b rw shared:1 - ext4 /dev/nosuch rw\n"
        "3 1 0:1 / /t rw - tmpfs tmpfs rw\n",
    )
    write(root, "/proc/swaps", "Filename Type\n/swapfile file 1 0 -2\n")
    snap = Snapshot()
    collect.collect_mounts(snap)
    assert [(m.target, m.source) for m in snap.mounts] == [
        ("/", "/dev/root"),
        ("/a b", "/dev/nosuch"),
        ("/t", "tmpfs"),
    ]
    assert [s.source for s in snap.swaps] == ["/swapfile"]


def test_parse_ss_skips_unusable_lines() -> None:
    assert collect.parse_ss("short\nu_str LISTEN 0 1 a b\ntcp LISTEN 0 1 0.0.0.0:* *:*\n") == []
    assert collect.parse_ss("udp UNCONN 0 0 0.0.0.0:53 0.0.0.0:*\n") == [Listener("udp", "0.0.0.0", 53)]


def test_collect_listeners_reads_user_services(
    root: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def line(port: int, uid: int, unit: str) -> str:
        cgroup = f"/user.slice/user@{uid}.service/app.slice/{unit}"
        return f"tcp LISTEN 0 1 *:{port} *:* cgroup:{cgroup}\n"

    text = line(1, 7, "a.service") + line(2, 7, "a.service") + line(3, 8, "b.service")
    text += "tcp LISTEN 0 1 *:4 *:* cgroup:/system.slice/x.service\n"
    monkeypatch.setattr(collect, "run", lambda argv: done(text))
    write(root, "/var/lib/systemd/linger/dev")

    def getpwuid(uid: int) -> SimpleNamespace:
        if uid == 8:
            raise KeyError(uid)
        return SimpleNamespace(pw_name="dev", pw_dir="/home/dev")

    monkeypatch.setattr(collect, "pwd", SimpleNamespace(getpwuid=getpwuid))
    snap = Snapshot()
    collect.collect_listeners(snap)
    first, second = snap.user_units
    assert (first.user, first.lingering, first.enabled) == ("dev", True, False)
    assert (second.user, second.lingering, second.enabled) == ("", None, None)


def test_user_enabled(root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert collect.user_enabled("/home/dev", "a.service") is False
    wants = root / "home/dev/.config/systemd/user/default.target.wants"
    wants.mkdir(parents=True)
    (wants / "a.service").symlink_to("/nowhere")
    assert collect.user_enabled("/home/dev", "a.service") is True
    assert collect.user_enabled("/home/dev", "b.service") is False

    def deny(self: pathlib.Path) -> None:
        raise PermissionError

    monkeypatch.setattr(pathlib.Path, "iterdir", deny)
    assert collect.user_enabled("/home/dev", "a.service") is None


def test_collect_records_what_it_could_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object) -> None:
        raise collect.CollectError("nope")

    monkeypatch.setattr(collect, "run", broken)
    for name in ("collect_units", "collect_bus", "collect_fstab", "collect_mounts", "collect_listeners"):
        monkeypatch.setattr(collect, name, broken)
    monkeypatch.setattr(collect, "verify_units", lambda snap: None)
    sections = [section for section, _ in collect.collect().errors]
    assert sections == ["services", "services", "dbus activation", "fstab", "mounts", "ports"]


def test_collect_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collect, "run", lambda argv: done("systemd 259\nfeatures\n"))
    for name in (
        "collect_units",
        "verify_units",
        "collect_bus",
        "collect_fstab",
        "collect_mounts",
        "collect_listeners",
    ):
        monkeypatch.setattr(collect, name, lambda snap: None)
    snap = collect.collect()
    assert snap.systemd_version == "systemd 259" and snap.errors == []
