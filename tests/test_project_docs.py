"""Project campaign documents: dead ends / strategies / levers markdown sync."""

from __future__ import annotations

import pytest

from mymlfw.saas.brain_store import CampaignBrainStore
from mymlfw.saas.project_docs import (
    render_dead_ends_markdown,
    render_levers_markdown,
    render_project_doc,
    render_strategies_markdown,
    sync_project_doc,
)
from mymlfw.saas.schemas import (
    DeadEndCreate,
    DeadEndStatus,
    GoalKind,
    ProjectCreate,
    ProjectDocKind,
    ProjectDocPut,
    ProjectGoalCreate,
    RoadmapStrategyCreate,
    RoadmapStrategyStatus,
)


def _project(store: CampaignBrainStore, name: str):
    return store.create_project(
        "org_test",
        ProjectCreate(
            name=name,
            kind="standalone",
            goals=[
                ProjectGoalCreate(
                    title="Primary",
                    kind=GoalKind.notebook_score,
                    metric_key="cv_mean",
                    threshold=0.4,
                )
            ],
        ),
    )


@pytest.mark.asyncio
async def test_dead_ends_doc_round_trip() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Doc Proj")
    pid = summary.id
    store.add_dead_end(
        "org_test",
        pid,
        DeadEndCreate(
            variable="_AP_KEEP1",
            lesson="mid-only never ships",
            status=DeadEndStatus.active_block,
        ),
    )
    items = store.list_dead_ends("org_test", pid)
    doc = render_project_doc(
        project_id=pid, kind=ProjectDocKind.dead_ends, items=items
    )
    assert "## _AP_KEEP1" in doc.markdown
    assert "<!-- id:" in doc.markdown

    md = (
        doc.markdown
        + "\n<!-- mymlfw:item -->\n## iso_v5\nstatus: needs_reverification\n\nDo not reopen.\n"
    )
    out = await sync_project_doc(
        kind=ProjectDocKind.dead_ends,
        project_id=pid,
        workspace_id="org_test",
        body=ProjectDocPut(markdown=md),
        list_items=lambda: store.list_dead_ends("org_test", pid),
        create_dead_end=lambda b: store.add_dead_end("org_test", pid, b),
        update_dead_end=lambda i, b: store.update_dead_end("org_test", pid, i, b),
        delete_dead_end=lambda i: store.delete_dead_end("org_test", pid, i),
    )
    vars_ = {d.variable for d in store.list_dead_ends("org_test", pid)}
    assert "_AP_KEEP1" in vars_
    assert "iso_v5" in vars_
    assert out.item_count >= 2


