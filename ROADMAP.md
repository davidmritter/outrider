# Outrider roadmap

## 1.0 goal

An independent administrator can build a personalized recovery and provisioning USB from a clean checkout without editing source. An offline machine should still provide useful diagnostics. SSH, VPN enrollment, installer modules and central services are separate choices. The system must work with humans and different agents.

## Milestones

| Version | Planned outcome | Acceptance check |
| --- | --- | --- |
| 0.1 | Original private proof of concept | Fedora and Ubuntu handoffs in a disposable VM, hardened virtual USB boot and SSH inventory. Physical results are tracked separately. |
| 0.2 | Discoverable CLI and live agent guide | A fresh agent finds the guide from login, obtains JSON inventory and status, and can tell which operations require a controller. |
| 0.3 | Console and agent communication | The console updates without an agent. SSH clients publish progress, warnings and messages. No unauthenticated shell. Test resizing, offline boot and reconnect. |
| 0.4 | Discovery on one LAN and across VLANs | Optional mDNS and outbound authenticated registration with expiring heartbeats. Discovery alone never grants access. |
| 0.5 | Diagnostics and backup | Read-only storage inspection, hardware health and verified backups. Match internal disks and boot media by stable identifiers. |
| 0.6 | Recovery and remote assistance | Linux and Windows data recovery, supported account recovery guidance, local consent, temporary VPN enrollment, revocation and expiry. No reusable administrator VPN secret on media. |
| 0.7 | Profile-driven builder | Validated configuration selects keys, packages, modules, branding, documentation and optional services. Remove home-lab assumptions from generic code. |
| 0.8 | Portable media layouts | Hybrid ISO and optional USB data partition with verified offline packages, drivers and explicit persistence choices. |
| 0.9 | Independent testing | Build on a second administrator's machine, exercise VM and physical compatibility, document signing, upgrades and failure recovery. |
| 1.0 | Reusable image creation toolkit | Build, verify, flash and use a custom image without project-specific infrastructure or source edits. |

Windows installation and Packer templates remain optional future work. Recovery has priority.

## 0.4 discovery and coordination

The [self-hosted controller](controller/README.md) is opt-in. Machine descriptions and purposes are untrusted context. Discovery never grants SSH access or permission to act.

| Increment | Status and acceptance check |
| --- | --- |
| 0.4.0 | Implemented in alpha. Outbound HTTPS registration, live pairing IDs, heartbeats and offline recovery work in BIOS and UEFI VMs. |
| 0.4.1 | Implemented in alpha. Persistent asset records match opt-in system UUID and serial fingerprints after pairing. Stale boots expire separately. Duplicate and conflicting evidence block automatic purposes. |
| 0.4.2 | Implemented in alpha. Administrators assign purposes before boot and can override them per boot. Agents watch JSON snapshots. Remote subscriptions remain open. |
| 0.4.3 | Implemented in alpha. Opt-in .local names and Outrider SSH service advertisements work without a controller. A separate VM resolved both BIOS and UEFI guests and confirmed the disabled profile stayed silent. |
| 0.4.4 | Implemented in alpha. Linux peer authentication, four operator roles, watch revocation and transactional audit history. The HTTPS listener accepts guest check-ins only. |
| 0.4.5 | Implemented in alpha. Optional loopback web dashboard, Linux role checks, boot pairing, asset purposes, access management, filtered audit history and an isolated demo. |
| 0.4.6 | Implemented in alpha. Guided first profile, builder preflight, diskless QEMU launcher and optional WPA2-Personal connections. |
| 0.4.7 | Implemented in alpha. A [pinned, diskless Arch builder](builder/README.md) runs on x86-64 Linux with KVM. Offline and two-VM comparison modes are available. |

The 0.4.7 repeat check ran in separate network-isolated builder VMs on one host with identical source and a fixed SSH public key. The ISO, manifest and checksum matched byte for byte. BIOS optical and UEFI USB boots ran the dashboard with key-only SSH and confirmed all 160 package versions.

