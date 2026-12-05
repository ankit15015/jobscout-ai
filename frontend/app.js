// JobScout AI - front-end wizard. No framework; everything rendered with textContent (XSS-safe).
const $ = (id) => document.getElementById(id);
const sections = ["step-1", "step-2", "loading", "step-3"];
let preferences = null;
let resumeFile = null;
let lastProfile = null;

function show(id) {
  if (id === "step-2") {
    // Offer "Use saved resume" whenever an earlier analysis exists.
    const s = loadSession();
    $("use-saved").classList.toggle("hidden", !s);
    if (s) $("saved-resume-name").textContent = s.resumeName ? `(${s.resumeName})` : "";
  }
  sections.forEach((s) => $(s).classList.toggle("hidden", s !== id));
  const stepIndex = { "step-1": 0, "step-2": 1, loading: 1, "step-3": 2 }[id];
  [...$("steps").children].forEach((li, i) => {
    li.classList.toggle("active", i === stepIndex);
    li.classList.toggle("done", i < stepIndex);
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// ---------- Step 1: questionnaire ----------
$("intl").addEventListener("change", (e) => {
  $("intl-regions").classList.toggle("hidden", !e.target.checked);
});

$("prefs-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  if (!form.current_location.value.trim()) {
    form.current_location.focus();
    form.current_location.setCustomValidity("Please tell us where you live.");
    form.current_location.reportValidity();
    return;
  }
  form.current_location.setCustomValidity("");
  const fd = new FormData(form);
  const minSalary = fd.get("min_salary");
  preferences = {
    current_location: fd.get("current_location").trim(),
    preferred_locations: fd.get("preferred_locations").split(",").map((s) => s.trim()).filter(Boolean),
    work_modes: fd.getAll("work_modes"),
    open_to_international: fd.get("open_to_international") === "on",
    international_regions: fd.getAll("international_regions"),
    min_salary: minSalary === "" ? null : Number(minSalary),
    salary_currency: fd.get("salary_currency"),
    salary_unit: fd.get("salary_unit"),
    company_types: fd.getAll("company_types"),
    target_role_hint: fd.get("target_role_hint").trim(),
    career_goal: fd.get("career_goal").trim(),
    freshness: fd.get("freshness"),
  };
  show("step-2");
});

// ---------- Step 2: resume upload ----------
const drop = $("drop");
const fileInput = $("file");
const ALLOWED = [".pdf", ".docx", ".txt"];

function setFile(file) {
  hideError();
  if (!file) return;
  const ok = ALLOWED.some((ext) => file.name.toLowerCase().endsWith(ext));
  if (!ok) return showError("Please choose a PDF, DOCX or TXT file.");
  if (file.size > 5 * 1024 * 1024) return showError("That file is over 5 MB.");
  resumeFile = file;
  $("drop-text").textContent = `✓ ${file.name} (${Math.round(file.size / 1024)} KB) — click to change`;
  drop.classList.add("ready");
  $("analyze").disabled = false;
}

fileInput.addEventListener("change", () => setFile(fileInput.files[0]));
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") fileInput.click(); });
["dragenter", "dragover"].forEach((ev) =>
  drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) =>
  drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => setFile(e.dataTransfer.files[0]));

function showError(msg) { $("error").textContent = msg; $("error").classList.remove("hidden"); }
function hideError() { $("error").classList.add("hidden"); }

$("back-1").addEventListener("click", () => show("step-1"));

