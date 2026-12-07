"""Serialize / parse Studio campaign documents (dead ends, strategies, levers).

Markdown is the human-editable surface; structured rows remain source of truth
in Mongo / BRAIN_STORE. HTML comments carry stable ids for round-trips.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from mymlfw.saas.schemas import (
    DeadEndCreate,
    DeadEndStatus,
    DeadEndUpdate,
    ExperimentCreate,
    LeverCloseRequest,
    ProjectDocKind,
    ProjectDocPut,
    ProjectDocResponse,
    RoadmapStrategyCreate,
    RoadmapStrategyStatus,
    RoadmapStrategyUpdate,
)

_ID_RE = re.compile(r"<!--\s*id:\s*([A-Za-z0-9_\-]+)\s*-->")
# Unambiguous item delimiter so prose ``##`` headings inside lessons are not rows.
_ITEM_MARK = "<!-- mymlfw:item -->"
_SECTION_RE = re.compile(
    rf"^{re.escape(_ITEM_MARK)}\s*\n##\s+(.+)$",
    re.M,
)
_SECTION_RE_LEGACY = re.compile(r"^##\s+(.+)$", re.M)
_META_LINE = re.compile(
    r"^(status|priority|goal_id|band_low|band_high|verdict|metric)\s*:\s*(.+?)\s*$",
    re.I | re.M,
)
_DOC_MARKDOWN_LIMIT = 500_000


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _dump(obj: Any) -> dict[str, Any]:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return dict(obj)


def _parse_leading_meta(body: str) -> tuple[dict[str, str], str]:
    """Take ``key: value`` lines only from the top of a section.

    Stops at the first blank line or non-meta line so lesson/plan prose may
    mention ``status:`` without being stripped.
    """
    meta: dict[str, str] = {}
    lines = (body or "").splitlines()
    idx = 0
    while idx < len(lines):
        raw = lines[idx]
        if not raw.strip():
            idx += 1
            break
        m = _META_LINE.match(raw.strip())
        if not m:
            break
        meta[m.group(1).lower()] = m.group(2).strip()
        idx += 1
    rest = "\n".join(lines[idx:]).strip()
    return meta, rest


def _split_sections(markdown: str, *, parse_result: bool = False) -> list[dict[str, str]]:
    text = markdown or ""
    if _ITEM_MARK in text:
        parts = _SECTION_RE.split(text)
    else:
        # Legacy docs without item markers (one-shot migrate on next save).
        parts = _SECTION_RE_LEGACY.split(text)
    if len(parts) < 3:
        return []
    out: list[dict[str, str]] = []
    for i in range(1, len(parts), 2):
        title = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        if not title:
            continue
        id_match = _ID_RE.search(body)
        item_id = id_match.group(1) if id_match else ""
        body_wo_id = _ID_RE.sub("", body, count=1).strip()
        meta, cleaned = _parse_leading_meta(body_wo_id)
        result = ""
        result_metric = meta.get("metric")
        if parse_result and (
            "\n### Result\n" in cleaned
            or cleaned.startswith("### Result\n")
            or cleaned.strip() == "### Result"
        ):
            head, _, tail = cleaned.partition("### Result")
            cleaned = head.strip()
            result_body = tail.strip()
            rmeta, result = _parse_leading_meta(result_body)
            if rmeta.get("metric"):
                result_metric = rmeta["metric"]
        out.append(
            {
                "id": item_id,
                "title": title,
                "body": cleaned,
                "status": meta.get("status", ""),
                "priority": meta.get("priority", ""),
                "goal_id": meta.get("goal_id", ""),
                "band_low": meta.get("band_low", ""),
                "band_high": meta.get("band_high", ""),
                "verdict": meta.get("verdict", ""),
                "result": result,
                "result_metric": result_metric or "",
            }
        )
    return out


def render_dead_ends_markdown(items: list[Any]) -> str:
    rows = [_dump(x) for x in items]
    lines = [
        "# Dead ends",
        "",
        "Blocked variables with verified lessons. Edit sections below, then Save document.",
        "",
    ]
    if not rows:
        lines.append("_No dead ends yet. Add a `## variable` section or use the form._")
        lines.append("")
        return "\n".join(lines)
    for row in rows:
        lines.append(_ITEM_MARK)
        lines.append(f"## {row.get('variable') or 'unnamed'}")
        lines.append(f"<!-- id: {row.get('id') or ''} -->")
        lines.append(f"status: {row.get('status') or DeadEndStatus.active_block.value}")
        lines.append("")
        lines.append(str(row.get("lesson") or "").strip() or "(lesson)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_strategies_markdown(items: list[Any]) -> str:
    rows = [_dump(x) for x in items]
    rows.sort(key=lambda r: (int(r.get("priority") or 100), str(r.get("title") or "")))
    lines = [
        "# Strategies",
        "",
        "Campaign roadmap. Change status to `in_progress` / `executed` or use Execute controls.",
        "",
    ]
    if not rows:
        lines.append("_No strategies yet. Add a `## Title` section or use the form._")
        lines.append("")
        return "\n".join(lines)
    for row in rows:
        lines.append(_ITEM_MARK)
        lines.append(f"## {row.get('title') or 'Untitled'}")
        lines.append(f"<!-- id: {row.get('id') or ''} -->")
        lines.append(f"status: {row.get('status') or RoadmapStrategyStatus.planned.value}")
        lines.append(f"priority: {int(row.get('priority') or 100)}")
        lines.append("")
        lines.append(str(row.get("plan") or "").strip() or "(plan)")
        lines.append("")
        result = str(row.get("result") or "").strip()
        metric = row.get("result_metric")
        if result or metric is not None:
            lines.append("### Result")
            if metric is not None:
                lines.append(f"metric: {metric}")
            if result:
                lines.append(result)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_levers_markdown(items: list[Any]) -> str:
    rows = [_dump(x) for x in items]
    lines = [
        "# Levers",
        "",
        "One open lever at a time. New sections with open status open a lever; "
        "closed/kill status + verdict closes the matching id.",
        "",
    ]
    if not rows:
        lines.append(
            "_No levers yet. Add a `## variable` with goal_id / band_low / band_high._"
        )
        lines.append("")
        return "\n".join(lines)
    for row in rows:
        lines.append(_ITEM_MARK)
        lines.append(f"## {row.get('variable') or 'unnamed'}")
        lines.append(f"<!-- id: {row.get('id') or ''} -->")
        lines.append(f"status: {row.get('status') or 'open'}")
        if row.get("goal_id"):
            lines.append(f"goal_id: {row['goal_id']}")
        lines.append(f"band_low: {row.get('band_low', 0)}")
        lines.append(f"band_high: {row.get('band_high', 0.05)}")
        if row.get("verdict"):
            lines.append(f"verdict: {row['verdict']}")
        notes = str(row.get("strategy") or "").strip()
        lines.append("")
        if notes:
            lines.append(notes)
            lines.append("")
        else:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_project_doc(
    *,
    project_id: str,
    kind: ProjectDocKind,
    items: list[Any],
) -> ProjectDocResponse:
    if kind == ProjectDocKind.dead_ends:
        md = render_dead_ends_markdown(items)
        title = "Dead ends"
    elif kind == ProjectDocKind.strategies:
        md = render_strategies_markdown(items)
        title = "Strategies"
    else:
        md = render_levers_markdown(items)
        title = "Levers"
    truncated = False
    if len(md) > _DOC_MARKDOWN_LIMIT:
        md = md[: _DOC_MARKDOWN_LIMIT - 80] + "\n\n_Document truncated — page or prune rows._\n"
        truncated = True
    item_ids = [str(_dump(x).get("id") or "") for x in items if _dump(x).get("id")]
    return ProjectDocResponse(
        project_id=project_id,
        kind=kind,
        title=title,
        markdown=md,
        item_count=len(items),
        item_ids=item_ids,
        updated_at=_utcnow(),
        truncated=truncated,
    )


def _index_by_key(rows: list[dict[str, Any]], key: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in rows:
        k = str(row.get(key) or "").strip()
        rid = str(row.get("id") or "")
        if not k or not rid:
            continue
        out.setdefault(k, []).append(rid)
    return out


def _resolve_row_id(
    *,
    section_id: str,
    key: str,
    by_id: dict[str, dict[str, Any]],
    by_key: dict[str, list[str]],
) -> str | None:
    """Prefer stable HTML comment id; else unique key match (variable/title).

    Unknown/stale ids do **not** create duplicates — they fall back to key match
    or create-as-new without treating the bad id as authoritative.
    Ambiguous keys (2+ rows sharing variable/title) raise ValueError.
    """
    if section_id and section_id in by_id:
        return section_id
    matches = by_key.get(key) or []
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f"ambiguous_doc_key:{key}")
    return None


async def sync_project_doc(
    *,
    kind: ProjectDocKind,
    project_id: str,
    workspace_id: str,
    body: ProjectDocPut,
    list_items,
    create_dead_end=None,
    update_dead_end=None,
    delete_dead_end=None,
    create_strategy=None,
    update_strategy=None,
    delete_strategy=None,
    open_lever=None,
    close_lever=None,
    default_goal_id: str | None = None,
) -> ProjectDocResponse:
    """Apply markdown sections onto structured stores. Callables are injected."""
    sections = _split_sections(
        body.markdown, parse_result=(kind == ProjectDocKind.strategies)
    )
    seen_ids: set[str] = set()

    if kind == ProjectDocKind.dead_ends:
        existing_rows = [_dump(x) for x in await _maybe_await(list_items())]
        existing = {r["id"]: r for r in existing_rows}
        by_var = _index_by_key(existing_rows, "variable")
        if body.prune_missing and not sections and existing:
            raise ValueError("refuse_prune_empty_document")
        if body.prune_missing:
            if body.expected_item_ids is None:
                raise ValueError("expected_item_ids_required_for_prune")
            live = {str(i) for i in existing}
            expected = {str(i) for i in body.expected_item_ids}
            if live != expected:
                raise ValueError("stale_document_reload")
        # Validate the whole changeset before mutation.
        prepared_dead: list[dict[str, Any]] = []
        for sec in sections:
            variable = sec["title"].strip()[:240]
            lesson = (sec["body"] or variable)[:2000]
            if not lesson.strip():
                continue
            try:
                status = DeadEndStatus(sec["status"]) if sec["status"] else DeadEndStatus.active_block
            except ValueError as exc:
                raise ValueError(f"invalid_dead_end_status:{sec['status']}") from exc
            item_id = _resolve_row_id(
                section_id=sec["id"],
                key=variable,
                by_id=existing,
                by_key=by_var,
            )
            prepared_dead.append(
                {
                    "variable": variable,
                    "lesson": lesson,
                    "status": status,
                    "item_id": item_id,
                }
            )
        for row in prepared_dead:
            variable = row["variable"]
            lesson = row["lesson"]
            status = row["status"]
            item_id = row["item_id"]
            if item_id and update_dead_end:
                await _maybe_await(
                    update_dead_end(
                        item_id,
                        DeadEndUpdate(variable=variable, lesson=lesson, status=status),
                    )
                )
                seen_ids.add(item_id)
                # Keep indexes coherent within one save
                prev = existing.get(item_id) or {}
                old_var = str(prev.get("variable") or "")
                if old_var and old_var in by_var:
                    by_var[old_var] = [i for i in by_var[old_var] if i != item_id]
                by_var.setdefault(variable, [])
                if item_id not in by_var[variable]:
                    by_var[variable].append(item_id)
                existing[item_id] = {
                    **prev,
                    "variable": variable,
                    "lesson": lesson,
                    "status": status.value,
                }
            elif create_dead_end:
                created = await _maybe_await(
                    create_dead_end(
                        DeadEndCreate(variable=variable, lesson=lesson, status=status)
                    )
                )
                cid = _dump(created)["id"]
                seen_ids.add(cid)
                existing[cid] = _dump(created)
                by_var.setdefault(variable, []).append(cid)
        if body.prune_missing and delete_dead_end:
            for eid in list(existing):
                if eid not in seen_ids:
                    await _maybe_await(delete_dead_end(eid))
        items = await _maybe_await(list_items())
        return render_project_doc(project_id=project_id, kind=kind, items=items)

    if kind == ProjectDocKind.strategies:
        existing_rows = [_dump(x) for x in await _maybe_await(list_items())]
        existing = {r["id"]: r for r in existing_rows}
        by_title = _index_by_key(existing_rows, "title")
        if body.prune_missing and not sections and existing:
            raise ValueError("refuse_prune_empty_document")
        if body.prune_missing:
            if body.expected_item_ids is None:
                raise ValueError("expected_item_ids_required_for_prune")
            live = {str(i) for i in existing}
            expected = {str(i) for i in body.expected_item_ids}
            if live != expected:
                raise ValueError("stale_document_reload")
        # Validate the whole changeset before any mutation (atomic apply).
        prepared: list[dict[str, Any]] = []
        for sec in sections:
            title = sec["title"].strip()[:240]
            plan = (sec["body"] or title)[:8000]
            if not plan.strip():
                continue
            try:
                status = (
                    RoadmapStrategyStatus(sec["status"])
                    if sec["status"]
                    else RoadmapStrategyStatus.planned
                )
            except ValueError as exc:
                raise ValueError(f"invalid_strategy_status:{sec['status']}") from exc
            try:
                priority = int(sec["priority"] or 100)
            except ValueError as exc:
                raise ValueError(f"invalid_strategy_priority:{sec['priority']}") from exc
            metric = None
            if sec["result_metric"]:
                try:
                    metric = float(sec["result_metric"])
                except ValueError as exc:
                    raise ValueError(f"invalid_strategy_metric:{sec['result_metric']}") from exc
            item_id = _resolve_row_id(
                section_id=sec["id"],
                key=title,
                by_id=existing,
                by_key=by_title,
            )
            prepared.append(
                {
                    "title": title,
                    "plan": plan,
                    "status": status,
                    "priority": priority,
                    "metric": metric,
                    "result": sec["result"],
                    "item_id": item_id,
                }
            )
        for row in prepared:
            title = row["title"]
            plan = row["plan"]
            status = row["status"]
            priority = row["priority"]
            metric = row["metric"]
            item_id = row["item_id"]
            patch = RoadmapStrategyUpdate(
                title=title,
                plan=plan,
                status=status,
                priority=priority,
                result=row["result"],
                result_metric=metric,
            )
            if item_id and update_strategy:
                await _maybe_await(update_strategy(item_id, patch))
                seen_ids.add(item_id)
                prev = existing.get(item_id) or {}
                old_title = str(prev.get("title") or "")
                if old_title and old_title in by_title:
                    by_title[old_title] = [i for i in by_title[old_title] if i != item_id]
                by_title.setdefault(title, [])
                if item_id not in by_title[title]:
                    by_title[title].append(item_id)
                existing[item_id] = {**prev, "title": title, "plan": plan}
            elif create_strategy:
                created = await _maybe_await(
                    create_strategy(
                        RoadmapStrategyCreate(
                            title=title, plan=plan, priority=priority, status=status
                        )
                    )
                )
                cid = _dump(created)["id"]
                seen_ids.add(cid)
                existing[cid] = _dump(created)
                by_title.setdefault(title, []).append(cid)
                if (row["result"] or metric is not None) and update_strategy:
                    await _maybe_await(
                        update_strategy(
                            cid,
                            RoadmapStrategyUpdate(
                                status=status,
                                result=row["result"],
                                result_metric=metric,
                            ),
                        )
                    )
        if body.prune_missing and delete_strategy:
            for eid in list(existing):
                if eid not in seen_ids:
                    await _maybe_await(delete_strategy(eid))
        items = await _maybe_await(list_items())
        return render_project_doc(project_id=project_id, kind=kind, items=items)

    # levers
    existing_list = [_dump(x) for x in await _maybe_await(list_items())]
    existing = {x["id"]: x for x in existing_list}
    open_ids = {x["id"] for x in existing_list if x.get("status") == "open"}
    for sec in sections:
        variable = sec["title"].strip()[:240]
        if not variable:
            continue
        item_id = sec["id"]
        status = (sec["status"] or "").lower() or "open"
        try:
            band_low = float(sec["band_low"] or 0.0)
            band_high = float(sec["band_high"] or 0.05)
        except ValueError:
            band_low, band_high = 0.0, 0.05
        goal_id = sec["goal_id"] or default_goal_id
        if item_id and item_id not in existing:
            raise ValueError(f"unknown_lever_id:{item_id}")
        if item_id and item_id in existing:
            seen_ids.add(item_id)
            cur = existing[item_id]
            if (
                status in {"closed", "kill", "killed", "promote", "promoted"}
                and cur.get("status") == "open"
                and close_lever
            ):
                await _maybe_await(
                    close_lever(
                        item_id,
                        LeverCloseRequest(
                            verdict=sec["verdict"] or status,
                            notes=(sec["body"] or "")[:2000],
                        ),
                    )
                )
                open_ids.discard(item_id)
            continue
        if status != "open":
            # Closing/creating historical closed levers via doc is not supported
            # without an id — ignore noise sections.
            continue
        if not open_lever:
            continue
        if not goal_id:
            raise ValueError("goal_id_required")
        if open_ids:
            raise RuntimeError("one_open_lever")
        created = await _maybe_await(
            open_lever(
                ExperimentCreate(
                    goal_id=goal_id,
                    variable=variable,
                    band_low=band_low,
                    band_high=band_high,
                    strategy=(sec["body"] or None) or None,
                )
            )
        )
        cid = _dump(created)["id"]
        seen_ids.add(cid)
        open_ids.add(cid)
    items = await _maybe_await(list_items())
    return render_project_doc(project_id=project_id, kind=kind, items=items)


async def _maybe_await(value: Any) -> Any:
    if hasattr(value, "__await__"):
        return await value
    return value
