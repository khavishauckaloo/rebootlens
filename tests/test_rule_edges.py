"""The less common branches of the rules."""

from test_rules import USER, running, snap, verdicts, wanted

from rebootlens import engine
from rebootlens.model import FstabEntry, Listener, Mount, Snapshot, Swap, Unit, UserUnit, Verdict
from rebootlens.rules import services


def entry(line: int, spec: str, target: str, fstype: str = "ext4", **extra: object) -> FstabEntry:
    extra.setdefault("options", ["defaults"])
    return FstabEntry(line, spec, target, fstype, **extra)  # type: ignore[arg-type]


def test_mounts_compared_with_fstab_and_units() -> None:
    s = snap(
        running("srv-u.mount", where="/srv/u"),
        mounts=[
            Mount("/", "ext4", "/dev/sda1"),
            Mount("/proc", "proc", "proc"),
            Mount("/srv/u", "ext4", "/dev/sdb1"),
            Mount("/srv/manual", "ext4", "/dev/sdc1"),
            Mount("/srv/other", "ext4", "/dev/sdd1"),
            Mount("/srv/same", "ext4", "/dev/sdf1"),
        ],
        fstab=[
            entry(1, "/dev/sdc1", "/srv/manual", options=["noauto"]),
            entry(2, "/dev/sde1", "/srv/other", options=["nofail"], device="/dev/sde1", device_exists=True),
            entry(3, "/dev/sdf1", "/srv/same", device="/dev/sdf1", device_exists=True),
        ],
    )
    found = verdicts(wanted(s, "srv-u.mount"))
    assert found["mount:/srv/manual:not-at-boot"] is Verdict.WILL_NOT_RETURN
    assert found["mount:/srv/other:different-source"] is Verdict.UNKNOWN
    assert not any("/srv/u:" in key for key in found)


def test_fstab_unreadable_type_name_and_nofail() -> None:
    s = snap(
        fstab=[
            entry(1, "UUID=a", "/srv/a", options=["noauto"]),
            entry(2, "UUID=b", "/srv/b", options=["nofail"], device="/dev/disk/by-uuid/b"),
            entry(
                3, "/dev/sdb1", "/srv/c", "xfs", device="/dev/sdb1", device_exists=True, device_fstype="ext4"
            ),
            entry(4, "server:/x", "/srv/n", "nfs"),
        ]
    )
    found = verdicts(s)
    assert found["fstab:/srv/b:unreadable"] is Verdict.UNKNOWN
    assert found["fstab:/srv/c:wrong-type"] is Verdict.BOOT_RISK
    assert found["fstab:/srv/c:unstable-name"] is Verdict.BOOT_RISK
    assert {"fstab:/srv/c:no-nofail", "fstab:/srv/n:no-nofail"} <= set(found)
    assert not any("/srv/a" in key for key in found)


def test_swap_covered_by_fstab_or_unit() -> None:
    s = snap(
        running("swap-b.swap"),
        swaps=[Swap("/swap/a"), Swap("/swap/b")],
        fstab=[entry(1, "/swap/a", "none", "swap", device="/swap/a", device_exists=True)],
    )
    assert verdicts(wanted(s, "swap-b.swap")) == {}


def port(number: int, cgroup: str, proto: str = "tcp", address: str = "0.0.0.0") -> Listener:
    return Listener(proto, address, number, cgroup)


def test_listener_special_cases() -> None:
    system = "/system.slice/"
    s = snap(
        running("web.service"),
        running("ondemand.service"),
        running("held.socket", listen=["[::]:5 (Stream)", "[::]:7 (Stream)"]),
        listeners=[
            port(1, "", "udp", "127.0.0.53"),
            port(2, "/", "udp"),
            port(3, ""),
            port(4, system + "docker-abc.scope"),
            port(5, "/init.scope"),
            port(6, system + "ondemand.service"),
            port(7, system + "held.service"),
        ],
    )
    s.units["held.service"] = running("held.service")
    wanted(s, "held.socket")
    s.units["ondemand.socket"] = Unit("ondemand.socket", triggers=["ondemand.service"])
    wanted(s, "ondemand.socket")
    report = engine.analyse(s)
    found = {f.id: f.verdict for f in report.findings if f.id.startswith("port")}
    assert found == {"port:tcp:3": Verdict.UNKNOWN, "port:tcp:4": Verdict.UNKNOWN}
    assert any("kernel socket" in item for item in report.ignored_temporary)
    assert any("loopback" in item for item in report.ignored_temporary)


def test_user_service_states() -> None:
    def cgroup(name: str) -> str:
        return f"{USER}/app.slice/{name}.service"

    s = snap(
        listeners=[port(1, cgroup("hidden")), port(2, cgroup("off")), port(3, cgroup("good"))],
        user_units=[
            UserUnit(1000, "off.service", "k", lingering=True, enabled=False),
            UserUnit(1000, "good.service", "k", lingering=True, enabled=True),
        ],
    )
    assert verdicts(s) == {"port:tcp:1": Verdict.UNKNOWN, "port:tcp:2": Verdict.WILL_NOT_RETURN}


def test_boot_plan_edges() -> None:
    s = snap(
        running("timer.timer", triggers=["job.service", "missing.service"]),
        Unit("job.service", pulls=["gone.service"]),
        Unit("user@1.service", active_state="active"),
    )
    s.cmdline_target = "rescue.target"
    plan = services.plan(wanted(s, "timer.timer", "nothing.service"))
    assert plan.demand == {"job.service": "timer.timer"}
    found = engine.analyse(s)
    assert [f.id for f in found.findings] == ["boot:cmdline-target"]
    assert any("user@1.service" in item for item in found.ignored_temporary)


def test_fix_advice() -> None:
    for unit, words in (
        (Unit("a", transient=True), "permanent unit file"),
        (Unit("a", fragment="/run/x"), "Move the unit file"),
        (Unit("a", file_state="masked"), "unmask"),
        (Unit("a", file_state="static"), "add-wants"),
        (Unit("a"), "systemctl enable"),
    ):
        assert words in services.fix_for(unit)


def test_verify_errors_and_runtime_dropins() -> None:
    s = snap(
        running("app.service", verify_error="bad line", dropins=["/run/systemd/system/app.service.d/x.conf"])
    )
    assert verdicts(wanted(s, "app.service")) == {
        "service:app.service:verify": Verdict.BOOT_RISK,
        "service:app.service:runtime-dropin": Verdict.UNKNOWN,
    }


def test_engine_skips_what_could_not_be_read() -> None:
    s = snap(mounts=[Mount("/srv/x", "tmpfs", "none")])
    s.errors = [["fstab", "denied"]]
    report = engine.analyse(s)
    assert report.findings == [] and "mounts, swap and /etc/fstab" not in report.checked
    missing = engine.analyse(Snapshot(default_target="gone.target"))
    assert missing.exit_code == 2 and "was not collected" in missing.errors[0][1]
    assert engine.parse_ignore("# comment\n\n") == []
