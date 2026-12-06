// SPDX-License-Identifier: AGPL-3.0-or-later
// Sawtak web page. Plain JavaScript, no libraries, no internet needed.
"use strict";

// ---------------------------------------------------------------- themes
// Catppuccin (all four flavours) + AMOLED + one of our own ("Nile"). Every accent is selectable.
const ACCENTS = ["rosewater","flamingo","pink","mauve","red","maroon","peach","yellow","green","teal","sky","sapphire","blue","lavender"];
const mk = (base, mantle, crust, s0, s1, s2, o0, text, sub, acc, dark = true) =>
  ({ base, mantle, crust, s0, s1, s2, o0, text, sub, dark, acc: Object.fromEntries(ACCENTS.map((n, i) => [n, acc[i]])) });
const MOCHA_ACC = ["#f5e0dc","#f2cdcd","#f5c2e7","#cba6f7","#f38ba8","#eba0ac","#fab387","#f9e2af","#a6e3a1","#94e2d5","#89dceb","#74c7ec","#89b4fa","#b4befe"];
const THEMES = {
  mocha:     mk("#1e1e2e","#181825","#11111b","#313244","#45475a","#585b70","#6c7086","#cdd6f4","#a6adc8", MOCHA_ACC),
  macchiato: mk("#24273a","#1e2030","#181926","#363a4f","#494d64","#5b6078","#6e738d","#cad3f5","#a5adcb",
    ["#f4dbd6","#f0c6c6","#f5bde6","#c6a0f6","#ed8796","#ee99a0","#f5a97f","#eed49f","#a6da95","#8bd5ca","#91d7e3","#7dc4e4","#8aadf4","#b7bdf8"]),
  frappe:    mk("#303446","#292c3c","#232634","#414559","#51576d","#626880","#737994","#c6d0f5","#a5adce",
    ["#f2d5cf","#eebebe","#f4b8e4","#ca9ee6","#e78284","#ea999c","#ef9f76","#e5c890","#a6d189","#81c8be","#99d1db","#85c1dc","#8caaee","#babbf1"]),
  latte:     mk("#eff1f5","#e6e9ef","#dce0e8","#ccd0da","#bcc0cc","#acb0be","#9ca0b0","#4c4f69","#6c6f85",
    ["#dc8a78","#dd7878","#ea76cb","#8839ef","#d20f39","#e64553","#fe640b","#df8e1d","#40a02b","#179299","#04a5e5","#209fb5","#1e66f5","#7287fd"], false),
  amoled:    mk("#000000","#000000","#000000","#111111","#1c1c1c","#2a2a2a","#555555","#e6e9f5","#a6adc8", MOCHA_ACC),
  nile:      mk("#0d1b24","#0a141b","#070e13","#16303d","#1f4153","#2b5870","#4d7a8f","#d7ecf2","#9dbccb", MOCHA_ACC),
};

