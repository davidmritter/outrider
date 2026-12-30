"""Normalize DMI system identifiers identically on the guest and controller."""
import hashlib
import json
from pathlib import Path
import re
import uuid


def fingerprint(kind, value):
    if not isinstance(value, str) or not value.isascii():
        raise ValueError("Invalid system identifier")
    value = value.strip().upper()
    if kind == "uuid":
        value = str(uuid.UUID(value))
        if len(set(value.replace("-", ""))) == 1:
            raise ValueError("Placeholder system UUID")
    elif kind == "serial":
        compact = re.sub("[^A-Z0-9]", "", value)
        if (not value.isprintable() or len(value) > 128 or len(compact) < 3
                or len(set(compact)) == 1 or compact in {
                    "TOBEFILLEDBYOEM", "UNKNOWN", "NONE", "DEFAULTSTRING", "NOTSPECIFIED",
                    "SYSTEMSERIALNUMBER", "SERIALNUMBER", "NOTAPPLICABLE", "NOTAVAILABLE",
                    "OEM", "123456789", "0123456789", "1234567890"}):
            raise ValueError("Missing or placeholder system serial")
    else:
        raise ValueError("Unknown identifier type")
    return hashlib.sha256(f"outrider-asset-v1:{kind}:{value}".encode("ascii")).hexdigest()


def collect(directory):
    result = {}
    for kind in ("uuid", "serial"):
        try:
            value = (directory / ("product_" + kind)).read_text(encoding="ascii")
            result[kind] = fingerprint(kind, value)
        except (OSError, ValueError):
            continue
    return result


if __name__ == "__main__":
    path = Path("/run/outrider-asset/claims.json")
    path.write_text(json.dumps(collect(Path("/sys/class/dmi/id"))))
