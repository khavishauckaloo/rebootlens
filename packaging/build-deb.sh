#!/bin/sh
# Build dist/rebootlens_<version>_all.deb with dpkg-deb only.
set -eu
cd "$(dirname "$0")/.."
version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
lib="$root/usr/lib/python3/dist-packages/rebootlens"
mkdir -p "$root/DEBIAN" "$root/usr/bin" "$lib/rules" "$root/usr/share/doc/rebootlens" dist
install -m644 rebootlens/*.py "$lib/"
install -m644 rebootlens/rules/*.py "$lib/rules/"
install -m644 LICENSE "$root/usr/share/doc/rebootlens/copyright"
printf '#!/bin/sh\nexec /usr/bin/python3 -I -B -m rebootlens "$@"\n' > "$root/usr/bin/rebootlens"
chmod 755 "$root/usr/bin/rebootlens"
cat > "$root/DEBIAN/control" <<CONTROL
Package: rebootlens
Version: $version
Architecture: all
Maintainer: Khavish Auckaloo <a.khavish.personal@gmail.com>
Depends: python3 (>= 3.10), systemd, iproute2, util-linux
Section: admin
Priority: optional
Description: read-only reboot-readiness checker
 Shows what will be different, or broken, after a reboot.
CONTROL
dpkg-deb --root-owner-group --build "$root" "dist/rebootlens_${version}_all.deb"