// ---------------------------------------------------------------- texts (Arabic is the default)
const T = {
  ar: {
    brand: "صوتك", dictionary: "القاموس", settings: "الإعدادات", back: "رجوع", save: "حفظ", saved: "تم الحفظ", download: "تنزيل SRT",
    s1_title: "١ · الترجمة العربية", drop_title: "اسحب الفيديو أو الصوت هنا", drop_sub: "أو اضغط للاختيار · mp4 · mkv · wav · mp3 · m4a",
    stage1: "ترجمة عربية", stage2: "ترجمة إنجليزية", stage3: "دبلجة بصوتك",
    in1: "الدخل: أي صوت أو فيديو", out1: "الخرج: ملف SRT عربي",
    in2: "الدخل: أي ملف SRT عربي", out2: "الخرج: ملف SRT إنجليزي",
    in3: "الدخل: نص أو SRT إنجليزي + عينة من صوتك", out3: "الخرج: ملف صوتي بصوتك",
    soon: "قريباً", ready: "جاهزة", p1: "تحويل الكلام إلى نص عربي بدقة عالية، ثم تدقيق بشرياً.",
    p2: "ترجمة بجودة عالية تعتمد على التدقيق العربي والقاموس.", p3: "صوتك أنت بالإنجليزية، بنفس التوقيت.",
    engine_ok: "المحرك جاهز", engine_bad: "المحرك غير موجود", queued: "في الانتظار", running: "قيد التنفيذ", done: "اكتمل", error: "فشل",
    st_prepare: "تجهيز الصوت", st_transcribe: "التفريغ", st_terms: "تصحيح المصطلحات", st_write: "كتابة الترجمة",
    open_audit: "فتح التدقيق", del: "حذف", eta: "المتبقي تقريباً", loading_model: "جارٍ تحميل النموذج", fixes: "تصحيح", subs: "ترجمة",
    audit_hint: "اضغط على الوقت للقفز إلى اللحظة. الكلمات الصفراء صححها القاموس تلقائياً، اضغط عليها للتراجع.",
    suggest: "أضف إلى القاموس؟", terms_hint: "سطر لكل قاعدة: الخطأ = الصواب. تُطبَّق تلقائياً على كل فيديو.",
    language: "اللغة", theme: "المظهر", accent: "لون التمييز", follow: "تتبّع الترجمة أثناء التشغيل", overlay: "إظهار الترجمة فوق الفيديو",
    engine: "المحرك", uploading: "جارٍ الرفع", confirm_del: "حذف هذه المهمة وملفاتها؟", none: "لا توجد مهام بعد", took: "استغرق",
    revert: "تراجع", added: "أُضيفت القاعدة", failed: "تعذر الحفظ",
    preview_wait: "جارٍ تجهيز نسخة فيديو يقبلها المتصفح… الصوت يعمل الآن والصورة ستظهر تلقائياً.", preview_failed: "تعذر تجهيز معاينة الفيديو؛ الصوت والتدقيق يعملان بشكل طبيعي.",
    threads: "عدد أنوية المعالج", threads_hint: "الأنوية الأربعة الصغيرة أبطأ؛ جرّب 8 ثم 12 وقارن الوقت.", max_chars: "أقصى طول للترجمة (حرف)", max_hint: "الأطول يُقسَّم تلقائياً للقراءة المريحة.", about: "تقريباً", cores_all: "كل الأنوية",
  },
  en: {
    brand: "Sawtak", dictionary: "Dictionary", settings: "Settings", back: "Back", save: "Save", saved: "Saved", download: "Download SRT",
    s1_title: "1 · Arabic subtitles", drop_title: "Drop a video or audio file here", drop_sub: "or click to choose · mp4 · mkv · wav · mp3 · m4a",
    stage1: "Arabic subtitles", stage2: "English subtitles", stage3: "Dub in your voice",
    in1: "In: any audio or video", out1: "Out: Arabic SRT file",
    in2: "In: any Arabic SRT file", out2: "Out: English SRT file",
    in3: "In: English text or SRT + a sample of your voice", out3: "Out: audio in your voice",
    soon: "Soon", ready: "Ready", p1: "Speech to accurate Arabic text, then a human audit.",
    p2: "High-quality translation built on your audited Arabic and dictionary.", p3: "Your own voice in English, in time with the video.",
    engine_ok: "Engine ready", engine_bad: "Engine not found", queued: "Waiting", running: "Running", done: "Done", error: "Failed",
    st_prepare: "Prepare audio", st_transcribe: "Transcribe", st_terms: "Fix terms", st_write: "Write subtitles",
    open_audit: "Open audit", del: "Delete", eta: "About", loading_model: "Loading the model", fixes: "fixes", subs: "subtitles",
    audit_hint: "Click a time to jump there. Yellow words were fixed by the dictionary: click one to undo it.",
    suggest: "Add to the dictionary?", terms_hint: "One rule per line: wrong = right. Applied automatically to every video.",
    language: "Language", theme: "Theme", accent: "Accent colour", follow: "Follow the subtitles while playing", overlay: "Show subtitles over the video",
    engine: "Engine", uploading: "Uploading", confirm_del: "Delete this job and its files?", none: "No jobs yet", took: "took",
    revert: "Undo", added: "Rule added", failed: "Could not save",
    preview_wait: "Preparing a browser-friendly copy of the video… audio plays now, the picture will appear by itself.", preview_failed: "Could not prepare the video preview; audio and the audit work normally.",
    threads: "CPU cores to use", threads_hint: "The 4 small cores are slower: try 8, then 12, and compare the time.", max_chars: "Longest subtitle (characters)", max_hint: "Longer ones are split automatically for easy reading.", about: "about", cores_all: "all cores",
  },
};

