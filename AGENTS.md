# Working on Outrider

Read README.md and ROADMAP.md. This is the **builder repository**. The guide shipped on the live system is runtime/AGENTS.md. Keep the two contexts separate.

- runtime/outrider is the local CLI and curses dashboard. usb-root.py injects files into the hardened image. build-usb and pack.sh assemble it. usb-check.sh checks the resulting filesystem.
- Run `python3 -m unittest discover -s tests -v` and `python3 test-safety.py`. Preview with a temporary state directory as described in the README.
- Never commit keys, unredacted logs, device inventories, raw images, build caches or local enrollment data. Keep per-admin configuration out of generic runtime code.
- Treat attached media and physical machines as inspection-only unless the user specifies the operation and target.
- Test image changes in disposable VMs. Keep local keys and generated media private.
