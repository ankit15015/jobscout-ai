// JobScout AI - live job results. Loaded after app.js; uses its $, el, preferences, lastProfile.

// ---------- Tabs ----------
function selectTab(id) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === id));
  ["tab-jobs", "tab-plan"].forEach((t) => $(t).classList.toggle("hidden", t !== id));
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => selectTab(t.dataset.tab)));

// ---------- Live job search ----------
const STAGES = [
  "Scanning company career pages…",
  "Checking remote job boards…",
  "Filtering by role, seniority and location…",
  "Reading full job descriptions…",
  "AI is reviewing each job against your resume…",
  "Checking salaries and posting dates…",
];
let stageTimer = null;
let jobsRequest = 0;

async function searchJobs() {
  if (!lastProfile) return;
  const myRequest = ++jobsRequest;
  $("jobs-loading").classList.remove("hidden");
  $("jobs-error").classList.add("hidden");
  $("jobs-results").classList.add("hidden");
  $("jobs-count").textContent = "";
  let i = 0;
  const list = $("jobs-stages");
  list.replaceChildren(...STAGES.map((s) => el("li", null, s.replace("…", ""))));
  const mark = () => {
    $("jobs-stage").textContent = STAGES[i];
    [...list.children].forEach((li, k) => {
      li.classList.toggle("done", k < i);
      li.classList.toggle("now", k === i);
    });
  };
  mark();
  clearInterval(stageTimer);
  stageTimer = setInterval(() => {
    i = Math.min(i + 1, STAGES.length - 1);
    mark();
  }, 9000);
  try {
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: lastProfile, preferences }),
    });
    const data = await res.json().catch(() => ({}));
    if (myRequest !== jobsRequest) return; // a newer search started
    if (!res.ok) throw new Error(data.detail || `Job search failed (${res.status}).`);
    renderJobs(data);
  } catch (err) {
    if (myRequest !== jobsRequest) return;
    $("jobs-error-text").textContent = err.message || "Job search failed.";
    $("jobs-error").classList.remove("hidden");
  } finally {
    if (myRequest === jobsRequest) {
      clearInterval(stageTimer);
      $("jobs-loading").classList.add("hidden");
    }
  }
}
$("jobs-retry").addEventListener("click", searchJobs);
$("jobs-refresh").addEventListener("click", searchJobs);

const SECTIONS = [
  { key: "fresh", title: "Fresh: posted in the last 24 hours", short: "Last 24h",
    note: "Newest openings that meet your salary filter. Apply early." },
  { key: "recent", title: "Recently posted: last 7 days", short: "Last 7 days",
    note: "Posted this week and meeting your salary filter." },
  { key: "strong_matches", title: "Strong matches: older but still open", short: "Strong matches",
    note: "Still accepting applications on the employer's site and a strong fit for you." },
  { key: "watchlist", title: "Salary verification watchlist", short: "Salary not disclosed",
    note: "Relevant open jobs where the employer hasn't published pay (common in India), so your minimum " +
          "salary can't be confirmed. Ask about compensation early in the process." },
];

function ago(hours) {
  if (hours == null) return "Date unknown";
  if (hours < 1) return "Just now";
  if (hours < 24) return `${Math.round(hours)} hours ago`;
  const d = Math.round(hours / 24);
  return d === 1 ? "1 day ago" : `${d} days ago`;
}

function money(v, cur) {
  if (v == null) return "?";
  if (cur === "INR") return `₹${(v / 100000).toFixed(v >= 1e7 ? 0 : 1)} L`;
  return `${cur} ${Math.round(v).toLocaleString()}`;
}

function thresholdLabel(stats) {
  if (stats.salary_threshold == null) return null;
  return stats.salary_currency === "INR"
    ? `₹${(stats.salary_threshold / 100000).toFixed(1)} LPA`
    : `${stats.salary_currency} ${Math.round(stats.salary_threshold).toLocaleString()}/yr`;
}

function salaryFact(s, stats) {
  const div = el("div");
  if (s.status === "undisclosed") {
    div.className = "sal-warn";
    div.textContent = s.text && s.text !== "Not disclosed" ? `${s.text} (no figures)` : "Not disclosed";
    return div;
  }
  let conv = "";
  const sameAsShown = s.currency === s.converted_currency && s.period === "year";
  if (!sameAsShown && (s.annual_min_converted != null || s.annual_max_converted != null)) {
    const lo = s.annual_min_converted, hi = s.annual_max_converted, cur = s.converted_currency;
    let range;
    if (lo == null) range = `up to ${money(hi, cur)}`;
    else if (hi == null || hi === lo) range = money(lo, cur) + (hi == null ? "+" : "");
    else range = `${money(lo, cur)}–${money(hi, cur)}`;
    conv = ` ≈ ${range} per year`;
  }
  const t = thresholdLabel(stats);
  const status = {
    meets: t ? `✓ above ${t}` : "",
    spans: t ? `range crosses ${t}` : "",
    unconvertible: "couldn't convert currency",
  }[s.status] || "";
  div.className = s.status === "meets" ? "sal-ok" : (s.status === "spans" || s.status === "unconvertible") ? "sal-warn" : "";
  div.textContent = `${s.text}${conv}${status ? " · " + status : ""}`;
  if (s.basis) div.title = `Source: ${s.basis}`;
  return div;
}

function fact(label, content) {
  const f = el("div", "fact");
  f.append(el("small", null, label));
  f.append(typeof content === "string" ? el("div", null, content) : content);
  return f;
}