// ---------------------------------------------------------------- tiny helpers
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) e.append(k instanceof Node ? k : document.createTextNode(k));
  return e;
};
const store = {
  get(k, d) { try { const v = localStorage.getItem("sawtak." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("sawtak." + k, JSON.stringify(v)); } catch { /* private mode: fine */ } },
};
const prefs = { lang: store.get("lang", "ar"), theme: store.get("theme", "mocha"), accent: store.get("accent", "mauve"),
  follow: store.get("follow", true), overlay: store.get("overlay", true) };
const tr = (k) => (T[prefs.lang] && T[prefs.lang][k]) || T.en[k] || k;
const fmtTime = (s) => { s = Math.max(0, s); const m = Math.floor(s / 60); return `${m}:${(s - m * 60).toFixed(1).padStart(4, "0")}`; };
const fmtEta = (s) => { s = Math.round(s); return s >= 60 ? `${Math.floor(s / 60)} ${prefs.lang === "ar" ? "د" : "m"} ${s % 60} ${prefs.lang === "ar" ? "ث" : "s"}` : `${s} ${prefs.lang === "ar" ? "ث" : "s"}`; };
let toastTimer;
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 2600); }
async function api(path, opts) {
  const r = await fetch(path, opts);
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.error) || r.statusText);
  return data;
}

// ---------------------------------------------------------------- theme and language
function applyTheme() {
  const th = THEMES[prefs.theme] || THEMES.mocha, r = document.documentElement.style;
  const map = { base: th.base, mantle: th.mantle, crust: th.crust, s0: th.s0, s1: th.s1, s2: th.s2, o0: th.o0, text: th.text, sub: th.sub };
  for (const [k, v] of Object.entries(map)) r.setProperty("--" + k, v);
  const acc = th.acc[prefs.accent] || th.acc.mauve;
  r.setProperty("--accent", acc);
  r.setProperty("--on-accent", th.dark ? "#11111b" : "#ffffff");
  r.setProperty("--red", th.acc.red); r.setProperty("--green", th.acc.green); r.setProperty("--yellow", th.acc.yellow);
  document.documentElement.style.colorScheme = th.dark ? "dark" : "light";
}
function applyLang() {
  const h = document.documentElement;
  h.lang = prefs.lang; h.dir = prefs.lang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-t]").forEach((n) => (n.textContent = tr(n.dataset.t)));
  document.title = prefs.lang === "ar" ? "صوتك · Sawtak" : "Sawtak · صوتك";
  renderStages(); renderEngine(); renderJobs(); renderSettings();
}

// ---------------------------------------------------------------- drawers and sheets (all animated)
const drawers = { settings: $("#drawer-settings"), terms: $("#drawer-terms") };
function openDrawer(name) {
  Object.entries(drawers).forEach(([k, d]) => { const on = k === name; d.classList.toggle("open", on); d.setAttribute("aria-hidden", String(!on)); });
  $("#scrim").classList.add("open");
}
function closeDrawers() {
  Object.values(drawers).forEach((d) => { d.classList.remove("open"); d.setAttribute("aria-hidden", "true"); });
  $("#scrim").classList.remove("open");
}
$("#btn-settings").onclick = () => openDrawer("settings");
$("#btn-terms").onclick = async () => { openDrawer("terms"); try { $("#terms-text").value = await api("/api/terms"); } catch (e) { toast(e.message); } };
$("#scrim").onclick = closeDrawers;
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeDrawers));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeDrawers(); closeAudit(); } });
$("#terms-save").onclick = async () => {
  try { await api("/api/terms", { method: "PUT", body: $("#terms-text").value }); const ok = $("#terms-ok"); ok.hidden = false; setTimeout(() => (ok.hidden = true), 1800); }
  catch (e) { toast(tr("failed") + ": " + e.message); }
};

