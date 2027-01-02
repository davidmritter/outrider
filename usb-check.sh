#!/bin/bash
# Verify the native ISO without mounting or booting it.
set -euo pipefail
profile=()
if [[ $# == 2 && $1 == --profile && -n $2 ]]; then
    profile=(--profile "$(realpath -s -- "$2")")
elif (( $# )); then
    echo 'Usage: ./usb-check.sh [--profile FILE]' >&2
    exit 2
fi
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

python3 stage-profile.py "$tmp/profile" "${profile[@]}"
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
if [[ -f "$fs/etc/outrider-wifi.conf" ]]; then
    grep -Eq '^-rw------- +0/0 +.*etc/outrider-wifi.conf$' "$tmp/files"
fi
for optional in etc/outrider-wifi.conf etc/udev/rules.d/90-outrider-wifi.rules \
    etc/systemd/{network/15-wifi.network,system/outrider-wifi@.service} \
    etc/systemd/dnssd/outrider.dnssd etc/systemd/network/20-ethernet.network.d/90-outrider.conf \
    usr/local/bin/{outrider_diagnostics,outrider_link,asset_identity}.py etc/outrider-controller.crt etc/sysusers.d/outrider-link.conf \
    etc/systemd/system/{outrider-link,outrider-asset}.service \
    etc/systemd/system/multi-user.target.wants/{sshd,outrider-display,outrider-link,outrider-asset}.service; do
    if [[ ! -e "$fs/$optional" && ! -L "$fs/$optional" ]] && grep -Fq "squashfs-root/$optional" "$tmp/files"; then
        echo "Unexpected $optional" >&2
        exit 1
    fi
done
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
