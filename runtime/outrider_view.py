"""Compose bounded console rows without trusting device or message text."""
import datetime
import math
import textwrap
import time

from outrider_events import clean


def network(info):
    links = info.get("interfaces")
    if links is None:
        return "Network probe unavailable"
    if not links:
        return "No non-loopback interfaces"
    def summary(link):
        address = ", ".join(link["ipv4"]) or "no IPv4"
        return clean(f"{link['name']} {link['state']}  {address}")
    return "   |   ".join(map(summary, sorted(links, key=lambda link: not link["ipv4"])))


def layout(info, disks, state, width, height, version, local=False, offset=0):
    """Return styled rows and the ID of a fully visible, answerable prompt."""
    w = max(1, width - 1)
    rows = []

    def add(text, style="plain"):
        if len(text) > w:
            text = text[:max(0, w-3)] + "..."[:w]
        rows.append((text, style))

    add(f" {clean(info.get('label', 'OUTRIDER'))}   {version}   {clean(info['host'])}   "
        f"up {datetime.timedelta(seconds=info['uptime_seconds'])}", "title")
    if w < 39 or height < 10:
        add(" Enlarge to 40 x 10", "warning")
        add(" " + network(info))
        add(" Agent: " + state["operation"])
        if state.get("request"):
            add(" Question: " + state["request"]["status"], "warning")
        return rows[:height], None

    add(" " + network(info))
    add(f" SSH {info['ssh']}   {info['firmware']}   RAM copy "
        + ("yes" if info["ram_copy"] else "unconfirmed"))
    if info["ssh"] != "disabled by profile":
        for part in textwrap.wrap(info["fingerprint"], w-1):
            add(" " + part, "identity")

    if wifi := info.get("wifi"):
        add(" Wi-Fi " + clean(wifi), "identity")
    if mdns := info.get("mdns"):
        hint = "" if mdns["interfaces"] else "   (unconfirmed)"
        add(" mDNS " + clean(mdns["hostname"]) + hint, "identity")

    link = info.get("controller")
    if link:
        add(f" Controller {clean(link['state'])}   {clean(link['id'])}", "identity")
        if assignment := link.get("assignment"):
            name = assignment["asset"] or assignment["match"]
            add(f" Asset {clean(name)}   Purpose source {clean(assignment['source'])}")
        if link["purpose"]:
            add(" Purpose (advisory) | " + clean(link["purpose"]))

    request = state.get("request")
    visible = None
    if request and request["status"] == "pending":
        prompt = textwrap.wrap(request["text"], w-3)
        if height >= len(rows) + len(prompt) + 5:
            remaining = max(0, math.ceil(request["deadline"] - time.monotonic()))
            add(f" AGENT QUESTION   |   {remaining}s left", "warning")
            for line in prompt:
                add(" > " + line)
            if local:
                visible = request["id"]
                add(" Y yes   N no   |   advisory only", "warning")
            else:
                add(" Awaiting answer on tty1", "warning")
        else:
            add(" Question pending - enlarge terminal", "warning")
    elif request:
        add(" Question: " + request.get("answer", request["status"]) + "   |   advisory only")

    if height - len(rows) >= 8:
        add(f" RAM {info['used_mib']} / {info['memory_mib']} MiB   "
            f"Load 1m {info['load']}   CPU threads {info['cpus']}")
        media = (disks or {}).get("boot_media", {})
        names = ", ".join(clean(d["name"]) for d in media.get("candidates", []))
        add(f" STORAGE   |   Boot {media.get('status', 'unknown')} {names}   |   inspection only",
            "section")
        devices = [] if disks is None else [d for d in disks["blockdevices"] if d["type"] in ("disk", "rom")]
        limit = min(5, max(1, height - len(rows) - 6))
        if not devices:
            add(" Inventory unavailable" if disks is None else " No disks reported")
        for d in devices[:limit]:
            add(f" {clean(d['name']):<10} {int(d['size'])/2**30:7.1f} GiB  "
                f"{clean(d['tran'] or '-'):<5}  {'RO' if d['ro'] else 'RW'}  {clean(d['model'] or '-')}")
        if len(devices) > limit:
            add(f" + {len(devices)-limit} more   |   outrider inventory")

    active = [v for v in state.get("operations", {}).values() if v["phase"] == "running"]
    phase = state.get("phase", "idle")
    show_global = not active or phase != "idle"
    if active and height - len(rows) >= (6 if show_global else 2):
        add(f" RUNNING   |   {len(active)}   |   outrider operations", "section")
        room = max(1, height - len(rows) - (4 if show_global else 2))
        for item in active[:min(5, room)]:
            progress = "-" if item["percent"] is None else str(item["percent"]) + "%"
            decision = item.get("decision", {}).get("status")
            badge = f" [decision {decision}]" if decision else ""
            detail = item["text"] if item["text"] != item["title"] else ""
            add(f" {item['id'][:8]}  {progress:>4}{badge}  {item['title']}  {detail}",
                "warning" if decision in ("pending", "denied") else "plain")

    if show_global:
        n = state["percent"]
        add(" GLOBAL REPORT   |   " + phase.upper() + (f"   {n}%" if n is not None else ""),
            "warning" if phase == "failed" else "section")
        add(" " + state["operation"])
        if n is not None and height - len(rows) >= 4:
            add(" [" + ("#" * (n*(w-3)//100)).ljust(w-3, "-") + "]", "identity")

    history = []
    for event in state["messages"]:
        prefix = " " + event["time"] + " "
        label = f"[{event['op'][:8]}] " if event.get("op") else ""
        for line in textwrap.wrap(label + event["text"], w-len(prefix)-2):
            history.append((prefix + ("! " if event["warning"] else "  ") + line,
                            "warning" if event["warning"] else "plain"))
            prefix = " " * len(prefix)
    room = height - len(rows) - 2
    if room > 0:
        offset = min(offset, max(0, len(history)-room))
        end = len(history)-offset
        add(" EVENTS   |   local time" + (f"   -{offset} lines" if offset else ""), "section")
        rows.extend(history[max(0, end-room):end] or [(" No messages this boot.", "plain")])
        rows.extend([("", "plain")] * (height-len(rows)-1))
    if len(rows) < height:
        add(" Up/Down history   End live   Q quit", "section")
    return rows[:height], visible