function renderSettings() {
  const body = $("#settings-body"); body.replaceChildren();
  const sel = (label, value, opts, onchange) => el("div", { class: "field" }, el("label", {}, label),
    el("select", { onchange: (e) => onchange(e.target.value) }, opts.map(([v, t]) => el("option", { value: v, selected: v === value }, t))));
  body.append(
    sel(tr("language"), prefs.lang, [["ar", "العربية"], ["en", "English"]], (v) => { prefs.lang = v; store.set("lang", v); applyLang(); }),
    sel(tr("theme"), prefs.theme, [["mocha", "Catppuccin Mocha"], ["macchiato", "Catppuccin Macchiato"], ["frappe", "Catppuccin Frappé"], ["latte", "Catppuccin Latte"], ["amoled", "AMOLED"], ["nile", "Nile"]],
      (v) => { prefs.theme = v; store.set("theme", v); applyTheme(); renderSettings(); }),
  );
  const th = THEMES[prefs.theme];
  const sw = el("div", { class: "swatches" }, ACCENTS.map((n) => el("button", { class: "sw" + (n === prefs.accent ? " on" : ""), title: n, style: `background:${th.acc[n]}`,
    onclick: () => { prefs.accent = n; store.set("accent", n); applyTheme(); renderSettings(); } })));
  body.append(el("div", { class: "field" }, el("label", {}, tr("accent")), sw));
  const check = (label, key) => el("label", { class: "row" }, el("input", { type: "checkbox", checked: prefs[key], onchange: (e) => { prefs[key] = e.target.checked; store.set(key, prefs[key]); updateOverlay(); } }), label);
  body.append(check(tr("follow"), "follow"), check(tr("overlay"), "overlay"));
  if (info && info.settings) {
    const cpus = info.cpus || 8;
    const threadOpts = Array.from({ length: cpus }, (_, i) => [String(i + 1), i + 1 === cpus ? `${i + 1} (${tr("cores_all")})` : String(i + 1)]);
    const saveSetting = async (k, v) => { try { info.settings = await api("/api/settings", { method: "PUT", body: JSON.stringify({ [k]: Number(v) }) }); toast(tr("saved")); } catch (e) { toast(tr("failed")); } };
    const f1 = sel(tr("threads"), String(info.settings.threads), threadOpts, (v) => saveSetting("threads", v));
    f1.append(el("div", { class: "hint" }, tr("threads_hint")));
    const f2 = el("div", { class: "field" }, el("label", {}, tr("max_chars")),
      el("input", { type: "number", min: "20", max: "120", value: String(info.settings.max_chars), class: "num", onchange: (e) => saveSetting("max_chars", e.target.value) }),
      el("div", { class: "hint" }, tr("max_hint")));
    body.append(f1, f2);
  }
  if (info && info.engines) {
    const g = info.engines;
    body.append(el("div", { class: "field" }, el("label", {}, tr("engine")),
      el("div", { class: "hint mono", dir: "ltr" }, g.ok ? `${g.whisper_bin}\n${g.whisper_model}\nVAD: ${g.vad_model || "—"}\nthreads: ${g.threads}` : g.error)));
  }
}

// ---------------------------------------------------------------- stages row
function renderStages() {
  const root = $("#stages"); root.replaceChildren();
  const card = (n, active) => el("div", { class: "stage " + (active ? "active" : "soon") },
    el("span", { class: "pill tag" + (active ? " ok" : "") }, tr(active ? "ready" : "soon")),
    el("h4", {}, el("span", { class: "num" }, String(n)), tr("stage" + n)),
    el("p", {}, tr("p" + n)), el("p", { class: "io" }, tr("in" + n)), el("p", { class: "io" }, tr("out" + n)));
  root.append(card(1, true), card(2, false), card(3, false));
}
function renderEngine() {
  const e = $("#engine"); const ok = info && info.engines && info.engines.ok;
  e.className = "pill " + (ok ? "ok" : "bad"); e.textContent = ok ? tr("engine_ok") : tr("engine_bad");
  e.title = ok ? "" : (info && info.engines && info.engines.error) || "";
}

// ---------------------------------------------------------------- jobs
let info = null, jobs = [];
const sources = {}; // EventSource per running job

