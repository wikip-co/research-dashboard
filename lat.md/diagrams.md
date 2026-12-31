# research-dashboard diagrams

Follow [[operation|the operating guide]] alongside these views. The [editable gallery](https://github.com/wikip-co/research-dashboard/tree/main/docs/diagrams) includes the source models and verification notes.

## Architecture

Identify the inputs, local processing and external dependencies.

![research-dashboard Architecture](../docs/diagrams/architecture.png)

## Flow and failure paths

Follow a successful operation and its early exits.

![research-dashboard Flow and failure paths](../docs/diagrams/flow.png)

## Module dependencies

Locate the code responsible for each handoff.

![research-dashboard Module dependencies](../docs/diagrams/modules.png)

## Command entry points

Match the command or control to its implementation.

![research-dashboard Command entry points](../docs/diagrams/cli.png)

## State machine

Check when the operation can finish or require intervention.

![research-dashboard State machine](../docs/diagrams/lifecycle.png)

## Checked statechart

Inspect the modeled transitions alongside the bounded verification report.

![research-dashboard Checked statechart](../docs/diagrams/statechart.png)

## Review and export

Track an edit from a private source to an export.

![research-dashboard Review and export](../docs/diagrams/decisions.png)
