# Outrider

> **Early alpha · 0.4.7 in development**
> Test in disposable virtual machines. The image is unsigned, SSH access grants root privileges, and writing an image erases the selected drive. Keep real disks and production credentials out of testing.

Outrider is a bootable Linux toolkit for assisted recovery and provisioning. An administrator or software agent can inspect hardware over key-only SSH, report progress to the person at the machine and request feedback. The local dashboard works offline. No cloud account or AI provider is required.

This source preview includes the runtime, image builder and tests. The original Fedora and Ubuntu experiments used a dedicated virtual lab. Those installers and machine-specific settings are excluded. There is no general-purpose OS installer or prebuilt image in this alpha.

[Roadmap](ROADMAP.md) · [Live guide](runtime/AGENTS.md) · [Builder instructions](AGENTS.md) · [GPL-3.0-only](LICENSE)

## Try the dashboard first

On Linux with Git, Python 3.10+ (including SQLite) and a desktop browser, run these commands as your regular user. No Arch installation, root access, ISO, SSH key or package installation is needed if you have those tools.

```sh
git clone https://github.com/davidmritter/outrider.git
cd outrider
./controller/outrider_controller.py web --demo
```

1. Open the private link printed in the terminal on the same computer. Keep the terminal open.
2. Select **Pair** on the pending boot. Enter the sample console ID printed above the link.
3. Select **Set purpose**, enter `Check recovery options` and save. Look for the change under **Audit**. The sample fleet is temporary and runs no commands on machines.
4. Choose **End session**, then press Ctrl+C in the terminal. Restart the demo if you reload the page or the link expires.