function stepPill(s) {
  const label = tr("st_" + s.key);
  const extra = s.key === "transcribe" && s.status === "running" ? ` ${s.estimated ? "~" : ""}${s.pct ?? 0}%` : "";
  return el("span", { class: "step " + s.status }, el("i", { class: "dot" }), label + extra);
}
function jobCard(j) {
  const run = j.status === "running" || j.status === "queued";
  const tstep = j.steps.find((s) => s.key === "transcribe");
  const head = el("div", { class: "job-head" },
    el("div", { class: "job-name ar", dir: "auto" }, j.name),
    el("span", { class: "pill " + (j.status === "done" ? "ok" : j.status === "error" ? "bad" : "") }, tr(j.status)));
  const card = el("div", { class: "job", "data-id": j.id }, head, el("div", { class: "steps" }, j.steps.map(stepPill)));
  if (run) {
    const loading = tstep.status === "running" && (tstep.pct ?? 0) === 0;
    const bar = el("div", { class: "bar" + (loading || j.status === "queued" ? " busy" : "") }, el("i", { style: `width:${tstep.pct ?? 0}%` }));
    card.append(bar);
    const note = loading ? tr("loading_model") + "…" : j.eta_seconds ? `${tr("eta")}: ${fmtEta(j.eta_seconds)}` : "";
    if (note) card.append(el("div", { class: "eta" }, note));
  }
  if (j.error) card.append(el("div", { class: "err", dir: "ltr" }, j.error));
  const btns = el("div", { class: "row", style: "margin-top:.8rem" });
  if (j.status === "done") {
    btns.append(el("button", { class: "btn primary", onclick: () => openAudit(j.id) }, tr("open_audit")),
      el("a", { class: "btn", href: `/api/jobs/${j.id}/srt` }, tr("download")));
    if (j.took) btns.append(el("span", { class: "hint" }, `${tr("took")} ${fmtEta(j.took)}`));
  }
  btns.append(el("div", { class: "spacer" }), el("button", { class: "btn ghost", onclick: () => removeJob(j.id) }, tr("del")));
  card.append(btns);
  return card;
}
function renderJobs() {
  const root = $("#jobs"); if (!root) return;
  const old = new Map([...root.children].map((c) => [c.dataset.id, c]));
  root.replaceChildren(...jobs.map((j) => {
    const prev = old.get(j.id);
    const card = jobCard(j);
    if (prev) card.style.animation = "none"; // do not replay the entrance on every progress update
    return card;
  }));
  if (!jobs.length) root.append(el("p", { class: "hint" }, tr("none")));
}
function follow(job) {
  if (sources[job.id] || !["queued", "running"].includes(job.status)) return;
  const es = new EventSource(`/api/jobs/${job.id}/events`); sources[job.id] = es;
  es.onmessage = (m) => {
    const j = JSON.parse(m.data); const i = jobs.findIndex((x) => x.id === j.id);
    if (i >= 0) jobs[i] = j; else jobs.unshift(j);
    renderJobs();
    if (j.status === "done" || j.status === "error") { es.close(); delete sources[j.id]; }
  };
  es.onerror = () => { es.close(); delete sources[job.id]; };
}
async function loadJobs() { try { jobs = await api("/api/jobs"); renderJobs(); jobs.forEach(follow); } catch (e) { /* server restarting */ } }
async function removeJob(id) {
  if (!confirm(tr("confirm_del"))) return;
  try { await api(`/api/jobs/${id}`, { method: "DELETE" }); jobs = jobs.filter((j) => j.id !== id); renderJobs(); } catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- upload with a progress bar
function upload(file) {
  const bar = $("#upbar"), fill = bar.firstElementChild; bar.hidden = false; fill.style.width = "0";
  const x = new XMLHttpRequest();
  x.open("POST", "/api/jobs?name=" + encodeURIComponent(file.name));
  x.upload.onprogress = (e) => { if (e.lengthComputable) fill.style.width = (100 * e.loaded / e.total) + "%"; };
  x.onload = () => {
    bar.hidden = true;
    if (x.status === 201) { const j = JSON.parse(x.responseText); jobs.unshift(j); renderJobs(); follow(j); }
    else { try { toast(JSON.parse(x.responseText).error); } catch { toast(tr("failed")); } }
  };
  x.onerror = () => { bar.hidden = true; toast(tr("failed")); };
  x.send(file);
}
const drop = $("#drop");
$("#file").onchange = (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; };
["dragenter", "dragover"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) upload(f); });

// ---------------------------------------------------------------- the audit editor
let cur = null, cues = [], dirty = false, activeIdx = -1;
const video = $("#video");

