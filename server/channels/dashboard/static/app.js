// Family dashboard (C9). Talks to the server over WebSockets only (contract 7.4).
const $ = (id) => document.getElementById(id);
const wsBase = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;
const LABELS = { stt: "Speech-to-text", llm: "LLM", twilio: "Twilio" };
const LANG_TAG = { hi: "hi-IN", en: "en-IN", mr: "mr-IN", ta: "ta-IN", te: "te-IN", kn: "kn-IN", bn: "bn-IN" };

let device = null;      // selected device id
let devWs = null;       // /ws/dashboard/<device>
let pendingApproval = null;
let takeover = false;
let hlTimer = null;
let lastHighlight = null;

function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function time(ts) { try { return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); } catch { return ""; } }
function clearMuted(list) { const m = list.querySelector(".muted"); if (m) m.remove(); }
function prepend(list, li, max = 200) { clearMuted(list); list.prepend(li); while (list.children.length > max) list.lastChild.remove(); }
function append(list, li, max = 200) { clearMuted(list); list.append(li); while (list.children.length > max) list.firstChild.remove(); list.scrollTop = list.scrollHeight; }
function notice(text) { $("notice").textContent = text || ""; if (text) setTimeout(() => { if ($("notice").textContent === text) $("notice").textContent = ""; }, 6000); }

function speak(text, lang) {
  if (!("speechSynthesis" in window) || !text) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = LANG_TAG[lang] || "hi-IN";
  const v = speechSynthesis.getVoices().find((v) => v.lang === u.lang) || speechSynthesis.getVoices().find((v) => v.lang.startsWith(u.lang.slice(0, 2)));
  if (v) u.voice = v;
  speechSynthesis.speak(u);
}

// ---------- status + devices ----------
async function loadStatus() {
  try {
    const cfg = await (await fetch("/api/config")).json();
    $("status").innerHTML = Object.entries(LABELS).map(([k, label]) => {
      const on = !!cfg[k];
      const txt = on ? (k === "llm" && cfg.llm_provider ? cfg.llm_provider : (k === "stt" ? cfg.stt : "on")) : "key not set";
      return `<li class="${on ? "on" : "off"}">${label}: <b>${esc(txt)}</b></li>`;
    }).join("");
  } catch { $("status").innerHTML = "<li class='off'>server unreachable</li>"; }
}

async function loadDevices() {
  let devs = [];
  try { devs = await (await fetch("/api/devices")).json(); } catch { /* offline */ }
  const ul = $("devices");
  if (!devs.length) {
    ul.innerHTML = "<li class='muted'>No phone connected.</li>";
    return;
  }
  ul.innerHTML = "";
  for (const d of devs) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.innerHTML = `<span>${esc(d.device_id)}</span><small>${d.kind === "adb" && d.device_id.includes(":") ? "redroid / network" : esc(d.kind)}</small>`;
    b.setAttribute("aria-current", String(d.device_id === device));
    b.onclick = () => selectDevice(d.device_id);
    li.append(b);
    ul.append(li);
  }
  if (!device && devs.length === 1) selectDevice(devs[0].device_id);
}

function selectDevice(id) {
  if (device === id) return;
  device = id;
  for (const b of $("devices").querySelectorAll("button")) b.setAttribute("aria-current", String(b.firstChild.textContent === id));
  $("screenTitle").textContent = id;
  for (const el of ["cmd", "cmdRun", "stop", "takeover"]) $(el).disabled = false;
  $("steps").innerHTML = "";
  $("transcript").innerHTML = "";
  $("screen").hidden = true; $("screenEmpty").hidden = false; $("screenEmpty").textContent = "Loading…";
  connectDevice();
}

// ---------- device channel ----------
function connectDevice() {
  if (devWs) { devWs.onclose = null; devWs.close(); }
  const id = device;
  devWs = new WebSocket(`${wsBase}/ws/dashboard/${encodeURIComponent(id)}`);
  devWs.onmessage = (m) => onEvent(JSON.parse(m.data));
  devWs.onclose = () => { if (device === id) setTimeout(connectDevice, 1500); };
}

function send(msg) {
  if (devWs && devWs.readyState === WebSocket.OPEN) { devWs.send(JSON.stringify(msg)); return true; }
  notice("Not connected to the phone yet.");
  return false;
}

