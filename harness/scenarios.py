"""Each scenario plants one change in a clean VM.

kind: "lost"     the planted item will be gone after reboot and must be flagged
      "harmless" it comes back (or returns on demand) and must not be flagged
      "risk"     the next boot goes wrong and must be flagged BOOT RISK
      "hard"     known weak spot, included so the results show it
"""

SERVE = "/usr/bin/python3 -m http.server {port} --bind 0.0.0.0"


def unit(name: str, body: str, folder: str = "/etc/systemd/system") -> str:
    return f"mkdir -p {folder}\ncat > {folder}/{name} <<'U'\n{body}\nU\n"


def service(name: str, port: int = 0, install: bool = True, extra: str = "",
            folder: str = "/etc/systemd/system", command: str = "") -> str:
    command = command or (SERVE.format(port=port) if port else "/usr/bin/sleep infinity")
    body = f"[Service]\n{extra}ExecStart={command}"
    if install:
        body += "\n[Install]\nWantedBy=multi-user.target"
    return unit(f"{name}.service", body, folder)


RELOAD = "systemctl daemon-reload\n"
NEWUSER = "useradd -m -s /bin/bash dev\n"
USERCTL = "systemctl --user -M dev@ "


def user_service(port: int) -> str:
    folder = "/home/dev/.config/systemd/user"
    body = f"[Service]\nExecStart={SERVE.format(port=port)}\n[Install]\nWantedBy=default.target"
    return unit("web.service", body, folder) + "chown -R dev:dev /home/dev/.config\n"


