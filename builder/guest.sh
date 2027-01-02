#!/bin/bash
# Runs only inside the pinned diskless Arch guest.
set -euo pipefail
umask 022
mount -t 9p -o trans=virtio,version=9p2000.L result /srv
progress() { echo "$1" | tee /srv/status; }
exec >/srv/build.log 2>&1
progress 'Initializing the Arch keyring'
mount -o remount,size=12G /tmp
pacman-key --init
pacman-key --populate archlinux
progress 'Installing pinned builder tools'
# Explicitly require signatures for local pacman -U archives too.
sed -E 's/^#?LocalFileSigLevel[[:space:]]*=.*/LocalFileSigLevel = Required/' /etc/pacman.conf >/tmp/strict.conf
grep -qx 'LocalFileSigLevel = Required' /tmp/strict.conf
pacman --config /tmp/strict.conf -U --noconfirm /mnt/tools/*.pkg.tar.zst
progress 'Preparing the offline workspace'
mkdir /tmp/outrider
cd /tmp/outrider
tar xf /mnt/source.tar
mkdir cache
ln -s /mnt/packages cache/packages
progress 'Building the locked live image'
./build-usb --offline --profile run/profile.json
progress 'Verifying the image and package manifest'
./usb-check.sh --profile run/profile.json
progress 'Exporting verified artifacts'
cp cache/outrider-usb.iso{,.sha256,.packages} /srv/
sync
progress complete
