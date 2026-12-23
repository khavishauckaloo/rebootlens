#!/bin/bash
# Build an Ubuntu test image. Run as root on a disposable machine.
# Usage: build-image.sh DIR [SUITE]   (noble = 24.04, resolute = 26.04)
set -euo pipefail
dir=$(realpath -m "$1")
suite=${2:-noble}
mkdir -p "$dir"
cd "$dir"
debootstrap --variant=minbase --components=main,universe \
  --include=systemd,systemd-sysv,udev,dbus,dbus-user-session,libpam-systemd,python3,linux-image-virtual,openssh-server,iproute2 \
  "$suite" rootfs http://archive.ubuntu.com/ubuntu /usr/share/debootstrap/scripts/gutsy
ssh-keygen -q -t ed25519 -N '' -f key
install -d -m700 rootfs/root/.ssh
cp key.pub rootfs/root/.ssh/authorized_keys
echo rl > rootfs/etc/hostname
printf '[Match]\nName=en*\n[Network]\nDHCP=yes\n' > rootfs/etc/systemd/network/80-dhcp.network
systemctl --root="$dir/rootfs" enable systemd-networkd ssh
echo '/dev/vda / ext4 defaults 0 1' > rootfs/etc/fstab
truncate -s 3G base.raw
mkfs.ext4 -q -d rootfs base.raw

accel="-accel tcg,thread=multi -cpu max"
if [ -w /dev/kvm ]; then accel="-accel kvm -cpu host"; fi
cat > vm.sh <<VM
#!/bin/bash
exec qemu-system-x86_64 $accel -smp 1 -m 1024 \\
  -kernel $dir/rootfs/boot/vmlinuz -append "root=/dev/vda rw console=ttyS0" \\
  -drive file="\$1",if=virtio,format=qcow2 \\
  -netdev user,id=n,hostfwd=tcp:127.0.0.1:"\$2"-:22 -device virtio-net-pci,netdev=n \\
  -display none -serial file:"\$1".log
VM
cat > ssh.sh <<SSH
#!/bin/bash
p=\$1; shift
exec ssh -q -i $dir/key -p "\$p" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \\
  -o ConnectTimeout=10 root@127.0.0.1 "\$@"
SSH
chmod +x vm.sh ssh.sh

# Boot once so first-boot-only units do not show up as differences later.
qemu-img create -q -f qcow2 -b base.raw -F raw prime.qcow2
./vm.sh prime.qcow2 2222 &
vm=$!
booted=0
for _ in $(seq 100); do
  if ./ssh.sh 2222 true; then booted=1; break; fi
  sleep 3
done
[ "$booted" = 1 ] || { kill "$vm"; echo "error: the VM did not accept SSH" >&2; exit 1; }
# Powering off can cut the SSH session before it reports success, so ignore its exit code
# and check that QEMU itself stops.
./ssh.sh 2222 'systemctl is-system-running --wait || true; sleep 10; systemctl poweroff' || true
for _ in $(seq 100); do
  kill -0 "$vm" 2>/dev/null || break
  sleep 3
done
if kill -0 "$vm" 2>/dev/null; then kill "$vm"; echo "error: the VM did not power off" >&2; exit 1; fi
wait "$vm"
qemu-img convert -O raw prime.qcow2 primed.raw
mv primed.raw base.raw
rm -f prime.qcow2*
