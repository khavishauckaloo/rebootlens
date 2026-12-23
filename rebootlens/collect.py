"""Read-only collectors. Every command is an argument array; nothing is changed."""

from __future__ import annotations

import os
import platform
import pwd
import re
import subprocess
from pathlib import Path

from .model import FstabEntry, Listener, Mount, Snapshot, Swap, Unit, UserUnit

PROPERTIES = (
    "Id Names LoadState ActiveState SubState UnitFileState FragmentPath DropInPaths Wants "
    "Requires BindsTo Upholds Triggers WantedBy Listen Where NeedDaemonReload Transient"
)
UNIT_TYPES = "service,socket,timer,path,target,mount,automount,swap"
SECRET = re.compile(r"^(password|pass|passwd|secret|key)=", re.I)


class CollectError(Exception):
    pass


def run(argv: list[str], timeout: int = 60, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "SYSTEMD_COLORS": "0"}
    try:
        done = subprocess.run(
            argv, capture_output=True, text=True, errors="replace", timeout=timeout, env=env, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CollectError(f"{argv[0]}: {exc}") from exc
    if check and done.returncode != 0:
        raise CollectError(f"{argv[0]} exited {done.returncode}: {done.stderr.strip()[:200]}")
    return done


def parse_show(text: str) -> list[Unit]:
    units = []
    for block in text.split("\n\n"):
        props: dict[str, list[str]] = {}
        for line in block.splitlines():
            key, sep, value = line.partition("=")
            if sep:
                props.setdefault(key, []).append(value)
        if "Id" not in props:
            continue

        def one(key: str, found: dict[str, list[str]] = props) -> str:
            return found.get(key, [""])[0]

        def many(*keys: str, found: dict[str, list[str]] = props) -> list[str]:
            return [word for key in keys for value in found.get(key, []) for word in value.split()]

        units.append(
            Unit(
                name=one("Id"),
                names=many("Names"),
                load_state=one("LoadState"),
                active_state=one("ActiveState"),
                sub_state=one("SubState"),
                file_state=one("UnitFileState"),
                fragment=one("FragmentPath"),
                dropins=many("DropInPaths"),
                pulls=many("Wants", "Requires", "BindsTo", "Upholds"),
                triggers=many("Triggers"),
                wanted_by=many("WantedBy"),
                listen=props.get("Listen", []),
                where=one("Where"),
                need_reload=one("NeedDaemonReload") == "yes",
                transient=one("Transient") == "yes",
            )
        )
    return units


def show(names: list[str]) -> list[Unit]:
    units: list[Unit] = []
    for start in range(0, len(names), 100):
        out = run(
            [
                "systemctl",
                "show",
                f"--property={','.join(PROPERTIES.split())}",
                "--",
                *names[start : start + 100],
            ]
        ).stdout
        units += parse_show(out)
    return units


def collect_units(snap: Snapshot) -> None:
    snap.default_target = run(["systemctl", "get-default"]).stdout.strip()
    names: set[str] = {snap.default_target}
    for argv in (
        ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--full", f"--type={UNIT_TYPES}"],
        ["systemctl", "list-unit-files", "--plain", "--no-legend", "--full", f"--type={UNIT_TYPES}"],
    ):
        for line in run(argv).stdout.splitlines():
            fields = line.split()
            if fields and "@." not in fields[0]:  # templates cannot be shown
                names.add(fields[0])
    cmdline = Path("/proc/cmdline").read_text(encoding="utf-8", errors="replace")
    for word in cmdline.split():
        if word.startswith("systemd.unit="):
            snap.cmdline_target = word.split("=", 1)[1]
    asked: set[str] = set()
    # Follow dependencies until no unknown unit is referenced.
    while names - asked:
        batch = sorted(names - asked)
        asked |= set(batch)
        for unit in show(batch):
            asked.add(unit.name)
            snap.units[unit.name] = unit
            names |= {n for n in unit.pulls + unit.triggers if "." in n}
    snap.runtime_edges = runtime_edges()


def runtime_edges(root: str = "") -> list[list[str]]:
    """Dependencies that exist only under /run/systemd/system and vanish at reboot."""

    def edges(base: str) -> set[tuple[str, str]]:
        found = set()
        for pattern in ("*.wants/*", "*.requires/*", "*.upholds/*"):
            for link in Path(root + base).glob(pattern):
                found.add((link.parent.name.rsplit(".", 1)[0], link.name))
        return found

    persistent: set[tuple[str, str]] = set()
    for base in (
        "/etc/systemd/system",
        "/usr/lib/systemd/system",
        "/lib/systemd/system",
        "/usr/local/lib/systemd/system",
    ):
        persistent |= edges(base)
    return sorted([a, b] for a, b in edges("/run/systemd/system") - persistent)


def verify_units(snap: Snapshot) -> None:
    """Verify only locally written units; vendor units are noisy and rarely broken."""
    for unit in snap.units.values():
        if not unit.fragment.startswith(("/etc/systemd/system/", "/usr/local/lib/systemd/")):
            continue
        done = run(["systemd-analyze", "verify", "--man=no", "--", unit.fragment], check=False)
        base = unit.fragment.rsplit("/", 1)[1]
        lines = [ln for ln in done.stderr.splitlines() if base in ln]
        if lines:
            unit.verify_error = lines[0][:300]


def collect_bus(snap: Snapshot) -> None:
    for base in (
        "/usr/share/dbus-1/system-services",
        "/usr/local/share/dbus-1/system-services",
        "/etc/dbus-1/system-services",
    ):
        for path in Path(base).glob("*.service"):
            for line in path.read_text(errors="replace").splitlines():
                if line.startswith("SystemdService="):
                    snap.bus_services.append(line.split("=", 1)[1].strip())


def unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def redact(option: str) -> str:
    return option.split("=", 1)[0] + "=<redacted>" if SECRET.match(option) else option


def parse_fstab(text: str) -> list[FstabEntry]:
    entries = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) < 4 or len(fields) > 6 or any(not f.isdigit() for f in fields[4:]):
            entries.append(
                FstabEntry(
                    number,
                    unescape(fields[0]),
                    unescape(fields[1]) if len(fields) > 1 else "",
                    "",
                    error="expected 'spec target type options [dump pass]'",
                )
            )
            continue
        spec, target, fstype, options = (unescape(f) for f in fields[:4])
        entries.append(
            FstabEntry(
                number, spec, target.rstrip("/") or "/", fstype, [redact(o) for o in options.split(",")]
            )
        )
    return entries


