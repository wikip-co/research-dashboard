"use strict";
function articlePreview(doc) {
  const back = '<a class="button" href="#review">Review desk</a>';
  const unverified = (doc.unverified_sources || []).length
    ? `<div class="panel"><small class="cue">${doc.unverified_sources.length} source(s) could not be verified and were excluded from preview.</small></div>`
    : "";
  view.innerHTML =
    intro(
      "Article composition",
      "Combine kept statements across papers, review exact Markdown diffs, bind explicit approval, and test mock publication proposals.",
      back,
    ) +
    unverified +
    (doc.kept
      ? `<section class="panel articlePreview">
      <div class="between"><div class="tiny">${doc.kept} keeps · ${doc.groups.length} destinations</div>${tag("Private workspace")}</div>
      <label>Destination or unmatched subject<select id="preview-group">
      ${doc.groups.map((g, i) => `<option value="${i}">${esc(g.name)} · ${g.count} keeps${g.page ? "" : " · unmatched"}</option>`).join("")}
      </select></label>
      <div id="preview-body"></div></section>`
      : '<div class="panel">Keep statements in the review desk to compose an article contribution.</div>');
  if (!doc.kept) return;

  const line = (r) => `<article class="proposed">
    <div class="row">${tag(r.subject, "ok")}${tag(r.kind)}${tag(r.coverage === "abstract" ? "Abstract only" : r.section)}
      ${r.cues.map((c) => tag(c, "warn")).join("")}</div>
    <p>${esc(r.text)} <sup>[${r.number}]</sup></p>
    ${r.checks.map((c) => `<small class="cue">${esc(c)}</small>`).join("")}
    <div class="between"><details><summary>Evidence [${r.number}] · ${esc(r.doi)}</summary>
      <blockquote>${esc(r.quote)}</blockquote><small>${esc(r.section)} · characters ${r.start}–${r.end}</small>
      ${detail("Archive SHA-256", r.sha256)}</details>
    <a class="button" href="#review/statements/${r.card}/${r.ordinal}">Review statement</a></div>
    </article>`;

  const renderDraftEditor = (container, draft) => {
    const startedAt = performance.now();
    const elapsedSec = () => Math.max(0.1, (performance.now() - startedAt) / 1000);
    const items = draft.items;
    const selected = new Set();

    const stalenessHtml = draft.staleness.stale
      ? `<div class="panel">${tag("Stale draft", "warn")} <p>${esc(draft.staleness.reasons.join(" "))}</p>
         <button type="button" id="comp-refresh">Refresh from latest keeps & page</button></div>`
      : draft.staleness.new_keeps_available
        ? `<div class="panel">${tag("New keeps available", "warn")} <button type="button" id="comp-refresh">Sync ${draft.staleness.new_keeps_available} new keep(s)</button></div>`
        : "";

    const approvalBadge = draft.approval
      ? draft.approval.valid
        ? tag("Approved · diff " + draft.approval.diff_sha256.slice(0, 8), "ok")
        : tag("Approval superseded/stale", "warn")
      : tag("Not approved yet");

    const dupHtml = (draft.duplicates || []).length
      ? `<details class="panel"><summary>Potential duplicates (${draft.duplicates.length})</summary>
         ${draft.duplicates.map((d) => `<p><small class="cue">${esc(d.message)} (${Math.round(d.similarity * 100)}%)</small></p>`).join("")}</details>`
      : "";

    const pathLabel = esc(draft.destination).replaceAll("/", "/<wbr>");
    container.innerHTML = `
      <div class="between">
        <div><strong class="dest-path">${pathLabel}</strong> · <small>Draft v${draft.version} · Base ${esc((draft.base_revision || "").slice(0, 8) || "local")}</small></div>
        <div class="row">${approvalBadge}</div>
      </div>
      ${stalenessHtml}
      ${dupHtml}
      ${draft.validation_errors.length ? `<div class="panel">${tag("Validation error", "warn")} ${esc(draft.validation_errors.join(", "))}</div>` : ""}
      <div class="row" style="margin:10px 0">
        <button type="button" id="comp-save" class="primary">Save draft</button>
        <button type="button" id="comp-undo" ${draft.can_undo ? "" : "disabled"}>Undo (${draft.history_count})</button>
        <button type="button" id="comp-merge" disabled>Merge selected</button>
      </div>
      <div id="comp-items">
        ${items
          .map(
            (item, idx) => `<article class="panel proposed" data-idx="${idx}" data-id="${esc(item.id)}">
          <div class="between">
            <label class="inline"><input type="checkbox" class="comp-sel" value="${esc(item.id)}">
              <span>${tag(item.subject, "ok")} ${tag(item.kind)} ${item.merged ? tag("Merged · " + item.sources.length + " sources", "ok") : ""}</span>
            </label>
            <div class="row">
              <button type="button" class="subtle comp-up" ${idx === 0 ? "disabled" : ""}>↑</button>
              <button type="button" class="subtle comp-down" ${idx === items.length - 1 ? "disabled" : ""}>↓</button>
              ${item.merged ? `<button type="button" class="comp-unmerge" data-id="${esc(item.id)}">Unmerge</button>` : ""}
            </div>
          </div>
          <label>Heading path (separate levels with ›)<input class="comp-heading" value="${esc(item.heading_path.join(" › "))}"></label>
          <label>Statement<textarea class="comp-text" rows="3">${esc(item.text)}</textarea></label>
          <details><summary>Provenance (${item.sources.length} source${item.sources.length === 1 ? "" : "s"})</summary>
            ${item.sources
              .map(
                (src) => `<div><strong>${esc(src.title || src.doi)}</strong> · ${esc(src.doi)} (${esc(src.coverage)})
              <blockquote>${esc(src.quote)}</blockquote>
              <small>${esc(src.section)} · chars ${src.start}–${src.end} · SHA-256 ${esc(src.sha256.slice(0, 12))}…</small></div>`,
              )
              .join("")}
          </details>
        </article>`,
          )
          .join("")}
      </div>
      <div class="panel">
        <div class="between"><h3>Proposed Markdown diff</h3><small>SHA-256 ${esc(draft.diff_sha256.slice(0, 12))}</small></div>
        <pre class="diff" style="overflow:auto;max-height:360px">${esc(draft.diff || "(No changes)")}</pre>
        ${detail("Consolidated citations (" + draft.citations.length + ")", draft.citations.map((c) => `[^${c.number}] ${c.doi} · ${c.title}${c.reused_existing ? " (reused existing)" : " (new)"}`).join("\n"))}
        ${detail("Existing page headings", draft.existing_headings.join("\n"))}
      </div>
      <div class="panel">
        <h3>Explicit article approval & controlled mock proposal</h3>
        <p class="muted">Approval is bound to this exact diff SHA-256, base article revision, and verified evidence versions. Ordinary statement keeps cannot publish.</p>
        <label>Approval note (optional)<input id="comp-note" maxlength="500" placeholder="Reviewed diff, citations, and scope"></label>
        <div class="row">
          <button type="button" id="comp-approve" class="primary" ${draft.staleness.stale || draft.validation_errors.length ? "disabled" : ""}>Approve reviewed diff</button>
          <button type="button" id="comp-propose" ${draft.approval?.valid ? "" : "disabled"}>Prepare mock proposal</button>
        </div>
        ${
          (draft.receipts || []).length
            ? `<div style="margin-top:10px"><small>Recent proposals: ${draft.receipts.map((r) => `#${r.id} (${r.transport}, ${r.status}, diff ${r.diff_sha256.slice(0, 8)})`).join(" · ")}</small></div>`
            : ""
        }
      </div>`;

    const collectItems = () =>
      [...container.querySelectorAll("#comp-items > article")].map((el) => {
        const orig = items[Number(el.dataset.idx)];
        const hpath = el
          .querySelector(".comp-heading")
          .value.split("›")
          .map((s) => s.trim())
          .filter(Boolean);
        return {
          ...orig,
          heading_path: hpath.length ? hpath : orig.heading_path,
          text: el.querySelector(".comp-text").value.trim(),
        };
      });

    container.querySelectorAll(".comp-sel").forEach((cb) => {
      cb.onchange = () => {
        if (cb.checked) selected.add(cb.value);
        else selected.delete(cb.value);
        $("#comp-merge").disabled = selected.size < 2;
      };
    });

    const move = async (idx, delta) => {
      const updated = collectItems();
      const target = idx + delta;
      if (target < 0 || target >= updated.length) return;
      [updated[idx], updated[target]] = [updated[target], updated[idx]];
      try {
        const next = await api("composition/draft", {
          destination: draft.destination,
          version: draft.version,
          items: updated,
          action: "reorder",
          seconds: elapsedSec(),
        });
        renderDraftEditor(container, next);
        toast("Reordered draft saved");
      } catch (err) {
        toast(err.message);
      }
    };

    container.querySelectorAll(".comp-up").forEach((b, idx) => (b.onclick = () => move(idx, -1)));
    container.querySelectorAll(".comp-down").forEach((b, idx) => (b.onclick = () => move(idx, 1)));

    container.querySelectorAll(".comp-unmerge").forEach((b) => {
      b.onclick = async () => {
        try {
          const next = await api("composition/draft/unmerge", {
            destination: draft.destination,
            version: draft.version,
            item_id: b.dataset.id,
            seconds: elapsedSec(),
          });
          renderDraftEditor(container, next);
          toast("Unmerged statement");
        } catch (err) {
          toast(err.message);
        }
      };
    });

    const refreshBtn = container.querySelector("#comp-refresh");
    if (refreshBtn) {
      refreshBtn.onclick = async () => {
        try {
          const next = await api(
            "composition/draft?destination=" + encodeURIComponent(draft.destination) + "&refresh=true",
          );
          renderDraftEditor(container, next);
          toast("Refreshed draft from latest keeps & page");
        } catch (err) {
          toast(err.message);
        }
      };
    }

    container.querySelector("#comp-save").onclick = async () => {
      try {
        const next = await api("composition/draft", {
          destination: draft.destination,
          version: draft.version,
          items: collectItems(),
          action: "edit",
          seconds: elapsedSec(),
        });
        renderDraftEditor(container, next);
        toast("Composition draft saved");
      } catch (err) {
        toast(err.message);
      }
    };

    container.querySelector("#comp-undo").onclick = async () => {
      try {
        const next = await api("composition/draft/undo", {
          destination: draft.destination,
          version: draft.version,
        });
        renderDraftEditor(container, next);
        toast("Undid last composition change");
      } catch (err) {
        toast(err.message);
      }
    };

    container.querySelector("#comp-merge").onclick = async () => {
      const ids = [...selected];
      const chosen = items.filter((it) => selected.has(it.id));
      const mergedText = prompt(
        "Confirm combined wording for " + ids.length + " merged statements (all citations will be preserved):",
        chosen[0]?.text || "",
      );
      if (!mergedText) return;
      try {
        const next = await api("composition/draft/merge", {
          destination: draft.destination,
          version: draft.version,
          item_ids: ids,
          merged_text: mergedText,
          confirm_material_differences: false,
          seconds: elapsedSec(),
        });
        renderDraftEditor(container, next);
        toast("Merged statements with preserved citations");
      } catch (err) {
        if (err.message.includes("material differences")) {
          if (confirm(err.message + "\n\nOverride warning and merge anyway?")) {
            try {
              const next = await api("composition/draft/merge", {
                destination: draft.destination,
                version: draft.version,
                item_ids: ids,
                merged_text: mergedText,
                confirm_material_differences: true,
                seconds: elapsedSec(),
              });
              renderDraftEditor(container, next);
              toast("Merged with editorial override");
            } catch (err2) {
              toast(err2.message);
            }
          }
        } else {
          toast(err.message);
        }
      }
    };

    container.querySelector("#comp-approve").onclick = async () => {
      try {
        const next = await api("composition/approve", {
          destination: draft.destination,
          version: draft.version,
          expected_diff_sha256: draft.diff_sha256,
          seconds: elapsedSec(),
          note: container.querySelector("#comp-note").value,
        });
        renderDraftEditor(container, next);
        toast("Article diff explicitly approved");
      } catch (err) {
        toast(err.message);
      }
    };

    container.querySelector("#comp-propose").onclick = async () => {
      if (!draft.approval?.valid) return;
      try {
        const res = await api("composition/propose", {
          destination: draft.destination,
          approval_id: draft.approval.id,
          expected_diff_sha256: draft.diff_sha256,
          transport: "mock",
        });
        toast("Mock proposal #" + res.receipt_id + " prepared (simulated, not published)");
        const next = await api(
          "composition/draft?destination=" + encodeURIComponent(draft.destination),
        );
        renderDraftEditor(container, next);
      } catch (err) {
        toast(err.message);
      }
    };
  };

  const select = $("#preview-group");
  const previous = sessionStorage.getItem("previewName");
  const index = doc.groups.findIndex((g) => (g.page || g.name) === previous);
  if (index >= 0) select.selectedIndex = index;
  select.onchange = async () => {
    const g = doc.groups[Number(select.value)];
    sessionStorage.setItem("previewName", g.page || g.name);
    const body = $("#preview-body");
    if (g.page) {
      body.innerHTML = "<p>Loading composition workspace…</p>";
      try {
        const draft = await api(
          "composition/draft?destination=" + encodeURIComponent(g.page),
        );
        renderDraftEditor(body, draft);
        return;
      } catch (err) {
        toast(err.message);
      }
    }
    body.innerHTML = `<p>${g.page ? esc(g.page) : tag("Unmatched · select a destination in statement review", "warn")} · ${g.sources.length} source${g.sources.length === 1 ? "" : "s"}</p>
      ${detail("Existing page headings", g.existing_headings.join("\n"))}
      ${detail("Read current page Markdown", g.current_page)}
      <p class="muted">Green borders mark proposed additions. Compare repeated claims and qualifications. Matching headings show current text on request.</p>
      ${g.sections
        .map(
          (section) => `<section class="preview-section depth-${section.depth}">
        <div class="between"><h3>${esc(section.label)}</h3>${tag(section.existing === null ? "Proposed heading" : "Existing heading")}</div>
        ${detail("Current section", section.existing)}${section.items.map(line).join("")}</section>`,
        )
        .join("")}
      <h2>Sources</h2>${g.sources.map((r) => `<p>[${r.number}] ${esc(r.title)} · <a href="https://doi.org/${esc(encodeURIComponent(r.doi).replaceAll("%2F", "/"))}" rel="noreferrer" target="_blank">${esc(r.doi)}</a></p>`).join("")}`;
  };
  select.onchange();
}

