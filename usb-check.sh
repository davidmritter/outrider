#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/cache"
export PATH="$PWD/bin:$PATH"
sha256sum -c outrider-usb.iso.sha256
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
xorriso -osirrox on -indev outrider-usb.iso -extract /arch/x86_64/airootfs.sfs "$tmp/root.sfs" 2>"$tmp/report"
grep -F 'MBR isohybrid' "$tmp/report"
grep -F 'UEFI' <(xorriso -indev outrider-usb.iso -report_el_torito plain 2>/dev/null)
cmp usb/airootfs.sfs "$tmp/root.sfs"
sqfscat "$tmp/root.sfs" root/.ssh/authorized_keys |cmp - ../run/usb.pub
unsquashfs -ll "$tmp/root.sfs" > "$tmp/files"
if grep -E 'getty@tty1.service.d/autologin.conf|/ssh_host_.*_key$|root/.ssh/id_' "$tmp/files"; then exit 1; fi
sqfscat "$tmp/root.sfs" etc/shadow | awk -F: '$2==""{exit 1}'
sqfscat "$tmp/root.sfs" etc/hostname | grep -Fx outrider
sqfscat "$tmp/root.sfs" etc/motd | grep -F 'Outrider | Run outrider help'
sqfscat "$tmp/root.sfs" usr/local/bin/outrider | cmp - ../runtime/outrider
sqfscat "$tmp/root.sfs" AGENTS.md | cmp - ../runtime/AGENTS.md
sqfscat "$tmp/root.sfs" etc/systemd/system/outrider-dashboard.service | cmp - ../runtime/outrider-dashboard.service
grep -F 'multi-user.target.wants/outrider-dashboard.service -> ../outrider-dashboard.service' "$tmp/files"
sqfscat "$tmp/root.sfs" etc/systemd/system/getty@tty1.service.d/20-outrider.conf | grep -Fx 'ConditionPathExists=!/usr/local/bin/outrider'
sqfscat "$tmp/root.sfs" usr/local/bin/outrider_events.py | cmp - ../runtime/outrider_events.py
sqfscat "$tmp/root.sfs" usr/local/bin/outrider_view.py | cmp - ../runtime/outrider_view.py
sqfscat "$tmp/root.sfs" usr/local/bin/outrider_media.py | cmp - ../runtime/outrider_media.py
sqfscat "$tmp/root.sfs" usr/local/bin/outrider_decisions.py | cmp - ../runtime/outrider_decisions.py
if [[ -f ../run/approver.pub ]]; then
  sqfscat "$tmp/root.sfs" etc/outrider-approvers | cmp - <(awk '{print "operator", $1, $2}' ../run/approver.pub)
elif grep -q '/etc/outrider-approvers$' "$tmp/files"; then
  exit 1
fi
echo 'Outrider filesystem, public key, console and boot entries verified'