function onEvent(ev) {
  switch (ev.type) {
    case "screen": showScreen(ev); break;
    case "highlight": drawHighlight(ev.bounds); break;
    case "step": addStep(ev); break;
    case "transcript": addTranscript($("transcript"), ev); break;
    case "state": setState(ev.state); break;
    case "approval_needed": showApproval(ev); break;
    case "takeover": setTakeover(ev.on); break;
    case "notice": notice(ev.text); break;
  }
}

function showScreen(ev) {
  const img = $("screen");
  img.src = `data:image/png;base64,${ev.png_b64}`;
  img.hidden = false; $("screenEmpty").hidden = true;
  if (ev.highlight) drawHighlight(ev.highlight);
  else if (lastHighlight) img.onload = () => placeHighlight(lastHighlight);
}

function drawHighlight(bounds) {
  lastHighlight = bounds;
  placeHighlight(bounds);
  clearTimeout(hlTimer);
  hlTimer = setTimeout(() => { $("hl").hidden = true; lastHighlight = null; }, 4000);
}

function placeHighlight(b) {
  const img = $("screen"), hl = $("hl");
  if (!b || img.hidden || !img.naturalWidth) return;
  const sx = img.clientWidth / img.naturalWidth, sy = img.clientHeight / img.naturalHeight;
  const ox = img.offsetLeft, oy = img.offsetTop;
  Object.assign(hl.style, { left: `${ox + b[0] * sx}px`, top: `${oy + b[1] * sy}px`, width: `${(b[2] - b[0]) * sx}px`, height: `${(b[3] - b[1]) * sy}px` });
  hl.hidden = false;
}

function addStep(ev) {
  const li = document.createElement("li");
  const thumb = ev.png_b64 ? `<img src="data:image/png;base64,${ev.png_b64}" alt="screenshot after step">` : "";
  li.innerHTML = `<div><div class="meta">${time(ev.ts)} <span class="res ${esc(ev.result)}">${esc(ev.result)}</span></div>
    ${ev.say ? `<div>${esc(ev.say)}</div>` : ""}<div class="act">${esc(ev.action)}</div></div>${thumb}`;
  const im = li.querySelector("img");
  if (im) im.onclick = () => { $("zoomImg").src = im.src; $("zoom").showModal(); };
  prepend($("steps"), li);
}

function addTranscript(list, ev) {
  const li = document.createElement("li");
  li.className = ev.who === "user" ? "user" : "agent";
  li.textContent = ev.text;
  append(list, li);
}

function setState(state) {
  const el = $("state");
  const s = String(state || "idle");
  el.textContent = s.toLowerCase().replace(/_/g, " ");
  const running = !["IDLE", "DONE", "cancelled", "idle"].includes(s);
  el.classList.toggle("running", running);
  setMood(running ? (/APPROVAL|CONFIRM|ASK/.test(s) ? "waiting" : "working") : "idle");
  if (["approved", "approval_denied", "cancelled", "DONE"].includes(s)) hideApproval();
}

// Header cat = agent status at a glance: Cali naps when idle, Tux hops while working, Cali perks up when it needs you.
function setMood(mood) {
  const img = $("mood"); if (!img) return;
  const sprite = { idle: "cali-nap", working: "tux-look", waiting: "cali" }[mood];
  img.src = `/static/cats/${sprite}.svg`;
  img.className = `pixelated mood ${mood}`;
  img.alt = img.title = { idle: "Agent is idle", working: "Agent is working on the phone", waiting: "Agent is waiting for you" }[mood];
}

// ---------- approval ----------
function showApproval(ev) {
  pendingApproval = ev;
  $("approvalText").textContent = `₹${Number(ev.amount).toLocaleString("en-IN")}${ev.payee ? " to " + ev.payee : ""}. Nothing is paid until you approve.`;
  $("approval").hidden = false;
  setMood("waiting");
}
function hideApproval() { pendingApproval = null; $("approval").hidden = true; }
function answerApproval(ok) {
  if (!pendingApproval) return;
  const msg = { type: ok ? "approve" : "reject", session_id: pendingApproval.session_id || "" };
  if (devWs && devWs.readyState === WebSocket.OPEN) devWs.send(JSON.stringify(msg));
  else if (callsWs && callsWs.readyState === WebSocket.OPEN) callsWs.send(JSON.stringify(msg));
  hideApproval();
}
$("approve").onclick = () => answerApproval(true);
$("reject").onclick = () => answerApproval(false);

