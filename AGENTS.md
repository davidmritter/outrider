# Working on Outrider

Read README.md and ROADMAP.md. This is the **builder repository**. The guide shipped on the live system is runtime/AGENTS.md. Keep the two contexts separate.

- runtime/outrider is the local CLI and curses dashboard. build-usb stages the native archiso/ profile with stage-profile.py and runs mkarchiso. usb-check.sh verifies the built image. Keep all keys outside archiso/. Use package-lock.py update only for deliberate updates. Verify two clean builds with the same public keys and test BIOS and UEFI before publishing a lock change.
- Run `python3 -m unittest discover -s tests -v` and `python3 test-safety.py`. Preview with a temporary state directory as described in the README.
- Never commit keys, unredacted logs, device inventories, raw images, build caches or local enrollment data. Keep per-admin configuration out of generic runtime code.
- Treat attached media and physical machines as inspection-only unless the user specifies the operation and target.
- Test image changes in disposable VMs. Keep local keys and generated media private.
