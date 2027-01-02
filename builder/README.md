# Pinned Arch builder

Run from the repository root on x86-64 Linux. You need Python 3.10+, curl for downloads, bsdtar, QEMU with virtio-9p support and read/write access to `/dev/kvm`. The builder uses four virtual CPUs and 16 GiB of guest RAM. Allow additional memory for your host and at least 10 GiB free on the checkout filesystem. The host does not need pacman, mkarchiso or a graphical desktop.

## Start here

```sh
./build-vm --profile examples/local.json
```

This builds an offline dashboard with SSH disabled. For a personalized profile, run [the setup helper](../docs/first-boot.md#2-make-one-profile) once, then omit `--profile` to select `run/first/profile.json`. The VM builder always requires a profile and never generates SSH keys. Use the same profile and public keys for repeat builds.

| Command | Result |
| --- | --- |
| `./build-vm` | Fetch missing inputs, build once and verify. |
| `./build-vm --offline` | Require every input locally. No downloads. |
| `./build-vm --repeat` | Build sequentially in two fresh VMs and compare all three outputs byte for byte. |
| `./build-vm --offline --repeat --profile examples/local.json` | Recheck the local example from a populated cache. |

Choose one command per run. The builder refuses to replace existing outputs. Move the ISO, checksum and package manifest together before starting another build. Compare builds from different checkouts with `cmp` on their ISO files.

## What is pinned

- [environment.lock](environment.lock) identifies the official x86-64 Arch installation ISO by release and SHA-256, followed by the exact additional tool packages with versions, repositories, filenames and SHA-256 hashes. The ISO fixes the guest kernel, base userspace and initial trust store.
- [packages.lock](../archiso/packages.lock) controls the installed live package set, expected build tool versions and image epoch. The VM runs the same [native build](../build-usb) and [image checks](../usb-check.sh) as a standalone Arch builder.
- The host verifies the ISO **before** extracting its kernel and initramfs. Package archives must match the lock hashes. Pacman inside the guest requires trusted signatures for the extra tools and live system packages. Use a trusted checkout. The resulting Outrider ISO is unsigned.

The host materializes the inputs once. Each guest boots from read-only media with no NIC, no installation disk, a read-only input share and its own temporary output directory. It receives the build sources and selected profile files. It cannot browse the administrator's profile directory. The guest builds in RAM and shuts down. The host rechecks the ISO checksum and manifest before publishing under `cache/`. A repeat run compares the ISO, checksum and package manifest before publishing either result.

The comparison covers separate guests on one host with the same inputs. QEMU, host CPU, host Python and source checkout permissions can vary across systems. Independent testing across different hosts remains useful.

## Cache and troubleshooting

- Missing files are fetched under `cache/packages/`. The pinned installation ISO is named `archlinux-YYYY.MM.DD-x86_64.iso`. Save it along with each archive **and its detached .sig** from both lock files. On Arch, files already present under `/var/cache/pacman/pkg/` may have been reused directly. Include them when transferring the cache to another builder.
- For a checksum failure, quarantine the incorrect cached file, verify the published digest and retrieve the exact pinned version again. A missing mirror or revoked signing key can require a deliberate lock update. Never bypass signature checks.
- For a boot failure, confirm KVM access, sufficient RAM and QEMU 9p support. A guest times out after one hour. VM failures may leave private logs under `cache/failed-builder-*/`. Review locally. Never upload raw logs or private configuration. Interrupted processes can leave temporary trees under `cache/builder-*/`.
- Keep all media and temporary inputs private, especially with [Wi-Fi](../docs/first-boot.md#optional-wi-fi). A reusable Wi-Fi key is part of that image. Keep login and decision signing private keys outside profiles.
- On hosts without KVM or sufficient RAM, use the [native Arch build](../README.md#native-archiso-build) on a suitable disposable builder.

## Updating the environment deliberately

1. Select an official release from the [Arch ISO archive](https://archive.archlinux.org/iso/). Verify its signed ISO using a trusted Arch release signing key and compare with its published checksum. Update the first line of `builder/environment.lock` with the release date and digest.
2. Read the ISO's base manifest with `bsdtar -xOf IMAGE.iso arch/pkglist.x86_64.txt`. Check the tool versions against the `tools` line in the live lock. Determine which additional packages the new release needs. Run the following in a trusted, synchronized disposable Arch environment to produce the current row format. Review the result before replacing any entries.

   ```sh
   pacman -Sp -dd --print-format '%n %v %r %f %h' \
     archiso erofs-utils libburn libdeflate libisoburn libisofs | LC_ALL=C sort
   ```

3. Check the [guest bootstrap](guest.sh) against the new ISO. Keep the pinned tool versions aligned. Follow the [live package update process](../README.md#updating-packages-deliberately) only when that lock needs a deliberate refresh.
4. Run the automated tests, build with `--repeat` using a fixed profile and public key, and test both BIOS and UEFI boots in disposable VMs. Review both lock diffs before publication.