@pytest.mark.asyncio
async def test_strategies_and_levers_doc_execute() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Strat Proj")
    pid = summary.id
    goals = store.list_goals("org_test", pid)
    goal = goals[0]
    store.add_roadmap_strategy(
        "org_test",
        pid,
        RoadmapStrategyCreate(
            title="Stage 2",
            plan="Lock CV harness",
            priority=10,
            status=RoadmapStrategyStatus.planned,
        ),
    )
    strat_md = render_strategies_markdown(store.list_roadmap_strategies("org_test", pid))
    strat_md = strat_md.replace("status: planned", "status: in_progress", 1)
    await sync_project_doc(
        kind=ProjectDocKind.strategies,
        project_id=pid,
        workspace_id="org_test",
        body=ProjectDocPut(markdown=strat_md),
        list_items=lambda: store.list_roadmap_strategies("org_test", pid),
        create_strategy=lambda b: store.add_roadmap_strategy("org_test", pid, b),
        update_strategy=lambda i, b: store.update_roadmap_strategy(
            "org_test", pid, i, b
        ),
        delete_strategy=lambda i: store.delete_roadmap_strategy("org_test", pid, i),
    )
    rows = store.list_roadmap_strategies("org_test", pid)
    assert any(r.status == RoadmapStrategyStatus.in_progress for r in rows)

    lever_md = (
        "# Levers\n\n## probe_a\n"
        f"status: open\ngoal_id: {goal.id}\nband_low: 0\nband_high: 0.05\n\n"
    )
    await sync_project_doc(
        kind=ProjectDocKind.levers,
        project_id=pid,
        workspace_id="org_test",
        body=ProjectDocPut(markdown=lever_md),
        list_items=lambda: store.list_levers("org_test", pid),
        open_lever=lambda b: store.open_lever("org_test", pid, b),
        close_lever=lambda i, b: store.close_lever("org_test", pid, i, b),
        default_goal_id=goal.id,
    )
    levers = store.list_levers("org_test", pid)
    assert len(levers) == 1
    assert levers[0].status.value == "open"
    # Replace the section meta line only (not prose in the document header).
    closed_md = render_levers_markdown(levers)
    closed_md = closed_md.replace(
        f"## {levers[0].variable}\n<!-- id: {levers[0].id} -->\nstatus: open",
        f"## {levers[0].variable}\n<!-- id: {levers[0].id} -->\nstatus: closed\nverdict: kill",
        1,
    )
    await sync_project_doc(
        kind=ProjectDocKind.levers,
        project_id=pid,
        workspace_id="org_test",
        body=ProjectDocPut(markdown=closed_md),
        list_items=lambda: store.list_levers("org_test", pid),
        open_lever=lambda b: store.open_lever("org_test", pid, b),
        close_lever=lambda i, b: store.close_lever("org_test", pid, i, b),
        default_goal_id=goal.id,
    )
    levers2 = store.list_levers("org_test", pid)
    assert levers2[0].status.value != "open"


def test_render_helpers_empty() -> None:
    assert "No dead ends" in render_dead_ends_markdown([])
    assert "No strategies" in render_strategies_markdown([])
    assert "No levers" in render_levers_markdown([])


@pytest.mark.asyncio
async def test_stale_id_updates_by_variable_not_duplicate() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Stale Id")
    pid = summary.id
    store.add_dead_end(
        "org_test",
        pid,
        DeadEndCreate(variable="soft_proxy", lesson="first lesson"),
    )
    items = store.list_dead_ends("org_test", pid)
    md = render_project_doc(
        project_id=pid, kind=ProjectDocKind.dead_ends, items=items
    ).markdown
    md = md.replace(items[0].id, "ded_bogus_stale_id")
    md = md.replace("first lesson", "updated lesson mentions status: soft carefully")
    await sync_project_doc(
        kind=ProjectDocKind.dead_ends,
        project_id=pid,
        workspace_id="org_test",
        body=ProjectDocPut(markdown=md),
        list_items=lambda: store.list_dead_ends("org_test", pid),
        create_dead_end=lambda b: store.add_dead_end("org_test", pid, b),
        update_dead_end=lambda i, b: store.update_dead_end("org_test", pid, i, b),
        delete_dead_end=lambda i: store.delete_dead_end("org_test", pid, i),
    )
    rows = store.list_dead_ends("org_test", pid)
    assert len(rows) == 1
    assert rows[0].id == items[0].id
    assert "updated lesson" in rows[0].lesson
    assert "status: soft" in rows[0].lesson


@pytest.mark.asyncio
async def test_refuse_prune_empty_document() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Prune Guard")
    pid = summary.id
    store.add_dead_end(
        "org_test",
        pid,
        DeadEndCreate(variable="keep_me", lesson="do not wipe"),
    )
    with pytest.raises(ValueError, match="refuse_prune_empty_document"):
        await sync_project_doc(
            kind=ProjectDocKind.dead_ends,
            project_id=pid,
            workspace_id="org_test",
            body=ProjectDocPut(markdown="# Dead ends\n\n", prune_missing=True),
            list_items=lambda: store.list_dead_ends("org_test", pid),
            create_dead_end=lambda b: store.add_dead_end("org_test", pid, b),
            update_dead_end=lambda i, b: store.update_dead_end("org_test", pid, i, b),
            delete_dead_end=lambda i: store.delete_dead_end("org_test", pid, i),
        )
    assert len(store.list_dead_ends("org_test", pid)) == 1


