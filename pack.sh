#!/bin/bash
# Run locally after retrieving the remastered filesystem.
set -euo pipefail
cd "$(dirname "$0")/cache"
fs=.
out=outrider.iso
if [[ ${OUTRIDER_USB:-0} = 1 ]]; then
  fs=usb
  out=outrider-usb.iso
fi
(cd "$fs"; sha512sum -c airootfs.sha512)
mkdir -p syslinux; chmod u+w syslinux
xorriso -osirrox on -indev arch.iso -extract /boot/syslinux/archiso_sys.cfg syslinux/archiso_sys.cfg -extract /boot/syslinux/archiso_sys-linux.cfg syslinux/archiso_sys-linux.cfg
chmod u+w syslinux
sed -i 's/^TIMEOUT .*/TIMEOUT 30/' syslinux/archiso_sys.cfg
sed -i '/^APPEND /s/$/ copytoram=y console=tty0 console=ttyS0,115200n8/;s/Arch Linux install medium/Outrider SSH/g' syslinux/archiso_sys-linux.cfg
[[ ! -e "$out" ]]
xorriso -indev arch.iso -outdev "$out" \
 -rm /arch/x86_64/airootfs.sfs.cms.sig -- \
 -map "$fs"/airootfs.sfs /arch/x86_64/airootfs.sfs \
 -map "$fs"/airootfs.sha512 /arch/x86_64/airootfs.sha512 \
 -map syslinux/archiso_sys.cfg /boot/syslinux/archiso_sys.cfg \
 -map syslinux/archiso_sys-linux.cfg /boot/syslinux/archiso_sys-linux.cfg \
 -boot_image any replay -volume_date uuid 2026120116102400 -commit
sha256sum "$out" > "$out.sha256"
