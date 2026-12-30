"""Correlate Archiso evidence with whole devices without opening media."""
from pathlib import Path


def identify(devices, cmdline, mounts):
    selectors = set()
    for token in cmdline.split():
        key, _, value = token.partition("=")
        if key == "archisosearchuuid" and value:
            selectors.add(("uuid", value))
        elif key == "archisolabel" and value:
            selectors.add(("label", value))
    mounted = {fields[2] for line in mounts.splitlines()
               if len(fields := line.split()) >= 5 and fields[4] == "/run/archiso/bootmnt"}
    candidates = []

    def evidence(node):
        reasons = {key for key, value in selectors if node.get(key) == value}
        if node.get("maj:min") in mounted:
            reasons.add("mount")
        for child in node.get("children", []):
            reasons.update(evidence(child))
        return reasons

    for device in devices:
        reasons = evidence(device)
        if reasons:
            candidates.append({key: device.get(key) for key in
                               ("name", "type", "serial", "wwn", "tran", "size")} |
                              {"evidence": sorted(reasons)})
    if not candidates:
        status = "unknown"
    elif len(candidates) > 1:
        status = "ambiguous"
    elif "mount" in candidates[0]["evidence"]:
        status = "mounted"
    else:
        status = "candidate"
    return dict(status=status, candidates=candidates)


def boot_media(devices):
    def read(name):
        try:
            return Path(name).read_text(errors="replace")
        except OSError:
            return ""
    return identify(devices, read("/proc/cmdline"), read("/proc/self/mountinfo"))
