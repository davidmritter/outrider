#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p cache
cd cache
base=${ARCH_URL:-https://geo.mirror.pkgbuild.com/iso/2026.12.01}/archlinux-2026.12.01-x86_64.iso
for suffix in .sig ''; do
  file=arch.iso$suffix
  if [[ ! -f "$file" ]]; then
    curl -fsSL --retry 3 "$base$suffix" -o "$file.part"
    mv "$file.part" "$file"
  fi
done
gpg --dearmor </usr/share/pacman/keyrings/archlinux.gpg >ring.gpg
gpgv --keyring ./ring.gpg --status-fd 1 arch.iso.sig arch.iso |
  grep -F 'VALIDSIG 3E80CA1A8B89F69CBA57D98A76A5EF9054449A5C '
