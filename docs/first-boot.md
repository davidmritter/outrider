# Your first Outrider boot

Want to explore the controller without building anything? Start with the [browser demo](../README.md#try-the-dashboard-first). These steps build a real image for an isolated virtual machine. They never flash a drive.

```mermaid
flowchart LR
    A[Create profile] --> B[Check builder]
    B --> C[Build ISO]
    C --> D[Verify contents]
    D --> E[Boot diskless VM]
```

## 1. Choose a builder

The [pinned VM builder](../builder/README.md) works from an x86-64 Linux host with Git, Python 3.10+, curl, bsdtar and QEMU with 9p support. Run as a regular user with access to `/dev/kvm`. Allow 16 GiB of RAM for the guest plus memory for the host, 10 GiB of free disk space and an internet connection for the first download. Arch and its build tools run inside the disposable VM.

```sh
git clone https://github.com/davidmritter/outrider.git
cd outrider
```

If your host cannot run this VM, follow the [native Arch instructions](#alternative-native-arch-builder). You can still try the browser demo without QEMU.

## 2. Make one profile

For an offline first boot, run this once.

```sh
./outrider-setup init
```

This creates `run/first/profile.json` with the terminal dashboard and diagnostics. It leaves SSH, controller reporting, Wi-Fi and mDNS off. Ethernet DHCP is available when an adapter is present. To customize a fresh profile, use **one** of these alternatives instead.

| Goal | Command |
| --- | --- |
| Choose a hostname | `./outrider-setup init --hostname bench-01` |
| Add wireless connectivity | `./outrider-setup init --wifi` |
| Allow key-only root SSH and the workspace | `./outrider-setup init --ssh /path/to/admin.pub` |
| Combine both on a laptop | `./outrider-setup init --wifi --ssh /path/to/admin.pub` |

Only supply an Ed25519 **public** key. The tool copies the key without its comment. Keep the corresponding private key on the administrator machine. Existing files are never overwritten.

## 3. Check, build and verify

```sh
./build-vm
```

The command reads `run/first/profile.json`, checks the pinned inputs, starts a temporary builder and verifies the resulting ISO. Look for `Verified cache/outrider-usb.iso`. Keep the ISO, checksum and manifest together.

- To test reproducibility on the first run, use `./build-vm --repeat` instead. It compares two fresh VM builds before publishing any output.
- To use a different profile, supply `--profile FILE`. To prohibit downloads, supply `--offline` with a [populated cache](../builder/README.md#cache-and-troubleshooting).
- The native preflight below checks Arch tools on the host. Skip it when using `build-vm`.

### Alternative native Arch builder

On a disposable, fully updated Arch builder with an initialized keyring, allow 8 GiB of working space plus the package cache. Install the tools inside that VM. The [native build](../README.md#native-archiso-build) requires the exact versions in the live lock. Use an account with the required namespace permissions or a dedicated disposable root builder.

```sh
sudo pacman -S --needed git python archiso arch-install-scripts dosfstools libisoburn mtools squashfs-tools openssh curl
```

Create your profile as in step 2, then run these commands.

```sh
./outrider-setup check
./build-usb --profile run/first/profile.json
./usb-check.sh --profile run/first/profile.json
```

Stop at any failure. The check lists missing tools, version mismatches, keyring presence, space, output conflicts and profile errors without installing packages. It cannot guarantee working build privileges, mirror availability or valid package signatures. For an air-gapped rebuild, add `--offline` to both the check and build commands. The check then verifies cached package hashes and the presence of detached signatures. Pacman verifies signatures during the build.

Expect `Verified Outrider BIOS and UEFI entries, package manifest and live filesystem.` Keep the ISO, checksum and manifest together. If you use an existing profile, pass its path to **all three** commands with `--profile FILE`.

## 4. Boot without attaching a disk

On a graphical x86-64 Arch test host with at least 5 GiB of guest memory available, install `qemu-desktop` and optionally `edk2-ovmf`. If the builder is headless, use the same source revision on the test host. Privately transfer `cache/outrider-usb.iso`, `cache/outrider-usb.iso.sha256` and `cache/outrider-usb.iso.packages` into its checkout under `cache/`. Keep the verified originals until the test succeeds.

```sh
./outrider-setup vm
# Close the first window, then try UEFI.
./outrider-setup vm --uefi
```

The launcher checks the ISO against its local checksum and uses a virtual CD-ROM, no network adapter, no installation disk and disposable UEFI variables. No KVM access? Software emulation can take several minutes. The checksum detects accidental changes. It does not authenticate a download.

Look for a screen like this after automatic boot.

```text
 OUTRIDER   0.4.7-dev   field-kit   up 0:00:20
 No non-loopback interfaces
 SSH disabled by profile   UEFI   RAM copy yes
 ...
 GLOBAL REPORT    IDLE
 Waiting for instructions
```

This is the live console. No login is needed. Close the QEMU window to discard the session. This isolated preview cannot test SSH, controller check-ins or Wi-Fi.

## Optional Wi-Fi

**Treat the image as a network credential.** Anyone who can read it can recover the network name and a reusable network key. Use a dedicated, limited recovery network. Restrict access to the ISO, staged trees, failed builds and backups. Rotate the network key if media goes missing. A file mode cannot protect a copied ISO.

The helper prompts privately for a WPA2-Personal passphrase twice and stores the SSID and derived key in a mode-0600 file. Use a printable SSID of 1–32 UTF-8 bytes and 8–63 printable ASCII passphrase characters. The original passphrase is never written by the helper. Never put it in shell arguments or profile JSON.

To add Wi-Fi to an **existing** profile, run the following from the checkout root.

```sh
./outrider-setup wifi run/first/site.wifi
```

Add `wifi` to the module list and reference the new filename in the profile. Preserve the other fields you already use. A minimal example follows.

```json
{
  "version": 1,
  "hostname": "field-kit",
  "modules": ["diagnostics", "wifi"],
  "wifi": ["site.wifi"]
}
```

Repeat with distinct filenames and SSIDs for up to 16 networks. Only regular private files beside the profile are allowed. Keep them outside Git and the source Archiso tree. To change credentials, generate a new file, update the filename, rebuild and verify. Old media still contains the old key.

On supported Wi-Fi adapters the live system uses [wpa_supplicant](https://man.archlinux.org/man/wpa_supplicant.conf.5.en) with WPA2-Personal and CCMP, then systemd-networkd for DHCP. Ethernet remains available. Use a visible network. WPA3-only, enterprise authentication and captive portals are outside this workflow. Wi-Fi does not enable remote access. To enable local discovery separately, see [mDNS](../README.md#local-discovery-with-mdns).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| VM builder cannot start | Check KVM access, available memory and [host tools](../builder/README.md). The builder requires KVM even though the smaller preview supports software emulation. |
| Existing profile or ISO | Reuse the profile or choose a new directory. Move all three previous outputs aside before building again. |
| Locked builder version mismatch | Compare the reported versions with the third line of the lock. Use a matching builder snapshot. Avoid partial upgrades and keep the lock unchanged for a first build. |
| Missing package or signature | Retry on a connected builder or supply the matching signed archives. Keep signature verification enabled. |
| Permission or namespace errors | Check the disposable builder's mkarchiso permissions, subordinate ID ranges and free space. |
| No network interfaces | Expected in the diskless preview. A virtual Ethernet adapter does not emulate a Wi-Fi radio. |
| Wi-Fi shows no adapter | Check the profile, adapter support, firmware and hardware radio switch. |
| Wi-Fi shows no link | Check coverage, radio blocking, exact SSID, WPA2 support and the passphrase. |
| Waiting for IPv4 | Check DHCP on the network. An address alone does not guarantee controller reachability. |
| Ambiguous boot source | A UEFI optical guest can report both a loop device and the virtual CD. Keep all candidates protected. Never infer a safe write target from this screen. |

For feedback, [open a first-run report](https://github.com/davidmritter/outrider/issues/new?template=first-run.md). Summarize the failing step without uploading configuration, credentials, screenshots, device inventories or raw logs.
