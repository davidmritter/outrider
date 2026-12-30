"""Preserve Archiso permissions and xattrs via squashfs-tools pseudo files."""
import base64, pathlib, shutil, subprocess, sys
P=pathlib.Path
key=P('../run/usb.pub').read_text().strip()
if not key.startswith('ssh-ed25519 ') or '\n' in key: sys.exit('Invalid public key')
shadow=subprocess.check_output(['sqfscat','airootfs.sfs','etc/shadow']).decode()
if not shadow.startswith('root::'): sys.exit('Unexpected shadow format')
files={
 'etc/hostname':('644','outrider\n'),
 'etc/shadow':('400',shadow.replace('root::','root:!:')),
 'root/.ssh/authorized_keys':('600',key+'\n'),
 'etc/issue':('644',r"""
Outrider    |    SSH inventory and recovery
IPv4   \4
"""),
 'etc/ssh/sshd_config.d/10-archiso.conf':('600','''PermitRootLogin prohibit-password
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
DisableForwarding yes
PermitUserEnvironment no
MaxAuthTries 3
LoginGraceTime 30
AllowUsers root
HostKey /etc/ssh/ssh_host_ed25519_key
'''),
 'etc/cloud/cloud-init.disabled':('644','disabled\n'),
 'etc/systemd/system/outrider-display.service':('644','''[Unit]
Description=Display the temporary SSH fingerprint
After=sshd.service
Wants=sshd.service
Before=getty@tty1.service
[Service]
Type=oneshot
ExecStart=/usr/local/bin/outrider-display
'''),
 'usr/local/bin/outrider-display':('755','''#!/bin/bash
set -eu
key=/etc/ssh/ssh_host_ed25519_key.pub
fp=$(ssh-keygen -lf "$key" | awk '{print $2}')
printf 'ED25519  %s\\nVerify this fingerprint on the controller. No automatic disk writes.\\n\\n' "$fp" >> /etc/issue
''')
}
runtime = P('../runtime')
files.update({
 'etc/systemd/system/getty@tty1.service.d/20-outrider.conf': ('644', '[Unit]\nConditionPathExists=!/usr/local/bin/outrider\n'),
 'AGENTS.md': ('644', (runtime/'AGENTS.md').read_text()),
 'etc/motd': ('644', 'Outrider | Run outrider help or read /AGENTS.md before acting.\n'),
 'usr/local/bin/outrider': ('755', (runtime/'outrider').read_text()),
 'usr/local/bin/outrider_events.py': ('644', (runtime/'outrider_events.py').read_text()),
 'usr/local/bin/outrider_view.py': ('644', (runtime/'outrider_view.py').read_text()),
 'usr/local/bin/outrider_decisions.py': ('644', (runtime/'outrider_decisions.py').read_text()),
 'usr/local/bin/outrider_media.py': ('644', (runtime/'outrider_media.py').read_text()),
 'etc/systemd/system/outrider-dashboard.service': ('644', (runtime/'outrider-dashboard.service').read_text()),
})
approver = P('../run/approver.pub')
if approver.exists():
    pub = approver.read_text().strip()
    parts = pub.split()
    if len(parts) < 2 or parts[0] != 'ssh-ed25519' or '\n' in pub:
        sys.exit('Expected a single Ed25519 approver public key')
    raw = base64.b64decode(parts[1], validate=True)
    if len(raw) != 51 or not raw.startswith(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20'):
        sys.exit('Invalid approver key')
    if raw == base64.b64decode(key.split()[1]):
        sys.exit('Use a decision key separate from the SSH login key')
    files['etc/outrider-approvers'] = ('644', 'operator ssh-ed25519 ' + parts[1] + '\n')
skip=set(files)|{'etc/outrider-approvers','etc/systemd/system/getty.target.wants/getty@tty1.service','etc/systemd/system/getty@tty1.service.d/autologin.conf','root/.automated_script.sh','root/.zlogin'}
# Older prepared filesystems may still contain the lab-only inventory helper.
skip.update({'usr/local/bin/pilot-inventory', 'usr/local/bin/outrider-inventory'})
with open('live.pf','rb') as src,open('usb.pf','wb') as dest:
    for line in src:
        if line==b'#\n': break
        if line.split(b' ',1)[0].decode(errors='replace') not in skip:
            dest.write(line)
    else: sys.exit('No pseudo file data marker')
    for i,(path,(mode,data)) in enumerate(files.items()):
        P(f'usb/file{i}').write_text(data)
        dest.write(f'{path} f {mode} 0 0 cat usb/file{i}\n'.encode())
    dest.write(b'root/AGENTS.md s 777 0 0 /AGENTS.md\n')
    dest.write(b'etc/systemd/system/multi-user.target.wants/outrider-dashboard.service s 777 0 0 ../outrider-dashboard.service\n')
    dest.write(b'etc/systemd/system/multi-user.target.wants/outrider-display.service s 777 0 0 ../outrider-display.service\n')
    dest.write(b'#\n')
    shutil.copyfileobj(src,dest,4<<20)