def resolve_spec(spec: str) -> str:
    for prefix, folder in (
        ("UUID=", "by-uuid"),
        ("LABEL=", "by-label"),
        ("PARTUUID=", "by-partuuid"),
        ("PARTLABEL=", "by-partlabel"),
    ):
        if spec.startswith(prefix):
            return f"/dev/disk/{folder}/{spec[len(prefix) :].strip(chr(34))}"
    return spec if spec.startswith("/") else ""


def collect_fstab(snap: Snapshot) -> None:
    path = Path("/etc/fstab")
    if not path.exists():
        return
    snap.fstab = parse_fstab(path.read_text(errors="replace"))
    for entry in snap.fstab:
        entry.device = resolve_spec(entry.spec)
        if not entry.device:
            continue
        try:
            os.stat(entry.device)
            entry.device_exists = True
        except FileNotFoundError:
            entry.device_exists = False
            continue
        except OSError:
            continue  # unreadable: stays None
        real = os.path.realpath(entry.device)
        if real.startswith("/dev/"):
            entry.device = real  # so that by-uuid links compare equal to mount sources
            done = run(["lsblk", "-ndo", "FSTYPE", "--", real], check=False)
            entry.device_fstype = done.stdout.strip()


def collect_mounts(snap: Snapshot) -> None:
    for line in Path("/proc/self/mountinfo").read_text(errors="replace").splitlines():
        left, _, right = line.partition(" - ")
        target, (fstype, source) = left.split()[4], right.split()[:2]
        source = unescape(source)
        if source.startswith("/dev/") and source != "/dev/root":
            source = os.path.realpath(source)
        snap.mounts.append(Mount(unescape(target), fstype, source))
    for line in Path("/proc/swaps").read_text().splitlines()[1:]:
        snap.swaps.append(Swap(os.path.realpath(unescape(line.split()[0]))))


def parse_ss(text: str) -> list[Listener]:
    found = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] not in ("tcp", "udp"):
            continue
        address, _, port = fields[4].rpartition(":")
        if not port.isdigit():
            continue
        cgroup = re.search(r"\bcgroup:(\S+)", line)
        processes = re.findall(r'\("((?:[^"\\]|\\.)*)",pid=\d+', line)
        found.append(
            Listener(
                fields[0],
                address.strip("[]"),
                int(port),
                cgroup.group(1) if cgroup else "",
                sorted(set(processes)),
            )
        )
    return found


def user_unit_of(cgroup: str) -> tuple[int, str] | None:
    match = re.search(r"/user@(\d+)\.service/(?:.*/)?([^/]+\.service)(?:/|$)", cgroup)
    return (int(match.group(1)), match.group(2)) if match else None


def collect_listeners(snap: Snapshot) -> None:
    snap.listeners = parse_ss(run(["ss", "-H", "-l", "-n", "-t", "-u", "-p", "-e"]).stdout)
    seen = set()
    for listener in snap.listeners:
        owner = user_unit_of(listener.cgroup)
        if not owner or owner in seen:
            continue
        seen.add(owner)
        item = UserUnit(owner[0], owner[1])
        snap.user_units.append(item)
        try:
            account = pwd.getpwuid(item.uid)
        except KeyError:
            continue
        item.user = account.pw_name
        item.lingering = Path("/var/lib/systemd/linger", item.user).exists()
        item.enabled = user_enabled(account.pw_dir, item.unit)


def user_enabled(home: str, unit: str) -> bool | None:
    unreadable = False
    for base in (Path(home, ".config/systemd/user"), Path("/etc/systemd/user")):
        try:
            if base.exists():
                if any(
                    (d / unit).is_symlink()
                    for d in base.iterdir()
                    if d.name.endswith((".wants", ".requires"))
                ):
                    return True
        except PermissionError:
            unreadable = True
    return None if unreadable else False


def collect() -> Snapshot:
    snap = Snapshot(host=platform.node(), is_root=os.geteuid() == 0)
    try:
        snap.systemd_version = run(["systemctl", "--version"]).stdout.split("\n", 1)[0]
    except CollectError as exc:
        snap.errors.append(["services", str(exc)])
    steps = (
        ("services", collect_units),
        ("unit verification", verify_units),
        ("dbus activation", collect_bus),
        ("fstab", collect_fstab),
        ("mounts", collect_mounts),
        ("ports", collect_listeners),
    )
    for section, step in steps:
        try:
            step(snap)
        except (CollectError, OSError, ValueError, IndexError) as exc:
            snap.errors.append([section, str(exc)])
    return snap
