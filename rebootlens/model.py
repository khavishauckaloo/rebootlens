"""Data passed between the three layers. Collectors fill it, rules only read it."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

SNAPSHOT_VERSION = 1


class Verdict(str, Enum):
    WILL_NOT_RETURN = "WILL NOT RETURN"
    BOOT_RISK = "BOOT RISK"
    UNKNOWN = "UNKNOWN"
    OK = "OK"


@dataclass(frozen=True)
class Finding:
    id: str
    verdict: Verdict
    what: str
    evidence: str
    why: str
    fix: str = ""
    confidence: str = "high"


@dataclass
class Unit:
    name: str
    names: list[str] = field(default_factory=list)
    load_state: str = "loaded"
    active_state: str = "inactive"
    sub_state: str = ""
    file_state: str = ""
    fragment: str = ""
    dropins: list[str] = field(default_factory=list)
    pulls: list[str] = field(default_factory=list)  # Wants, Requires, BindsTo, Upholds
    triggers: list[str] = field(default_factory=list)
    wanted_by: list[str] = field(default_factory=list)
    listen: list[str] = field(default_factory=list)
    where: str = ""
    need_reload: bool = False
    transient: bool = False
    verify_error: str = ""


@dataclass
class FstabEntry:
    line: int
    spec: str
    target: str
    fstype: str
    options: list[str] = field(default_factory=list)
    error: str = ""
    device: str = ""  # resolved device path, "" when not a block device spec
    device_exists: bool | None = None
    device_fstype: str = ""


@dataclass
class Mount:
    target: str
    fstype: str
    source: str


@dataclass
class Swap:
    source: str


@dataclass
class Listener:
    proto: str
    address: str
    port: int
    cgroup: str = ""
    processes: list[str] = field(default_factory=list)


@dataclass
class UserUnit:
    uid: int
    unit: str
    user: str = ""
    lingering: bool | None = None
    enabled: bool | None = None


@dataclass
class Snapshot:
    host: str = ""
    systemd_version: str = ""
    is_root: bool = False
    default_target: str = ""
    cmdline_target: str = ""
    units: dict[str, Unit] = field(default_factory=dict)
    runtime_edges: list[list[str]] = field(default_factory=list)  # [from, to], lost at boot
    bus_services: list[str] = field(default_factory=list)
    fstab: list[FstabEntry] = field(default_factory=list)
    mounts: list[Mount] = field(default_factory=list)
    swaps: list[Swap] = field(default_factory=list)
    listeners: list[Listener] = field(default_factory=list)
    user_units: list[UserUnit] = field(default_factory=list)
    errors: list[list[str]] = field(default_factory=list)  # [section, message]
    schema_version: int = SNAPSHOT_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Snapshot:
        if data.get("schema_version") != SNAPSHOT_VERSION:
            raise ValueError(f"unsupported snapshot version {data.get('schema_version')!r}")
        data = dict(data)
        data["units"] = {k: Unit(**v) for k, v in data.get("units", {}).items()}
        kinds: list[tuple[str, type]] = [
            ("fstab", FstabEntry),
            ("mounts", Mount),
            ("swaps", Swap),
            ("listeners", Listener),
            ("user_units", UserUnit),
        ]
        for key, kind in kinds:
            data[key] = [kind(**item) for item in data.get(key, [])]
        return cls(**data)
