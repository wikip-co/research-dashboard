# Research dashboard

[Architecture, commands, modules and behavior diagrams](docs/diagrams/README.md)

Private web application for local research drafts, Scholar alerts and the editorial desk. The [Agent Wiki operating guide](https://agent.wikip.co/research-controller-and-repository-atlas/) covers setup and use with the [research pipeline](https://github.com/wikip-co/research-pipeline).

The application has no authentication. Anyone who can reach it can view the private material and operate its controls. Keep it on a trusted network. All publication activity stays outside the application.

## Review by statement

Open Review and choose an existing draft. **Find more statements** queues the local Qwen extraction in the sibling pipeline's `evals/statements.py`. Monitor it in Runs. When complete, return to Review and open the statement list. The dashboard retains the existing card and decision history. The source coverage label comes from the archive receipt, so a full article may be available even when the earlier draft was limited.

Start with Highlights or switch to All suggestions. Filter by source section or subject. Compare each proposed statement with the excerpt and surrounding passage. Edit the wording, subject, topic and attribution as needed. Keep, Skip and Save as pending act on a single statement. Changes are versioned separately from article decisions. Selections never trigger publication or count as article approvals.

The Markdown outline groups kept statements under subject and topic with a reference to the paper consulted. Evidence JSON includes exact source passages, citation markers, normalized offsets and the archive hash. Keep it private. Missing exact page matches yield provisional stub titles and suggested Scholar searches. Review aliases before creating anything. The dashboard does not register alerts or modify content pages.
