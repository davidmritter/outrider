#!/usr/bin/env bash
# shellcheck disable=SC2034
iso_name="outrider"
iso_label="OUTRIDER_$(date -u -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"
iso_publisher="Outrider"
iso_application="Outrider live recovery and provisioning"
iso_version="$(date -u -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y.%m.%d)"
install_dir="arch"
bootmodes=('bios.syslinux' 'uefi.systemd-boot')
pacman_conf="pacman.conf"
airootfs_image_type="squashfs"
airootfs_image_tool_options=('-comp' 'zstd' '-b' '1M' '-Xcompression-level' '5'
    '-e' 'var/cache/ldconfig/aux-cache')
file_permissions=(
    ["/etc/shadow"]="0:0:400"
    ["/root"]="0:0:700"
    ["/root/.ssh"]="0:0:700"
    ["/root/.ssh/authorized_keys"]="0:0:600"
    ["/usr/local/bin/outrider"]="0:0:755"
    ["/usr/local/bin/outrider-display"]="0:0:755"
)

# mkarchiso 92 sets the volume date, but generated ISO directory entries
# otherwise retain wall-clock mtimes. Scope this to its mkisofs invocation.
xorriso() {
    if [[ ${1-} == -no_rc && ${2-} == -as && ${3-} == mkisofs ]]; then
        # Archiso 92 prepends an absolute build path to the Syslinux HDT
        # modalias archive. Our boot menu has no HDT entry. Omit that file.
        # Exclusions must precede the input directory.
        shift 3
        set -- -no_rc -as mkisofs -m modalias.gz --set_all_file_dates \
            "$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y%m%d%H%M%S00)" "$@"
    fi
    command xorriso "$@"
}
