# Research dashboard

[Published guide](https://wikip-co.github.io/research-dashboard/) · [Component guide](lat.md/lat.md) · [Research handbook](https://wikip-co.github.io/wikip-research-project/)

[Architecture, commands, modules and behavior diagrams](docs/diagrams/README.md)

Public source for a private editorial desk. Run it alongside the [research pipeline](https://github.com/wikip-co/research-pipeline). Publishing this repository does not make the application or its local database public.

The application has no authentication. Anyone who can reach it can view the private material and operate its controls. Keep it on a trusted network. All publication activity stays outside the application.

## Prepare the desk

Use Python 3.13 or later and run `uv sync --frozen` beside a sibling research-pipeline checkout. Review the [private setup and startup behavior](lat.md/operation.md) before running `./launch`. Startup initializes the database and starts a worker.

## Review by statement

Open Review and choose an existing draft. **Find more statements** queues the local Qwen extraction in the sibling pipeline's `evals/statements.py`. Monitor it in Runs. When complete, return to Review and open the statement list. The dashboard retains the existing card and decision history. The source coverage label comes from the archive receipt, so a full article may be available even when the earlier draft was limited.

Start with Highlights or switch to All suggestions. Filter by source section or subject. Compare each proposed statement with the excerpt and surrounding passage. Edit the wording, subject, topic and attribution as needed. Keep, Skip and Save as pending act on a single statement. Changes are versioned separately from article decisions. Selections never trigger publication or count as article approvals.

The Markdown outline groups kept statements under subject and topic with a reference to the paper consulted. Evidence JSON includes exact source passages, citation markers, normalized offsets and the archive hash. Keep it private. Unmatched subjects can yield provisional stub titles and suggested Scholar searches. Review aliases before creating anything. The dashboard does not register alerts or modify content pages.

## Reviewing an extraction without an article draft

The local operator can add a small sample from a completed private `research-pipeline/evals/section_batch.py` run. Start the dashboard once to initialize the database, then run the following from its checkout using the same `DASH_STATE`.

```bash
uv run --frozen python samples.py "$RUN/case001/sections"
```

Open **Review → Extraction samples** or append the printed route to the dashboard URL. Keep the verified folder in place. The importer compares the receipt, article text, packet digest and exact quotes. Repeat imports are safe. Store a changed run in a fresh directory. Samples use separate IDs, cannot receive article decisions and never enter the article approval rate.

The statement summary counts the latest keep or skip for each suggestion. “Kept as written” compares text alone. The hourly rate only includes statements with positive timer intervals on every save. Skips and repeated edits contribute time. An untimed vote still counts toward decisions. The timer is optional and does not measure reading outside the desk.

Page matching uses the filename and front matter title, uppercase parenthetical acronyms, aliases and synonyms. An opening definition such as **Green tea** (GT) also contributes its acronym when the bold name matches the page title. Multiple matches and recognizable condition, genotype or engineered material labels suppress new stub and alert suggestions. These heuristics may miss other unsuitable subjects. Parent pages are context only. An edit cue flags terms about uncertainty, negative findings, or experimental models that disappeared from the proposal. Inspect the source before deciding whether the term matters. Cues never change a saved decision. On a flagged expansion, open **Abbreviations in the source** to compare parenthetical codes on the same line with the first matching source passages. These passages are examples of usage and may omit the definition. The private evidence JSON includes their normalized offsets.

### Start a private batch

Choose **Selected batch → Extract private statements only** in the run dialog. The desk chooses selected, unprocessed DOI titles matching a unique page name or alias of at least four characters. It skips DOI references in Natural Healing, prior workspace intake snapshots, records already in statement review and completed dashboard batch captures, including held or empty captures. An interrupted capture without a completion record remains eligible. A fresh batch is a convenience sample. Matching a page name does not establish that the article supports a claim. The optional Clef checkbox orders titles only.

The optional `research-desk-sample.timer` checks for capacity at 10 a.m. local time. With the desk and Qwen already running it can queue one private section job from existing Scholar data. It respects pause, inference locks, conflicting services, queued work, a limit of one automatic attempt per local calendar day and a backlog of three samples with undecided highlights. It does not start a model, sync Gmail, mark an alert processed or publish. This is independent of the publisher's autopilot. To opt in using the default checkout and state directory, install the two sample units in the user unit directory, reload systemd and enable the timer. Disable it with `systemctl --user disable --now research-desk-sample.timer`. Jobs already queued stay visible under Runs.

**Check wording and scope** includes the expanded list. It flags certain missing qualifiers, strong claims about safety or effectiveness and subject names that appear to describe conditions. These are text comparisons. A flag can refer to a different clause in the quotation and absence of a flag does not verify a claim. Evidence JSON preserves the checks separately from the editor's wording.

A separate vocabulary check flags unfamiliar words before a parenthesized abbreviation. Compare the long form with the paper's own definition. This screen can miss a wrong expansion that uses familiar words. Newly generated suspect suggestions stay in the full list. Older saved highlights keep their original positions.
