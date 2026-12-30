# Outrider

> **Early alpha · 0.2 / 0.3 in development**
> Test in disposable virtual machines. The image is unsigned, SSH access grants root privileges, and writing an image erases the selected drive. Keep real disks and production credentials out of testing.

Outrider is a bootable Linux toolkit for assisted recovery and provisioning. An administrator or software agent can inspect hardware over key-only SSH, report progress to the person at the machine and request feedback. The local dashboard works offline. No cloud account or AI provider is required.

This source preview includes the runtime, image builder and tests. The original Fedora and Ubuntu experiments used a dedicated virtual lab. Those installers and machine-specific settings are excluded. There is no general-purpose OS installer or prebuilt image in this alpha.

[Roadmap](ROADMAP.md) · [Live guide](runtime/AGENTS.md) · [Builder instructions](AGENTS.md) · [GPL-3.0-only](LICENSE)

The CLI is `outrider`. Use a fresh build and state directory when switching versions. Signed decisions use the `outrider-decision-v1` namespace and must be requested again after a rebuild.

## Try the runtime locally

Use Linux, Python 3.10+ with curses, util-linux, iproute2 and OpenSSH. No root privileges or VM access are needed for the preview.

```sh
./runtime/outrider help
./runtime/outrider capabilities
./runtime/outrider inventory
mkdir -p run/outrider-demo
./runtime/outrider --state-dir run/outrider-demo dashboard
```

In a second terminal from the same directory, run

```sh
./runtime/outrider --state-dir run/outrider-demo message "Checking drive health"
./runtime/outrider --state-dir run/outrider-demo progress 35 "Reading SMART data"
./runtime/outrider --state-dir run/outrider-demo message --warning "Waiting for a backup drive"
./runtime/outrider --state-dir run/outrider-demo ask --ttl 120 "Is the backup drive connected?"
# Press y or n on the dashboard. Substitute the id printed by ask below.
./runtime/outrider --state-dir run/outrider-demo response ID
./runtime/outrider --state-dir run/outrider-demo finish "Inspection complete"
./runtime/outrider --state-dir run/outrider-demo status
```

These examples only report activity. The dashboard polls for events every quarter second and samples hardware and network state in the background about every two seconds. Up and Down scroll through wrapped events, End returns to live updates, Ctrl-L repaints the display, and q exits. The tty1 kiosk restarts automatically. Enlarge a small terminal to see the full question before responding.

## Live console and SSH

On a development USB use `outrider` without a state override. A privileged SSH session publishes events under /run/outrider. The kiosk runs as a dedicated dynamic user with a separate reply directory under /run/outrider-console. Keep secrets off the console. Local replies are **advisory only**. Anyone at the keyboard can answer. Nothing in this protocol executes a command or authorizes a change.

- `outrider capabilities` lists command syntax, descriptions and module dependencies. `outrider status` keeps observed system data under `system` and reports the current operation, phase, percentage, history and latest question separately.
- `outrider progress` marks work as running. Use `outrider finish` or `outrider fail` for the result. Plain messages and questions leave progress intact.
- `outrider ask` accepts a single yes/no question up to 160 characters. Its default timeout is 120 seconds, adjustable from 5 to 3600. Poll `outrider response ID` or withdraw with `outrider cancel ID`. Save the result before asking another question. Replies are tied to the current ID and boot. A new question replaces the previous result.
- After verifying the console fingerprint and logging in with the build's key, run `outrider workspace` in an interactive root SSH session. It opens a tmux dashboard above a shell. Ctrl-b then o switches panes. Ctrl-b then d destroys the temporary workspace. The remote dashboard cannot answer tty1 questions. The kiosk offers no shell or network listener.

## Identifying boot media

`outrider inventory` reports whole devices, partitions and `boot_media`. The same summary appears under `system.boot_media` in `outrider status`. The runtime reads mount information, the kernel's Archiso selectors and the lsblk tree using udev metadata. It does not mount devices or probe filesystem contents. A missing udev database or unsupported lsblk options can limit these results.

| Status | Interpretation |
| --- | --- |
| mounted | The Archiso boot mount maps to one device or its child. |
| candidate | One device matches the Archiso UUID or label. Copying to RAM can remove mount evidence. |
| ambiguous | More than one possible source, such as cloned media or a stacked device. Protect them all. |
| unknown / unavailable | No matching evidence or the inventory probe failed. Stop and verify independently. |

Compare serial numbers and WWNs with the operator. Device names can change. Neither a missing match nor a RAM copy indicates that a disk is safe to erase or unplug.

## Tracking concurrent work

Run `outrider start "Storage inspection"` and save the returned `id`. Use the full ID for updates. For example, with the returned ID in `op`, run

```sh
outrider progress --op "$op" 25 "Reviewing device list"
outrider message --op "$op" --warning "Boot source unconfirmed"
outrider operations "$op"
outrider finish --op "$op" "Report ready"
```

Use `fail` instead of `finish` for a failed result. Closing an operation blocks further updates. `outrider operations` lists up to 32 records. Starting a new one evicts the earliest started closed record first and fails if all 32 are running. Dashboard rows show abbreviated IDs. Commands without `--op` retain the original global display. IDs correlate reports and confer no access rights.

