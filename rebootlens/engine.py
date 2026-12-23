"""Run every rule over a snapshot and build the report."""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Finding, Snapshot, Verdict
from .rules import mounts, ports, services

CHECKED = {
    "services": "services, sockets, timers and paths",
    "mounts": "mounts, swap and /etc/fstab",
    "ports": "listening TCP and UDP ports",
}
NOT_CHECKED = [
    "firewall rules",
    "sysctl values",
    "container restart policies",
    "network configuration",
    "bootloader",
    "initramfs",
    "user services that do not listen on a port",
    "unit Condition*= results at next boot",
    "enabled units that are not running now",
    "whether a service will start successfully",
]
ORDER = list(Verdict)


@dataclass
class Report:
    host: str
    findings: list[Finding]
    ignored_temporary: list[str]
    accepted: list[tuple[Finding, str]]
    errors: list[list[str]]
    is_root: bool
    checked: list[str]
    desktop_apps: list[str] = field(default_factory=list)  # a note, not a problem

    @property
    def exit_code(self) -> int:
        if self.errors:
            return 2
        return 1 if any(f.verdict is not Verdict.OK for f in self.findings) else 0


def analyse(snap: Snapshot, ignore: list[tuple[str, str]] | None = None) -> Report:
    errors = [list(e) for e in snap.errors]
    failed = {section for section, _ in errors}
    findings: list[Finding] = []
    skipped: list[str] = []
    checked: list[str] = []
    if "services" not in failed and snap.default_target in snap.units:
        boot = services.plan(snap)
        for section, rule in (("services", services.check), ("mounts", mounts.check), ("ports", ports.check)):
            if section != "services" and (section in failed or section == "mounts" and "fstab" in failed):
                continue
            found, ignored = rule(snap, boot)
            findings += found
            skipped += ignored
            checked.append(CHECKED[section])
    elif "services" not in failed:
        errors.append(["services", f"boot target {snap.default_target!r} was not collected"])

    accepted: list[tuple[Finding, str]] = []
    remaining = []
    for finding in findings:
        reason = next((why for pattern, why in ignore or [] if matches(pattern, finding.id)), None)
        if reason is None:
            remaining.append(finding)
        else:
            accepted.append((finding, reason))
    remaining.sort(key=lambda f: (ORDER.index(f.verdict), f.id))
    apps = ports.desktop_apps(snap) if CHECKED["ports"] in checked else []
    return Report(snap.host, remaining, sorted(skipped), accepted, errors, snap.is_root, checked, apps)


def matches(pattern: str, ident: str) -> bool:
    """Exact match, or a prefix when the pattern ends with *."""
    return ident.startswith(pattern[:-1]) if pattern.endswith("*") else ident == pattern


def parse_ignore(text: str) -> list[tuple[str, str]]:
    rules = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ident, _, reason = line.partition(" ")
        if not reason.strip():
            raise ValueError(f"ignore file line {number}: a reason is required after the finding id")
        rules.append((ident, reason.strip()))
    return rules
