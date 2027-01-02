"use strict";
function statementDesk(cid, doc) {
  const path = "statements/" + cid;
  const header = `<div class="intro between"><a href="${doc.sample ? "#review" : "#review/" + cid}" class="button">${icon("ChevronLeft")} ${doc.sample ? "Review desk" : "Original review"}</a>${doc.ready ? `<div class="row"><a class="button" href="#review/composition">Article preview</a><a class="button" href="/api/${path}/outline">${icon("Download")} Markdown outline</a><a class="button" href="/api/${path}/export">Evidence JSON</a></div>` : ""}</div>
  <div class="panel"><div class="tiny">${doc.sample ? "Extraction sample " + -cid : "Statement review · #" + cid}</div><h2>${esc(doc.title)}</h2>
  <p class="muted">Keep useful statements, edit the wording or skip duplicates. Check each quotation in context. Cited background describes prior work as reported by this paper. Subject suggests the destination page. Parent headings organize the topic, which is the most specific heading in your outline. Saving here is private.</p></div>`;
  if (!doc.ready) {
    view.innerHTML =
      header +
      `<div class="panel"><h3>Find more statements</h3><p>Use Qwen to scan the saved source, starting with the abstract and conclusions. You can follow progress under Runs.</p>${btn("Extract statements", "extract:" + cid, "primary")}</div>`;
    return;
  }
  edit = { cid, c: doc };
  editing = false;
  watch = started = 0;
  let saving = false;
  const items = doc.items,
    dirty = new Set();
  const options = (xs, value) =>
    xs
      .map((x) => `<option ${x === value ? "selected" : ""}>${esc(x)}</option>`)
      .join("");
  const kinds = [
    "Finding",
    "Authors' interpretation",
    "Cited background",
    "Background",
    "Limitation",
  ];
  const filter = (field, label) =>
    `<select aria-label="${label}" id="by-${field}"><option value="">All ${label}</option>${options([...new Set(items.map((x) => x[field]))], "")}</select>`;
  const flagged = (x) => x.route_warning || x.context_check || x.check_edit.length || x.checks.length || x.check_expansions.length;
  const destination = (x) => {
    const route = x.page
      ? esc(x.page)
      : x.ambiguous.length
        ? "Choose between matching pages · " + esc(x.ambiguous.join(" or "))
        : x.review_subject
          ? "Review the subject before choosing a page"
          : "No page match · check aliases before creating a stub or Scholar alert";
    const context = x.parents.length
      ? "<br>Parent pages for context only · " + esc(x.parents.join(" · "))
      : "";
    const cue = x.check_edit.length
      ? "<br>" + tag("Check wording", "warn") + " Earlier wording mentioned " +
        esc(x.check_edit.join(", ")) + ". Review the passage before reuse."
      : "";
    const checks = x.checks.map((msg) =>
      "<br>" + tag("Check scope", "warn") + " " + esc(msg)
    ).join("");
    const terms = x.check_expansions.length
      ? "<br>" + tag("Check abbreviation", "warn") + " Verify " +
        esc(x.check_expansions.join(", ")) + " against the source. Some words before the abbreviation were absent from the article."
      : "";
    return route + context + cue + checks + terms + (x.route_warning ? "<br>"+esc(x.route_warning) : "");
  };
  const usage = (x) => {
    const snippets = (x.abbreviation_context || []).map(
      (r) => r.code + " · " + r.start + "–" + r.end + "\n" + r.quote,
    );
    const notes = (x.glossary_notes || []).map(
      (n) => n.term + " · " + n.message + (n.quote ? "\n" + n.quote : ""),
    );
    const sugg = x.glossary_suggestion
      ? `<div class="glossary-apply">
      <p><strong>Suggested contextual expansion</strong></p>
      <p>${esc(x.glossary_suggestion.text)}</p>
      ${(x.glossary_suggestion.additions || [])
        .map(
          (a) => `<blockquote>${esc(a.quote || "")}</blockquote>
      <small>${esc(a.term)} → ${esc(a.replacement || "(removed)")} · source characters ${Number(a.start)}–${Number(a.end)}</small>`,
        )
        .join("")}
      <button type="button" class="apply-glossary">Apply glossary suggestion</button>
      <small class="muted">Opt-in. The saved keep changes only after Keep or Save as pending.</small>
    </div>`
      : "";
    return (
      detail(
        "Possible definitions from this paper",
        Object.entries(x.defined_terms || {})
          .map(([code, term]) => code + " · " + term)
          .join("\n"),
      ) +
      detail("Abbreviations in the source", snippets.join("\n\n")) +
      detail("Glossary & context notes", notes.join("\n\n")) +
      sugg
    );
  };
  view.innerHTML = `<div class="editor statementDesk">${header}
    <details class="panel"><summary>Page matches and suggested Scholar searches</summary>
    <p class="muted">Subjects in highlights and keeps are matched by filename, title, acronym or listed alias. Parent pages give context only. Check spelling and aliases. The private export omits stub ideas for ambiguous matches and flagged subjects.</p><div id="page-list"></div></details>
    ${doc.uncovered?.length ? `<details class="panel"><summary>Abstract passages outside the suggestions · ${doc.uncovered.length}</summary>
    <p>These closing or qualifying passages have no overlapping candidate. Check for missed context before finalizing the outline.</p>
    ${doc.uncovered.map(s=>`<blockquote>${esc(s.quote)}</blockquote><small>Abstract · ${s.start}–${s.end}</small>`).join("")}</details>` : ""}
    <div class="panel sticky"><div class="between"><strong id="summary"></strong>${tag(doc.coverage === "full" ? "Full source" : doc.coverage)}</div>
    <div class="row"><span id="watch">0:00</span><button type="button" id="toggle" data-act="timer">Start timer</button>
    <small id="timed"></small></div>
    <div class="row"><select id="by-focus" aria-label="Show"><option value="focus">Highlights</option><option value="all">All suggestions</option><option value="rest">Other suggestions</option><option value="checks">Check wording and scope</option><option value="cautions">Null results and limitations</option><option value="recovered">Recovered suggestions</option></select>${filter("section", "sections")}${filter("subject", "subjects")}<select id="by-choice" aria-label="Decisions"><option value="">All decisions</option>${options(["pending", "keep", "skip"])}</select></div></div>
    <p class="muted">${doc.guided ? "AI-edited highlights based on your feedback. " : "Automated suggestions. "}Switch to All suggestions to inspect the rest. ${doc.inspected} source passages scanned · ${doc.rejected} invalid suggestions excluded. Only saved selections are exported. No pages or alerts are created.</p>
    ${doc.reading ? `<p>Reading order · ${esc(doc.reading.used)}. ${esc(doc.reading.fallback || "")}</p>` : ""}
    ${doc.recovery ? `<p>Extra abstract pass · ${doc.recovery.added} added. ${doc.recovery.unavailable ? "Model unavailable. Original suggestions retained." : ""}</p>` : ""}
    <datalist id="destinations">${(doc.destinations || []).map(p=>`<option value="${esc(p)}"></option>`).join("")}</datalist>
    <div id="suggestions">${items
      .map(
        (x, i) => `<form class="panel statement" id="statement-${i}">
    <div class="between"><div class="tiny">${esc(x.section)} · ${i + 1}</div><span class="picked">${badge(x.choice)}</span></div>
    <div class="topic-trail muted">${esc((x.topic_parents || []).join(" › "))}</div>
    <h3>${esc(x.topic)}</h3>
    <div class="row">${x.recovered ? tag("Recovered · verify scope","warn") : ""}${(x.evidence_cues||[]).map(c=>tag(c,"warn")).join("")}</div>
    ${x.recovered ? '<p class="muted">Selected from an uncovered abstract passage. Check the context, comparator and any abbreviations.</p>' : ""}
    ${x.source_lead ? '<p class="muted">Source sentence from an otherwise empty abstract review. Check abbreviations, attribution and population before reuse.</p>' : ""}
    <div class="split"><div>
    <label>Standalone statement<textarea name="text" required maxlength="1200" rows="5">${esc(x.text)}</textarea></label>
    <details class="placement"><summary>Subject, headings and attribution</summary>
    <label>Subject · proposed page<input name="subject" value="${esc(x.subject)}" required maxlength="120"></label>
    <label>Destination override · optional<input name="destination" list="destinations" value="${esc(x.destination||"")}" maxlength="512" placeholder="Automatic page match"></label>
    <small>Choose an existing page to place this statement there while keeping the exact subject. Check formulation and scope.</small>
    <div class="related row"></div>
    <p class="muted">Choose headings from broad to specific. Leave parents empty for a single heading. Use a condition only when supported by the source.</p>
    <div class="path-options"></div>
    ${["Main heading","Subheading","Further subheading"].map((label,j)=>`<label>${label} · optional<input class="parent-heading" value="${esc(x.topic_parents?.[j] || "")}" maxlength="120"></label>`).join("")}
    <label>Topic · specific heading<input name="topic" value="${esc(x.topic)}" required maxlength="120"></label>
    <label>Attribution<select name="kind">${options(kinds, x.kind)}</select></label></details>
    <small class="destination">${destination(x)}</small></div>
    <div><div class="row">${tag(x.kind, "")}${tag(x.subject, "ok")}</div>
    <blockquote>${esc(x.quote)}</blockquote>${detail("Surrounding passage", x.context)}
    <div class="abbreviation-context">${usage(x)}</div>
    ${esc(x.context_check || "")}
    ${x.before_cleanup ? detail("Before cleanup", x.before_cleanup) : ""}
    ${detail("Original suggestion", x.original)}</div></div>
    <div class="row"><button class="primary" value="keep">Keep</button><button value="skip">Skip</button><button value="pending">Save as pending</button></div>
    </form>`,
      )
      .join("")}</div><p id="empty" hidden>No matching statements.</p></div>`;
  const forms = all(".statement");
  if (!items.some((x) => x.highlight !== false)) $("#by-focus").value = "all";
  function update() {
    const match = (x, k) =>
      !$("#by-" + k).value || $("#by-" + k).value === x[k];
    const subjects = new Map(
      items
        .filter((x) => x.highlight !== false || x.choice === "keep")
        .map((x) => [JSON.stringify([x.subject, x.page]), x]),
    );
    $("#page-list").innerHTML = [...subjects]
      .map(
        ([, { subject: name, page, ambiguous, review_subject }]) => {
          let label = "Stub idea", detail = 'Scholar search · "' + name + '"';
          if (page) [label, detail] = ["Matched", page];
          else if (ambiguous.length) [label, detail] = ["Ambiguous", ambiguous.join(" or ")];
          else if (review_subject) [label, detail] = ["Check subject", "Identify the natural item first"];
          return `<div class="line"><div><strong>${esc(name)}</strong><small>${esc(detail)}</small></div>${tag(label, page ? "ok" : "warn")}</div>`;
        },
      )
      .join("");
    let count = 0;
    forms.forEach((f, i) => {
      f.hidden =
        !dirty.has(i) &&
        (($("#by-focus").value === "focus" && items[i].highlight === false) ||
          ($("#by-focus").value === "rest" && items[i].highlight !== false) ||
          ($("#by-focus").value === "recovered" && !items[i].recovered) ||
          ($("#by-focus").value === "cautions" && !items[i].evidence_cues?.some(c=>["Null result","Limitation"].includes(c))) ||
          ($("#by-focus").value === "checks" && !flagged(items[i])) ||
          !["section", "subject", "choice"].every((k) => match(items[i], k)));
      if (!f.hidden) count++;
    });
    if (doc.reading) {
      const order = (i) => $("#by-focus").value === "focus" ? items[i].reading_rank ?? Infinity : i;
      const list = $("#suggestions");
      [...forms.keys()].sort((a, b) => order(a) - order(b)).forEach((i) => list.append(forms[i]));
    }
    $("#empty").hidden = !!count;
    $('#by-focus option[value="checks"]').textContent =
      "Check wording and scope (" + items.filter(flagged).length + ")";
    const highlights = items.filter((x) => x.highlight !== false);
    const decided = (xs) => xs.filter((x) => x.choice !== "pending").length;
    const kept = items.filter((x) => x.choice === "keep");
    const others = items.filter((x) => x.highlight === false);
    $("#summary").textContent =
      `${decided(highlights)}/${highlights.length} highlights reviewed · ${others.length - decided(others)} other suggestions pending · ${kept.length} kept · ${decided(items) - kept.length} skipped · ${count} visible`;
    $("#timed").textContent = doc.timed_seconds
      ? clock(doc.timed_seconds) + " timed across saves"
      : "Optional timing starts here and resets on save.";
  }
  all(".statementDesk .sticky select").forEach((f) => (f.onchange = update));
  $("#by-subject").onchange = () => {
    if ($("#by-subject").value) $("#by-focus").value = "all";
    update();
  };
  forms.forEach((f, i) => {
    const x = items[i];
    const parents = [...f.querySelectorAll(".parent-heading")];
    const headings = () => parents.map(el => el.value.trim()).filter(Boolean);
    const setHeadings = (path) => {
      parents.forEach((el,j) => el.value = path[j] || "");
      f.dispatchEvent(new Event("input"));
    };
    const showPaths = () => {
      const options = f.querySelector(".path-options");
      options.replaceChildren();
      const subject = f.elements.subject.value.trim().toLowerCase();
      const same = subject === x.subject.toLowerCase();
      const paths = new Map();
      const include = (path, label) => {
        if (path?.length && !paths.has(path.join(" › "))) paths.set(path.join(" › "), {path,label});
      };
      include(x.topic_suggestion, "Suggested from source");
      for (const other of items)
        if (other.subject.toLowerCase() === subject && other.choice === "keep")
          include(other.topic_parents, "Kept here");
      for (const path of doc.saved_paths?.[subject] || []) include(path,"Saved for this subject");
      const page=f.elements.destination.value || (same && !x.destination ? x.page : "");
      for (const path of doc.heading_paths?.[page] || []) include(path, "Existing page");
      if (!paths.size) return;
      const select = document.createElement("select");
      select.setAttribute("aria-label","Reuse parent headings");
      select.add(new Option("Choose parent headings…",""));
      for (const [key,{label}] of paths) select.add(new Option(label + " · " + key,key));
      select.onchange = () => {
        if (select.value) setHeadings(paths.get(select.value).path);
        select.value = "";
      };
      options.append(select);
    };
    const placement = f.querySelector(".placement");
    placement.ontoggle = () => { if (placement.open) showPaths(); };
    const related = () => {
      const root=f.querySelector(".related");
      root.replaceChildren();
      for (const page of [...new Set([...(x.ambiguous||[]),...(x.related_pages||[])])]) {
        const b=document.createElement("button");
        b.type="button";
        b.textContent="Consider "+page.split("/").pop().replace(/\.md$/,"").replaceAll("-"," ");
        b.title=page;
        b.onclick=()=>{
          f.elements.destination.value=page;
          f.elements.destination.dispatchEvent(new Event("input",{bubbles:true}));
          showPaths();
        };
        root.append(b);
      }
    };
    related();
    const bindGlossary = () => {
      const applyGlossary = f.querySelector(".apply-glossary");
      if (applyGlossary && x.glossary_suggestion) {
        applyGlossary.onclick = () => {
          const suggestion = x.glossary_suggestion.text || "";
          if (suggestion.length > 1200) {
            toast("Suggestion exceeds the 1200 character statement limit. It was not applied.");
            return;
          }
          f.elements.text.value = suggestion;
          f.elements.text.dispatchEvent(new Event("input", { bubbles: true }));
          toast("Glossary suggestion is in the editor. Save to keep it.");
        };
      }
    };
    bindGlossary();
    f.elements.subject.oninput = () => {
      f.elements.destination.value="";
      f.querySelector(".related").replaceChildren();
      showPaths();
    };
    f.elements.destination.onchange = showPaths;
    f.oninput = () => {
      f.querySelector(".topic-trail").textContent = headings().join(" › ");
      f.querySelector("h3").textContent = f.elements.topic.value;
      dirty.add(i);
      editing = true;
      f.querySelector(".picked").innerHTML = tag("unsaved", "warn");
    };
    f.onsubmit = async (e) => {
      e.preventDefault();
      if (saving) return;
      saving = true;
      const running = !!started;
      timer(false);
      const seconds = Math.min(86400, elapsed());
      const fields = Object.fromEntries(new FormData(f));
      fields.topic_parents = headings();
      const choice = e.submitter?.value || "pending";
      const inputs = f.querySelectorAll("button,input,textarea,select");
      inputs.forEach((el) => (el.disabled = true));
      try {
        const result = await api(path + "/" + i, {
          ...fields,
          choice,
          version: x.version,
          digest: doc.digest,
          seconds,
        });
        if (!f.isConnected) return;
        doc.timed_seconds += seconds;
        watch = started = 0;
        if (x.original === undefined) x.original = x.text;
        Object.assign(x, fields, result, { choice });
        dirty.delete(i);
        editing = dirty.size > 0;
        f.querySelector(".picked").innerHTML = badge(choice);
        f.querySelector("h3").textContent = x.topic;
        f.querySelector(".topic-trail").textContent = x.topic_parents.join(" › ");
        parents.forEach((el, j) => el.value = x.topic_parents[j] || "");
        if (x.page && result.headings) doc.heading_paths[x.page] = result.headings;
        related();
        showPaths();
        f.querySelector(".destination").innerHTML = destination(x);
        f.querySelector(".abbreviation-context").innerHTML = usage(x);
        bindGlossary();
        f.querySelector(".split > div:last-child .row").innerHTML =
          tag(x.kind, "") + tag(x.subject, "ok");
        const filter = $("#by-subject");
        if (![...filter.options].some((o) => o.value === x.subject))
          filter.add(new Option(x.subject, x.subject));
        update();
        toast("Saved privately · " + choice);
      } catch (err) {
        toast(err.message);
      } finally {
        saving = false;
        if (f.isConnected && running && !document.hidden) timer(true);
        inputs.forEach((el) => (el.disabled = false));
      }
    };
  });
  update();
}
