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
let last = null,
  elapsed = 0,
  active = null;
function clock() {
  const seconds =
    (elapsed + (last === null ? 0 : performance.now() - last)) / 1000;
  pause.textContent =
    (last === null ? "Resume · " : "Pause · ") +
    Math.floor(seconds / 60) +
    ":" +
    String(Math.floor(seconds % 60)).padStart(2, "0");
  return seconds;
}
function toggle(running) {
  const now = performance.now();
  if (last !== null) elapsed += now - last;
  last = running ? now : null;
  panel.hidden = !running;
  clock();
}
pause.onclick = () => toggle(last === null);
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
  elapsed = 0;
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
    ? `<details><summary>Read the full abstract</summary><p>${esc(c.body)}</p></details>` +
      c.items.map((i) => line(i) + ballot(i.text)).join("")
    : c.blocks
        .map(([k, items]) => `<h3>${esc(k)}</h3>` + items.map(line).join(""))
        .join("") + ballot("");
  panel.innerHTML = `<h1>${wording ? "Review statements" : esc(c.subject) + " · Review the outline"}</h1>
 <p>${wording ? "Judge each statement against the abstract. Check the subject, species, formulation and limitations." : "Rate the whole arrangement. Look for repeated outcomes, conflicts and missing qualifications. The same evidence may appear in a different order."}</p>
 <p class="muted">Private trial only. Similar passages may recur. Pause to stop the timer. Leaving before saving discards this screen’s edits.</p>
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
    "/api/comparisons",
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
  toggle(false);
  pause.disabled = true;
  try {
    await request({ digest: active.digest, answers, seconds });
  } catch (e) {
    toggle(!document.hidden);
    error(e);
  } finally {
    pause.disabled = false;
  }
}
request().catch(error);