## Optional signed decisions

To enable this feature, put one dedicated Ed25519 **public** key at `run/approver.pub` before building. Keep its private key on the operator's controller. The builder rejects reuse of the SSH login key. Omitting the file disables proposals. Check `outrider capabilities` for `decisions.available`. The existing key-only SSH policy still applies.

1. On the live system, start an operation and request a decision with `outrider propose "$op" --ttl 300 "Read only the inventory for the test guest"`. State the exact scope and target in 1–240 printable ASCII characters. A pending request expires after 5–3600 seconds, default 120. Closing the operation cancels it.
2. From the controller, over a fingerprint-verified SSH connection, capture the unmodified stdout of `outrider challenge ID approve` into a fresh file called `decision.json`. Use `deny` for a refusal. Preserve the trailing newline and avoid a pseudo-terminal.
3. Review the entire file locally. Check the boot ID against the intended guest's `/proc/sys/kernel/random/boot_id`, the full operation ID, title, proposal, choice and submission deadline in boot-local monotonic seconds. If they match the operator's intent, run `ssh-keygen -Y sign -f /path/to/operator-key -n outrider-decision-v1 decision.json` on the controller.
4. Pipe `decision.json.sig` over that verified connection into `outrider decide ID approve` or `outrider decide ID deny`. Read the result with `outrider operations ID`. Only one verified outcome is accepted per operation. An expired pending proposal can be replaced with a fresh one. This changes the nonce and requires a new signature.

The result records the choice for that exact proposal. It executes nothing and never grants blanket permission for later steps. The deadline limits submission. A recorded outcome remains historical after completion. The guest trusts its root users and its boot image. A privileged SSH client can change the runtime or state, so the local status display cannot enforce separation from a malicious root user. Verify the signed bytes independently on a trusted controller when that distinction matters. Never sign an agent message or treat a console answer as a signature.

## Test and build

```sh
python3 -m unittest discover -s tests -v
python3 test-safety.py
```

### Experimental image build

The local preview above is the easiest way to try Outrider. Building the image currently depends on a specific Archiso snapshot and kexec-tools package. These may rotate off mirrors. The boot UUID in `pack.sh` must match the source image. Do not substitute another snapshot without checking the boot configuration.

1. On an Arch builder with archlinux-keyring and GnuPG installed, run `./fetch.sh` to download and verify the pinned ISO. Set `ARCH_URL` to a mirror directory containing that snapshot and its signature if necessary.
2. Generate a dedicated development key with `mkdir -p run && chmod 700 run && ssh-keygen -t ed25519 -f run/usb`. Keep the private key on the controller. Boot the stock ISO in a disposable VM. Copy only `prepare-root.sh` and `usb.pub` into an empty Linux work directory with at least 6 GiB free in the guest.
3. In that directory as root, run `bash prepare-root.sh usb.pub`. It expects the Archiso files at `/run/archiso/bootmnt` or a directory specified by `BASE`. Return `airootfs.sfs` and `airootfs.sha512` to the controller's `cache/` directory.
4. On the controller, with squashfs-tools and xorriso installed, run `./build-usb` followed by `./usb-check.sh`. Test `cache/outrider-usb.iso` as read-only media in a disposable VM. Verify its ED25519 fingerprint against the guest console before connecting. Use `./connect-usb ADDRESS SHA256:FINGERPRINT 'outrider status'` with the actual address and complete fingerprint.

Keep `run/` and `cache/` private. Never publish personalized images, device inventories or unredacted logs. The optional `flash-usb.py` utility can destroy data. It is unnecessary for VM tests.

## Development smoke test

A diskless x86-64 QEMU guest booted a separate development build with SeaBIOS, 5 GiB RAM and restricted user-mode networking. With the virtual cable disconnected, tty1 showed the down interface and no IPv4 address. Reconnecting brought up DHCP. After checking the ED25519 fingerprint against tty1, the controller published progress, a warning and a question. A keyboard answer appeared in the matching SSH response. The SSH workspace displayed the dashboard and shell together, updated on completion and left no tmux server after detach.

The dashboard ran as an unprivileged dynamic user with zero service restarts. No units failed. The effective SSH configuration required public keys and disabled password authentication, keyboard-interactive authentication and forwarding. This first test covered BIOS boot.

A subsequent build with a temporary, separate decision key booted in two disposable QEMU guests with 5 GiB RAM each. SeaBIOS booted the virtual CD-ROM and OVMF booted a read-only USB mass-storage device. Both copied to RAM. After checking each console fingerprint, SSH tests confirmed that the correct whole device remained a UUID candidate. Attaching another copy to the UEFI guest changed both JSON and tty1 to ambiguous and listed both devices.

Both guests ran concurrent reports. The BIOS guest verified a signed denial and the UEFI guest verified a signed approval. Both rejected the opposite choice and a repeated signature. A follow-up dashboard change tested live in the UEFI guest restored the display after systemd session messages overwrote tty1. The kiosk repaints every five seconds. These tests covered neither Secure Boot nor physical machines or installation.

## License

Outrider is licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). Third-party packages included in locally built images retain their own licenses.
