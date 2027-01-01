"use strict";
const get = (s) => document.querySelector(s),
  panel = get("#panel"),
  pause = get("#pause");
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const idle = get("#idle");
const roundParam = new URLSearchParams(location.search).get("round");
const endpoint =
  "/api/comparisons" +
  (roundParam === "replication" || roundParam === "exp0033"
    ? "?round=" + encodeURIComponent(roundParam)
    : "");
let last = null, active = null, began, touched, timing, phase;
function clock() {
  if (!active) return 0;
  const now = performance.now();
  if (last !== null) {
    const end = idle.checked ? Math.min(touched + 120000, now) : now;
    timing[phase] += Math.max(0, end - last) / 1000;
    last = now;
    if (idle.checked && now >= touched + 120000) {
      timing.idle_pauses++;
      timing.pauses++;
      last = null;
      panel.hidden = true;
      get("#phase").textContent = "Paused for inactivity. Resume to continue.";
    }
  }
  const seconds = timing.reading + timing.source + timing.editing;
  pause.textContent = (last === null ? "Resume · " : "Pause · ") +
    Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
  if (last !== null) get("#phase").textContent = {
    editing:"Editing a correction", source:"Checking source", reading:"Reading and rating"
  }[phase];
  return seconds;
}
function toggle(running) {
  if (!active) return;
  clock();
  if (!running && last !== null) timing.pauses++;
  last = running ? performance.now() : null;
  if (running) touched = last;
  panel.hidden = !running;
  if (!running) get("#phase").textContent = "Paused";
  clock();
}
function activity() {
  if (last === null) return;
  clock();
  if (last === null) return;
  touched = performance.now();
  phase = document.activeElement?.matches("textarea") ? "editing" :
    panel.querySelector("details[open]") ? "source" : "reading";
  clock();
}
pause.onclick = () => toggle(last === null);
for (const event of ["keydown","pointerdown","input","scroll","focusin","focusout","toggle"])
  document.addEventListener(event, activity, true);
document.addEventListener("visibilitychange", () => {
  if (document.hidden && active) toggle(false);
});
setInterval(clock, 500);
function ballot(line) {
  return `<fieldset class="panel"><legend>Assessment</legend>
 <select required aria-label="Assessment"><option value="">Choose a rating</option><option value="keep">Keep unchanged</option><option value="edit">Needs an edit</option><option value="skip">Skip</option><option value="uncertain">Unsure</option></select>
 <textarea hidden maxlength="2400" aria-label="Correction" placeholder="Describe the correction">${esc(line)}</textarea>
 <div>${Object.entries({
   scope: "Lost qualification",
   factual: "Factual error",
   duplicate: "Repetition",
   conflict: "Contradiction",
   omission: "Missing finding",
 })
   .map(([k, v]) => `<label><input type="checkbox" value="${k}">${v}</label>`)
   .join("")}</div>
 </fieldset>`;
}
function line(i) {
  return `<div class="panel"><small>${esc(i.subject || i.topic)} · ${esc(i.kind)}</small><p>${esc(i.text)}</p>
 <details><summary>Check source passage</summary><blockquote>${esc(i.quote)}</blockquote><small>${esc(i.doi || active.card.doi)} · ${esc(i.coverage || active.card.coverage)} · ${Number(i.start)}–${Number(i.end)}</small></details></div>`;
}
function show(data) {
  active = data.item;
  began = performance.now();
  timing = { reading:0, editing:0, source:0, pauses:0, idle_pauses:0 };
  phase = "reading";
  get("#controls").hidden = !active;
  get("#interrupted").checked = false;
  last = null;
  get("#error").textContent = "";
  get("#counter").textContent = `${data.done} of ${data.count} saved`;
  get("#meter").max = data.count || 1;
  get("#meter").value = data.done;
  pause.hidden = !active;
  panel.hidden = false;
  if (!active) {
    panel.textContent = data.count
      ? "Review complete. Your trial ratings are separate from editorial decisions."
      : "No private comparisons are installed.";
    return;
  }
  const c = active.card,
    wording = active.kind === "wording";
  const rows = wording
    ? `<details><summary>Read the ${c.coverage === "full" ? "captured article" : "full abstract"}</summary><p>${esc(c.body)}</p></details>` +
      c.items.map((i) => line(i) + ballot(i.text)).join("")
    : c.blocks
        .map(([k, items]) => `<h3>${esc(k)}</h3>` + items.map(line).join(""))
        .join("") + ballot("");
  panel.innerHTML = `<h1>${wording ? "Review statements" : esc(c.subject) + " · Review the outline"}</h1>
 <p>${wording ? "Judge each statement against the source. Check the subject, species, formulation and limitations." : "Rate the whole arrangement. Look for repeated outcomes, conflicts and missing qualifications. The same evidence may appear in a different order."}</p>
 <p class="muted">Private trial only. Similar passages may recur. The timer measures review effort. Opening evidence counts as source checking. Typing a correction takes precedence. Pause to stop the timer. Leaving before saving discards this screen’s edits.</p>
 <form>${rows}<button class="primary">Save and continue</button></form>`;
  document.querySelectorAll("fieldset").forEach((el) => {
    const select = el.querySelector("select"),
      area = el.querySelector("textarea");
    select.onchange = () => {
      area.hidden = select.value !== "edit";
      area.required = !area.hidden;
    };
  });
  get("form").onsubmit = submit;
  window.scrollTo(0, 0);
  toggle(!document.hidden);
}
async function request(body) {
  const response = await fetch(
    endpoint,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Research": "desk" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const data = await response.json();
  if (!response.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the ratings and try again.",
    );
  show(data);
}
function error(e) {
  get("#error").textContent = e.message;
}
async function submit(e) {
  e.preventDefault();
  if (last === null) return;
  const answers = Array.from(document.querySelectorAll("fieldset"), (el) => {
    const choice = el.querySelector("select").value;
    return {
      choice,
      text: choice === "edit" ? el.querySelector("textarea").value : "",
      flags: Array.from(
        el.querySelectorAll(":checked[type=checkbox]"),
        (x) => x.value,
      ),
    };
  });
  const seconds = clock();
  if (last === null) return;
  last = null;
  timing.wall = (performance.now()-began)/1000;
  timing.interrupted = get("#interrupted").checked;
  panel.hidden = true;
  pause.disabled = true;
  try {
    await request({ digest: active.digest, answers, seconds, timing });
  } catch (e) {
    toggle(!document.hidden);
    error(e);
  } finally {
    pause.disabled = false;
  }
}
request().catch(error);
