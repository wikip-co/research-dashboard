"use strict";
const $ = (s) => document.querySelector(s),
  all = (s) => [...document.querySelectorAll(s)];
const view = $("#view"),
  modal = $("#modal");
let data,
  stats,
  icons,
  refreshing = false,
  noticeTimer,
  edit,
  editing = false,
  current,
  epoch = 0;
const nav = {
  overview: ["LayoutDashboard", "Overview"],
  review: ["BookOpenCheck", "Review"],
  alerts: ["Inbox", "Alerts"],
  runs: ["Activity", "Runs"],
  system: ["Cpu", "System"],
};
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (t) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        t
      ],
  );
const icon = (k) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[
    k
  ]
    .map(
      ([tag, attrs]) =>
        `<${tag} ${Object.entries(attrs)
          .map(([a, b]) => `${a}="${esc(b)}"`)
          .join(" ")}/>`,
    )
    .join("")}</svg>`;
const fmt = (n) => Number(n || 0).toLocaleString("en-US"),
  gib = (n) => (n / 2 ** 30).toFixed(1) + " GiB";
const clock = (t) =>
  Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");
const when = (t) =>
  t
    ? new Date(typeof t === "number" ? t * 1000 : t).toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "—";
const tag = (x, t = "") => `<span class="tag ${t}">${esc(x)}</span>`;
const btn = (name, action, cl = "", i = "") =>
  `<button type="button" class="${cl}" data-act="${esc(action)}">${i ? icon(i) : ""}${esc(name)}</button>`;
const intro = (h, p, extra = "") =>
  `<div class="intro between"><div><h1>${esc(h)}</h1><p>${esc(p)}</p></div>${extra}</div>`;
const metric = (title, num, sub, i, link) =>
  `<a class="metric" href="#${link}"><div class="between">${title}${icon(i)}</div><strong>${num}</strong><small>${sub}</small></a>`;
const detail = (title, t) =>
  t
    ? `<details><summary>${esc(title)}</summary><pre>${esc(typeof t === "string" ? t : JSON.stringify(t, null, 2))}</pre></details>`
    : "";
const badge = (state) =>
  tag(
    (state || "pending").replaceAll("_", " "),
    ["accept", "candidate", "finished", "running", "active"].includes(state)
      ? "ok"
      : ["failed", "reject", "interrupted"].includes(state)
        ? "bad"
        : ["defer", "queued", "stopping"].includes(state)
          ? "warn"
          : "",
  );
function toast(t) {
  $("#toast").textContent = t;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("#toast").textContent = ""), 5500);
}
async function api(path, body) {
  const res = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Research": "desk" },
          body: JSON.stringify(body),
        },
  );
  const obj = await res.json();
  if (!res.ok)
    throw Error(
      typeof obj.detail === "string"
        ? obj.detail
        : "Check the fields and try again.",
    );
  return obj;
}
const route = () => location.hash.slice(1).split("/")[0] || "overview";
const active = () =>
  data.services.some(
    (x) => x.key === "research-confirmation" && x.state === "active",
  );
const queued = () =>
  data.queue.filter((j) => ["running", "queued", "stopping"].includes(j.state));
const totalSec = () => data.cards.reduce((a, c) => a + (c.effort || 0), 0);
const decisions = () => data.cards.filter((c) => c.decision);
const pending = () => data.cards.filter((c) => !c.decision);
function caseRow(c) {
  return `<div class="line"><div class="grow"><a class="listbtn" href="#review/${c.id}"><strong>${esc(c.target)}</strong><small>${esc(c.title)}</small></a>
