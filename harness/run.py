#!/usr/bin/env python3
"""Plant, predict, reboot, compare. Usage: run.py --vm-dir DIR --out DIR [names...]"""

import argparse
import io
import json
import shlex
import subprocess
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scenarios import SCENARIOS

REPO = Path(__file__).resolve().parent.parent

STATE = r"""
import json, subprocess
def out(*a): return subprocess.run(a, capture_output=True, text=True).stdout
items = []
for l in out("systemctl","list-units","--plain","--no-legend","--full","--state=active",
             "--type=service,socket,timer,path").splitlines():
    n = l.split()[0]
    if not n.startswith(("user@","user-runtime-dir@")): items.append("service:"+n)
for l in open("/proc/self/mountinfo"):
    left, right = l.split(" - ")
    t, fs = left.split()[4], right.split()[0]
    if t.startswith("/srv"): items.append("mount:"+t)
for l in open("/proc/swaps").readlines()[1:]: items.append("swap:"+l.split()[0])
for l in out("ss","-Hltun").splitlines():
    f = l.split(); port = int(f[4].rsplit(":",1)[1])
    if port < 32768: items.append(f"port:{f[0]}:{port}")
print(json.dumps(sorted(set(items))))
"""


class VM:
    def __init__(self, vm_dir: Path, work: Path, port: int) -> None:
        self.dir, self.work, self.port = vm_dir, work, port
        disk = work / "disk.qcow2"
        for args in (
            ["create", "-q", "-f", "qcow2", "-b", str(vm_dir / "base.raw"), "-F", "raw", str(disk)],
            ["create", "-q", "-f", "qcow2", str(work / "data.qcow2"), "128M"],
        ):
            subprocess.run(["qemu-img", *args], check=True)
        script = (
            (vm_dir / "vm.sh")
            .read_text()
            .replace("-display none", f"-drive file={work}/data.qcow2,if=virtio,format=qcow2 -display none")
        )
        (work / "vm.sh").write_text(script)
        self.proc = subprocess.Popen(
            ["bash", str(work / "vm.sh"), str(disk), str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def ssh(self, command: str, data: bytes | None = None, timeout: int = 180) -> tuple[int, str]:
        try:
            done = subprocess.run(
                [str(self.dir / "ssh.sh"), str(self.port), command],
                input=data,
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return 255, ""
        return done.returncode, done.stdout.decode(errors="replace")

    def wait(self, old_boot: str = "", limit: int = 240) -> str:
        end = time.time() + limit
        while time.time() < end:
            code, out = self.ssh("cat /proc/sys/kernel/random/boot_id", timeout=20)
            if code == 0 and out.strip() != old_boot:
                self.ssh("timeout 90 systemctl is-system-running --wait")
                time.sleep(8)
                return out.strip()
            time.sleep(4)
        return ""


def source_tar() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(REPO / "rebootlens", arcname="rebootlens")
    return buffer.getvalue()


def compare(findings: list[dict], before: list[str], after: list[str]) -> dict:
    by_item: dict[str, str] = {}
    for f in findings:
        ident = f["id"]
        if ident.startswith(("service:", "mount:", "swap:")) and ident.endswith(":not-at-boot"):
            by_item[ident.removesuffix(":not-at-boot")] = f["verdict"]
        elif ident.startswith("port:"):
            by_item[ident] = f["verdict"]
    lost = set(before) - set(after)
    return {
        "correct": sorted(i for i in lost if by_item.get(i) in ("WILL NOT RETURN", "OK")),
        "unsure": sorted(i for i in lost if by_item.get(i) == "UNKNOWN"),
        "missed": sorted(lost - set(by_item)),
        "false_alarm": sorted(
            i for i, v in by_item.items() if v == "WILL NOT RETURN" and i in before and i in after
        ),
        "unknown_returned": sorted(i for i, v in by_item.items() if v == "UNKNOWN" and i in after),
    }


def run_one(name: str, vm_dir: Path, out: Path, port: int) -> dict:
    spec, work = SCENARIOS[name], out / name
    work.mkdir(parents=True, exist_ok=True)
    result: dict = {"name": name, "kind": spec["kind"], "about": spec["about"]}
    vm = VM(vm_dir, work, port)
    try:
        boot = vm.wait()
        if not boot:
            return result | {"error": "clean VM did not boot"}
        vm.ssh("rm -rf /opt/rl; mkdir -p /opt/rl; tar xzf - -C /opt/rl", source_tar())
        code, _ = vm.ssh("bash -es", ("set -e\n" + spec["plant"] + "\n").encode())
        if code:
            return result | {"error": f"plant failed ({code})"}
        time.sleep(6)
        before = json.loads(vm.ssh("python3 -", STATE.encode())[1])
        tool = "cd /opt/rl && python3 -m rebootlens --json"
        code, text = vm.ssh(tool + " --save /root/snap-$$.json; true")
        report = json.loads(text)
        vm.ssh("cat /root/snap-*.json > /root/s.json")
        (work / "snapshot.json").write_text(vm.ssh("cat /root/s.json")[1])
        (work / "report.json").write_text(text)
        plain = vm.ssh(
            f"setpriv --reuid=nobody --regid=nogroup --clear-groups sh -c {shlex.quote(tool)}; true"
        )[1]
        unprivileged = {f["id"] for f in json.loads(plain)["findings"]} if plain else set()
        result["nonroot_missing"] = sorted({f["id"] for f in report["findings"]} - unprivileged)
        vm.ssh("systemctl reboot")
        rebooted = vm.wait(boot, limit=150 if spec["kind"] == "risk" else 240)
        if rebooted:
            after = json.loads(vm.ssh("python3 -", STATE.encode())[1])
            result["failed_after"] = vm.ssh("systemctl --failed --plain --no-legend")[1].split()[0:1]
            result |= compare(report["findings"], before, after)
        result["booted"] = bool(rebooted)
        log = (work / "disk.qcow2.log").read_text(errors="replace")
        result["emergency"] = "emergency mode" in log.lower() or "Emergency Shell" in log

        found = {f["id"]: f["verdict"] for f in report["findings"]}
        if "expect" in spec:
            result["verdict"] = found.get(spec["expect"], "none")
            want = {"risk": "BOOT RISK", "hardware": "UNKNOWN"}.get(spec["kind"], "WILL NOT RETURN")
            result["pass"] = result["verdict"] == want
        else:
            watch = spec.get("watch", "")
            noisy = [i for i, v in found.items() if watch and i.startswith(watch) and v != "OK"]
            result["verdict"] = ", ".join(sorted(found[i] for i in noisy)) or "not flagged"
            result["pass"] = not noisy
        return result
    except (json.JSONDecodeError, KeyError, ValueError) as exc:
        return result | {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        vm.proc.kill()
        vm.proc.wait()
        for disk in work.glob("*.qcow2"):
            disk.unlink()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vm-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    names = args.names or list(SCENARIOS)
    args.out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(args.jobs) as pool:
        ports = {name: 2300 + i for i, name in enumerate(names)}
        for result in pool.map(lambda n: run_one(n, args.vm_dir.resolve(), args.out, ports[n]), names):
            (args.out / result["name"] / "result.json").write_text(json.dumps(result, indent=2))
            print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
