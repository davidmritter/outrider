#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/cache"
export PATH="$PWD/bin:$PATH"
sha256sum -c pilot-usb.iso.sha256
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
xorriso -osirrox on -indev pilot-usb.iso -extract /arch/x86_64/airootfs.sfs "$tmp/root.sfs" 2>"$tmp/report"
grep -F 'MBR isohybrid' "$tmp/report"
grep -F 'UEFI' <(xorriso -indev pilot-usb.iso -report_el_torito plain 2>/dev/null)
cmp usb/airootfs.sfs "$tmp/root.sfs"
sqfscat "$tmp/root.sfs" root/.ssh/authorized_keys |cmp - ../run/usb.pub
unsquashfs -ll "$tmp/root.sfs" > "$tmp/files"
if grep -E 'getty@tty1.service.d/autologin.conf|/ssh_host_.*_key$|root/.ssh/id_' "$tmp/files"; then exit 1; fi
sqfscat "$tmp/root.sfs" etc/shadow | awk -F: '$2==""{exit 1}'
echo 'Filesystem, public key, console and boot entries verified'
sqfscat "$tmp/root.sfs" usr/local/bin/pilot | cmp - ../runtime/pilot
sqfscat "$tmp/root.sfs" AGENTS.md | cmp - ../runtime/AGENTS.md
sqfscat "$tmp/root.sfs" etc/systemd/system/pilot-dashboard.service | cmp - ../runtime/pilot-dashboard.service
grep -F 'multi-user.target.wants/pilot-dashboard.service -> ../pilot-dashboard.service' "$tmp/files"
sqfscat "$tmp/root.sfs" etc/systemd/system/getty@tty1.service.d/20-pilot.conf | grep -Fx 'ConditionPathExists=!/usr/local/bin/pilot'
sqfscat "$tmp/root.sfs" usr/local/bin/pilot_events.py | cmp - ../runtime/pilot_events.py
sqfscat "$tmp/root.sfs" usr/local/bin/pilot_view.py | cmp - ../runtime/pilot_view.py
sqfscat "$tmp/root.sfs" usr/local/bin/pilot_media.py | cmp - ../runtime/pilot_media.py
sqfscat "$tmp/root.sfs" usr/local/bin/pilot_decisions.py | cmp - ../runtime/pilot_decisions.py
if [[ -f ../run/approver.pub ]]; then
  sqfscat "$tmp/root.sfs" etc/pilot-approvers | cmp - <(awk '{print "operator", $1, $2}' ../run/approver.pub)
elif grep -q '/etc/pilot-approvers$' "$tmp/files"; then
  exit 1
fi
