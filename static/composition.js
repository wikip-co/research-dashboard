"use strict";
function articlePreview(doc) {
  const back = '<a class="button" href="#review">Review desk</a>';
  view.innerHTML = intro("Article preview", "Latest keeps across papers. Review placement and evidence before preparing any page changes.", back) +
    (doc.kept ? `<section class="panel articlePreview">
      <div class="between"><div class="tiny">${doc.kept} keeps · ${doc.groups.length} destinations</div>${tag("Private preview")}</div>
      <label>Destination or unmatched subject<select id="preview-group">
      ${doc.groups.map((g,i) => `<option value="${i}">${esc(g.name)} · ${g.count} keeps${g.page ? "" : " · unmatched"}</option>`).join("")}
      </select></label>
      <div id="preview-body"></div></section>` : '<div class="panel">Keep statements in the review desk to see a combined outline.</div>');
  if (!doc.kept) return;
  const line = (r) => `<article class="proposed">
    <div class="row">${tag(r.subject,"ok")}${tag(r.kind)}${tag(r.coverage === "abstract" ? "Abstract only" : r.section)}
      ${r.cues.map(c=>tag(c,"warn")).join("")}</div>
    <p>${esc(r.text)} <sup>[${r.number}]</sup></p>
    ${r.checks.map(c=>`<small class="cue">${esc(c)}</small>`).join("")}
    <div class="between"><details><summary>Evidence [${r.number}] · ${esc(r.doi)}</summary>
      <blockquote>${esc(r.quote)}</blockquote><small>${esc(r.section)} · characters ${r.start}–${r.end}</small>
      ${detail("Archive SHA-256",r.sha256)}</details>
    <a class="button" href="#review/statements/${r.card}/${r.ordinal}">Review statement</a></div>
    </article>`;
  const select = $("#preview-group");
  const previous = sessionStorage.getItem("previewName");
  const index = doc.groups.findIndex(g => (g.page || g.name) === previous);
  if (index >= 0) select.selectedIndex = index;
  select.onchange = () => {
    const g = doc.groups[Number(select.value)];
    sessionStorage.setItem("previewName",g.page || g.name);
    $("#preview-body").innerHTML = `<p>${g.page ? esc(g.page) : tag("Unmatched · select a destination in statement review","warn")} · ${g.sources.length} source${g.sources.length===1?"":"s"}</p>
      ${detail("Existing page headings",g.existing_headings.join("\n"))}
      ${detail("Read current page Markdown",g.current_page)}
      <p class="muted">Green borders mark proposed additions. Compare repeated claims and qualifications. Matching headings show current text on request.</p>
      ${g.sections.map(section=>`<section class="preview-section depth-${section.depth}">
        <div class="between"><h3>${esc(section.label)}</h3>${tag(section.existing===null?"Proposed heading":"Existing heading")}</div>
        ${detail("Current section",section.existing)}${section.items.map(line).join("")}</section>`).join("")}
      <h2>Sources</h2>${g.sources.map(r=>`<p>[${r.number}] ${esc(r.title)} · <a href="https://doi.org/${esc(encodeURIComponent(r.doi).replaceAll("%2F","/"))}" rel="noreferrer" target="_blank">${esc(r.doi)}</a></p>`).join("")}`;
  };
  select.onchange();
}

function comparisonResults(data) {
  const x=data.overall, phases=x.phase_totals, count=x.ratings;
  view.innerHTML = intro("Comparison results","Completed private reviews. Keeps measure wording preference. They do not approve a page.",'<a class="button" href="#review">Review desk</a>') +
    `<div class="panel"><div class="tiny">${x.screens} screens · ${clock(x.seconds)} active</div>
      <h2>${count.keep||0} kept unchanged · ${count.edit||0} to edit · ${count.skip||0} skipped · ${count.uncertain||0} uncertain</h2>
      ${phases ? `<p>Reading ${clock(phases.reading)} · Source checks ${clock(phases.source)} · Editing ${clock(phases.editing)}</p>` : ""}
      <small>Median ${x.median_seconds}s · 90th percentile ${x.p90_seconds}s · Longest ${clock(data.longest)}. Time uses minutes and seconds.</small></div>
      ${data.methods.map(m=>`<div class="panel"><div class="between"><h3>${esc(m.method)}</h3>${tag(m.unchanged_percent+"% unchanged","ok")}</div>
      <p>${m.ratings.keep||0} kept · ${m.ratings.edit||0} to edit · ${m.ratings.skip||0} skipped · ${m.flags} flags</p>
      <small>${m.screens} screens · ${clock(m.seconds)} active · ${m.median_seconds}s median · ${m.unchanged_per_hour} unchanged keeps per hour</small></div>`).join("")}
      <p class="muted">Methods received different articles. Small samples and long screens can change the rates substantially.</p>`;
}
