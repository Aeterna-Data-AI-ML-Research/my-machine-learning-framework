"""Equal-mean multi-task ledger sidecar (SiClink-style S=(S1+S2+S3)/3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from mymlfw.errors import MymlfwError
from mymlfw.metrics.registry import ocf_equal_mean


def load_multitask(path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {"schema_version": 1, "tasks": {}, "splices": [], "promotions": []}
    data = json.loads(p.read_text())
    if not isinstance(data, dict):
        raise MymlfwError("MULTITASK", "Multitask ledger must be a JSON object.")
    data.setdefault("schema_version", 1)
    data.setdefault("tasks", {})
    data.setdefault("splices", [])
    data.setdefault("promotions", [])
    return data


def save_multitask(path, data: dict[str, Any]) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return out


def set_task_score(
    data: dict[str, Any],
    *,
    task_id: str,
    score: float,
    n: int | None = None,
    group: str | None = None,
) -> dict[str, Any]:
    tasks = dict(data.get("tasks") or {})
    entry = {"score": float(score)}
    if n is not None:
        entry["n"] = int(n)
    if group is not None:
        entry["group"] = str(group)
    tasks[str(task_id)] = entry
    data = dict(data)
    data["tasks"] = tasks
    data["equal_mean"] = ocf_equal_mean([float(v["score"]) for v in tasks.values()])
    return data


def equal_mean_from_tasks(data: dict[str, Any]) -> float:
    tasks = data.get("tasks") or {}
    if not tasks:
        raise MymlfwError("MULTITASK", "No task scores recorded.")
    return ocf_equal_mean([float(v["score"]) for v in tasks.values()])


def splice_task_group(
    data: dict[str, Any],
    *,
    task_id: str,
    group: str,
    score: float,
    n: int | None = None,
) -> dict[str, Any]:
    """Record a per-(task, group) splice; task score becomes equal-mean of its groups.

    Prevents Task3-volume bias: groups are averaged first, then tasks equal-mean.
    """
    data = dict(data)
    splices = list(data.get("splices") or [])
    entry = {
        "task_id": str(task_id),
        "group": str(group),
        "score": float(score),
    }
    if n is not None:
        entry["n"] = int(n)
    # replace same (task, group) if present
    splices = [
        s
        for s in splices
        if not (s.get("task_id") == entry["task_id"] and s.get("group") == entry["group"])
    ]
    splices.append(entry)
    data["splices"] = splices
    # recompute each task as mean of its group splices
    by_task: dict[str, list[float]] = {}
    by_task_n: dict[str, list[int]] = {}
    for s in splices:
        tid = str(s["task_id"])
        by_task.setdefault(tid, []).append(float(s["score"]))
        if s.get("n") is not None:
            by_task_n.setdefault(tid, []).append(int(s["n"]))
    tasks = dict(data.get("tasks") or {})
    for tid, scores in by_task.items():
        meta: dict[str, Any] = {"score": float(np.mean(scores))}
        ns = by_task_n.get(tid) or []
        if ns:
            meta["n"] = int(sum(ns))  # total rows across groups (gate uses this)
        meta["n_groups"] = len(scores)
        tasks[tid] = meta
    data["tasks"] = tasks
    data["equal_mean"] = ocf_equal_mean([float(v["score"]) for v in tasks.values()])
    return data


def assert_promote_gates(
    data: dict[str, Any],
    *,
    baseline_equal_mean: float,
    min_delta: float = 0.001,
    min_z: float | None = None,
    require_full_fold_n: int | None = None,
) -> dict[str, Any]:
    score = equal_mean_from_tasks(data)
    try:
        base = float(baseline_equal_mean)
        need = float(min_delta)
    except (TypeError, ValueError) as exc:
        raise MymlfwError(
            "MULTITASK_DELTA",
            "baseline_equal_mean and min_delta must be finite numbers.",
        ) from exc
    if not (np.isfinite(base) and np.isfinite(need) and np.isfinite(score)):
        raise MymlfwError(
            "MULTITASK_DELTA",
            "baseline_equal_mean, min_delta, and equal_mean must be finite.",
            baseline=base,
            min_delta=need,
            equal_mean=score,
        )
    if min_z is not None:
        try:
            z_need = float(min_z)
        except (TypeError, ValueError) as exc:
            raise MymlfwError("MULTITASK_Z", "min_z must be a finite number.") from exc
        if not np.isfinite(z_need):
            raise MymlfwError("MULTITASK_Z", "min_z must be finite.", min_z=z_need)
        min_z = z_need
    delta = score - base
    if delta < need:
        raise MymlfwError(
            "MULTITASK_DELTA",
            f"equal-mean Δ {delta:.6g} < min_delta {need}.",
            equal_mean=score,
            delta=delta,
        )
    if require_full_fold_n is not None:
        for task_id, meta in (data.get("tasks") or {}).items():
            n = meta.get("n")
            if n is None or int(n) < int(require_full_fold_n):
                raise MymlfwError(
                    "MULTITASK_SUBSAMPLE",
                    "Full-fold n required per task (fold_subsample_invalid).",
                    task_id=task_id,
                    n=n,
                    require_full_fold_n=require_full_fold_n,
                )
    z = None
    if min_z is not None:
        # Prefer paired per-sample deltas (ocf_cand - ocf_base) when present.
        # Avoids broken N=2 between-fold std (e.g. 27.71 vs 22.83 → z≈0.30).
        # Stuff ``paired_sample_deltas`` (+ optional ``fold_deltas``) into the
        # multitask JSON before ``promote-check --min-z``.
        paired = np.asarray(data.get("paired_sample_deltas") or [], dtype=float).ravel()
        folds = np.asarray(data.get("fold_scores") or [], dtype=float).ravel()
        if paired.size >= 2:
            if not np.isfinite(paired).all():
                raise MymlfwError(
                    "MULTITASK_Z",
                    "paired_sample_deltas must be finite (no NaN/Inf).",
                    n_paired=int(paired.size),
                )
            mean_d = float(paired.mean())
            # Note: mean(paired) need not equal equal-mean Δ (multi-task vs
            # per-sample OCF). Callers keep both coherent for their contest.
            n_boot = int(data.get("paired_n_boot", 2000))
            if n_boot < 2:
                raise MymlfwError(
                    "MULTITASK_Z",
                    "paired_n_boot must be >= 2 for bootstrap SE.",
                    paired_n_boot=n_boot,
                )
            rng = np.random.default_rng(int(data.get("paired_boot_seed", 0)))
            boots = np.empty(n_boot, dtype=float)
            n = paired.size
            for i in range(n_boot):
                boots[i] = paired[rng.integers(0, n, size=n)].mean()
            se = float(boots.std(ddof=1))
            if not np.isfinite(se) or se <= 0.0:
                raise MymlfwError(
                    "MULTITASK_Z",
                    "bootstrap SE is non-finite or zero — cannot compute z.",
                    se=se,
                )
            z = mean_d / (se + 1e-12)
            if not np.isfinite(z):
                raise MymlfwError(
                    "MULTITASK_Z",
                    f"paired_sample_z is non-finite ({z}).",
                    z=z,
                )
            # Both folds non-negative when provided (symmetric).
            fold_deltas = data.get("fold_deltas")
            if fold_deltas is not None and len(fold_deltas) >= 2:
                d0, d1 = float(fold_deltas[0]), float(fold_deltas[1])
                if not (np.isfinite(d0) and np.isfinite(d1)):
                    raise MymlfwError(
                        "MULTITASK_Z",
                        "fold_deltas must be finite.",
                        fold_deltas=[d0, d1],
                    )
                if d0 < 0.0 or d1 < 0.0:
                    raise MymlfwError(
                        "MULTITASK_Z",
                        f"fold deltas require Δ_fold0>=0 and Δ_fold1>=0; got {d0:.4g}, {d1:.4g}.",
                        z=z,
                        fold_deltas=[d0, d1],
                    )
            if z < float(min_z):
                raise MymlfwError(
                    "MULTITASK_Z",
                    f"paired_sample_z={z:.4g} < min_z={min_z}.",
                    z=z,
                )
        elif folds.size >= 2:
            # Legacy fallback: fold-level scores (discouraged for SiClink)
            if not np.isfinite(folds).all():
                raise MymlfwError(
                    "MULTITASK_Z",
                    "fold_scores must be finite (no NaN/Inf).",
                    n_folds=int(folds.size),
                )
            denom = float(folds.std(ddof=1))
            if not np.isfinite(denom) or denom <= 0.0:
                raise MymlfwError(
                    "MULTITASK_Z",
                    "fold_scores std is non-finite or zero — cannot compute z.",
                    fold_std=denom,
                )
            z = float((score - float(baseline_equal_mean)) / (denom + 1e-12))
            if not np.isfinite(z):
                raise MymlfwError(
                    "MULTITASK_Z",
                    f"z is non-finite ({z}).",
                    z=z,
                )
            if z < float(min_z):
                raise MymlfwError(
                    "MULTITASK_Z",
                    f"z={z:.4g} < min_z={min_z}.",
                    z=z,
                )
        else:
            raise MymlfwError(
                "MULTITASK_Z",
                "min_z set but no usable series: add paired_sample_deltas="
                "[ocf_cand-ocf_base,...] (optional fold_deltas=[d0,d1]) or "
                "fold_scores (>=2 finite) on the multitask JSON before "
                "promote-check --min-z.",
            )
    return {"ok": True, "equal_mean": score, "delta": delta, "z": z}
