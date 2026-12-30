#!/bin/bash
# Verify the native ISO without mounting or booting it.
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
iso=cache/outrider-usb.iso
(cd cache && sha256sum -c outrider-usb.iso.sha256)
xorriso -osirrox on -indev "$iso" \
  -extract /arch/x86_64/airootfs.sfs "$tmp/airootfs.sfs" \
  -extract /arch/x86_64/airootfs.sha512 "$tmp/airootfs.sha512" \
  -extract /arch/pkglist.x86_64.txt "$tmp/packages" \
  -find /boot/syslinux -name modalias.gz -exec echo -- \
  -report_el_torito plain >"$tmp/boot" 2>"$tmp/report"
if grep -Fq modalias.gz "$tmp/boot"; then
    echo 'Unexpected Syslinux archive containing the build path' >&2
    exit 1
fi
grep -F 'MBR isohybrid' "$tmp/report"
grep -E 'El Torito boot img .*BIOS' "$tmp/boot"
grep -E 'El Torito boot img .*UEFI' "$tmp/boot"
(cd "$tmp" && sha512sum -c airootfs.sha512)
cmp "$tmp/packages" "$iso.packages"
python3 package-lock.py verify "$tmp/packages"

python3 stage-profile.py "$tmp/profile"
fs="$tmp/profile/airootfs"
unsquashfs -lln "$tmp/airootfs.sfs" >"$tmp/files"
if grep -E 'getty@tty1.service.d/autologin.conf|/ssh_host_.*_key$|root/.ssh/id_|/root/.automated_script.sh|/root/.zlogin' "$tmp/files"; then
    exit 1
fi
grep -Eq '^-rw------- +0/0 +.*root/.ssh/authorized_keys$' "$tmp/files"
grep -Eq '^-rwxr-xr-x +0/0 +.*usr/local/bin/outrider$' "$tmp/files"
if [[ ! -f "$fs/etc/outrider-approvers" ]] && grep -q '/etc/outrider-approvers$' "$tmp/files"; then
    echo 'Unexpected decision key' >&2
    exit 1
fi
while IFS= read -r -d '' path; do
    name=${path#"$fs/"}
    if [[ -L $path ]]; then
        grep -Fq "squashfs-root/$name -> $(readlink "$path")" "$tmp/files" || { echo "Incorrect link $name" >&2; exit 1; }
    elif [[ $name == etc/shadow ]]; then
        sqfscat "$tmp/airootfs.sfs" "$name" | awk -F: '$2==""{exit 1} $1=="root" && $2~/^!/{locked=1} END{if (!locked) exit 1}'
    else
        sqfscat "$tmp/airootfs.sfs" "$name" | cmp - "$path"
    fi
done < <(find "$fs" \( -type f -o -type l \) -print0)
echo 'Verified Outrider BIOS and UEFI entries, package manifest and live filesystem.'
