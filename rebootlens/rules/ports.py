"""Link each listening port to a unit, and say whether it comes back."""

from __future__ import annotations

import re

from ..collect import user_unit_of
from ..model import Finding, Listener, Snapshot, Verdict
from .services import Plan, predict


def system_unit_of(cgroup: str) -> str:
    """First service or socket in the path; deeper parts belong to that unit."""
    for part in cgroup.split("/"):
        if part.endswith((".service", ".socket", ".scope")):
            return part
    return ""


def socket_for(snap: Snapshot, listener: Listener) -> str:
    kind = "Stream" if listener.proto == "tcp" else "Datagram"
    pattern = re.compile(rf"(?:^|[:\]]){listener.port} \({kind}\)$")
    bare = f"{listener.port} ({kind})"
    for name, unit in snap.units.items():
        if name.endswith(".socket") and unit.active_state == "active":
            if any(value == bare or pattern.search(value) for value in unit.listen):
                return name
    return ""


# Scopes and processes that may be hosting a server you started yourself. Never grouped away.
SHELL_HOSTS = (
    "terminal",
    "console",
    "konsole",
    "kitty",
    "alacritty",
    "wezterm",
    "ghostty",
    "ptyxis",
    "tilix",
    "xterm",
    ".foot",
    "terminator",
    "-code-",
    "codium",
    "jetbrains",
    "idea",
    "pycharm",
)
RUNTIMES = (
    "python",
    "node",
    "ruby",
    "java",
    "php",
    "perl",
    "deno",
    "bun",
    "nc",
    "ncat",
    "socat",
    "bash",
    "sh",
    "docker",
    "podman",
    "nginx",
    "apache2",
    "caddy",
)


def desktop_app(listener: Listener) -> str:
    """Name of the desktop application holding this port, or "" if that is not clearly what it is."""
    match = re.search(r"/user@\d+\.service/app\.slice/(?:.*/)?(app-[^/]+\.scope)$", listener.cgroup)
    if not match or not listener.processes:
        return ""
    if any(word in match.group(1).lower() for word in SHELL_HOSTS):
        return ""
    if any(name.lower().rstrip("0123456789.") in RUNTIMES for name in listener.processes):
        return ""
    return ", ".join(listener.processes)


def desktop_apps(snap: Snapshot) -> list[str]:
    return sorted(
        {f"{item.proto}/{item.port} {desktop_app(item)}" for item in snap.listeners if desktop_app(item)}
    )


def check(snap: Snapshot, boot: Plan) -> tuple[list[Finding], list[str]]:
    results: dict[str, Finding] = {}
    ignored: list[str] = []
    user_units = {(u.uid, u.unit): u for u in snap.user_units}
    for item in snap.listeners:
        if item.address.startswith("127.0.0.5") or item.address == "::1" and item.proto == "udp":
            ignored.append(f"port {item.proto}/{item.port} (local resolver or loopback UDP)")
            continue
        if desktop_app(item):
            continue  # reported once, as a note
        ident = f"port:{item.proto}:{item.port}"
        label = f"{item.proto} port {item.port}"
        who = ", ".join(item.processes) or "process not visible without sudo"
        evidence = f"ss: {item.address}:{item.port}, {who}, cgroup {item.cgroup or 'not shown'}"

        def add(
            verdict: Verdict,
            why: str,
            fix: str,
            confidence: str,
            ident: str = ident,
            label: str = label,
            evidence: str = evidence,
        ) -> None:
            verb = {
                Verdict.WILL_NOT_RETURN: "will disappear",
                Verdict.UNKNOWN: "may disappear",
                Verdict.OK: "returns on demand",
            }[verdict]
            results.setdefault(
                ident, Finding(ident, verdict, f"{label} {verb}", evidence, why, fix, confidence)
            )

        owner = user_unit_of(item.cgroup)
        if owner:
            info = user_units.get(owner)
            unit = f"user service {owner[1]} (uid {owner[0]})"
            if "/session.slice/" in item.cgroup:
                add(
                    Verdict.OK,
                    f"{unit} is part of the desktop session and returns when you log in.",
                    "",
                    "medium",
                )
            elif info is None or info.lingering is None or info.enabled is None:
                add(Verdict.UNKNOWN, f"Cannot read the settings of {unit}.", "Run with sudo.", "low")
            elif not info.lingering:
                add(
                    Verdict.WILL_NOT_RETURN,
                    f"{unit} has no lingering, so it cannot start before that user logs in.",
                    f"Only if it must run without a login: sudo loginctl enable-linger {info.user}",
                    "medium",
                )
            elif not info.enabled:
                add(
                    Verdict.WILL_NOT_RETURN,
                    f"{unit} is not enabled.",
                    f"As {info.user}: systemctl --user enable {owner[1]}",
                    "medium",
                )
            continue
        if re.search(r"/user@\d+\.service/", item.cgroup):
            add(
                Verdict.WILL_NOT_RETURN,
                "An application in a user session holds it. It is gone until the application is "
                "started again (desktop autostart is not checked).",
                "Nothing to fix for a desktop app. For a server, run it as an enabled service.",
                "medium",
            )
            continue
        name = system_unit_of(item.cgroup)
        if name.endswith(".scope") and name.startswith("session-"):
            add(
                Verdict.WILL_NOT_RETURN,
                "It was started from a login session, not by a unit.",
                "Run it from a systemd service and enable that service.",
                "high",
            )
            continue
        if name == "init.scope" or not name:
            name = socket_for(snap, item)
        if not name:
            if item.cgroup in ("", "/") and item.proto == "udp":
                ignored.append(f"port udp/{item.port} (kernel socket)")
            else:
                add(
                    Verdict.UNKNOWN,
                    "No systemd unit could be linked to this listener.",
                    "Run with sudo, or check what started it.",
                    "low",
                )
            continue
        unit_info = snap.units.get(boot.name(name))
        if unit_info is None:
            add(
                Verdict.UNKNOWN,
                f"{name} is not a system unit this tool can evaluate (a container or scope).",
                "Check how it is started.",
                "low",
            )
            continue
        verdict, why, confidence = predict(unit_info, boot)
        if verdict is Verdict.OK or verdict is None:
            continue
        # A socket unit that starts at boot keeps the port, whatever holds it now.
        holder = socket_for(snap, item)
        if holder and boot.name(holder) in boot.boot:
            continue
        add(verdict, f"{name}: {why}.", f"See the finding for {name}.", confidence)
    return list(results.values()), ignored
