"""Compare what is mounted and swapped now with what the next boot will set up."""

from __future__ import annotations

import os

from ..model import Finding, FstabEntry, Snapshot, Verdict
from .services import Plan, lost_at_boot

PSEUDO = {
    "proc",
    "sysfs",
    "devtmpfs",
    "devpts",
    "cgroup",
    "cgroup2",
    "securityfs",
    "debugfs",
    "tracefs",
    "pstore",
    "bpf",
    "configfs",
    "fusectl",
    "mqueue",
    "hugetlbfs",
    "autofs",
    "binfmt_misc",
    "efivarfs",
    "rpc_pipefs",
    "nsfs",
    "ramfs",
    "squashfs",
}
TEMPORARY = (
    "/proc/",
    "/sys/",
    "/dev/",
    "/run/",
    "/snap/",
    "/media/",
    "/var/lib/docker/",
    "/var/lib/containers/",
    "/var/lib/kubelet/",
)
ESSENTIAL = ("/", "/usr", "/var", "/boot", "/boot/efi")
NETWORK = {"nfs", "nfs4", "cifs", "smb3", "sshfs", "fuse.sshfs", "glusterfs", "ceph"}
UNSTABLE = ("/dev/sd", "/dev/vd", "/dev/nvme", "/dev/xvd", "/dev/hd", "/dev/mmcblk")


def ignored_mount(target: str, fstype: str) -> str:
    if fstype in PSEUDO:
        return "pseudo or read-only image filesystem"
    if target.startswith(TEMPORARY) or target in ("/dev", "/run", "/proc", "/sys"):
        return "runtime, container, snap or removable media path"
    return ""


def auto(entry: FstabEntry) -> bool:
    return "noauto" not in entry.options or "x-systemd.automount" in entry.options