To explore further, [preview the live terminal locally](#try-the-runtime-locally), [connect a real controller](controller/README.md#web-dashboard) or [build and boot your first VM](docs/first-boot.md). Feedback on confusing steps is welcome in [GitHub issues](https://github.com/davidmritter/outrider/issues). Leave out private links, keys, machine details and raw logs.

The CLI is `outrider`. Use a fresh build and state directory when switching versions. Signed decisions use the `outrider-decision-v1` namespace and must be requested again after a rebuild.

## Build your first image

The [pinned builder](builder/README.md) runs Archiso inside a fresh VM. On x86-64 Linux with KVM, Python 3.10+, curl, bsdtar and QEMU with 9p support, allow 16 GiB for the guest plus host memory and 10 GiB of free disk space. Follow the [first-boot guide](docs/first-boot.md) or run these commands from a clean checkout.

```sh
./outrider-setup init
./build-vm
```

For two independent builds with a byte comparison, use `./build-vm --repeat` in place of the second command. Add `--offline` when all pinned inputs are cached. You can also [build directly on Arch](#native-archiso-build).

On a graphical QEMU host use `./outrider-setup vm` or `./outrider-setup vm --uefi` for an isolated, diskless preview. Both start without network adapters.

**Need Wi-Fi?** Choose `./outrider-setup init --wifi` instead of the plain init command. [Wi-Fi setup](docs/first-boot.md#optional-wi-fi) covers existing profiles and multiple WPA2-Personal networks. Anyone who has the ISO can reuse its network credentials. Keep it private and use a dedicated recovery network.

## Local discovery with mDNS

Use the optional `mdns` module on a trusted local network. It works independently of the controller. Existing profiles keep mDNS off. The [example](examples/mdns.json) enables key-only SSH and local discovery together.

```sh
mkdir -p run/field
cp examples/mdns.json run/field/profile.json
# Place the administrator's Ed25519 public key at run/field/usb.pub.
./build-usb --profile run/field/profile.json
./usb-check.sh --profile run/field/profile.json
```

On a Linux technician machine with Python 3 and an mDNS-enabled systemd-resolved, select the interface on the same link. Replace `enp3s0` with your interface. Omit `--interface` to use the resolver's eligible links.

```sh
./discover --interface enp3s0
```

The command queries only the Outrider service via mDNS and returns a JSON array of candidate hostnames, IPv4 addresses, port and `verified: false`. It never connects to SSH or changes trust settings. It needs a recent `resolvectl` with JSON record support. A missing answer or timeout can indicate disabled multicast, network isolation or no available guest. For a direct lookup use `resolvectl -p mdns query NAME.local` with the name printed on the guest console.

**Verify the complete ED25519 fingerprint on the intended physical console** before using a discovered IPv4 address with `./connect-usb -i /path/to/key ADDRESS SHA256:FINGERPRINT 'outrider status'`. mDNS answers can be spoofed or stale. Never use a name as a permanent asset identifier, approval, or proof of device ownership.

- The configured hostname becomes a prefix of up to 54 characters. At boot [systemd](https://www.freedesktop.org/software/systemd/man/latest/hostname.html) appends a hyphen and eight hex digits derived from the machine ID to distinguish copies of a profile. The live hostname can differ from the configured prefix. Suffixes can repeat.
- The dashboard, `outrider mdns` and `outrider status` report the local name and resolver configuration. They cannot confirm a peer can reach the machine. The interface list is null if the resolver cannot be queried.
- With SSH enabled, [systemd-resolved](https://www.freedesktop.org/software/systemd/man/latest/systemd.dnssd.html) advertises `_outrider._tcp.local` on port 22 with `transport=ssh`. Without SSH only the hostname is published. An advertisement describes configuration and may remain visible when SSH is down.
- Link-local multicast reveals the hostname and addresses to peers. Keep personal and sensitive data out of the hostname. Service records omit asset identifiers, controller settings, keys and assignments. For routed networks use the optional controller.

## Optional self-hosted discovery

The [Outrider Controller](controller/README.md) registers boots over HTTPS, watches heartbeats and delivers an advisory purpose for each paired boot. A local agent can consume JSON from `./controller/outrider_controller.py watch`. The live dashboard and `outrider controller` show the pairing ID and purpose. An assignment grants no access or approval. Existing profiles stay standalone.

See the [controller profile](examples/controller.json) and [setup and pairing guide](controller/README.md). The controller requires no SSH or inbound connection to the guest. If the service goes offline, local tools keep working and the dashboard hides stale assignments.

### Controller permissions

Version 0.4.4 moves management commands behind a local Linux socket. The service account owns the private registry. Before the first start or after upgrading, run `./controller/outrider_controller.py init USER` as the service account, choosing the first administrator. Management commands now require a running controller. Use `whoami` to check access and `audit` to review activity. Separate viewer, operator, auditor and admin roles are available. See [operator authentication and migration](controller/README.md#operator-authentication).

### Assign a purpose before boot

Enable `share_asset` in the profile's `controller` settings to match system UUIDs or serial numbers after pairing. This option defaults to false. The controller stores assets independently of individual boots.

```sh
ctl=./controller/outrider_controller.py
"$ctl" asset-add LT-00452 --serial DEMO-00452
"$ctl" asset-assign LT-00452 'INC-4821 Review backup requirements'
```

Each boot still requires pairing. The dashboard shows the matching asset and whether its purpose came from the asset or a boot override. Clear completed work with `asset-clear LT-00452`. See [matching, duplicate handling and retention](controller/README.md#persistent-assets-and-pre-boot-purposes).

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

For the default build, put one dedicated Ed25519 **public** key at `run/approver.pub` before building. Keep its private key on the operator's controller. The builder rejects reuse of the SSH login key. Omitting the file disables proposals. Check `outrider capabilities` for `decisions.available`. The existing key-only SSH policy still applies.

1. On the live system, start an operation and request a decision with `outrider propose "$op" --ttl 300 "Read only the inventory for the test guest"`. State the exact scope and target in 1–240 printable ASCII characters. A pending request expires after 5–3600 seconds, default 120. Closing the operation cancels it.
2. From the controller, over a fingerprint-verified SSH connection, capture the unmodified stdout of `outrider challenge ID approve` into a fresh file called `decision.json`. Use `deny` for a refusal. Preserve the trailing newline and avoid a pseudo-terminal.
3. Review the entire file locally. Check the boot ID against the intended guest's `/proc/sys/kernel/random/boot_id`, the full operation ID, title, proposal, choice and submission deadline in boot-local monotonic seconds. If they match the operator's intent, run `ssh-keygen -Y sign -f /path/to/operator-key -n outrider-decision-v1 decision.json` on the controller.
4. Pipe `decision.json.sig` over that verified connection into `outrider decide ID approve` or `outrider decide ID deny`. Read the result with `outrider operations ID`. Only one verified outcome is accepted per operation. An expired pending proposal can be replaced with a fresh one. This changes the nonce and requires a new signature.

The result records the choice for that exact proposal. It executes nothing and never grants blanket permission for later steps. The deadline limits submission. A recorded outcome remains historical after completion. The guest trusts its root users and its boot image. A privileged SSH client can change the runtime or state, so the local status display cannot enforce separation from a malicious root user. Verify the signed bytes independently on a trusted controller when that distinction matters. Never sign an agent message or treat a console answer as a signature.

## Test and build

The controller integration test uses the OpenSSL CLI and a temporary loopback HTTPS listener.

```sh
python3 -m unittest discover -s tests -v
python3 test-safety.py
```

### Native Archiso build

Use an x86-64 Arch Linux builder with the tool versions in `archiso/packages.lock`, Python 3.10+, OpenSSH, curl and an initialized Arch package keyring. The native profile was tested with Archiso 92 in a disposable Arch VM. Allow at least 8 GiB of working space on a Linux filesystem plus room for pacman's package cache. Run as a regular user where [mkarchiso](https://man.archlinux.org/man/mkarchiso.1.en) supports user namespaces and subordinate UID/GID mappings. A disposable, dedicated builder VM can also run the build as root.

Choose an [administrator profile](#administrator-profiles) or use the following default build.

1. Put one Ed25519 login **public** key in `run/usb.pub`. The private key can stay on a separate controller. If neither key exists, the wrapper generates a dedicated pair with an unencrypted private key in `run/usb`. Protect it like a root credential. Optionally add a different decision key in `run/approver.pub`.
2. From the checkout, run

   ```sh
   ./build-usb
   ./usb-check.sh
   ```

3. Boot `cache/outrider-usb.iso` as read-only media in an isolated VM. Verify the complete ED25519 fingerprint against tty1 before authenticating. On the controller, `./connect-usb ADDRESS SHA256:FINGERPRINT 'outrider status'` uses `run/usb`. The helper uses port 22252 for 127.0.0.1 and 22 elsewhere.

The wrapper stages a fresh profile under `cache/` and runs `mkarchiso`. It writes `outrider-usb.iso`, its `.sha256` checksum and the installed `.packages` manifest. Move all three aside before rebuilding. Both the builder and `usb-check.sh` reject a missing, extra, duplicate or changed package in the image manifest.

### Administrator profiles

Use a profile to build from a clean checkout without editing the source. An explicit profile ignores keys in `run/` and never generates credentials. Keep your own JSON and public keys together outside the repository or under ignored `run/`. Never put a private key in the image. Anyone with the media can read its configuration.

For a local dashboard with no SSH access, use [local.json](examples/local.json).

```sh
./build-usb --profile examples/local.json
./usb-check.sh --profile examples/local.json
```

For remote assistance, copy [assisted.json](examples/assisted.json) and supply the selected Ed25519 public keys. The example grants **root SSH** to two administrators and uses a separate decision signer. Remove the backup entry if only one administrator needs access. Filenames are relative to the profile, with no directories or symlinks. Each file must contain one ordinary Ed25519 public key. Key comments are discarded.

```sh
mkdir -p run/field
cp examples/assisted.json run/field/profile.json
# Place admin.pub, backup.pub and operator.pub in run/field/
python3 stage-profile.py --profile run/field/profile.json cache/review-profile
./build-usb --offline --profile run/field/profile.json
./usb-check.sh --profile run/field/profile.json
```

Staging is optional and requires a new directory. Omit `--offline` if the package cache is incomplete. Always verify with the same profile and keys. On the controller, check the fingerprint on tty1 and run `./connect-usb -i /path/to/admin ADDRESS SHA256:FINGERPRINT 'outrider capabilities'`. The helper uses batch mode, so unlock encrypted identities in your SSH agent first.

| JSON field | Meaning |
| --- | --- |
| `version` | Required integer `1`. |
| `hostname` | Required single lowercase host label, 1–63 letters, digits or internal hyphens. |
| `label` | Optional dashboard title, default `OUTRIDER`. Use 1–32 ASCII letters, digits, spaces, dots, underscores or hyphens, starting with a letter or digit. |
| `modules` | Required list. Use `[]` for the local dashboard. DHCP remains enabled. |
| `wifi` | List of 1–16 private `.wifi` filenames. Required only with the `wifi` module. |
| `login_keys` | List of distinct `.pub` filenames. Required for `ssh`, otherwise omit. |
| `controller` | Required only for the controller module. Set an HTTPS URL, public CA filename and optional reporting flags. |
| `decision_key` | One separate `.pub` filename, required only with `decisions`. |

- `ssh` enables key-only root access. Without it, SSH units are masked and the authorized key list is empty.
- `workspace` enables the interactive SSH split screen. `decisions` enables the signed proposal commands. Both require `ssh`. These switches select CLI features. A root operator still controls the live machine.
- `wifi` enables automatic WPA2-Personal connections and DHCP. The public profile and status omit SSIDs and credentials.
- `mdns` enables [local discovery](#local-discovery-with-mdns). It does not enable SSH or controller registration.
- `controller` enables outbound registration. Only the paired controller receives the configured summary. Its URL and public certificate are readable from the media.
- `diagnostics` adds `outrider diagnostics` for failed system units and Linux CPU, memory and I/O pressure. An unavailable probe returns JSON null.

All profiles use the same locked packages. Selection controls services, commands and optional runtime files. Only built-in modules are accepted. The image records the hostname, label, profile version, module list and optional controller settings in `/etc/outrider-profile.json`. Inspect `outrider capabilities` for the active profile and commands. Profile filenames, source paths and key comments are omitted.

### Reproducing a build

For the simplest repeat check, move aside any existing outputs and run `./build-vm --repeat --profile examples/local.json`. The [builder lock](builder/environment.lock) pins the base Arch ISO and extra packages for each fresh VM. See [cache and update instructions](builder/README.md) for offline use and deliberate changes.

[The lock file](archiso/packages.lock) records the requested package names, the resolved x86-64 dependency set (versions, repositories, filenames and SHA-256 digests), seven builder tool versions and a UTC build epoch. The build checks the installed tools before creating a temporary pacman repository populated only from those locked archives. Pacman requires Arch package signatures. A missing or invalid package stops the build. The guest does not need network access to boot.

- Use the same source revision, builder environment, profile and public keys for both builds. A newly generated key changes the ISO. SSH host keys are generated on each boot. Keep the controller's private keys off the builder when supplying existing public keys.
- Archives and their detached `.sig` files are read from `cache/packages/` and `/var/cache/pacman/pkg/`. Online builds try the Arch mirror and then the Arch Linux Archive for missing files. For long-term rebuilds, retain both files for each locked package and a matching builder VM. An old package can disappear or its signing key can be revoked. Do not disable signature checks.
- Use `./build-usb --offline` to prohibit downloads. To compare two builds, run `./usb-check.sh` on each and compare their ISO files with `cmp`. Use different clean working directories and reuse the same public keys. Only the listed build tools are version-checked. Other host differences may affect the result.
- The lock sets `SOURCE_DATE_EPOCH` and therefore the Archiso search UUID. Different images built with the same epoch can share this UUID. Attach only one such image at a time and verify the SSH fingerprint on the intended console.

### Updating packages deliberately

1. Use a fully updated disposable Arch builder with current trusted core and extra sync databases. Edit `archiso/packages.x86_64` if you want to change the package list. Live files belong in `archiso/airootfs/`. Keep keys out of the profile.
2. Run the following from the checkout. Choose a new UTC date for the release epoch. The date sets timestamps and does **not** select a historical package snapshot.

   ```sh
   ./package-lock.py update "$(date -u +%F)"
   git diff -- archiso/packages.x86_64 archiso/packages.lock
   ```

3. Review all tool and package changes. The updater resolves against a temporary copy of the builder's sync databases with no installed packages. It does not upgrade the host or change the lock during an ordinary build. Refreshing the lock alone does not verify or download the packages.
4. Build twice, check the manifests and ISO hashes, then boot under BIOS and UEFI before committing the updated lock. Schedule regular refreshes for security fixes. For rollback, restore the earlier source and lock together and use their matching builder.

The ISO is unsigned. Secure Boot is untested.

### Native image validation

The 0.4.7 pinned builder produced matching ISO files, checksums and manifests from two fresh offline QEMU builders with one SSH public key. The first image booted as a BIOS CD and the second as a UEFI USB device. Both copied to RAM, ran the dashboard, enforced public-key SSH and matched all 160 locked packages.

An isolated controller VM authenticated separate Linux accounts for the BIOS and UEFI tests. Operators paired boots and assigned purposes. Unauthorized changes were denied and audited, and revoking a viewer grant ended its active watch.

An isolated Arch observer VM used `./discover` to resolve DNS-SD records for the same ISO booted under BIOS and UEFI. The UEFI advertisement disappeared during link loss and returned after reconnect. A second profile with SSH enabled and mDNS disabled gave no discovery answer.

Two virtual machines using one ISO retained their respective asset purposes after a controller restart and a swap between BIOS and UEFI. A simultaneous clone caused both claimants to lose their automatic purpose.

The optional controller was tested with disposable BIOS and UEFI guests. Both registered with separate boot IDs, reported only after pairing, displayed distinct purposes, stayed usable through a controller outage and reconnected to their saved assignments.

Both administrator examples booted in disposable BIOS and UEFI guests with two network adapters. The local dashboard showed SSH disabled and neither local guest offered SSH. Both assisted guests accepted each configured login key, rejected the decision key for login, reported resource pressure and matched all 156 locked package versions. Verification rejected the assisted image against the local profile.

Earlier reproducibility tests used the default build. Two clean offline builds in different directories on the same disposable Arch builder with identical public keys produced byte-for-byte identical ISOs. Both boot modes reported all 156 locked packages at the expected versions.

The locked image booted unattended in two disposable x86-64 QEMU guests with 5 GiB RAM, no installation disks and restricted networking. SeaBIOS used a virtual CD-ROM with the network initially disconnected. OVMF used read-only USB mass storage. Both copied to RAM, displayed their boot source and a distinct host fingerprint, and ran the unprivileged dashboard with no failed units. BIOS acquired DHCP after reconnect. SSH tests checked the effective key-only policy, rejected an unrelated key, exercised the CLI and confirmed the installed package list. Earlier native image tests also collected tty1 replies and verified a signed denial while rejecting changed and replayed decisions.

The test image included linux-firmware. Initramfs generation still warned about possible missing firmware for some storage, network and USB controllers. Verify support on the intended hardware separately. No physical installation was tested.

Keep `run/` and `cache/` private. Never publish personalized images, device inventories or unredacted logs. The optional `flash-usb.py` utility can destroy data. It is unnecessary for VM tests.

## Earlier remastered image tests

A diskless x86-64 QEMU guest booted a separate development build with SeaBIOS, 5 GiB RAM and restricted user-mode networking. With the virtual cable disconnected, tty1 showed the down interface and no IPv4 address. Reconnecting brought up DHCP. After checking the ED25519 fingerprint against tty1, the controller published progress, a warning and a question. A keyboard answer appeared in the matching SSH response. The SSH workspace displayed the dashboard and shell together, updated on completion and left no tmux server after detach.

The dashboard ran as an unprivileged dynamic user with zero service restarts. No units failed. The effective SSH configuration required public keys and disabled password authentication, keyboard-interactive authentication and forwarding. This first test covered BIOS boot.

A subsequent build with a temporary, separate decision key booted in two disposable QEMU guests with 5 GiB RAM each. SeaBIOS booted the virtual CD-ROM and OVMF booted a read-only USB mass-storage device. Both copied to RAM. After checking each console fingerprint, SSH tests confirmed that the correct whole device remained a UUID candidate. Attaching another copy to the UEFI guest changed both JSON and tty1 to ambiguous and listed both devices.

Both guests ran concurrent reports. The BIOS guest verified a signed denial and the UEFI guest verified a signed approval. Both rejected the opposite choice and a repeated signature. A follow-up dashboard change tested live in the UEFI guest restored the display after systemd session messages overwrote tty1. The kiosk repaints every five seconds. These tests covered neither Secure Boot nor physical machines or installation.

## License

Outrider is licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). Third-party packages included in locally built images retain their own licenses.