// ---------- command, stop, take over ----------
$("cmdForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("cmd").value.trim();
  if (text && send({ type: "command", text })) { $("cmd").value = ""; growCmd(); }
};
$("stop").onclick = () => { send({ type: "stop" }); if ("speechSynthesis" in window) speechSynthesis.cancel(); };

function setTakeover(on) {
  takeover = !!on;
  $("takeover").checked = takeover;
  $("typeForm").hidden = !takeover;
  $("screenWrap").classList.toggle("takeover", takeover);
  $("takeoverHint").textContent = takeover ? "Agent paused. Click the screen to tap; type below." : "Pauses the agent. Then click the screen to tap.";
}
$("takeover").onchange = (e) => send({ type: "takeover", on: e.target.checked });
$("screen").onclick = (e) => {
  if (!takeover) return;
  const img = e.currentTarget, r = img.getBoundingClientRect();
  const x = Math.round((e.clientX - r.left) * img.naturalWidth / r.width);
  const y = Math.round((e.clientY - r.top) * img.naturalHeight / r.height);
  drawHighlight([x - 20, y - 20, x + 20, y + 20]);
  send({ type: "tap", x, y });
};
$("typeForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("typeText").value;
  if (text && send({ type: "type", text })) $("typeText").value = "";
};
window.addEventListener("resize", () => lastHighlight && placeHighlight(lastHighlight));

// ---------- SMS outbox + live calls ----------
function addSms(ev) {
  const li = document.createElement("li");
  li.innerHTML = `<div class="meta">${time(ev.ts)} to ${esc(ev.to)} · ${esc(ev.status)}</div><div>${esc(ev.text)}</div>`;
  prepend($("sms"), li, 50);
}
function channelSocket(name, onEv) {
  const ws = new WebSocket(`${wsBase}/ws/dashboard/${name}`);
  ws.onmessage = (m) => onEv(JSON.parse(m.data));
  ws.onclose = () => setTimeout(() => { const n = channelSocket(name, onEv); if (name === "calls") callsWs = n; }, 2000);
  return ws;
}
channelSocket("sms", (ev) => ev.type === "sms" && addSms(ev));
let callsWs = channelSocket("calls", (ev) => {
  if (ev.type === "approval_needed") showApproval(ev);
  else if (ev.type === "transcript" && !simWs) addTranscript($("simLog"), ev);  // a real Twilio call
});

// ---------- call simulator (Flow 1 without Twilio) ----------
let simWs = null;
function simEnable(on) {
  $("simStart").disabled = on; $("simEnd").disabled = !on;
  $("simText").disabled = !on; $("simSend").disabled = !on;
}
$("simStart").onclick = () => {
  $("simLog").innerHTML = "";
  const q = new URLSearchParams({ lang: "en" });
  if (device) q.set("device", device);
  simWs = new WebSocket(`${wsBase}/ws/callsim?${q}`);
  simWs.onopen = () => { simEnable(true); $("simText").focus(); };
  simWs.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "say") { addTranscript($("simLog"), { who: "agent", text: ev.text }); if ($("simTts").checked) speak(ev.text, ev.lang); }
    else if (ev.type === "stop_speaking" && "speechSynthesis" in window) speechSynthesis.cancel();
    else if (ev.type === "hangup") { addTranscript($("simLog"), { who: "agent", text: "(call ended)" }); simWs.close(); }
  };
  simWs.onclose = () => { simWs = null; simEnable(false); };
};
$("simEnd").onclick = () => { if (simWs) { simWs.send(JSON.stringify({ type: "hangup" })); simWs.close(); } };
$("simForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("simText").value.trim();
  if (!text || !simWs) return;
  if ("speechSynthesis" in window) speechSynthesis.cancel();  // barge-in
  addTranscript($("simLog"), { who: "user", text });
  simWs.send(JSON.stringify({ type: /^(stop|ruko|cancel|bas karo|band karo)$/i.test(text) ? "stop" : "text", text }));
  $("simText").value = "";
};

$("refresh").onclick = () => { loadDevices(); loadStatus(); };
loadStatus();
loadDevices();
setInterval(loadDevices, 10000);

// Chat box grows with the text (up to 6 lines); Enter sends, Shift+Enter makes a new line.
function growCmd() { const b = $("cmd"); b.style.height = "auto"; b.style.height = Math.min(b.scrollHeight, 160) + "px"; }
$("cmd").addEventListener("input", growCmd);
$("cmd").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("cmdForm").requestSubmit(); }
});