async function openAudit(id) {
  try {
    const [job, data] = await Promise.all([api(`/api/jobs/${id}`), api(`/api/jobs/${id}/cues`)]);
    cur = job; cues = data.cues; dirty = false; activeIdx = -1;
    $("#audit-title").textContent = job.name; $("#audit-dl").href = `/api/jobs/${id}/srt`;
    video.src = `/api/jobs/${id}/media`; $("#suggest").hidden = true; $("#saved").hidden = true;
    watchPreview(job);
    renderCues();
    const a = $("#audit"); a.classList.add("open"); a.setAttribute("aria-hidden", "false");
  } catch (e) { toast(e.message); }
}
// The picture may need a converted copy (e.g. old MPEG-4 video in a .mov). Wait for it, then swap.
let previewTimer;
function watchPreview(job) {
  clearTimeout(previewTimer);
  const note = $("#preview-note");
  note.hidden = !["building", "failed"].includes(job.preview);
  note.textContent = job.preview === "building" ? tr("preview_wait") : job.preview === "failed" ? tr("preview_failed") : "";
  if (job.preview !== "building") return;
  previewTimer = setTimeout(async () => {
    try {
      const j = await api(`/api/jobs/${job.id}`);
      if (j.preview === "ready" && cur && cur.id === j.id) {
        const t = video.currentTime, playing = !video.paused;
        video.src = `/api/jobs/${j.id}/media?v=ready`; video.currentTime = t; if (playing) video.play();
      }
      if (cur && cur.id === j.id) watchPreview(j);
    } catch (e) { /* try again on the next open */ }
  }, 3000);
}
async function closeAudit() {
  const a = $("#audit"); if (!a.classList.contains("open")) return;
  if (dirty) await saveCues(true);
  a.classList.remove("open"); a.setAttribute("aria-hidden", "true"); video.pause(); clearTimeout(previewTimer);
}
$("#audit-back").onclick = closeAudit;
$("#audit-save").onclick = () => saveCues(false);

function fit(t) { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; }
function renderCues() {
  const root = $("#cues"); root.replaceChildren();
  cues.forEach((c, i) => {
    const ta = el("textarea", { class: "ar", dir: "rtl", rows: "1", spellcheck: "false" }); ta.value = c.text;
    ta.addEventListener("input", () => { c.text = ta.value; dirty = true; fit(ta); if (i === activeIdx) updateOverlay(); });
    ta.addEventListener("focus", () => { video.currentTime = c.start + 0.01; });
    const chips = el("div", { class: "chips" }, (c.changes || []).map((ch) => el("button", { class: "chip ar", title: tr("revert"),
      onclick: (e) => { if (ta.value.includes(ch.after)) { ta.value = ta.value.replace(ch.after, ch.before); c.text = ta.value; dirty = true; fit(ta); e.target.remove(); } } },
      `${ch.before} ← ${ch.after}`)));
    const row = el("div", { class: "cue", "data-i": i },
      el("button", { class: "time", onclick: () => { video.currentTime = c.start + 0.01; video.play(); } }, fmtTime(c.start)),
      el("div", {}, ta, chips));
    root.append(row); requestAnimationFrame(() => fit(ta));
  });
}
function updateOverlay() {
  const o = $("#overlay"); o.style.opacity = prefs.overlay ? 1 : 0;
  o.textContent = activeIdx >= 0 ? cues[activeIdx].text : "";
}
video.addEventListener("timeupdate", () => {
  const t = video.currentTime; let idx = cues.findIndex((c) => t >= c.start && t < c.end);
  if (idx === activeIdx) return;
  const rows = $("#cues").children;
  if (rows[activeIdx]) rows[activeIdx].classList.remove("now");
  activeIdx = idx; updateOverlay();
  if (idx >= 0 && rows[idx]) { rows[idx].classList.add("now"); if (prefs.follow && !video.paused) rows[idx].scrollIntoView({ block: "center", behavior: "smooth" }); }
});
async function saveCues(quiet) {
  try {
    const r = await api(`/api/jobs/${cur.id}/cues`, { method: "PUT", body: JSON.stringify({ cues: cues.map(({ start, end, text }) => ({ start, end, text })) }) });
    dirty = false;
    if (!quiet) { const s = $("#saved"); s.hidden = false; setTimeout(() => (s.hidden = true), 1800); showSuggestions(r.suggestions || []); }
  } catch (e) { toast(tr("failed") + ": " + e.message); }
}
function showSuggestions(list) {
  const box = $("#suggest"); box.replaceChildren(); box.hidden = !list.length; if (!list.length) return;
  box.append(el("b", {}, tr("suggest")));
  const wrap = el("div", { class: "chips" }); box.append(wrap);
  list.forEach((s) => wrap.append(el("button", { class: "chip add ar", onclick: async (e) => {
    try { await api("/api/terms/add", { method: "POST", body: JSON.stringify(s) }); e.target.remove(); toast(tr("added")); if (!wrap.children.length) box.hidden = true; }
    catch (err) { toast(err.message); } } }, `${s.before} = ${s.after}`)));
}
window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

// ---------------------------------------------------------------- start
(async function init() {
  applyTheme(); applyLang();
  try { info = await api("/api/info"); } catch (e) { info = null; }
  renderEngine(); renderSettings();
  await loadJobs();
  setInterval(loadJobs, 8000); // a safety net in case a live connection dropped
})();
