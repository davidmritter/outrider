"use strict";
const $ = selector => document.querySelector(selector);
const pages = {list:"Boots", "asset-list":"Assets", roles:"Access", audit:"Audit"};
const dialog = $("dialog");
let token = location.hash.slice(1);
history.replaceState(null, "", "/");
let user, page, busy = false, changes = true;
const allowed = action => user.permissions.includes(action);
const date = value => new Date(value * 1000).toLocaleString();

function node(tag, text, style) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (style) el.className = style;
  return el;
}

function button(title, click, style) {
  const el = node("button", title, style);
  el.onclick = click;
  return el;
}

function notice(text, error = false) {
  $("#status").textContent = text;
  $("#status").className = error ? "error" : "";
}

async function api(action, fields = {}) {
  const response = await fetch("/api", {
    method:"POST", credentials:"omit", redirect:"error",
    headers:{"Content-Type":"application/json", Authorization:"Bearer " + token},
    body:JSON.stringify({action, ...fields})
  });
  const data = await response.json();
  if (response.status === 401) token = "";
  if (!response.ok) throw new Error(data.error || "Dashboard unavailable");
  return data;
}

function edit(action, args, title, description, fields = {}) {
  if (busy) return;
  $("#title").textContent = title;
  $("#description").textContent = description;
  $("#fields").replaceChildren();
  $("#error").textContent = "";
  $("#submit").textContent = title;
  for (const [name, label] of Object.entries(fields)) {
    const wrap = node("label", label);
    const input = node(name === "role" ? "select" : "input");
    if (name === "role") {
      for (const role of ["viewer","operator","auditor","admin"]) input.add(new Option(role, role));
    }
    input.name = name;
    input.required = !["uuid","serial"].includes(name);
    if (name === "purpose") input.maxLength = 160;
    wrap.append(input);
    $("#fields").append(wrap);
  }
  $("form").onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    const values = Object.fromEntries(new FormData(event.target));
    if (action === "pair" && values.id.trim() !== args.id) {
      $("#error").textContent = "ID does not match this boot. Check the console.";
      return;
    }
    for (const key in values) if (!values[key]) delete values[key];
    busy = $("#submit").disabled = true;
    try {
      await api(action, {...values, ...args});
      dialog.close();
      notice("Controller updated.");
    } catch (error) {
      $("#error").textContent = error.message;
      if (!token || error.message === "Permission denied") {
        dialog.close();
        notice(error.message, true);
        if (!token) reset();
      }
      else return;
    } finally {
      busy = $("#submit").disabled = false;
    }
    refresh();
  };
  dialog.showModal();
}

function card(title, badge, color, details, description, subject) {
  const row = node("article");
  const head = node("div");
  head.append(node("span", badge, "mark " + color), node("h2", title));
  if (subject && subject !== title) head.append(node("code", subject));
  head.dataset.key = subject || title;
  const body = node("div");
  body.append(node("b", details), node("p", description));
  const actions = node("div", "", "row");
  row.append(head, body, actions);
  $("#records").append(row);
  return (action, args, label, message, fields, style) => {
    if (allowed(action)) actions.append(button(label, () => edit(action,args,label,message,fields), style));
  };
}

function boot(b) {
  const s = b.summary, a = b.assignment;
  const status = !b.online ? "Offline" : b.paired ? "Online" : "Pending";
  const info = [s.firmware, s.version, s.cpus && s.cpus + " CPUs",
    s.memory_mib && s.memory_mib + " MiB", ...(s.ipv4 || []),
    a && "Asset " + (a.asset || a.match), a?.source === "asset" && "Default purpose", "Seen " + date(b.last_seen)];
  const add = card(s.hostname || (b.paired ? "Paired boot" : "Awaiting pairing"),
    status, status.toLowerCase(), b.purpose || "No purpose assigned",
    info.filter(Boolean).join(" · "), b.id);
  const args = {id:b.id};
  if (!b.paired && b.online) {
    add("pair",args,"Pair","Enter the full boot ID shown on the machine’s console.",{id:"Console ID"},"primary");
  }
  if (b.paired) {
    add("assign",args,"Set purpose","Advisory for boot " + b.id + " only.",{purpose:"Purpose"},"primary");
    if (b.purpose && a?.source !== "asset") add("clear",args,"Clear","Remove the boot override for " + b.id + "? An asset purpose can still apply.");
    if (b.online && a?.match === "unknown") add("asset-add",{boot:b.id},"Enroll","Save reported identifiers for " + b.id + ". Verify the machine first.",{name:"Asset name"});
  }
  add("forget",args,"Forget","Delete registration " + b.id + "? A running guest can register again.",{},"danger");
}

function asset(a) {
  const args = {name:a.name};
  const add = card(a.name, "Asset", "offline", a.purpose || "No default purpose",
    "Matched by " + a.identifiers.join(" and "), a.name);
  add("asset-assign",args,"Set default","For paired boots matching " + a.name,{purpose:"Purpose"},"primary");
  if (a.purpose) add("asset-clear",args,"Clear","Clear the default purpose for " + a.name + "?");
  add("asset-remove",args,"Remove","Delete " + a.name + " and its default purpose?",{},"danger");
}