@pytest.mark.asyncio
async def test_ambiguous_dead_end_variable_refuses() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Ambiguous")
    pid = summary.id
    store.add_dead_end(
        "org_test", pid, DeadEndCreate(variable="dup", lesson="first")
    )
    store.add_dead_end(
        "org_test", pid, DeadEndCreate(variable="dup", lesson="second")
    )
    md = "# Dead ends\n\n## dup\nstatus: active_block\n\nmerged lesson\n"
    with pytest.raises(ValueError, match="ambiguous_doc_key"):
        await sync_project_doc(
            kind=ProjectDocKind.dead_ends,
            project_id=pid,
            workspace_id="org_test",
            body=ProjectDocPut(markdown=md),
            list_items=lambda: store.list_dead_ends("org_test", pid),
            create_dead_end=lambda b: store.add_dead_end("org_test", pid, b),
            update_dead_end=lambda i, b: store.update_dead_end("org_test", pid, i, b),
            delete_dead_end=lambda i: store.delete_dead_end("org_test", pid, i),
        )


@pytest.mark.asyncio
async def test_lever_open_requires_goal() -> None:
    store = CampaignBrainStore()
    summary = _project(store, "Lever Goal")
    pid = summary.id
    with pytest.raises(ValueError, match="goal_id_required"):
        await sync_project_doc(
            kind=ProjectDocKind.levers,
            project_id=pid,
            workspace_id="org_test",
            body=ProjectDocPut(
                markdown="# Levers\n\n## probe_x\nstatus: open\nband_low: 0\nband_high: 0.1\n\n"
            ),
            list_items=lambda: store.list_levers("org_test", pid),
            open_lever=lambda b: store.open_lever("org_test", pid, b),
            close_lever=lambda i, b: store.close_lever("org_test", pid, i, b),
            default_goal_id=None,
        )


@pytest.mark.asyncio
async def test_project_docs_http_api() -> None:
    from httpx import ASGITransport, AsyncClient

    from mymlfw.api.app import create_app
    from mymlfw.api.auth import seed_dev_personas
    from mymlfw.api.settings import Settings

    seed_dev_personas()
    app = create_app(Settings(env="dev", mongo_uri="", redis_url=""))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/v1/auth/login",
            json={"email": "owner@localhost", "password": "devpassword"},
            headers={"X-Mymlfw-Client-Version": "0.5.0"},
        )
        token = login.json()["access_token"]
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Mymlfw-Client-Version": "0.5.0",
        }
        created = await client.post(
            "/v1/projects",
            headers={**headers, "Idempotency-Key": "docs-http-1"},
            json={
                "name": "Docs HTTP",
                "kind": "standalone",
                "goals": [
                    {
                        "title": "CV",
                        "kind": "notebook_score",
                        "metric_key": "cv_mean",
                        "threshold": 0.3,
                    }
                ],
            },
        )
        assert created.status_code == 200, created.text
        pid = created.json()["id"]
        for kind in ("dead_ends", "strategies", "levers"):
            got = await client.get(
                f"/v1/projects/{pid}/docs/{kind}", headers=headers
            )
            assert got.status_code == 200, got.text
            assert got.json()["kind"] == kind
        put = await client.put(
            f"/v1/projects/{pid}/docs/dead_ends",
            headers={**headers, "Idempotency-Key": "docs-http-put"},
            json={
                "markdown": (
                    "# Dead ends\n\n## soft_proxy\nstatus: active_block\n\n"
                    "Never soft IoU\n"
                )
            },
        )
        assert put.status_code == 200, put.text
        assert put.json()["item_count"] >= 1
        listed = await client.get(f"/v1/projects/{pid}/dead-ends", headers=headers)
        assert any(d["variable"] == "soft_proxy" for d in listed.json()["dead_ends"])