The 0.4.5 check used a fresh offline Archiso build in a disposable VM. In Firefox, an operator with admin access paired diskless QEMU guests booted from BIOS optical media and UEFI USB, assigned separate purposes and verified the results on their consoles. The UEFI guest inherited an asset default after its boot override was cleared.

The [first-boot guide](docs/first-boot.md) covers a clean checkout through verification and an offline VM boot. Two independent builds in the same disposable builder with identical inputs produced byte-identical ISOs with 160 locked packages. BIOS and UEFI guests used simulated radios to associate and obtain DHCP leases. The default local profile booted in both modes without a network adapter. Physical Wi-Fi adapters, hidden networks, WPA3-only and enterprise authentication remain unverified or unsupported.

### Next focus · first-time users

- Have an independent tester follow the [demo quickstart](README.md#try-the-dashboard-first) from a clean checkout. Record where the instructions or UI need explanation.
- Have a second administrator follow the first-boot guide, repeat the same profile on another host and compare ISO hashes. Record differences in CPU, QEMU and checkout permissions.
- Use the [first-run feedback template](.github/ISSUE_TEMPLATE/first-run.md) to improve errors and troubleshooting. Test keyboard navigation, narrow screens and larger fleets.

External audit retention, rate limiting, identity-provider integration and managed enrolment remain open. Test routed networks and larger groups of guests. Test firmware identifiers on diverse hardware and define organisational retention policies. Asset records persist until explicitly removed. They never replace per-boot pairing. Keep the standalone and disconnected paths covered.

## 0.2 and 0.3 foundations

The native x86-64 Archiso profile now builds the USB image directly from Arch packages with Syslinux and systemd-boot. The builder pins the package closure, checks builder tool versions and compares the installed package manifest against the lock. The pinned VM supplies these tools. Cross-host rebuilds and release signing remain future work.

The standard-library runtime now reports interface state, IPv4 addresses, memory, uptime, load, firmware and read-only disk inventory. The CLI describes module dependencies and usage. Console history includes progress, completion, failures and warnings. A dedicated unprivileged tty1 service handles expiring yes/no questions. Authenticated SSH users can opt into a temporary tmux workspace.

Boot-media evidence now includes the Archiso mount and UUID or label matches, with ambiguity reported for clones. Operation IDs isolate concurrent progress and outcomes. Optional offline OpenSSH signatures bind an operator decision to a boot, operation, exact proposal, choice and submission deadline. The live system records decisions without executing work. Local answers remain advisory. A message displayed by an agent must never count as approval.

Disposable BIOS and UEFI guests exercised these paths, including two network interfaces. The UEFI guest flagged a second copy of the virtual USB as ambiguous. Both guests continued from RAM after removal of all boot media and reported an unknown boot source. Next, test stacked storage in disposable VMs. Define structured plans with stable device identities and independent controller verification before connecting signed decisions to recovery actions.

Before installing on physical hardware, inventory the actual host, select targets by durable identity, identify protected media and verify the plan inside the installer. Keep lab-specific installation paths separate. Test Ubuntu network-only media delivery separately from the verified virtual DVD fallback.

## Work brought forward

- **0.5** includes an optional read-only diagnostics command for Linux resource pressure and failed services. Hardware health, stable disk selection and verified backups remain open.
- **0.7** includes validated administrator profiles, multiple login keys, a separate decision signer, hostnames, dashboard labels and optional SSH, workspace, decisions and diagnostics. Both examples share the same package lock. Per-profile package sets and administrator-supplied documentation remain open.
- **0.8** has a hybrid BIOS/UEFI ISO. A separate data partition, offline driver bundles and persistence choices remain open.

The project is still an alpha. Keep discovery separate from access control and preserve the local dashboard when disconnected. Recovery, VPN enrollment and installer execution remain outside the live CLI.