SCENARIOS: dict[str, dict] = {
    "clean": {"kind": "harmless", "plant": "true", "about": "Untouched system"},
    "manual-start": {
        "kind": "lost", "expect": "service:app.service:not-at-boot", "about": "Started, never enabled",
        "plant": service("app", 8080) + RELOAD + "systemctl start app"},
    "enabled": {
        "kind": "harmless", "watch": "service:app.service", "about": "Started and enabled",
        "plant": service("app", 8080) + RELOAD + "systemctl enable --now app"},
    "socket-activated": {
        "kind": "harmless", "watch": "service:echo.service", "about": "Disabled service behind an enabled socket",
        "plant": unit("echo.socket", "[Socket]\nListenStream=9000\n[Install]\nWantedBy=sockets.target")
        + service("echo", install=False) + RELOAD + "systemctl enable --now echo.socket\n"
        "systemctl start echo.service"},
    "socket-not-enabled": {
        "kind": "lost", "expect": "service:echo.socket:not-at-boot", "about": "Socket started, not enabled",
        "plant": unit("echo.socket", "[Socket]\nListenStream=9000\n[Install]\nWantedBy=sockets.target")
        + service("echo", install=False) + RELOAD + "systemctl start echo.socket"},
    "dependency-only": {
        "kind": "harmless", "watch": "service:helper.service", "about": "Static unit pulled in by Wants=",
        "plant": service("helper", install=False)
        + unit("main.service", "[Unit]\nWants=helper.service\n[Service]\nExecStart=/usr/bin/sleep infinity\n[Install]\nWantedBy=multi-user.target")
        + RELOAD + "systemctl enable --now main"},
    "static-manual": {
        "kind": "lost", "expect": "service:helper.service:not-at-boot", "about": "Static unit started by hand",
        "plant": service("helper", install=False) + RELOAD + "systemctl start helper"},
    "transient": {
        "kind": "lost", "expect": "service:tmpweb.service:not-at-boot", "about": "systemd-run unit with a port",
        "plant": f"systemd-run --unit=tmpweb {SERVE.format(port=8081)}"},
    "masked-running": {
        "kind": "lost", "expect": "service:app.service:not-at-boot", "about": "Enabled, running, then masked",
        "plant": service("app", folder="/usr/local/lib/systemd/system") + RELOAD
        + "systemctl enable --now app\nsystemctl mask app"},
    "enabled-runtime": {
        "kind": "lost", "expect": "service:app.service:not-at-boot", "about": "enable --runtime only",
        "plant": service("app") + RELOAD + "systemctl enable --runtime --now app"},
    "unit-in-run": {
        "kind": "lost", "expect": "service:app.service:not-at-boot", "about": "Unit file lives in /run",
        "plant": service("app", folder="/run/systemd/system") + RELOAD + "systemctl enable --now app"},
    "timer-not-enabled": {
        "kind": "lost", "expect": "service:job.timer:not-at-boot", "about": "Timer started only",
        "plant": service("job", install=False, command="/bin/true")
        + unit("job.timer", "[Timer]\nOnCalendar=daily\n[Install]\nWantedBy=timers.target")
        + RELOAD + "systemctl start job.timer"},
    "timer-enabled": {
        "kind": "harmless", "watch": "service:job.timer", "about": "Enabled timer",
        "plant": service("job", install=False, command="/bin/true")
        + unit("job.timer", "[Timer]\nOnCalendar=daily\n[Install]\nWantedBy=timers.target")
        + RELOAD + "systemctl enable --now job.timer"},
    "path-activated": {
        "kind": "harmless", "watch": "service:watch.service", "about": "Service behind an enabled path unit",
        "plant": service("watch", install=False)
        + unit("watch.path", "[Path]\nPathExists=/var/tmp/go\n[Install]\nWantedBy=paths.target")
        + RELOAD + "systemctl enable --now watch.path\ntouch /var/tmp/go"},
    "failed-enabled": {
        "kind": "risk", "expect": "service:app.service:failed", "about": "Enabled unit that fails",
        "plant": service("app", command="/bin/false") + RELOAD + "systemctl enable --now app || true"},
    "manual-tmpfs": {
        "kind": "lost", "expect": "mount:/srv/scratch:not-at-boot", "about": "tmpfs mounted by hand",
        "plant": "mkdir -p /srv/scratch && mount -t tmpfs none /srv/scratch"},
    "manual-disk": {
        "kind": "lost", "expect": "mount:/srv/data:not-at-boot", "about": "Disk mounted by hand",
        "plant": "mkfs.ext4 -q /dev/vdb && mkdir -p /srv/data && mount /dev/vdb /srv/data"},
    "fstab-nofail": {
        "kind": "harmless", "watch": "mount:/srv/data", "about": "UUID entry with nofail",
        "plant": "mkfs.ext4 -q /dev/vdb && mkdir -p /srv/data && echo \"UUID=$(blkid -s UUID -o value /dev/vdb) /srv/data ext4 nofail 0 2\" >> /etc/fstab && systemctl daemon-reload && mount /srv/data"},
    "missing-nofail": {
        "kind": "harmless", "watch": "fstab:/srv/gone", "about": "Missing disk with nofail",
        "plant": "echo 'UUID=00000000-0000-0000-0000-000000000000 /srv/gone ext4 nofail,x-systemd.device-timeout=10s 0 2' >> /etc/fstab && systemctl daemon-reload"},
    "missing-required": {
        "kind": "risk", "expect": "fstab:/srv/gone:missing", "about": "Missing disk without nofail",
        "plant": "echo 'UUID=00000000-0000-0000-0000-000000000000 /srv/gone ext4 x-systemd.device-timeout=10s 0 2' >> /etc/fstab && systemctl daemon-reload"},
    "mount-unit": {
        "kind": "harmless", "watch": "mount:/srv/unit", "about": "Enabled .mount unit",
        "plant": unit("srv-unit.mount", "[Mount]\nWhat=none\nWhere=/srv/unit\nType=tmpfs\n[Install]\nWantedBy=multi-user.target") + RELOAD + "systemctl enable --now srv-unit.mount"},
    "manual-swap": {
        "kind": "lost", "expect": "swap:/swapfile:not-at-boot", "about": "swapon by hand",
        "plant": "dd if=/dev/zero of=/swapfile bs=1M count=64 status=none && chmod 600 /swapfile && mkswap -q /swapfile && swapon /swapfile"},
    "fstab-swap": {
        "kind": "harmless", "watch": "swap:/swapfile", "about": "Swap file listed in fstab",
        "plant": "dd if=/dev/zero of=/swapfile bs=1M count=64 status=none && chmod 600 /swapfile && mkswap -q /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab && systemctl daemon-reload && swapon /swapfile"},
    "session-process": {
        "kind": "lost", "expect": "port:tcp:8082", "about": "nohup server from a login session",
        "plant": f"nohup {SERVE.format(port=8082)} >/dev/null 2>&1 &"},
    "user-no-linger": {
        "kind": "lost", "expect": "port:tcp:8083", "about": "User service, enabled, no lingering",
        "plant": NEWUSER
        # A login session keeps the user manager alive while the checker runs.
        + "systemd-run --unit=keepalive -p User=dev -p PAMName=login /usr/bin/sleep infinity\n"
         + user_service(8083) + "systemctl start user@$(id -u dev)\n"
        + USERCTL + "daemon-reload\n" + USERCTL + "enable --now web"},
    "user-linger-disabled": {
        "kind": "lost", "expect": "port:tcp:8084", "about": "Lingering, service not enabled",
        "plant": NEWUSER + user_service(8084) + "loginctl enable-linger dev\nsleep 3\n"
        + USERCTL + "daemon-reload\n" + USERCTL + "start web"},
    "user-linger-enabled": {
        "kind": "harmless", "watch": "port:tcp:8085", "about": "Lingering and enabled",
        "plant": NEWUSER + user_service(8085) + "loginctl enable-linger dev\nsleep 3\n"
        + USERCTL + "daemon-reload\n" + USERCTL + "enable --now web"},
    "user-scope-app": {
        "kind": "lost", "expect": "port:tcp:8086", "about": "Program in a user app scope",
        "plant": NEWUSER + "loginctl enable-linger dev\nsleep 3\n"
        + f"systemd-run --user -M dev@ --unit=launcher systemd-run --user --scope --slice=app.slice {SERVE.format(port=8086)}\nsleep 5\nss -Hltn | grep -q :8086"},
    "fstab-by-uuid-path": {
        "kind": "harmless", "watch": "mount:/srv/data", "about": "fstab uses a /dev/disk/by-uuid path",
        "plant": "mkfs.ext4 -q /dev/vdb && mkdir -p /srv/data && echo \"/dev/disk/by-uuid/$(blkid -s UUID -o value /dev/vdb) /srv/data ext4 nofail 0 2\" >> /etc/fstab && systemctl daemon-reload && mount /srv/data"},
    "device-target": {
        "kind": "hardware", "expect": "service:card.service:not-at-boot", "about": "Service behind a device-wanted target",
        "plant": unit("card.target", "[Unit]\nWants=card.service")
        + service("card", install=False)
        + unit("99-card.rules", 'SUBSYSTEM=="net", KERNEL=="en*", TAG+="systemd", ENV{SYSTEMD_WANTS}+="card.target"', "/etc/udev/rules.d")
        + RELOAD + "udevadm control --reload && udevadm trigger --action=add --subsystem-match=net && sleep 5"},
    "symlink-removed": {
        "kind": "hard", "expect": "service:app.service:not-at-boot", "about": "Wants symlink deleted, no daemon-reload",
        "plant": service("app") + RELOAD + "systemctl enable --now app\nrm /etc/systemd/system/multi-user.target.wants/app.service"},
    "condition-false": {
        "kind": "hard", "expect": "service:app.service:not-at-boot", "about": "ConditionPathExists= on a file in /run",
        "plant": "touch /run/flag\n" + service("app").replace("[Service]", "[Unit]\nConditionPathExists=/run/flag\n[Service]") + RELOAD + "systemctl enable --now app"},
    "started-by-script": {
        "kind": "harmless", "watch": "service:helper.service", "known_failure": True, "about": "Enabled unit runs systemctl start",
        "plant": service("helper", install=False) + service("boot", extra="Type=oneshot\nRemainAfterExit=yes\n", command="/usr/bin/systemctl start --no-block helper") + RELOAD + "systemctl enable --now boot"},
}
