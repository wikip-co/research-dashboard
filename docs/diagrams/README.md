# research-dashboard diagrams

The web desk stores decisions separately from jobs. Changing a statement does not modify its source packet or publish a page.

[Source entry point](../../jobs.py) · [Research atlas](https://agent.wikip.co/research-controller-and-repository-atlas/) · Reviewed December 31, 2026

[Architecture](#architecture) · [Flowchart](#flowchart) · [State machine](#state-machine) · [CLI architecture](#cli-architecture) · [Module map](#module-map) · [Checked statechart](#checked-statechart) · [Private review and export](#private-review-and-export)

## Architecture

[![research-dashboard — Components and information flow](architecture.png)](architecture.svg)

[Open SVG](architecture.svg) · [Editable source](architecture.json)

## Flowchart

[![research-dashboard — Decisions in a single operation](flow.png)](flow.svg)

[Open SVG](flow.svg) · [Editable source](flow.mmd)

## Private review and export

The [review store](../../extracts.py) appends edits and exports the latest keeps. [Placement checks](../../placement.py) help decide where to file each one. Parent pages and ambiguous matches appear in the evidence JSON. The Markdown groups statements by subject and topic. Both remain private. A keep leaves article approval, page creation and alerts unchanged.

[![Private review and export](decisions.png)](decisions.svg)

[Open SVG](decisions.svg) · [Editable source](decisions.mmd)

## State machine

[![research-dashboard — Events that change the lifecycle state](lifecycle.png)](lifecycle.svg)

[Open SVG](lifecycle.svg) · [Editable source](lifecycle.mmd)

## CLI architecture

[![research-dashboard — Entry points, clients and outputs](cli.png)](cli.svg)

[Open SVG](cli.svg) · [Editable source](cli.json)

## Module map

[![research-dashboard — Selected dependencies and file relationships](modules.png)](modules.svg)

[Open SVG](modules.svg) · [Editable source](modules.json)

## Checked statechart

[![research-dashboard — One bounded decision with explicit failure paths](statechart.png)](statechart.svg)

[Open SVG](statechart.svg) · [Editable source](statechart.mmd)

The EditPath model only reaches “Return new version” when the prerequisite (currentVersion) and the final check both hold. It treats external results as inputs and omits process crashes and concurrent writers. TLC checks this abstraction. Run the code tests separately.

[TLA+ model](EditPath.tla) · [Config](EditPath.cfg) · [View](EditPath.mjs) · [TLC report](verification.txt)

Generated with [diagram-generator](https://github.com/anthonyrussano/diagram-generator/tree/6d75738) using spec, Mermaid and the integrated statechart runtime.
