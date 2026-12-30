#!/usr/bin/env python3
"""Plan by default. Only write an explicitly selected, idle USB disk."""
import argparse, hashlib, json, os, stat, subprocess
from pathlib import Path
def check(ok, why):
    if not ok:
        raise SystemExit(why)
def validate(info, size):
    check(info['type']=='disk' and info['tran']=='usb' and info['rm'] and not info['ro'], 'Need a writable removable USB disk')
    check(info['serial'] and info['size'] >= size, 'Missing serial or insufficient capacity')
    for part in [info]+info.get('children',[]):
        if part is not info:
            check(part['type']=='part' and not part.get('children'), 'Active storage stack')
        check(not any(part['mountpoints']), 'Mounted or active swap')
def digest(f,n):
    h=hashlib.sha256()
    while n:
        b=f.read(min(n,4<<20))
        check(b,'Unexpected end of device or image')
        h.update(b)
        n-=len(b)
    return h.hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('usb', type=Path, help='whole /dev/disk/by-id/usb-… device')
    p.add_argument('--erase-serial', help='actually erase this exact USB serial')
    args=p.parse_args()
    path=args.usb
    check(path.parent==Path('/dev/disk/by-id') and path.name.startswith('usb-') and path.is_symlink(), 'Select by USB ID')
    node=path.resolve(strict=True)
    st=node.stat()
    check(stat.S_ISBLK(st.st_mode),'Need a block device')
    image=Path(__file__).resolve().parent/'cache'/'outrider-usb.iso'
    expected=Path(str(image)+'.sha256').read_text().split()[0]
    with image.open('rb') as src:
        n=os.fstat(src.fileno()).st_size
        check(n>0 and digest(src,n)==expected,'ISO checksum mismatch')
        info=json.loads(subprocess.check_output(['lsblk','-Jb','-o','NAME,TYPE,TRAN,MODEL,SERIAL,SIZE,RO,RM,MOUNTPOINTS',node]))['blockdevices'][0]
        validate(info,n)
        print(json.dumps(info,indent=2),flush=True)
        if args.erase_serial is None:
            print('Plan only. Writing will destroy all partitions on this disk.')
            return
        check(args.erase_serial==info['serial'],'Wrong serial')
        with os.fdopen(os.open(node,os.O_RDWR|os.O_EXCL|os.O_NOFOLLOW),'r+b',buffering=0) as out:
            check(os.fstat(out.fileno()).st_rdev==st.st_rdev and path.resolve()==node,'Device changed')
            check(subprocess.check_output(['lsblk','-dno','SERIAL',node],text=True).strip()==args.erase_serial,'Serial changed')
            src.seek(0)
            while chunk:=src.read(4<<20):
                check(out.write(chunk)==len(chunk),'Short write')
            os.fsync(out.fileno())
            os.posix_fadvise(out.fileno(),0,n,os.POSIX_FADV_DONTNEED)
            out.seek(0)
            check(digest(out,n)==expected,'Readback mismatch')
            print('Image verified. Power off or eject the USB before removal.')
if __name__=='__main__':
    main()