function comparisonResults(data) {
  const x = data.overall,
    phases = x.phase_totals,
    count = x.ratings;
  view.innerHTML =
    intro(
      "Comparison results",
      "Completed private reviews. Keeps measure wording preference. They do not approve a page.",
      '<a class="button" href="#review">Review desk</a>',
    ) +
    `<div class="panel"><div class="tiny">${x.screens} screens · ${clock(x.seconds)} active</div>
      <h2>${count.keep || 0} kept unchanged · ${count.edit || 0} to edit · ${count.skip || 0} skipped · ${count.uncertain || 0} uncertain</h2>
      ${phases ? `<p>Reading ${clock(phases.reading)} · Source checks ${clock(phases.source)} · Editing ${clock(phases.editing)}</p>` : ""}
      <small>Median ${x.median_seconds}s · 90th percentile ${x.p90_seconds}s · Longest ${clock(data.longest)}. Time uses minutes and seconds.</small></div>
      ${data.methods
        .map(
          (m) => `<div class="panel"><div class="between"><h3>${esc(m.method)}</h3>${tag(m.unchanged_percent + "% unchanged", "ok")}</div>
      <p>${m.ratings.keep || 0} kept · ${m.ratings.edit || 0} to edit · ${m.ratings.skip || 0} skipped · ${m.flags} flags</p>
      <small>${m.screens} screens · ${clock(m.seconds)} active · ${m.median_seconds}s median · ${m.unchanged_per_hour} unchanged keeps per hour</small></div>`,
        )
        .join("")}
      <p class="muted">Methods received different articles. Small samples and long screens can change the rates substantially.</p>`;
}