def check(snap: Snapshot, boot: Plan) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    ignored: list[str] = []
    fstab = {e.target: e for e in snap.fstab if not e.error and e.fstype != "swap"}
    unit_mounts = {
        u.where
        for name, u in snap.units.items()
        if name.endswith((".mount", ".automount"))
        and u.where
        and not lost_at_boot(u)
        and (boot.name(name) in boot.boot or name in boot.demand)
        # mount units generated from fstab are judged from fstab itself
        and not u.fragment.startswith("/run/systemd/generator")
    }

    # Later mounts hide earlier ones at the same path.
    for target, mount in sorted({m.target: m for m in snap.mounts}.items()):
        reason = ignored_mount(target, mount.fstype)
        if reason:
            ignored.append(f"mount {target} ({reason})")
            continue
        if target == "/" or target in unit_mounts:
            continue
        entry = fstab.get(target)
        evidence = f"/proc/self/mountinfo: {mount.source} on {target} type {mount.fstype}"
        if entry is None or not auto(entry):
            why = (
                "No fstab entry or enabled mount unit covers it."
                if entry is None
                else "Its fstab entry has noauto."
            )
            findings.append(
                Finding(
                    f"mount:{target}:not-at-boot",
                    Verdict.WILL_NOT_RETURN,
                    f"The mount on {target} will not return",
                    evidence,
                    why,
                    "Add an fstab entry (use UUID=, and nofail if it is not essential).",
                    "medium",
                )
            )
        elif (
            entry.device
            and entry.device_exists
            and mount.source.startswith("/dev/")
            and mount.source != "/dev/root"
            and "bind" not in entry.options
            and os.path.basename(mount.source) != os.path.basename(entry.device)
            and mount.fstype == entry.fstype
            and entry.spec.startswith("/dev/")
        ):
            findings.append(
                Finding(
                    f"mount:{target}:different-source",
                    Verdict.UNKNOWN,
                    f"A different device may be mounted on {target} after boot",
                    f"{evidence}; fstab line {entry.line} says {entry.spec}",
                    "What is mounted now does not match fstab.",
                    "Compare them with lsblk -f.",
                    "low",
                )
            )

    for e in snap.fstab:
        where = f"/etc/fstab line {e.line}: {e.spec} {e.target} {e.fstype} {','.join(e.options)}"
        ident = f"fstab:{e.target or e.line}"
        if e.error:
            findings.append(
                Finding(
                    f"fstab:line{e.line}:bad-entry",
                    Verdict.BOOT_RISK,
                    f"fstab line {e.line} is malformed",
                    where.strip(),
                    e.error,
                    "Correct the line, then run: findmnt --verify",
                    "high",
                )
            )
            continue
        if not auto(e):
            continue
        nofail = "nofail" in e.options
        if e.device_exists is False:
            findings.append(
                Finding(
                    f"{ident}:missing",
                    Verdict.OK if nofail else Verdict.BOOT_RISK,
                    f"The source for {e.target} does not exist" + (" (nofail set)" if nofail else ""),
                    f"{where}; {e.device} not found",
                    "Boot continues without it." if nofail else "Boot can wait, then drop to emergency mode.",
                    "" if nofail else "Fix the source, or add nofail.",
                    "high",
                )
            )
            continue
        if e.device and e.device_exists is None:
            findings.append(
                Finding(
                    f"{ident}:unreadable",
                    Verdict.UNKNOWN,
                    f"Cannot check the source for {e.target}",
                    where,
                    "Permission or I/O error while reading it.",
                    "Run with sudo.",
                    "low",
                )
            )
        compatible = (
            e.fstype in ("auto", "none")
            or "," in e.fstype
            or "bind" in e.options
            or (e.fstype.startswith("ext") and e.device_fstype.startswith("ext"))
        )
        if e.device_fstype and not compatible and e.device_fstype != e.fstype:
            findings.append(
                Finding(
                    f"{ident}:wrong-type",
                    Verdict.OK if nofail else Verdict.BOOT_RISK,
                    f"fstab type for {e.target} does not match the device",
                    f"{where}; lsblk says {e.device_fstype}",
                    "The mount is likely to fail.",
                    f"Change the type to {e.device_fstype}.",
                    "medium",
                )
            )
        if e.spec.startswith(UNSTABLE):
            findings.append(
                Finding(
                    f"{ident}:unstable-name",
                    Verdict.BOOT_RISK,
                    f"{e.target} uses an unstable device name",
                    where,
                    "Kernel device names can change when disks are added or reordered.",
                    "Use UUID= (see lsblk -f).",
                    "low",
                )
            )
        local_disk = e.device.startswith("/dev/") and e.fstype != "swap"
        if not nofail and e.target not in ESSENTIAL and (local_disk or e.fstype in NETWORK):
            findings.append(
                Finding(
                    f"{ident}:no-nofail",
                    Verdict.BOOT_RISK,
                    f"{e.target} has no nofail option",
                    where,
                    "If this disk or server is unavailable, boot may stop.",
                    "Add nofail if the system can start without it.",
                    "medium",
                )
            )

    swap_specs = {
        os.path.realpath(e.device) for e in snap.fstab if e.fstype == "swap" and e.device and auto(e)
    }
    swap_units = {
        u.where or n
        for n, u in snap.units.items()
        if n.endswith(".swap")
        and not lost_at_boot(u)
        and boot.name(n) in boot.boot
        and not u.fragment.startswith("/run/systemd/generator")
    }
    for swap in snap.swaps:
        stem = swap.source.strip("/").replace("-", "\\x2d").replace("/", "-") + ".swap"
        if swap.source not in swap_specs and stem not in swap_units:
            findings.append(
                Finding(
                    f"swap:{swap.source}:not-at-boot",
                    Verdict.WILL_NOT_RETURN,
                    f"Swap on {swap.source} will not return",
                    f"/proc/swaps lists {swap.source}",
                    "No fstab entry or enabled swap unit covers it.",
                    "Add a swap line to /etc/fstab.",
                    "medium",
                )
            )
    return findings, ignored
