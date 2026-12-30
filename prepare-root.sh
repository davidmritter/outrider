#!/bin/bash
# Run from an empty work directory on a stock Archiso with >6 GiB free.
set -euo pipefail
key=${1:?provide a single ed25519 public key}
ssh-keygen -lf "$key"
[[ $(awk 'END {print NR}' "$key") = 1 ]] && grep -q '^ssh-ed25519 ' "$key" || exit 1
root=squashfs-root
if [[ ! -d $root ]]; then
  unsquashfs -no-progress "${BASE:-/run/archiso/bootmnt}/arch/x86_64/airootfs.sfs"
fi
pkg=kexec-tools-2.0.32-1-x86_64.pkg.tar.zst
for f in "$pkg" "$pkg.sig"; do
  curl --retry 3 -fsSLO "https://geo.mirror.pkgbuild.com/extra/os/x86_64/$f"
done
pacman-key --verify "$pkg.sig"
bsdtar -xf "$pkg" -C "$root" usr/bin/kexec
chroot "$root" /usr/bin/kexec --version
install -Dm600 "$key" "$root/root/.ssh/authorized_keys"
cat > "$root/etc/ssh/sshd_config.d/10-archiso.conf" <<'CONFIG'
PermitRootLogin prohibit-password
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
CONFIG
echo outrider > "$root/etc/hostname"
install -Dm755 /dev/stdin "$root/usr/local/bin/outrider-inventory" <<'INVENTORY'
#!/bin/bash
set -e
lsblk -Jbd -o NAME,SIZE,TYPE,MODEL,SERIAL,TRAN,RO,RM
INVENTORY
mksquashfs "$root" airootfs.sfs -noappend -no-progress -comp zstd -b 1M -Xcompression-level 5
sha512sum airootfs.sfs > airootfs.sha512
