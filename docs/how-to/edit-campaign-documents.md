# Edit Dead ends, Strategies, and Levers in Studio

How-to. Every Studio project keeps three campaign documents you can **read and write** in the web console: Dead ends, Strategies, and Levers. Cards stay for quick actions; the markdown document is the bulk editor.

## Open the tabs

After [Run the Campaign SaaS stack](run-campaign-saas.md) and opening a project:

| Tab | Route fragment | Structured API | Document API |
| --- | --- | --- | --- |
| **Dead ends** | `#studio/{id}/dead-ends` | `GET/POST/PATCH/DELETE …/dead-ends` | `GET/PUT …/docs/dead_ends` |
| **Strategies** | `#studio/{id}/strategies` | `GET/POST/PATCH/DELETE …/roadmap` | `GET/PUT …/docs/strategies` |
| **Levers** | `#studio/{id}/levers` | `GET/POST …/levers`, `POST …/levers/{id}/close` | `GET/PUT …/docs/levers` |

Legacy `#…/roadmap` still opens Strategies.

## Edit the document

1. Open the tab → **Edit document**.
2. Keep `<!-- mymlfw:item -->` immediately above each `##` heading, and `<!-- id: … -->` under the heading so Save updates existing rows. A stale/unknown id falls back to a unique variable/title match (does not duplicate). Two rows sharing the same variable/title without ids refuse save (`ambiguous_doc_key`).
3. Click **Save document**. Optional **Prune missing sections** soft-deletes rows that disappeared from the markdown (Dead ends / Strategies only). Prune with an empty document is refused; prune also sends `expected_item_ids` and refuses if the live set changed (`stale_document_reload`).
4. Meta lines (`status:`, `priority:`, …) must sit at the **top** of each section (before the blank line). Prose below may mention those words freely; prose `##` headings no longer become rows when item markers are present.

### Dead ends shape

```markdown
# Dead ends

## soft_proxy_vs_exact_metric
<!-- id: ded_… -->
status: active_block

Never soft IoU for Exact PNG.
```

`status` is `active_block` or `needs_reverification`. Cards can toggle status or remove a row without opening the editor.

### Strategies shape

```markdown
# Strategies

## Stage 2 — Master CV harness
<!-- id: rds_… -->
status: planned
priority: 10

Lock GroupKFold before any model claim.

### Result
metric: 0.5008
Locked CV on fold0+fold1.
```

Set `status` to `in_progress` / `executed` in the document **or** use **Start** / **Mark executed** on the card. Wizard-seeded Stages 1–5 land here ([Studio new project wizard](studio-new-project-wizard.md)).

### Levers shape

```markdown
# Levers

## probe_tau
<!-- id: exp_… -->
status: open
goal_id: gol_…
band_low: 0
band_high: 0.05
```

One open lever at a time. New open sections call `POST …/levers`; `status: closed` (or kill) + `verdict` closes the matching id. Prefer the **Open lever** / **close lever** buttons when you only need a single execute.

## Agents / MCP

MCP still uses structured tools (`record_dead_end`, roadmap tools, `propose_lever_execution`). Studio documents are the human surface for the same stores — keep both in sync after vault ingest or overnight digests. See [Keep a Studio project updated via MCP](agent-mcp-campaign-sync.md).

## See also

- [SaaS plan ↔ API ↔ GUI parity](../reference/saas-plan-parity-matrix.md)
- [SaaS API](../reference/saas-api.md)
- [CASMI ranked canary](casmi-ranked-canary.md) — vault → dead ends
