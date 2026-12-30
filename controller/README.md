# Outrider Controller

This optional alpha service accepts outbound HTTPS check-ins on a trusted management network. The local operator CLI and agents on the controller can watch boots and assign advisory purposes. Existing profiles do not contact it. SSH access, signed decisions and provisioning remain separate.

## Web dashboard

To try a synthetic fleet first, run `./controller/outrider_controller.py web --demo` from the checkout on Linux with Python 3.10+ and SQLite. It creates a temporary controller, ignores the real socket and state, and simulates check-ins. Stop with Ctrl+C to remove the temporary directory.

For live use, [start the controller](#start-a-controller) with the same version of the code. In a separate terminal on the controller host, run these commands as the Linux operator who will use the browser.

```sh
./controller/outrider_controller.py whoami
./controller/outrider_controller.py web
```

If the service uses a custom management socket, put `--socket /path/to/control.sock` before both subcommands. If access fails, check that the service is running, the socket is accessible and your account has a [role](#roles). Restart an older service after upgrading so it understands reverse audit pagination.

Open the printed link on the same machine within five minutes. It grants access as the launching account. Keep it private. The browser removes the single-use fragment and keeps the session token in memory for up to eight hours. Use the dashboard’s **Refresh** button. Reloading the browser loses the session. Choose **End session** to invalidate it, then Ctrl+C to stop the listener. Run the command again for a fresh link.

- **Boots** refreshes every 15 seconds while visible and pauses updates during editing. Check the full ID on the target console before pairing. Allow a few heartbeats for the summary and advisory purpose to appear. A purpose never starts work.
- **Assets** lists persistent matches and default purposes. Admins can enroll a verified boot reporting identifiers or register an asset in advance. Clearing a boot override restores any applicable asset default.
- **Access** lets admins review Linux account grants, replace roles and revoke access. Every operation goes through the existing authenticated socket. A change takes effect on the next request.
- **Audit** starts with changes and failed requests, newest first. Choose **Include successful reads** to see everything, including automatic refreshes. The filter only affects display. Refreshes add audit rows, so close idle sessions and plan storage accordingly.

The web command listens only on HTTP at `127.0.0.1` on an automatic port (or `web --port 8765`). Use a trusted local browser. Keep this single-user alpha listener off shared networks and reverse proxies. Neither the guest image nor `serve` starts a web dashboard. The HTTPS check-in port remains separate.

## Operator authentication

The controller uses local Linux accounts. Its management socket reads [kernel peer credentials](https://man7.org/linux/man-pages/man7/unix.7.html) and checks the UID and account name against a stored role on every operation. The client sends no passwords, API tokens or trusted username. The HTTPS listener accepts guest check-ins only. A guest's boot identity, an SSH login on the guest and a controller account are independent.

The service must be running for management commands. Only the service account runs `init` and `serve`. Keep that account, the controller installation, its TLS key and its SQLite state separate from delegated users. Anyone able to change the service code or database can bypass these controls. Local root remains trusted.

### Upgrade from 0.4.3

Stop the old controller, back up the private state directory and restrict it to its owner (mode 0700). From the service account run `./controller/outrider_controller.py init USER` once with the existing Linux account that should be the first administrator. This adds the roles and audit tables without dropping boots or assets. Run the new server against that same state. Existing guests use the same check-in protocol. Retire older direct-database CLI copies.

### Roles

| Role | Permissions |
| --- | --- |
| `viewer` | List and watch boot records, including summaries and purposes. List assets. |
| `operator` | Viewer permissions plus pair, assign and clear individual boots. |
| `auditor` | Read the audit history without access to live inventories or purposes. |
| `admin` | All operations, including user grants, revocation, forgetting boots and managing persistent assets and purposes. |

Every granted account can use `whoami`. An unassigned account has no permissions. A grant replaces the previous role. Removing or demoting the last administrator is refused. Keep a second administrator, revoke grants before deleting or reusing OS accounts, and give agents their own least-privileged accounts. A watch checks the grant again every two seconds and stops on revocation.

### Delegate to multiple users

By default the socket is private at `STATE/control.sock`. For a team, provision a separate directory such as `/run/outrider-ops` owned by the service user with group `field` and mode 0710. Recreate it on boot. Its parent directories must permit traversal, and operators must not have write access to the socket directory. The service account must be able to set the socket's group. Add intended users to that OS group. Group access allows connecting, while a controller grant determines what the account can do.

Start the service with `--socket /run/outrider-ops/control.sock` before `serve` and `--group field` after it. For example, after preparing the state and certificates as below, run the following under the service account.

```sh
./controller/outrider_controller.py --socket /run/outrider-ops/control.sock \
  serve --group field --bind 192.0.2.10 --port 8443 \
  --cert run/controller/controller.crt --key run/controller/server.key
```

From a separate administrator login, substitute real account names and use the same socket for all management commands.

```sh
ctl=./controller/outrider_controller.py
sock=/run/outrider-ops/control.sock
"$ctl" --socket "$sock" whoami
"$ctl" --socket "$sock" grant tech operator
"$ctl" --socket "$sock" grant monitor viewer
"$ctl" --socket "$sock" grant reviewer auditor
"$ctl" --socket "$sock" roles
"$ctl" --socket "$sock" audit --after 0 --limit 100
"$ctl" --socket "$sock" revoke monitor
```

### Audit history

Audit entries include a sequence number, Unix time, caller UID, account, role, action, target where applicable and outcome (`ok`, `denied` or `failed`). Use the last sequence number with `audit --after N` for ascending pages of up to 1000 entries. Audit reads are themselves recorded after the returned snapshot. Store exports privately.

Successful changes and their audit records commit together. Rejected management calls, new guest registrations, guest reconnects and malformed bearer credentials are also recorded. A successful watch records its start, not every poll. Normal heartbeats, local CLI parsing errors, OS-level socket refusals and TLS handshake failures are outside this log. Guest events carry no authenticated operator identity. Targets may include asset names or boot IDs. The log omits credentials, raw inventories, purpose text and raw serials and UUIDs.

This is a local SQLite history. It has no automatic rotation or independent tamper protection. Monitor free space, restrict backups, and arrange external retention before sensitive deployments. A service crash can leave a socket file. Verify the service is stopped and the path is the intended stale socket before removing it.

## Start a controller

Use Linux with Python 3.10+, SQLite and TLS. The following single-account example uses the private socket. For team access, follow the delegation instructions above. Run as a dedicated unprivileged account. Work from the repository root, or pass the same absolute `--state DIRECTORY` **before** each subcommand. The default state directory is `run/controller` relative to the working directory. Restrict it to the controller account. Local write access to the database confers administrative control.

For a lab, replace the example DNS name and bind address with values reachable from the guests. Use OpenSSL to create a short-lived self-signed certificate on the server, or use a server chain and a dedicated CA issued by your organisation. Keep the private key on the server. Check guest clocks and the certificate's DNS or IP subject alternative name.

```sh
umask 077
mkdir -p run/controller
# First start only. For team deployments substitute the first administrator's account.
./controller/outrider_controller.py init "$(id -un)"
openssl req -x509 -newkey rsa:3072 -nodes -days 7 \
  -subj /CN=controller.example.org -addext 'subjectAltName=DNS:controller.example.org' \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -keyout run/controller/server.key -out run/controller/controller.crt
./controller/outrider_controller.py serve --bind 192.0.2.10 --port 8443 \
  --cert run/controller/controller.crt --key run/controller/server.key
```

The default bind address is loopback. Restrict access to the intended network. The Python server is intended for small trusted labs. It accepts new pending identities without prior enrolment, limits concurrent requests to 32 and pending records to 256, and has no enterprise rate limiting. Operator roles apply only to the local management socket. Do not expose it directly to the public internet.

## Build media

Copy just the public trust certificate to the builder over a trusted channel. Place it at `run/field/controller.crt` alongside your profile. For a CA-issued server certificate use its dedicated CA certificate. Supply a single standard PEM certificate. Use a DNS name or IPv4 address and optional port in the HTTPS URL, with no path, query or credentials.

```sh
mkdir -p run/field
cp examples/controller.json run/field/profile.json
# Set the URL in profile.json and place controller.crt beside it.
./build-usb --profile run/field/profile.json
./usb-check.sh --profile run/field/profile.json
```

The [example](../examples/controller.json) runs without SSH. Add the `controller` module and matching settings to an existing assisted profile to use both. Only the check-in client and public trust material belong on the ISO. The controller service, database and TLS private key stay on the management system.

## Pair and assign

1. Boot the guest. Compare the **entire 24-character ID** on its local dashboard with a pending record from `list`. Alternatively use `outrider controller` over independently fingerprint-verified SSH. A hostname or source address is insufficient.
2. On the controller, use the verified ID for that boot. Pairing permits reporting and assignment only. Treat every reported value as a claim from the guest.
3. Watch for a summary and the purpose on the intended dashboard. The guest can take two successful check-ins after pairing to publish its summary. Keep private details out of the purpose. It appears on a physical screen and in the registry.

```sh
ctl=./controller/outrider_controller.py
"$ctl" list
read -r id
"$ctl" pair "$id"
"$ctl" assign "$id" 'INC-4821 Review backup requirements with the operator'
"$ctl" watch
```

`watch` prints a JSON array immediately and on changes, polling every two seconds. Heartbeat timestamp changes alone do not trigger output. Stop with Ctrl-C. Agents should check `online`, `paired` and the exact boot ID before using any context. `list` includes the server's `last_seen` in Unix seconds. Use `clear ID` to remove a boot override and `forget ID` to remove a pairing and its record. A running guest can appear again as pending. Neither command disables an existing SSH connection.

## Persistent assets and pre-boot purposes

Set `"share_asset": true` inside the profile's `controller` object and rebuild. This setting defaults to false, independently of hardware totals and IPv4 reporting. Upgrade the controller before enabling it. Only opted-in images include the isolated DMI reader. Missing firmware information leaves the dashboard and pairing usable.

On the controller, register a named asset from the manufacturer's **system** UUID, system serial, or both. Use the identifiers as reported by Linux DMI (`product_uuid` and `product_serial`). Check vendor records independently. Use both when available. Give each asset a unique name, starting with a letter or digit and using up to 48 letters, digits, dots, underscores or hyphens.

```sh
ctl=./controller/outrider_controller.py
"$ctl" asset-add LT-00452 --serial DEMO-00452 --uuid 32d95b43-17ce-4857-861f-a029daca1220
"$ctl" asset-assign LT-00452 'INC-4821 Review backup requirements with the operator'
"$ctl" asset-list
```

Boot the machine and pair the new ID as described above. Registration does not skip pairing. After the next report, check `assignment.match`, `assignment.asset` and `assignment.source` in `list`, `watch` or the guest's `outrider controller`. The guest obtains its current assignment on each successful report. A controller snapshot shows the current decision and does not confirm delivery.

If no trusted inventory is available, verify a paired machine independently, wait for its first summary, then use `asset-add NAME --boot ID` to enroll all available identifiers. This alternative requires a live, paired boot with unique evidence. Existing asset names and registered identifiers cannot be reused.

| Match | Meaning |
| --- | --- |
| `matched` | All registered identifiers agree and no other live paired boot reports a required identifier. |
| `missing` | No usable identifiers or some required evidence is absent. |
| `unknown` | No registered identifiers matched. |
| `conflict` | Evidence disagrees or points to multiple assets. |
| `duplicate` | Multiple live boots claim the same required evidence. |

Only a unique match receives an asset purpose. A clone can be detected only after it reports. Both guests lose the automatic purpose on their next successful check-in while the collision persists. A quick reboot can also create a temporary duplicate until the previous heartbeat expires. A single spoofed identifier can look valid. Verify ownership independently and keep sensitive details out of assignments.

- `assign ID TEXT` overrides the asset purpose for that boot. `clear ID` removes the override and restores any eligible asset purpose. The source is `boot`, `asset` or `none`.
- `asset-clear NAME` ends the persistent assignment. Clear completed tickets explicitly. Purposes remain in effect across boots until changed or cleared.
- `asset-remove NAME` deletes the asset and its assignment. Re-register after hardware replacement. `forget ID` removes only one boot record. Existing boot summaries expire separately.
- Identifiers are normalized and fingerprinted with SHA-256 before transmission after pairing. Raw DMI values stay off the wire. Fingerprints are stable, linkable and potentially guessable. Treat them as sensitive inventory. Explicit CLI identifiers can appear in shell history. Use a trusted controller account and protect database backups. No hardware identifier authenticates a machine or authorizes work.

## Protocol and limits

- At boot the client generates a random 256-bit bearer credential. The credential stays in a mode-0600 file in volatile storage across service restarts. The controller receives it through certificate-verified TLS and stores only its SHA-256 digest. The first 24 hex characters identify the boot. A new boot requires new pairing. No permanent device identity or hardware attestation is implied.
- Every ten seconds the client sends `POST /v1/check-in` with bearer authentication and a JSON object. There are no network management endpoints. Before pairing it sends an empty object. The server also sees network connection metadata. Paired reports include configured hostname, Outrider version and firmware mode. `share_hardware` adds CPU count and total memory in MiB. `share_ipv4` adds up to 16 global-scope IPv4 addresses. Both default to false. The service sends no disk inventory, serial numbers, keys for login or agent messages.
- Replies contain `paired` and `purpose`, with `assignment` for opted-in paired asset reports. Purposes are up to 160 printable ASCII characters. They never execute, approve actions, open a tunnel or imply access. Read the full text in `outrider controller` or `outrider status` if the dashboard truncates it.
- A failed exchange hides the local purpose. Check-ins resume automatically. The registry marks a boot offline after 35 seconds without a heartbeat. Offline summaries and assignments are historical. Pending records expire after two minutes without contact and paired records after 24 hours. Expired rows are hidden and removed on the next check-in. Protect the database and backups as potentially sensitive data.
