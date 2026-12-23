from rebootlens import engine
from rebootlens.model import FstabEntry, Listener, Mount, Snapshot, Swap, Unit, UserUnit, Verdict


def snap(*units: Unit, **extra: object) -> Snapshot:
    base = [
        Unit("default.target", pulls=["multi-user.target"], active_state="active"),
        Unit("multi-user.target", active_state="active"),
    ]
    table = {u.name: u for u in base}
    table.update({u.name: u for u in units})
    return Snapshot(default_target="default.target", units=table, **extra)  # type: ignore[arg-type]


def wanted(s: Snapshot, *names: str) -> Snapshot:
    s.units["multi-user.target"].pulls += names
    return s


def running(name: str, **extra: object) -> Unit:
    return Unit(name, active_state="active", **extra)  # type: ignore[arg-type]


def verdicts(s: Snapshot) -> dict[str, Verdict]:
    return {f.id: f.verdict for f in engine.analyse(s).findings}


ID = "service:app.service:not-at-boot"


def test_reached_unit_is_quiet() -> None:
    assert verdicts(wanted(snap(running("app.service")), "app.service")) == {}


def test_unreached_unit_will_not_return() -> None:
    assert verdicts(snap(running("app.service")))[ID] is Verdict.WILL_NOT_RETURN


def test_dependency_of_reached_unit_is_quiet() -> None:
    s = snap(running("main.service", pulls=["app.service"]), running("app.service"))
    assert verdicts(wanted(s, "main.service")) == {}


def test_socket_activation_is_on_demand() -> None:
    s = snap(running("app.socket", triggers=["app.service"]), running("app.service"))
    assert verdicts(wanted(s, "app.socket")) == {ID: Verdict.OK}


def test_dbus_activation_through_alias() -> None:
    s = snap(
        running("app.service", names=["app.service", "dbus-org.example.service"]),
        bus_services=["dbus-org.example.service"],
    )
    assert verdicts(s)[ID] is Verdict.OK


def test_transient_and_masked_beat_reachability() -> None:
    for change in (
        {"transient": True},
        {"file_state": "masked"},
        {"fragment": "/run/systemd/system/app.service"},
    ):
        s = wanted(snap(running("app.service", **change)), "app.service")
        assert verdicts(s)[ID] is Verdict.WILL_NOT_RETURN


def test_runtime_only_edge_is_ignored() -> None:
    s = wanted(snap(running("app.service")), "app.service")
    s.runtime_edges = [["multi-user.target", "app.service"]]
    assert verdicts(s)[ID] is Verdict.WILL_NOT_RETURN


def test_failed_enabled_and_unreloaded() -> None:
    s = snap(Unit("app.service", active_state="failed", file_state="enabled", need_reload=True))
    assert verdicts(s) == {
        "service:app.service:failed": Verdict.BOOT_RISK,
        "service:app.service:reload": Verdict.UNKNOWN,
    }


def test_fstab_problems() -> None:
    entries = [
        FstabEntry(
            1, "UUID=x", "/srv/a", "ext4", ["defaults"], device="/dev/disk/by-uuid/x", device_exists=False
        ),
        FstabEntry(
            2, "UUID=y", "/srv/b", "ext4", ["nofail"], device="/dev/disk/by-uuid/y", device_exists=False
        ),
        FstabEntry(3, "junk", "", "", error="bad"),
    ]
    assert verdicts(snap(fstab=entries)) == {
        "fstab:/srv/a:missing": Verdict.BOOT_RISK,
        "fstab:/srv/b:missing": Verdict.OK,
        "fstab:line3:bad-entry": Verdict.BOOT_RISK,
    }


def test_manual_mount_and_swap() -> None:
    s = snap(
        mounts=[Mount("/srv/x", "tmpfs", "none"), Mount("/run/y", "tmpfs", "none")], swaps=[Swap("/swapfile")]
    )
    assert set(verdicts(s)) == {"mount:/srv/x:not-at-boot", "swap:/swapfile:not-at-boot"}


def test_session_and_user_listeners() -> None:
    s = snap(
        listeners=[
            Listener("tcp", "0.0.0.0", 1, "/user.slice/user-0.slice/session-3.scope"),
            Listener("tcp", "0.0.0.0", 2, "/user.slice/user-9.slice/user@9.service/app.slice/w.service"),
        ],
        user_units=[UserUnit(9, "w.service", "dev", lingering=False, enabled=True)],
    )
    assert verdicts(s) == {"port:tcp:1": Verdict.WILL_NOT_RETURN, "port:tcp:2": Verdict.WILL_NOT_RETURN}


def test_listener_is_linked_to_its_unit() -> None:
    s = snap(running("app.service"), listeners=[Listener("tcp", "*", 8080, "/system.slice/app.service")])
    finding = next(f for f in engine.analyse(s).findings if f.id == "port:tcp:8080")
    assert "app.service" in finding.why


# The next tests use cgroup paths from a real Ubuntu desktop run.
USER = "/user.slice/user-1000.slice/user@1000.service"


def test_desktop_app_scope_is_not_blamed_on_the_user_manager() -> None:
    s = snap(listeners=[Listener("tcp", "127.0.0.1", 6463, f"{USER}/app.slice/app-discord-1.scope")])
    (finding,) = engine.analyse(s).findings
    assert "application" in finding.why and "user@" not in finding.why


def test_desktop_session_service_returns_at_login() -> None:
    s = snap(
        listeners=[Listener("udp", "*", 3702, f"{USER}/session.slice/gvfs-daemon.service")],
        user_units=[UserUnit(1000, "gvfs-daemon.service", "k", lingering=False, enabled=False)],
    )
    (finding,) = engine.analyse(s).findings
    assert finding.verdict is Verdict.OK and "linger" not in finding.fix


def test_unit_behind_device_wanted_target_is_unknown() -> None:
    s = snap(
        Unit("sound.target", active_state="active", wanted_by=["card.device"], pulls=["app.service"]),
        running("app.service"),
    )
    assert verdicts(s)[ID] is Verdict.UNKNOWN


def app_port(scope: str, process: str, port: int = 1) -> Listener:
    return Listener("tcp", "0.0.0.0", port, f"{USER}/app.slice/{scope}", [process])


def test_desktop_app_ports_are_a_note_not_a_problem() -> None:
    s = snap(
        listeners=[
            app_port("app-discord-1.scope", "Discord"),
            app_port(r"app-gnome-google\x2dchrome-4.scope", "chrome", 2),
        ]
    )
    report = engine.analyse(s)
    assert report.findings == [] and report.exit_code == 0 and len(report.desktop_apps) == 2


def test_servers_are_never_grouped_as_desktop_apps() -> None:
    s = snap(
        listeners=[
            app_port("app-gnome-org.gnome.Terminal-1.scope", "myserver", 1),
            app_port("app-gnome-code-2.scope", "esbuild", 2),
            app_port("app-thing-3.scope", "python3.12", 3),
            app_port("run-r1.scope", "myserver", 4),
            app_port("vte-spawn-5.scope", "myserver", 5),
        ]
    )
    report = engine.analyse(s)
    assert len(report.findings) == 5 and report.desktop_apps == []