$("analyze").addEventListener("click", async () => {
  if (!resumeFile || !preferences) return;
  const body = new FormData();
  body.append("resume", resumeFile);
  body.append("preferences", JSON.stringify(preferences));
  show("loading");
  try {
    const res = await fetch("/api/analyze", { method: "POST", body });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Something went wrong (${res.status}).`);
    saveSession(data, resumeFile.name);
    openResults(data);
  } catch (err) {
    show("step-2");
    showError(typeof err.message === "string" ? err.message : "Something went wrong.");
  }
});

// ---------- Step 3: results ----------
function fillTags(id, items) {
  const box = $(id);
  box.replaceChildren(...items.map((t) => el("span", "tag", t)));
}
function fillList(id, items) {
  $(id).replaceChildren(...items.map((t) => el("li", null, t)));
}

function renderResults({ profile, search_links, agent_prompt }) {
  $("r-name").textContent = profile.full_name || "Your profile";
  const initials = (profile.full_name || "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
  $("r-avatar").textContent = initials || "✦";
  $("r-headline").textContent = profile.headline;
  $("r-years").textContent = profile.total_experience_years;
  $("r-level").textContent = profile.seniority;
  fillTags("r-skills", profile.core_skills);
  fillTags("r-tools", profile.tools_and_platforms);
  fillTags("r-keywords", profile.search_keywords);
  fillList("r-strengths", profile.strengths);
  fillList("r-gaps", profile.gaps);
  fillList("r-tips", profile.resume_tips);

  $("r-roles").replaceChildren(...profile.target_roles.map((r) => {
    const card = el("div", "role");
    const title = el("div", "role-title", r.title);
    title.append(el("span", `badge ${r.fit}`, r.fit));
    card.append(title, el("p", null, r.reason));
    return card;
  }));

  renderLinks(search_links);
  $("r-prompt").textContent = agent_prompt;
}

function renderLinks(links) {
  const platforms = ["All", ...new Set(links.map((l) => l.platform))];
  let active = "All";
  const draw = () => {
    [...$("link-filter").children].forEach((b) => b.classList.toggle("on", b.textContent === active));
    const shown = links.filter((l) => active === "All" || l.platform === active);
    $("r-links").replaceChildren(...shown.map((l) => {
      const a = el("a");
      a.href = l.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.append(el("div", "plat", l.platform), el("div", "what", l.role), el("div", "where", l.location));
      return a;
    }));
  };
  $("link-filter").replaceChildren(...platforms.map((p) => {
    const b = el("button", null, p);
    b.type = "button";
    b.addEventListener("click", () => { active = p; draw(); });
    return b;
  }));
  draw();
}

$("copy-prompt").addEventListener("click", async () => {
  const btn = $("copy-prompt");
  try {
    await navigator.clipboard.writeText($("r-prompt").textContent);
    btn.textContent = "Copied ✓";
  } catch {
    btn.textContent = "Select & copy manually";
  }
  setTimeout(() => (btn.textContent = "Copy"), 2000);
});

// ---------- Saved session (this browser only; replace with user accounts when deployed) ----------
const STORE_KEY = "jobscout.session.v1";

function loadSession() {
  try {
    const s = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
    return s && s.analysis && s.analysis.profile && s.preferences ? s : null;
  } catch {
    return null;
  }
}

function saveSession(analysis, resumeName) {
  const prev = loadSession();
  const session = {
    preferences,
    analysis,
    resumeName: resumeName || (prev && prev.resumeName) || "",
    savedAt: new Date().toISOString(),
  };
  try { localStorage.setItem(STORE_KEY, JSON.stringify(session)); } catch { /* storage full/blocked: just skip */ }
}

function clearSession() {
  try { localStorage.removeItem(STORE_KEY); } catch { /* ignore */ }
}

function openResults(analysis) {
  renderResults(analysis);
  lastProfile = analysis.profile;
  const s = loadSession();
  $("saved-banner").classList.toggle("hidden", !s);
  if (s) {
    const when = new Date(s.savedAt).toLocaleString();
    $("saved-when").textContent = ` · ${s.analysis.profile.full_name || "Profile"} · resume ${s.resumeName || "analyzed"} on ${when}`;
  }
  selectTab("tab-jobs");
  show("step-3");
  searchJobs();
}

// Put saved answers back into the questionnaire so "Edit preferences" starts from them.
function fillForm(p) {
  const form = $("prefs-form");
  form.reset();
  const set = (name, v) => { if (form[name] && v != null) form[name].value = v; };
  set("current_location", p.current_location);
  set("preferred_locations", (p.preferred_locations || []).join(", "));
  set("min_salary", p.min_salary ?? "");
  set("salary_currency", p.salary_currency);
  set("salary_unit", p.salary_unit);
  set("target_role_hint", p.target_role_hint);
  set("career_goal", p.career_goal);
  set("freshness", p.freshness);
  const checks = { work_modes: p.work_modes, international_regions: p.international_regions, company_types: p.company_types };
  Object.entries(checks).forEach(([name, values]) => {
    form.querySelectorAll(`input[name="${name}"]`).forEach((cb) => { cb.checked = (values || []).includes(cb.value); });
  });
  $("intl").checked = !!p.open_to_international;
  $("intl-regions").classList.toggle("hidden", !p.open_to_international);
}

function resetUpload() {
  resumeFile = null;
  fileInput.value = "";
  $("drop-text").innerHTML = "Drag your resume here, or <u>browse</u>";
  drop.classList.remove("ready");
  $("analyze").disabled = true;
  hideError();
}

$("use-saved-btn").addEventListener("click", async () => {
  const s = loadSession();
  if (!s || !preferences) return;
  show("loading");
  try {
    // Same resume profile, new preferences: rebuild links + prompt without another AI call.
    const res = await fetch("/api/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: s.analysis.profile, preferences }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Something went wrong (${res.status}).`);
    saveSession(data, s.resumeName);
    openResults(data);
  } catch (err) {
    show("step-2");
    showError(err.message || "Something went wrong.");
  }
});

$("edit-prefs").addEventListener("click", () => {
  const s = loadSession();
  if (s) fillForm(s.preferences);
  resetUpload();
  show("step-1");
});

$("new-resume").addEventListener("click", () => {
  resetUpload();
  show("step-2");
});

$("forget").addEventListener("click", () => {
  if (!confirm("Remove your saved profile and preferences from this browser?")) return;
  clearSession();
  preferences = null;
  lastProfile = null;
  $("prefs-form").reset();
  $("intl-regions").classList.add("hidden");
  resetUpload();
  show("step-1");
});

// On page load: returning visitors go straight to their live jobs.
window.addEventListener("DOMContentLoaded", () => {
  const s = loadSession();
  if (!s) return;
  preferences = s.preferences;
  fillForm(s.preferences);
  openResults(s.analysis);
});