function link(text, href, className) {
  const a = el("a", className, text);
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function jobCard(j, stats) {
  const card = el("article", "job");

  const head = el("div", "job-head");
  const left = el("div");
  left.append(el("h3", "job-title", j.title), el("p", "job-company", j.company));
  const score = el("div", `score ${j.fit_score >= 75 ? "hi" : j.fit_score >= 60 ? "mid" : "lo"}`);
  score.style.setProperty("--p", String(Math.max(0, Math.min(100, j.fit_score))));
  score.title = `Fit score ${j.fit_score} / 100`;
  const num = el("span", null, String(j.fit_score));
  num.append(el("small", null, "fit"));
  score.append(num);
  head.append(left, score);

  const meta = el("div", "meta");
  if (j.age_hours != null && j.age_hours <= 24) meta.append(el("span", "pill new", "NEW"));
  meta.append(el("span", null, `📍 ${j.location || "Location not listed"}`));
  meta.append(el("span", null, `✓ ${j.location_match}`));
  if (j.workplace !== "unknown") meta.append(el("span", null, j.workplace[0].toUpperCase() + j.workplace.slice(1)));
  if (j.employment_type) meta.append(el("span", null, j.employment_type));
  const posted = el("span", null, `🕒 ${ago(j.age_hours)}`);
  if (j.posted_at) posted.title = `${j.date_basis}: ${new Date(j.posted_at).toLocaleString()}`;
  meta.append(posted);
  meta.append(el("span", j.verified_employer_page ? "pill verified" : "pill board",
    j.verified_employer_page ? `Employer page · ${j.source}` : `Job board · ${j.source}`));

  const facts = el("div", "facts");
  facts.append(fact("Salary", salaryFact(j.salary, stats)));
  facts.append(fact("Experience asked", j.experience_required || "Not stated"));
  const elig = j.eligibility === "yes" ? "Yes" : "Unclear";
  facts.append(fact("Can you apply?", j.eligibility_note ? `${elig}: ${j.eligibility_note}` : elig));

  const skills = el("div", "skills");
  j.matching_skills.forEach((s) => skills.append(el("span", "skill has", `✓ ${s}`)));
  j.missing_skills.forEach((s) => skills.append(el("span", "skill gap", `△ ${s}`)));

  const actions = el("div", "job-actions");
  actions.append(link("Apply ↗", j.apply_url, "btn primary"));
  if (j.url && j.url !== j.apply_url) actions.append(link("View posting", j.url, "btn"));
  const ids = [j.requisition_id && `Req ID ${j.requisition_id}`, j.department].filter(Boolean).join(" · ");
  if (ids) actions.append(el("span", "req", ids));

  card.append(head, meta, facts, el("p", "why", j.fit_reason));
  if (skills.childElementCount) card.append(skills);
  card.append(actions);
  return card;
}

function renderJobs(data) {
  const st = data.stats;
  const total = SECTIONS.reduce((n, s) => n + data[s.key].length, 0);
  $("jobs-count").textContent = total;
  const warming = st.boards_total && st.boards_loaded < st.boards_total
    ? ` The server is still loading company boards (${st.boards_loaded.toLocaleString()} of ` +
      `${st.boards_total.toLocaleString()}), so refresh in a minute for full coverage.` : "";
  $("jobs-summary").textContent =
    `Scanned ${st.jobs_scanned.toLocaleString()} live jobs from ${st.companies_scanned.toLocaleString()} company ` +
    `career pages and job boards in ${st.seconds}s. ${st.title_matches.toLocaleString()} matched your target ` +
    `roles, ${st.location_eligible} are open to your location; AI reviewed ${st.ai_reviewed} and recommends ` +
    `${total}.${warming}`;
  const kpi = (value, label, hl) => {
    const k = el("div", hl ? "kpi hl" : "kpi");
    k.append(el("b", null, value), el("span", null, label));
    return k;
  };
  $("jobs-kpis").replaceChildren(
    kpi(st.jobs_scanned.toLocaleString(), "live jobs scanned"),
    kpi(st.companies_scanned.toLocaleString(), "company career sites"),
    kpi(String(st.ai_reviewed), "read by AI against your resume"),
    kpi(String(total), "recommended for you", true));

  const jump = $("jobs-jump");
  const sections = $("jobs-sections");
  jump.replaceChildren();
  sections.replaceChildren();

  if (!total) {
    const box = el("div", "card");
    box.append(
      el("h2", null, "No matching jobs right now"),
      el("p", "muted", "Nothing passed all your filters today. Try adding more locations, allowing remote " +
        "work, or lowering the minimum salary, or check back later: job boards refresh every 30 minutes."));
    sections.append(box);
  } else {
    SECTIONS.forEach((s) => {
      const items = data[s.key];
      const a = el("a");
      a.href = `#sec-${s.key}`;
      a.append(document.createTextNode(`${s.short} `), el("b", null, String(items.length)));
      jump.append(a);

      const sec = el("section", "job-section");
      sec.id = `sec-${s.key}`;
      sec.append(el("h2", null, `${s.title} (${items.length})`), el("p", "muted small", s.note));
      if (!items.length) sec.append(el("div", "empty", "No jobs in this group right now."));
      items.forEach((j) => sec.append(jobCard(j, st)));
      sections.append(sec);
    });
  }
  $("jobs-results").classList.remove("hidden");
}
