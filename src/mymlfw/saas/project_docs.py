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
_SECTION_RE = re.compile(r"^##\s+(.+)$", re.M)
_META_LINE = re.compile(
    r"^(status|priority|goal_id|band_low|band_high|verdict|metric)\s*:\s*(.+?)\s*$",
    re.I | re.M,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _dump(obj: Any) -> dict[str, Any]:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return dict(obj)


def _split_sections(markdown: str) -> list[dict[str, str]]:
    text = markdown or ""
    parts = _SECTION_RE.split(text)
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
        meta: dict[str, str] = {}
        for m in _META_LINE.finditer(body_wo_id):
            meta[m.group(1).lower()] = m.group(2).strip()
        cleaned = _META_LINE.sub("", body_wo_id).strip()
        # Optional ### Result block for strategies
        result = ""
        result_metric = meta.get("metric")
        if "\n### Result" in cleaned or cleaned.startswith("### Result"):
            head, _, tail = cleaned.partition("### Result")
            cleaned = head.strip()
            result_body = tail.strip()
            m2 = re.search(r"(?im)^metric\s*:\s*(.+)$", result_body)
            if m2:
                result_metric = m2.group(1).strip()
                result_body = re.sub(
                    r"(?im)^metric\s*:\s*.+$", "", result_body, count=1
                ).strip()
            result = result_body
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
    return ProjectDocResponse(
        project_id=project_id,
        kind=kind,
        title=title,
        markdown=md,
        item_count=len(items),
        updated_at=_utcnow(),
    )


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
    sections = _split_sections(body.markdown)
    seen_ids: set[str] = set()

    if kind == ProjectDocKind.dead_ends:
        existing = {_dump(x)["id"]: _dump(x) for x in await _maybe_await(list_items())}
        for sec in sections:
            variable = sec["title"].strip()[:240]
            lesson = (sec["body"] or variable)[:2000]
            if not lesson.strip():
                continue
            try:
                status = DeadEndStatus(sec["status"]) if sec["status"] else DeadEndStatus.active_block
            except ValueError:
                status = DeadEndStatus.active_block
            item_id = sec["id"]
            if item_id and item_id in existing and update_dead_end:
                await _maybe_await(
                    update_dead_end(
                        item_id,
                        DeadEndUpdate(variable=variable, lesson=lesson, status=status),
                    )
                )
                seen_ids.add(item_id)
            elif create_dead_end:
                created = await _maybe_await(
                    create_dead_end(
                        DeadEndCreate(variable=variable, lesson=lesson, status=status)
                    )
                )
                seen_ids.add(_dump(created)["id"])
        if body.prune_missing and delete_dead_end:
            for eid in list(existing):
                if eid not in seen_ids:
                    await _maybe_await(delete_dead_end(eid))
        items = await _maybe_await(list_items())
        return render_project_doc(project_id=project_id, kind=kind, items=items)

    if kind == ProjectDocKind.strategies:
        existing = {_dump(x)["id"]: _dump(x) for x in await _maybe_await(list_items())}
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
            except ValueError:
                status = RoadmapStrategyStatus.planned
            try:
                priority = int(sec["priority"] or 100)
            except ValueError:
                priority = 100
            metric = None
            if sec["result_metric"]:
                try:
                    metric = float(sec["result_metric"])
                except ValueError:
                    metric = None
            item_id = sec["id"]
            if item_id and item_id in existing and update_strategy:
                await _maybe_await(
                    update_strategy(
                        item_id,
                        RoadmapStrategyUpdate(
                            title=title,
                            plan=plan,
                            status=status,
                            priority=priority,
                            result=sec["result"] or None,
                            result_metric=metric,
                        ),
                    )
                )
                seen_ids.add(item_id)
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
                if (sec["result"] or metric is not None) and update_strategy:
                    await _maybe_await(
                        update_strategy(
                            cid,
                            RoadmapStrategyUpdate(
                                status=status,
                                result=sec["result"] or None,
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
        if status == "open" and open_lever and goal_id and not open_ids:
            created = await _maybe_await(
                open_lever(
                    ExperimentCreate(
                        goal_id=goal_id,
                        variable=variable,
                        band_low=band_low,
                        band_high=band_high,
                        strategy=(sec["body"] or None),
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
