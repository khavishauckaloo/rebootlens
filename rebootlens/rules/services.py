"""Will each running service, socket, timer and path come back? Pure functions."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model import Finding, Snapshot, Unit, Verdict

KINDS = (".service", ".socket", ".timer", ".path")
RUNNING = ("active", "reloading", "activating")
# Created per login or per device; they are not something an admin configures.
IGNORED_PREFIXES = (
    "user@",
    "user-runtime-dir@",
    "systemd-fsck@",
    "systemd-backlight@",
    "systemd-cryptsetup@",
    "lvm2-pvscan@",
)


@dataclass
class Plan:
    """What the next boot reaches: directly, or only when something triggers it."""

    boot: set[str]
    demand: dict[str, str]  # unit -> what would activate it
    aliases: dict[str, str]
    hardware: set[str] = field(default_factory=set)  # reached only if a device appears

    def name(self, unit: str) -> str:
        return self.aliases.get(unit, unit)


def lost_at_boot(unit: Unit) -> str:
    if unit.transient or unit.fragment.startswith("/run/systemd/transient/"):
        return "it is a transient unit, which exists only until shutdown"
    if unit.fragment.startswith("/run/systemd/system/"):
        return "its unit file is under /run, which is emptied at boot"
    if unit.file_state == "masked" or (unit.load_state == "masked" and unit.file_state != "masked-runtime"):
        return "it is masked, so the next boot cannot start it"
    return ""


def plan(snap: Snapshot) -> Plan:
    aliases = {alias: u.name for u in snap.units.values() for alias in u.names}
    start = snap.default_target
    runtime = {(aliases.get(a, a), aliases.get(b, b)) for a, b in snap.runtime_edges}
    boot: set[str] = set()
    demand: dict[str, str] = {}

    def walk(first: str, into: set[str]) -> None:
        todo = [first]
        while todo:
            name = todo.pop()
            name = aliases.get(name, name)
            unit = snap.units.get(name)
            if not unit or name in boot or name in into or lost_at_boot(unit):
                continue
            into.add(name)
            for child in unit.pulls:
                child = aliases.get(child, child)
                if (name, child) in runtime:
                    continue
                todo.append(child)

    walk(start, boot)
    changed = True
    while changed:
        changed = False
        for parent in [*boot, *demand]:
            unit = snap.units[parent]
            for target in unit.triggers:
                target = aliases.get(target, target)
                if target in boot or target in demand or target not in snap.units:
                    continue
                pulled: set[str] = set()
                walk(target, pulled)
                for name in pulled - set(demand):
                    demand[name] = parent
                    changed = True
    for bus_name in snap.bus_services:
        target = aliases.get(bus_name, bus_name)
        pulled = set()
        walk(target, pulled)
        for name in pulled:
            demand.setdefault(name, "D-Bus activation")
    hardware: set[str] = set()
    for name, unit in snap.units.items():
        if any(w.endswith(".device") for w in unit.wanted_by):
            walk(name, hardware)
    return Plan(boot, demand, aliases, hardware)


def predict(unit: Unit, boot: Plan) -> tuple[Verdict | None, str, str]:
    """(None, ..) means it starts at boot and needs no finding."""
    reason = lost_at_boot(unit)
    if reason:
        return Verdict.WILL_NOT_RETURN, reason, "high"
    if unit.name in boot.boot:
        return None, "", "high"
    if unit.name in boot.demand:
        return Verdict.OK, f"it starts only when {boot.demand[unit.name]} triggers it", "medium"
    if unit.name in boot.hardware:
        return (
            Verdict.UNKNOWN,
            "a device asks for it (directly or through a target), so it depends on hardware",
            "low",
        )
    return (Verdict.WILL_NOT_RETURN, "nothing reached from the boot target starts or triggers it", "medium")


def fix_for(unit: Unit) -> str:
    if unit.transient:
        return "Write a permanent unit file for it, then enable that unit."
    if unit.fragment.startswith("/run/"):
        return "Move the unit file to /etc/systemd/system and enable it."
    if unit.file_state.startswith("masked"):
        return f"sudo systemctl unmask -- {unit.name} && sudo systemctl enable -- {unit.name}"
    if unit.file_state in ("static", "indirect"):
        return (
            f"It cannot simply be enabled. Add it as a dependency: systemctl add-wants <target> {unit.name}"
        )
    return f"sudo systemctl enable -- {unit.name}"


def check(snap: Snapshot, boot: Plan) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    ignored: list[str] = []
    if snap.cmdline_target and snap.cmdline_target != snap.default_target:
        findings.append(
            Finding(
                "boot:cmdline-target",
                Verdict.UNKNOWN,
                "Kernel command line overrides the boot target",
                f"/proc/cmdline has systemd.unit={snap.cmdline_target}",
                f"Predictions assume the default target, {snap.default_target}.",
                "Check the boot loader configuration.",
                "low",
            )
        )
    for name, unit in sorted(snap.units.items()):
        if not name.endswith(KINDS):
            continue
        if name.startswith(IGNORED_PREFIXES):
            ignored.append(f"unit {name} (per login or per device)")
            continue
        state = f"ActiveState={unit.active_state}, UnitFileState={unit.file_state or '-'}"
        if unit.active_state in RUNNING:
            verdict, why, confidence = predict(unit, boot)
            if verdict:
                findings.append(
                    Finding(
                        f"service:{name}:not-at-boot",
                        verdict,
                        f"{name} is running and "
                        + (
                            "will not start by itself at boot"
                            if verdict is Verdict.OK
                            else "may not return"
                            if verdict is Verdict.UNKNOWN
                            else "will not return"
                        ),
                        f"systemctl show: {state}, FragmentPath={unit.fragment or '-'}",
                        why,
                        ""
                        if verdict is Verdict.OK
                        else "Check after a reboot; hardware events start it."
                        if verdict is Verdict.UNKNOWN
                        else fix_for(unit),
                        confidence,
                    )
                )
        elif unit.active_state == "failed" and (unit.file_state == "enabled" or name in boot.boot):
            findings.append(
                Finding(
                    f"service:{name}:failed",
                    Verdict.BOOT_RISK,
                    f"{name} is meant to run but has failed",
                    f"systemctl show: {state}",
                    "It may fail again at the next boot.",
                    f"journalctl -u {name} -b",
                    "medium",
                )
            )
        if unit.need_reload:
            findings.append(
                Finding(
                    f"service:{name}:reload",
                    Verdict.UNKNOWN,
                    f"{name} changed on disk but was not reloaded",
                    "systemctl show: NeedDaemonReload=yes",
                    "The next boot reads the new files, which this report has not evaluated.",
                    "sudo systemctl daemon-reload, then run rebootlens again",
                    "high",
                )
            )
        if unit.verify_error and (unit.active_state in RUNNING or name in boot.boot):
            findings.append(
                Finding(
                    f"service:{name}:verify",
                    Verdict.BOOT_RISK,
                    f"{name} fails unit verification",
                    f"systemd-analyze verify: {unit.verify_error}",
                    "A broken unit file can stop the service from starting.",
                    f"systemd-analyze verify {unit.fragment}",
                    "medium",
                )
            )
        if any(d.startswith("/run/systemd/system/") for d in unit.dropins):
            findings.append(
                Finding(
                    f"service:{name}:runtime-dropin",
                    Verdict.UNKNOWN,
                    f"{name} has temporary settings that vanish at reboot",
                    "DropInPaths includes a file under /run/systemd/system",
                    "Its behaviour after boot may differ.",
                    "systemctl cat -- " + name,
                    "medium",
                )
            )
    return findings, ignored