<small>${esc(c.batch)}${c.guided ? " · Guided" : ""} &nbsp; · &nbsp; ${esc(c.coverage)}${c.effort ? " · " + clock(c.effort) : ""}</small></div>${badge(c.decision)}<a aria-label="Open review" href="#review/${c.id}">${icon("ChevronRight")}</a></div>`;
}
function trialBox() {
  const t = data.trial,
    n = t.results.length,
    candidates = t.counts.candidate || 0,
    verified = (t.coverage.full || 0) + (t.coverage.abstract || 0);
  return `<div class="panel"><div class="between"><h3>Independent validation</h3>${tag(active() ? "Running" : n === t.total && n ? "Complete" : n ? "Interrupted" : "No batch", active() ? "ok" : "")}</div>
 <div class="between"><h2>${n} <span class="muted">of ${t.total} articles</span></h2><strong>${Math.round((100 * n) / (t.total || 1))}%</strong></div>
 <div class="chart" aria-label="First result for each article">${Array.from(
   { length: t.total },
   (_, i) => {
     const r = t.results[i];
     return `<i title="${i + 1} · ${esc(r?.outcome || "waiting")}" class="${!r ? "" : r.outcome === "candidate" ? "candidate" : r.coverage ? "held" : "missing"}"></i>`;
   },
 ).join("")}</div>
 <div class="row muted">${[
   ["#1e785a", candidates, "drafts"],
   ["#e6b762", verified - candidates, "held"],
   ["#a5b4b1", n - verified, "source issues"],
 ]
   .map(
     ([color, count, k]) =>
       `<span><i class="dot" style="background:${color}"></i>${count} ${k}</span>`,
   )
   .join("")}</div>
 <div class="detail between"><span class="muted">Verified sources</span><strong>${t.coverage.full || 0} full texts · ${t.coverage.abstract || 0} abstracts</strong></div>
 ${active() ? t.current.map((x) => `<div class="line"><div><strong>Article ${x.number} · ${esc(x.stage)}</strong><small>${esc(x.title)}</small></div></div>`).join("") : ""}
 <a class="button" style="margin-top:12px" href="#runs">Inspect runs ${icon("ArrowRight")}</a></div>`;
}
function meter(name, used, total) {
  return `<div class="between"><strong>${name}</strong><small>${gib(used)} / ${gib(total)}</small></div><div class="track"><i style="width:${(100 * used) / (total || 1)}%"></i></div>`;
}
function models(full = false) {
  const h = data.host;
  return `<div class="panel"><div class="between"><h3>Model services</h3>${full ? "" : `<a href="#system" class="button">Manage ${icon("ArrowUpRight")}</a>`}</div>
 ${data.services
   .filter((s) => s.port && (full || s.control))
   .map(
     (s) =>
       `<div class="line"><div><strong><i class="dot ${s.ready ? "on" : ""}"></i>${esc(s.label)}</strong><small>Port ${s.port} ${s.memory ? " · " + gib(s.memory) + " host" : ""}</small></div>${s.ready ? tag("Ready", "ok") : s.state === "active" ? tag("No health response", "warn") : badge(s.state)}${full && s.control ? btn(s.state === "active" ? "Stop" : "Start", "model:" + s.key + ":" + (s.state === "active" ? "stop" : "start"), "chip") : ""}</div>`,
   )
   .join("")}
 <div style="margin-top:22px">${meter("GPU memory", h.vram, h.gpu)}<br>${meter("Host memory", h.used, h.ram)}</div></div>`;
}
function overview() {
  const p = pending(),
    n = decisions().length;
  return (
    intro(
      "Research overview",
      "Scholar intake, local inference and editorial review on Iconium.",
    ) +
    `<div class="metrics">${metric("Scholar alerts", fmt(stats.total), fmt(stats.papers) + " unique papers", "Inbox", "alerts")}
 ${metric("Selected", fmt(stats.waiting), "Awaiting processing", "Layers", "alerts/selected")}
 ${metric("Review desk", p.length, n + " decisions saved", "BookOpenCheck", "review")}
 ${metric("Active jobs", queued().filter((j) => j.state === "running").length + Number(active()), queued().filter((j) => j.state === "queued").length + " queued · " + (data.paused ? "paused" : "draft only"), "CirclePlay", "runs")}</div>
 <div class="cols"><div>${trialBox()}<div class="panel"><div class="between"><h3>Next for review</h3><a class="button" href="#review">View all ${icon("ArrowRight")}</a></div>${p.slice(0, 3).map(caseRow).join("") || "No pending contributions."}</div></div>
 <div>${models()}<div class="panel"><h3>Scholar inbox</h3>${["selected", "review", "rejected"].map((k) => `<div class="line"><a class="grow" href="#alerts/${k}">${k === "review" ? "Needs triage" : k === "selected" ? "Selected" : "Rejected"}</a><strong>${fmt(stats[k])}</strong></div>`).join("")}<p class="muted" style="margin-top:18px">Last intake · ${when(stats.synced)}</p></div></div></div>`
  );
}
let reviewFilter = "all";
function reviewList() {
  const first = pending().find((x) => x.guided),
    saved = decisions(),
    accepted = saved.filter((c) => c.decision === "accept"),
    seconds = totalSec();
  const list = data.cards.filter(
    (c) =>
      reviewFilter === "all" ||
      (reviewFilter === "pending" && !c.decision) ||
      (reviewFilter === "saved" && c.decision) ||
      reviewFilter === c.batch,
  );
  return (
    intro(
      "Editorial desk",
      "Review the evidence, revise the wording and time each decision.",
      '<a class="button" href="/api/export">' +
        icon("Download") +
        " Export decisions</a>",
    ) +
    `<div class="metrics">${metric("Pending", pending().length, saved.length + " reviewed", "BookOpen", "review")}
 ${metric("Accepted", accepted.length, accepted.filter((c) => !c.changed).length + " without edits", "Check", "review")}
 ${metric("Active time", clock(seconds), seconds ? ((3600 * accepted.length) / seconds).toFixed(1) + " accepted / hour" : "No timed reviews", "Timer", "review")}
 ${metric("Factual flags", saved.filter((c) => c.factual).length, saved.filter((c) => c.changed).length + " edited drafts", "TriangleAlert", "review")}</div>
 ${first ? `<div class="panel between"><div class="grow"><h3>Start with a guided review</h3><small>Check one comparison against the quote. Edit the suggested wording or explain what is missing.</small></div><a class="button" href="#review/${first.id}">Review ${esc(first.target)} ${icon("ArrowRight")}</a></div>` : ""}
 <div class="panel"><div class="between"><h3>Review by statement</h3><a class="button primary" href="#review/composition">Article preview</a></div><p class="muted">Check findings, interpretations and background by subject. Open any draft to extract more.</p>
 ${data.statement_effort ? statementMetrics(data.statement_effort) : ""}<div class="row">${data.cards
   .filter((x) => x.statements != null)
   .map(
     (x) =>
       `<a class="button" href="#review/statements/${x.id}">#${x.id} · ${esc(x.target)} · ${x.statement_decided}/${x.statements} reviewed</a>`,
   )
   .join("")}</div></div>
 ${data.samples?.length ? `<div class="panel"><h3>Extraction samples</h3>
 <p class="muted">These verified sources have statement suggestions only. Your selections stay separate from article approvals.</p>
 ${data.samples.map((x) => `<a class="line" href="#review/statements/${x.id}"><div><strong>${esc(x.title)}</strong><small>Sample ${-x.id} · ${esc(x.coverage)} · ${x.reviewed}/${x.total} reviewed</small></div>${icon("ArrowRight")}</a>`).join("")}</div>` : ""}
 <div class="panel between"><div><h3>Compare editorial approaches</h3><small>Review masked shortlists and grouped outlines separately from your saved decisions.</small></div><a class="button" href="/comparisons">Pilot ${icon("ArrowRight")}</a><a class="button" href="/comparisons?round=replication">New articles ${icon("ArrowRight")}</a><a class="button" href="#review/results">Results</a></div>
 <div class="panel between"><div><h3>Compare related passages</h3><small>Rate evidence suggestions without seeing the search method.</small></div><a class="button" href="#review/passages">Passage check ${icon("ArrowRight")}</a></div>
 <div class="panel"><div class="filters">${["all", "pending", "saved", "Editorial baseline", "Validation"].map((k) => btn(k[0].toUpperCase() + k.slice(1), "filter:" + k, reviewFilter === k ? "primary chip" : "chip")).join("")}</div>
 <p class="muted">Baseline includes AI corrections. Validation contains new first-pass drafts. Acceptance records your assessment and keeps the contribution private.</p>
 ${list.map(caseRow).join("") || '<p class="detail">No drafts in this group.</p>'}</div>`
  );
}
function statementMetrics(x) {
  const rate = x.kept_per_hour == null
    ? "No fully timed decisions yet"
    : x.kept_per_hour + " kept per timed hour · " + x.timed + " fully timed decisions";
  return `<p>${x.kept} kept across ${x.decisions} decisions · ${x.unchanged} kept as written<br><small>${rate}. Rates cover statements with the timer used on every save, including skips. These are private selections.</small></p>`;
}
function runs() {
  return (
    intro(
      "Pipeline runs",
      "Automatic checks, saved outcomes and the private draft queue.",
      btn(
        data.paused ? "Resume queue" : "Pause queue",
        "pause",
        "",
        data.paused ? "Play" : "Pause",
      ),
    ) +
    `<div class="panel"><div class="between"><h3>Dashboard jobs</h3>${tag(data.paused ? "Paused" : active() ? "Waiting for validation" : "Serial queue")}</div>
 <p class="muted">Pausing affects queued dashboard jobs. An active validation batch keeps its place.</p>
 ${data.queue.map((j) => `<div class="line"><div><strong>#${j.id} · ${esc(j.label)}</strong><small>${when(j.created)} · ${esc(j.outcome || j.progress || j.options.op)} ${j.started ? " · " + clock((j.finished || data.now) - j.started) : ""}</small></div>${badge(j.state)}${["running", "queued"].includes(j.state) ? btn("Cancel", "cancel:" + j.id, "chip") : ""}${btn("Details", "trace:job:" + j.id, "chip")}</div>`).join("") || '<div class="detail">Use New run to queue a URL, a Scholar batch or an inbox sync.</div>'}</div>
 <div class="cols">${trialBox()}<div class="panel"><h3>First outcomes</h3>${Object.entries(
   data.trial.counts,
 )
   .sort((a, b) => b[1] - a[1])
   .map(
     ([k, v]) =>
       `<div class="line"><div>${badge(k)}</div><strong>${v}</strong></div>`,
   )
   .join("")}</div></div>
 <div class="panel"><h3>Validation history</h3>${[...data.trial.results]
   .reverse()
   .map(
     (r) =>
       `<div class="line"><div><strong>Article ${r.case + 1} · ${esc(r.title)}</strong><small>${esc(r.backend || "Retrieval")} · ${esc(r.coverage || "Unverified")} · ${Math.round((r.capture || 0) + (r.seconds || 0))}s</small></div>${badge(r.outcome)}${r.retry ? btn("Retry", "retry:" + r.case, "chip") : ""}${btn("Trace", "trace:trial:" + r.case, "chip")}</div>`,
   )
   .join("")}</div>`
  );
}
function stageRows(block) {
  return Object.entries(block.stages)
    .map(
      ([name, row]) =>
        `<tr><td>${esc(name.replaceAll("_", " "))}</td><td>${fmt(row.unique_completed)}</td><td>${fmt(row.failures)}</td><td>${fmt(row.rejections)}</td><td>${fmt(row.retries)}</td></tr>`,
    )
    .join("");
}
function telemetryColumn(title, block, tone, note) {
  return `<section class="panel telemetry ${tone}"><h3>${esc(title)}</h3><p class="muted">${esc(note)}</p>
    <p>Reader-visible pages · <strong>${fmt(block.verified_reader_visible_pages)}</strong> · Pipeline failures · ${fmt(block.pipeline_failures)}</p>
    <table class="telemetry-table"><thead><tr><th>Stage</th><th>Completed</th><th>Failures</th><th>Rejections</th><th>Retries</th></tr></thead><tbody>${stageRows(block)}</tbody></table></section>`;
}
function telemetryGrid(report) {
  const published = report.throughput?.published_articles_count ?? 0;
  return `<div class="panel"><p>Genuine published articles · <strong>${fmt(published)}</strong>. Simulated receipts · ${fmt(report.desk_inventory?.simulated_receipts || 0)}. A simulated 12-stage run cannot increase the genuine published count.</p></div>
    <div class="telemetry-grid">${telemetryColumn("Genuine", report.genuine, "genuine", "Events recorded with simulated set to false.")}${telemetryColumn("Simulated", report.simulated, "simulated", "Test and mock receipts. These stay out of the genuine published count.")}</div>`;
}
async function workflowView(epochNow) {
  view.innerHTML =
    intro(
      "Workflow telemetry",
      "Twelve-stage publication counts split into genuine receipts and simulated test receipts.",
      '<a class="button" href="#system">System</a>',
    ) + `<div id="telemetry"><p>Loading workflow metrics…</p></div>`;
  const report = await api("metrics/workflow");
  if (epochNow !== epoch) return;
  const host = $("#telemetry");
  if (host) host.innerHTML = telemetryGrid(report);
}
function system() {
  const h = data.host;
  return (
    intro("System", "Local model readiness and host resources.", '<a class="button" href="#system/workflow">Workflow telemetry</a>') +
    `<div class="cols"><div>${models(true)}<div class="panel"><h3>Pipeline services</h3>${data.services
      .filter((s) => !s.port)
      .map(
        (s) =>
          `<div class="line"><div>${esc(s.label)}</div>${badge(s.state)}</div>`,
      )
      .join("")}</div></div>
 <div><div class="panel"><h3>Iconium</h3>${meter("Workspace disk", h.storage - h.free, h.storage)}<small>${gib(h.free)} available</small><div class="detail">CPU load · ${h.load.map((x) => x.toFixed(1)).join(" / ")}<br><small>1, 5 and 15 minutes · ${h.threads} threads</small></div>
 <div class="tiny">Local access</div>${esc(location.host)}<p class="muted">HTTP · trusted LAN · no login</p></div>
 <div class="panel"><h3>Operating rules</h3><p>Qwen handles generation. Clef can run alongside it. Stop both before starting Nemotron.</p><p class="detail">${active() ? "Validation owns the models. Controls unlock after it finishes." : "Dashboard jobs leave warmed models running. Stop them here when finished."}</p>
 <small>The embedding model runs on demand on CPU. Host memory figures include each service’s cache.</small></div></div></div>`
  );
}

let alarm,
  watch = 0,
  started = 0;
function elapsed() {
  return watch + (started ? (performance.now() - started) / 1000 : 0);
}
function paintTime() {
  if ($("#watch")) $("#watch").textContent = clock(elapsed());
}
function timer(on) {
  if (!edit) return;
  if (started && !on) {
    watch = elapsed();
    started = 0;
  }
  if (!started && on) started = performance.now();
  if ($("#toggle"))
    $("#toggle").textContent = started ? "Pause timer" : "Start timer";
  paintTime();
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) timer(false);
});
setInterval(paintTime, 500);
function editor(cid, c) {
  edit = { cid, c, ratings: { ...c.prior?.ratings } };
  watch = 0;
  started = 0;
  editing = false;
  const record = data.cards.find((x) => x.id === cid),
    prior = c.prior;
  const doi = /^10\.\d{4,9}\//.test(c.doi)
    ? `<a class="button" href="https://doi.org/${esc(encodeURI(c.doi))}" target="_blank" rel="noopener noreferrer">Original article ${icon("ExternalLink")}</a>`
    : "";
  view.innerHTML = `<div class="editor">
 <div class="intro between"><a href="#review" class="button">${icon("ChevronLeft")} Review desk</a><div class="row">${tag(record.batch)}${tag(c.coverage, c.coverage === "full" ? "ok" : "warn")}${doi}</div></div>
 <div class="panel"><div class="tiny">${esc(c.target)} · ${esc(c.journal)} · ${esc(c.date)}</div><h2 style="margin-top:9px">${esc(c.title)}</h2>
 <a class="button primary" href="#review/statements/${cid}">${record.statements == null ? "Find more statements" : "Review " + record.statements + " statements"} ${icon("ArrowRight")}</a>
 ${c.coverage !== "full" ? '<p class="detail">Coverage is limited. Keep the finding within the available text.</p>' : ""}
 ${c.background?.basis ? '<p class="detail">Cited background. The underlying work has not been independently verified.</p>' : ""}
 <div class="detail"><strong>${esc(c.study_type || "Study design")}</strong>
 ${c.guidance ? `<p class="guided"><strong>AI review tip</strong> · ${esc(c.guidance.intro)}</p>` : ""}
 <details ${c.guidance ? "open" : ""}><summary>How to review this draft</summary>
 <ol><li>Read each statement and its source quote. Check who was studied, what was tested and what changed.</li><li>Edit only what needs correcting. Preserve the exact treatment, comparison and important null findings.</li><li>Flag factual issues. Save Accept if the revised draft is usable, Defer if evidence or a label needs checking, or Reject if the contribution is unsuitable.</li></ol>Accept saves your editorial judgment. Recheck the saved version to run the evidence checks again. Neither step publishes.</details></div>
 ${detail("Abstract", c.abstract)}${detail("Verified article text · up to 250,000 characters", c.article)}${detail("Existing wiki page", c.context)}${detail("Original proposed change", c.diff)}</div>
 <div class="between sticky"><h3>Draft review</h3><div class="row">${icon("Timer")}<span id="watch">0:00</span><button type="button" id="toggle" data-act="timer">Start timer</button></div></div>
 <form id="reviewForm">
 ${c.claims
   .map((b, i) => {
     const draft = prior?.claims[i] || b,
       hint = c.guidance?.items?.[i];
     return `<div class="split">
 <div class="panel"><div class="between"><h3>Statement ${i + 1}</h3>${badge(b.evidence_scope)}</div>
 <div class="muted">${esc(b.heading)}</div>
 ${hint ? `<div class="detail"><strong>Review tip</strong><p>${esc(hint.reason)}</p>${hint.revision ? `<p class="guided">${esc(hint.revision)}</p>${btn("Use this wording", "suggest:" + i, "chip", "FileText")}` : ""}</div>` : ""}
 <label>Subsection<input id="sub${i}" required maxlength="500" value="${esc(draft.subsection)}"></label>
 <label>Proposed wording<textarea required maxlength="5000" rows="7" id="text${i}">${esc(draft.text)}</textarea></label>${detail("Initial wording", b.text)}</div>
 <div class="panel"><div class="between"><h3>Source evidence</h3>${badge(b.claim_kind)}</div>
 <blockquote>${esc(b.source_quote)}</blockquote>${b.certainty_quote ? `<blockquote>${esc(b.certainty_quote)}</blockquote>` : ""}
 ${detail("Surrounding passage", c.source?.[i]?.context)}${detail("Quantities and offsets", c.records?.[i]?.provenance)}
 </div></div>`;
   })
   .join("")}
 ${
   c.related.groups?.length
     ? `<div class="panel"><h3>Related passages</h3><p class="muted">${esc(c.related.method)} · Suggestions only. Rate whether each passage helps you evaluate the outcome.</p>
 ${c.related.groups
   .map(
     (g, i) =>
       `<details class="evidence"><summary>${esc(g.query)}</summary>${g.hits
         .map((hit, j) => {
           const key = i + "-" + j;
           return `<blockquote>${esc(hit.quote)}</blockquote><label>Relevance<select data-rating="${key}">${[
             ["", "Unrated"],
             ["useful", "Useful context"],
             ["irrelevant", "Irrelevant"],
             ["misleading", "Potentially misleading"],
           ]
             .map(
               ([value, name]) =>
                 `<option value="${value}" ${prior?.ratings?.[key] === value ? "selected" : ""}>${name}</option>`,
             )
             .join("")}</select></label>`;
         })
         .join("")}</details>`,
   )
   .join("")}</div>`
     : ""
 }
 <div class="panel">${detail("Evidence audit", c.audit)}${detail("Support check", c.support)}
 <label>Editorial feedback<textarea id="note" placeholder="What needed correcting? What should the writer preserve?" maxlength="5000">${esc(prior?.note)}</textarea></label>
 <label class="inline"><input type="checkbox" id="flag" ${prior?.factual ? "checked" : ""}> Factual issue identified</label>
 <div class="between"><div class="row"><select aria-label="Decision" id="verdict" required><option value="">Choose decision</option>${["accept", "defer", "reject"].map((k) => `<option value="${k}" ${prior?.decision === k ? "selected" : ""}>${k[0].toUpperCase() + k.slice(1)}</option>`).join("")}</select>
 <button class="primary">${icon("Check")} Save decision</button></div>${prior?.decision === "accept" ? btn("Recheck saved version", "check:" + c.version, "", "RefreshCw") : ""}</div>
 <p class="muted" style="margin-top:14px">${prior ? "Last decision · " + esc(prior.decision) + ". " : ""}Saved privately on Iconium. Acceptance never publishes. Recheck edited drafts separately.</p></div>
 </form><div class="between"><a href="#review">Back to all drafts</a>${btn("Next pending draft", "next", "", "ArrowRight")}</div></div>`;
  $("#reviewForm").oninput = () => {
    editing = true;
    timer(true);
  };
  $("#reviewForm").onsubmit = saveDecision;
  timer(!document.hidden);
}
async function saveDecision(e) {
  e.preventDefault();
  timer(false);
  const { cid, c } = edit,
    ratings = {};
  for (const el of all("[data-rating]"))
    if (el.value) ratings[el.dataset.rating] = el.value;
  const record = {
    seconds: elapsed(),
    digest: c.digest,
    version: c.version,
    factual: $("#flag").checked,
    note: $("#note").value,
    decision: $("#verdict").value,
    ratings,
    claims: c.claims.map((_, i) => ({
      text: $("#text" + i).value,
      subsection: $("#sub" + i).value,
    })),
  };
  const save = e.submitter;
  save.disabled = true;
  try {
    await api("cards/" + cid, record);
    editing = false;
    await refresh(true);
    toast("Saved privately · " + record.decision);
    if ($("#verdict")) $("#verdict").scrollIntoView({ block: "center" });
  } catch (err) {
    save.disabled = false;
    toast(err.message);
  }
}
window.addEventListener("beforeunload", (e) => {
  if (editing) {
    e.preventDefault();
    e.returnValue = true;
  }
});
let articles = [],
  page = 0;
function alerts(status) {
  view.innerHTML =
    intro(
      "Scholar alerts",
      fmt(stats.messages) +
        " messages · " +
        fmt(stats.papers) +
        " unique papers · " +
        fmt(stats.processed) +
        " processed",
      btn("Sync inbox", "sync", "", "RefreshCw"),
    ) +
    `<form class="filters" id="find"><input type="search" aria-label="Search alerts" id="q" placeholder="Title, DOI, host or alert name" maxlength="160"><select aria-label="Status" id="status"><option value="">All statuses</option><option value="selected">Selected</option><option value="review">Needs triage</option><option value="rejected">Rejected</option></select><label class="inline"><input id="unprocessed" type="checkbox">Unprocessed</label><button class="primary">${icon("Search")}Search</button></form><div class="panel" id="articles"></div>`;
  $("#status").value = status || "";
  $("#unprocessed").checked = status === "selected";
  $("#find").onsubmit = (e) => {
    e.preventDefault();
    search(0);
  };
  $("#status").onchange = $("#unprocessed").onchange = () => search(0);
  search(0);
}
let searchNo = 0;
async function search(offset) {
  const node = $("#articles"),
    seq = ++searchNo;
  const params = new URLSearchParams({
    q: $("#q").value,
    status: $("#status").value,
    pending: $("#unprocessed").checked,
    offset,
  });
  node.textContent = "Searching…";
  try {
    const r = await api("alerts?" + params);
    if (seq !== searchNo) return;
    articles = r.items;
    page = offset;
    const pager = `<div class="between"><strong>${r.count ? fmt(offset + 1) + "–" + fmt(offset + r.items.length) + " of " : ""}${fmt(r.count)} alerts</strong><div class="row">${offset ? btn("Previous", "prevAlerts", "chip", "ChevronLeft") : ""}${offset + r.items.length < r.count ? btn("Next", "nextAlerts", "chip", "ChevronRight") : ""}</div></div>`;
    node.innerHTML =
      pager +
      articles
        .map(
          (r, i) =>
            `<div class="line"><div><strong>${esc(r.title)}</strong><small>${esc(r.source_host)} · ${esc(r.alert_name)} · ${when(r.received_at)} · Score ${r.score} ${r.processed_at ? " · Processed" : ""}</small>${detail("Article details", [r.doi, r.publication_info, r.snippet, r.url].filter(Boolean).join("\n\n"))}</div>${badge(r.status)}${btn("Draft", "article:" + i, "chip", "CirclePlay")}</div>`,
        )
        .join("") +
      (articles.length > 5 ? pager : "");
  } catch (err) {
    node.textContent = err.message;
  }
}
function dialog(title, body) {
  modal.innerHTML = `<div class="between"><h2>${esc(title)}</h2>${btn("Close", "close", "subtle", "X")}</div>${body}`;
  if (!modal.open) modal.showModal();
}
function runForm(type = "url", article = null, trial = 0) {
  const extra = type === "retry",
    sync = type === "sync",
    batch = type === "batch";
  dialog(
    sync
      ? "Sync Scholar alerts"
      : extra
        ? "Retry held article"
        : "New pipeline run",
    `<form id="runform">
 ${
   sync
     ? '<label>Days of Gmail alerts<input id="days" type="number" required min="1" max="30" value="7"></label><p>This updates the Scholar database using your existing account.</p>'
     : extra
       ? `<div class="detail">Article ${trial + 1} · try an alternate selection using the existing verified capture and hold. Its original outcome will stay in the benchmark.</div><label>Additional background destinations<input type="number" min="0" max="3" required id="extra" value="1"></label>`
       : `<div class="filters">${btn("Article URL", "new", batch ? "" : "primary")}${btn("Selected batch", "batch", batch ? "primary" : "")}</div>
 ${
   batch
     ? `<label>Highest scoring unprocessed DOI articles<input type="number" id="amount" min="1" max="25" value="3" required></label>
 <label class="inline"><input type="checkbox" id="sections">Extract private statements only</label>
 <div id="reading" hidden>
 <label>Statement highlights<select id="ranking">
 <option value="current">Current highlights</option><option value="position">Abstract thesis and section endings</option>
 <option value="clef">Clef relevance</option><option value="hybrid">Clef plus thesis</option><option value="coverage">Across sections</option><option value="balanced">Balanced · four highlights with Clef</option>
 </select></label>
 <label>Limit per ranking<input type="number" min="1" max="25" id="readingLimit" disabled placeholder="Automatic"></label>
 <small>All candidates stay available. Thesis and Clef default to three each. Combining them can double the limit. Across sections adapts to the paper.</small>
 <label class="inline"><input type="checkbox" id="cleanup">Try standalone wording cleanup</label>
 <label class="inline"><input type="checkbox" id="secondLook">Check for missing abstract findings in one extra pass</label>
 <label class="inline"><input type="checkbox" id="recoverAbstracts">Match structured abstracts inside full texts</label></div>
 <small id="sectionHint" hidden>Choose fresh DOI titles matching existing page names or aliases. Skip previous section captures. No article draft or claim support check. Open Review → Extraction samples afterward.</small>
 <label class="inline"><input type="checkbox" id="triage">Prioritize titles with Clef in groups of four</label><small id="draftHint">Dry runs leave alerts unprocessed. Repeating the same batch can revisit the same papers.</small>`
     : `${article ? `<p>${esc(article.title)}</p>` : ""}<label>Public HTTPS article URL<input type="url" id="url" maxlength="2048" placeholder="https://doi.org/10.…" required value="${esc(article?.url)}" ${article ? "readonly" : ""}></label>
 <label class="inline"><input type="checkbox" id="background">Focus on cited background findings</label>`
 }
 <label>Claim support<select id="clef"><option value="required">Clef required</option><option value="auto">Use if available</option><option value="off">Disabled for diagnostics</option></select></label>
 <label>Evidence budget in characters<input type="number" min="4000" max="75000" value="18000" required id="budget"></label>
 <label class="inline"><input type="checkbox" id="warm" checked>Start required models and keep them warm</label>`
 }
 <div class="detail">${active() ? "The current validation run has priority. This request will wait in the queue. " : ""}${sync ? "No publication." : "Private drafts only. No GitHub PR or public archive. Retrieval can use Browse on Iconium."}</div>
 <p id="feedback" role="alert"></p><button class="primary">${icon("Plus")} Add to queue</button></form>`,
  );
  if (batch) {
    $("#sections").onchange = () => {
      const enabled = $("#sections").checked;
      $("#sectionHint").hidden = !enabled;
      $("#reading").hidden = !enabled;
      $("#readingLimit").disabled = !enabled;
      $("#draftHint").hidden = enabled;
      for (const id of ["#clef", "#budget"]) {
        $(id).disabled = enabled;
        $(id).closest("label").hidden = enabled;
      }
    };
  }
  $("#runform").onsubmit = async (e) => {
    e.preventDefault();
    const options = sync
      ? { op: type, days: +$("#days").value }
      : extra
        ? { op: type, case: trial, extra: +$("#extra").value }
        : {
            op: type,
            clef: batch && $("#sections").checked && !$("#triage").checked
              ? "off"
              : $("#clef").value,
            budget: +$("#budget").value,
            warm: $("#warm").checked,
            ...(batch
              ? { count: +$("#amount").value, triage: $("#triage").checked, sections: $("#sections").checked,
                  ...($("#sections").checked ? {
                    ranking: $("#ranking").value,
                    limit: +$("#readingLimit").value || null,
                    cleanup: $("#cleanup").checked,
                    second_look: $("#secondLook").checked,
                    recover_abstracts: $("#recoverAbstracts").checked,
                  } : {}) }
              : {
                  url: $("#url").value.trim(),
                  background: $("#background").checked,
                  article_key: article?.article_key || "",
                }),
          };
    e.submitter.disabled = true;
    try {
      const r = await api("jobs", options);
      modal.close();
      location.hash = "runs";
      toast("Queued job #" + r.id);
      await refresh();
    } catch (err) {
      $("#feedback").textContent = err.message;
      e.submitter.disabled = false;
    }
  };
}

async function click(action) {
  const [a, b, c] = action.split(":");
  if (a === "extract") {
    const r = await api("statements/" + b + "/generate", {});
    toast("Queued extraction #" + r.id);
    location.hash = "runs";
  } else if (a === "suggest") {
    const input = $("#text" + b),
      old = edit.c.claims[Number(b)].text;
    if (
      input.value !== old &&
      !confirm("Replace your current wording with the suggestion?")
    )
      return;
    input.value = edit.c.guidance.items[b].revision;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
    toast("Wording applied. Review the draft before saving.");
  } else if (a === "report") {
    const summary = await api("ratings/summary");
    dialog(
      "Passage ratings",
      Object.entries(summary)
        .map(
          ([batch, rows]) =>
            `<p class="detail">${esc(batch)}</p>${Object.entries(rows)
              .map(
                ([method, counts]) =>
                  `<div class="line"><div><strong>${esc(method)}</strong><small>${Object.entries(
                    counts,
                  )
                    .map(([name, n]) => esc(name) + " " + n)
                    .join(" · ")}</small></div></div>`,
              )
              .join("")}`,
        )
        .join("") || "No saved ratings.",
    );
  } else if (a === "close") modal.close();
  else if (["new", "sync", "batch", "article", "retry"].includes(a))
    runForm(
      a === "new" || a === "article" ? "url" : a,
      a === "article" ? articles[+b] : null,
      +b,
    );
  else if (a === "timer") timer(!started);
  else if (a === "filter") {
    reviewFilter = b;
    view.innerHTML = reviewList();
  } else if (a === "next") {
    const n = pending().find((r) => r.id !== edit.cid);
    location.hash = n ? "review/" + n.id : "review";
  } else if (a === "check") {
    if (editing) throw Error("Save your changes first.");
    const result = await api("jobs", { op: "check", version: +b });
    toast("Recheck queued · job #" + result.id);
  } else if (a === "trace") {
    const r = await api("trace/" + b + "/" + c),
      job = b === "job" && data.queue.find((j) => j.id === +c);
    dialog(
      "Run details",
      `<p class="detail">${esc(r.title)}</p>${job ? detail("Run settings", job.options) : ""}${r.diagnostics?.length ? `<div class="detail"><strong>Review findings</strong>${r.diagnostics.map((issue) => `<p>${esc(issue)}</p>`).join("")}</div>` : ""}${r.steps.map((t) => `<div class="line"><div><strong>${esc(t.step)}</strong><small>${esc(t.file)} · ${esc(t.reason || t.exception || t.mode || "")}</small></div>${t.p != null ? tag("p " + t.p.toFixed(3)) : ""}${t.seconds != null ? esc(t.seconds) + " s" : t.ms != null ? esc(t.ms) + " ms" : ""}</div>`).join("") || "No completed stages yet."}`,
    );
  } else if (a === "pause")
    await api("queue/" + (data.paused ? "resume" : "pause"), {});
  else if (
    a === "cancel" &&
    confirm("Cancel this job? Existing local artifacts will be retained.")
  )
    await api("jobs/" + b + "/cancel", {});
  else if (a === "model" && confirm(c + " " + b + " on Iconium?")) {
    toast("Updating " + b + "…");
    await api("service/" + b + "/" + c, {});
    toast("Service request complete");
  } else if (a === "prevAlerts" || a === "nextAlerts") {
    await search(page + (a === "prevAlerts" ? -25 : 25));
    scrollTo(0, 0);
  }
  if (["pause", "cancel", "model", "check"].includes(a)) await refresh();
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  b.disabled = true;
  click(b.dataset.act)
    .catch((err) => toast(err.message))
    .finally(() => (b.disabled = false));
});
function shell() {
  const key = route();
  $("nav").innerHTML = Object.entries(nav)
    .map(
      ([k, [i, label]]) =>
        `<a href="#${k}" class="${key === k ? "selected" : ""}">${icon(i)}${label}${k === "review" ? "<b>" + pending().length + "</b>" : ""}</a>`,
    )
    .join("");
  $("#network").textContent = location.host;
  $("#trail").innerHTML =
    `<span>Research &nbsp; /</span> ${nav[key]?.[1] || "Workspace"}`;
  $("#live").innerHTML =
    '<i class="dot on"></i>Live · ' +
    new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
async function render() {
  const now = ++epoch;
  shell();
  const sub = location.hash.split("/")[1];
  if (route() === "review" && sub) {
    if (sub === "composition" || sub === "results") {
      const preview = sub === "composition";
      const doc = await api(preview ? "composition" : "comparisons/results");
      if (now === epoch) (preview ? articlePreview : comparisonResults)(doc);
      return;
    }
    if (sub === "statements") {
      const cid = Number(location.hash.split("/")[2]);
      const result = await api("statements/" + cid);
      if (now === epoch) {
        statementDesk(cid, result);
        const ordinal = location.hash.split("/")[3];
        if (result.ready && /^\d+$/.test(ordinal)) {
          $("#by-focus").value = "all";
          $("#by-focus").onchange();
          const form = $("#statement-" + ordinal);
          form?.scrollIntoView({block:"center"});
          if (form) form.querySelector(".placement").open = true;
        }
      }
      return;
    }
    if (sub === "passages") {
      const result = await api("ratings");
      if (now === epoch) comparisonPage(result);
      return;
    }
    const cid = Number(sub);
    const c = await api("cards/" + cid);
    if (now === epoch) editor(cid, c);
  } else if (route() === "alerts") alerts(sub);
  else if (route() === "system" && sub === "workflow") {
    await workflowView(now);
    return;
  } else
    view.innerHTML = (
      { review: reviewList, runs, system, overview }[route()] || overview
    )();
}
async function refresh(force = false) {
  if (refreshing && !force) return;
  refreshing = true;
  try {
    const state = await api("status");
    if (!stats || force || Date.now() - stats.at > 60000)
      stats = { ...(await api("counts")), at: Date.now() };
    data = state;
    if (
      force ||
      (!edit &&
        !["#review/passages","#review/composition","#review/results"].includes(location.hash) &&
        route() !== "alerts" &&
        !modal.open)
    )
      await render();
    else shell();
  } catch (err) {
    $("#live").textContent = "Offline";
    if (force || !data) toast(err.message);
  } finally {
    refreshing = false;
  }
}
window.addEventListener("hashchange", async () => {
  if (current === location.hash) return;
  if (editing && !confirm("Leave without saving the decision?")) {
    location.hash = current;
    return;
  }
  current = location.hash;
  timer(false);
  edit = null;
  editing = false;
  modal.close();
  scrollTo(0, 0);
  if (!data) return;
  try {
    await render();
  } catch (err) {
    view.textContent = err.message;
  }
});
async function boot() {
  icons = await (await fetch("/static/icons.json")).json();
  $("#new").innerHTML = icon("Plus") + " New run";
  $("#new").dataset.act = "new";
  current = location.hash;
  await refresh(true);
  alarm = setInterval(() => {
    if (!document.hidden) refresh();
  }, 6000);
}
boot();

function comparisonPage(r) {
  const t = r.item;
  view.innerHTML =
    `<div class="intro"><a class="button" href="#review">${icon("ChevronLeft")} Review desk</a></div>` +
    intro("Passage check", r.done + " of " + r.count + " outcomes rated") +
    (t
      ? `<form id="passages"><div class="panel"><div class="tiny">${esc(t.batch)} · ${esc(t.title)}</div><h2 style="margin-top:12px">${esc(t.question)}</h2>
 <p class="detail">Does the passage help an editor check this specific outcome? Consider comparators, null results, populations and limitations. If the source does not say enough, choose Unsure. Search methods stay hidden and identical suggestions appear once.</p>
 ${t.choices
   .map(
     (text, i) =>
       `<div class="evidence"><h3>Passage ${i + 1}</h3><blockquote>${esc(text)}</blockquote><div class="row">${[
         ["useful", "Useful"],
         ["irrelevant", "Unrelated"],
         ["misleading", "Misleading"],
         ["uncertain", "Unsure"],
       ]
         .map(
           ([k, v]) =>
             `<label class="inline"><input type="radio" name="r${i}" value="${k}" required>${v}</label>`,
         )
         .join("")}</div></div>`,
   )
   .join("")}
 <div class="between"><small>These ratings do not change the article.</small><button class="primary">Save &amp; continue ${icon("ArrowRight")}</button></div></div></form>`
      : '<div class="panel">All currently available comparisons have been reviewed.</div>') +
    btn("Show aggregate results", "report", "", "Activity");
  if (t)
    $("#passages").onsubmit = async (e) => {
      e.preventDefault();
      const form = new FormData(e.target);
      e.submitter.disabled = true;
      try {
        const next = await api("ratings", {
          digest: t.digest,
          answers: t.choices.map((_, i) => form.get("r" + i)),
        });
        if (location.hash === "#review/passages") {
          comparisonPage(next);
          scrollTo(0, 0);
        }
        toast("Relevance ratings saved");
      } catch (err) {
        toast(err.message);
        e.submitter.disabled = false;
      }
    };
}