function render(rows) {
  $("#records").replaceChildren();
  $("#summary").replaceChildren();
  const tools = $("#tools");
  tools.replaceChildren();
  if (page === "list") {
    const counts = {Online:0, Pending:0, Offline:0};
    for (const b of rows) counts[!b.online ? "Offline" : b.paired ? "Online" : "Pending"]++;
    for (const [label,count] of Object.entries(counts)) {
      const item = node("div", label, label.toLowerCase());
      item.append(node("b", count));
      $("#summary").append(item);
    }
    tools.append(node("p","Refreshes every 15 seconds. Purposes are advisory and run no commands."));
    rows.sort((a,b) => Number(b.online)-Number(a.online) || Number(a.paired)-Number(b.paired)).forEach(boot);
  } else if (page === "asset-list") {
    if (allowed("asset-add")) tools.append(button("Add asset", () => edit("asset-add",{},"Add asset",
      "Provide a system UUID, serial number or both.",{name:"Name",uuid:"System UUID",serial:"Serial number"}),"primary"));
    rows.forEach(asset);
  } else if (page === "roles") {
    tools.append(button("Set role", () => edit("grant",{},"Set role","This replaces any current role immediately.",
      {user:"Linux username",role:"Role"}),"primary"));
    for (const u of rows) {
      const add = card(u.username,u.role,"offline","Local account",null,"UID " + u.uid);
      add("revoke",{user:u.username},"Revoke","Remove access for " + u.username + "?",{},"danger");
    }
  } else {
    tools.append(node("b", changes ? "Changes and failed requests" : "All events"),
      button(changes ? "Include successful reads" : "Hide successful reads", () => {
        if (!busy) {
          changes = !changes;
          refresh(page);
        }
      }), button("Latest", () => refresh(page)));
    if (rows.length > 25) {
      const older = rows[24].seq;
      tools.append(button("Older", () => refresh(page, older)));
    }
    for (const e of rows.slice(0,25)) card(e.action,e.outcome,e.outcome === "ok" ? "online":"pending",
      e.actor + (e.role ? " · " + e.role : ""),date(e.timestamp) + " · #" + e.seq,e.target);
  }
  if (!rows.length) $("#records").append(node("article",page === "list" ?
    "No registrations yet. Boot a controller-enabled image to see it here." : "No records here yet."));
}

function reset() {
  for (const id of ["nav","#summary","#tools","#records","#account","#time"]) $(id).replaceChildren();
  $("h1").textContent = "Controller";
  $("#refresh").hidden = $("#close").hidden = !token;
}

async function refresh(next = page, cursor) {
  if (busy || dialog.open || !token) return;
  busy = true;
  try {
    user = (await api("whoami")).result;
    const tabs = Object.keys(pages).filter(allowed);
    page = tabs.includes(next) ? next : tabs[0];
    const rows = (await api(page, page === "audit" ? {before:cursor, limit:26, changes:Number(changes)} : {})).result;
    const focused = document.activeElement;
    const subject = el => el.closest("article")?.firstChild.dataset.key;
    const previous = subject(focused);
    reset();
    for (const tab of tabs) {
      const link = button(pages[tab], () => { notice(""); refresh(tab); });
      if (tab === page) link.setAttribute("aria-current","page");
      $("nav").append(link);
    }
    $("#account").textContent = user.username + " · " + user.role;
    $("h1").textContent = pages[page];
    $("#time").textContent = "Updated " + new Date().toLocaleTimeString();
    render(rows);
    if (page === "audit" && cursor) window.scrollTo(0,0);
    if (focused.tagName === "BUTTON" && !focused.isConnected) {
      const replacement = [...document.querySelectorAll("button")].find(el =>
        el.textContent === focused.textContent &&
        subject(el) === previous);
      (replacement || $("#refresh")).focus({preventScroll:true});
    }
    if ($("#status").className && $("#status").textContent !== "Permission denied") notice("");
  } catch (error) {
    reset();
    notice(error.message, true);
  } finally {
    busy = false;
  }
}

$("#refresh").onclick = () => { notice(""); refresh(); };
$("#cancel").onclick = () => dialog.close();
$("#close").onclick = async () => {
  if (busy) return;
  busy = true;
  try {
    await api("close");
    notice("Session ended. Stop web with Ctrl+C.");
  } catch {
    notice("Disconnected. Stop web with Ctrl+C to invalidate this session.",true);
  }
  token = "";
  reset();
};

async function checkAccess() {
  try {
    const current = (await api("whoami")).result;
    if (!token || current.role === user.role) return;
    dialog.close();
    notice("Your controller role changed.");
    refresh();
  } catch (error) {
    dialog.close();
    reset();
    notice(error.message, true);
  }
}

async function start() {
  try {
    const session = await api("open");
    token = session.session;
    $("#demo").hidden = !session.demo;
    notice("");
    await refresh();
    setInterval(() => {
      if (document.hidden || busy) return;
      if (page === "list" && !dialog.open) refresh();
      else if (user && token) checkAccess();
    },15000);
  } catch (error) {
    notice(error.message,true);
  }
}
start();
