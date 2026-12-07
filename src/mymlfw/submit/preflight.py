"""Preflight reads the ledger and side documents. It does not import blend."""

from __future__ import annotations

import json
from pathlib import Path

from mymlfw.campaign.ledger import load_ledger, set_artifact_sha
from mymlfw.errors import MymlfwError
from mymlfw.kaggle_notebook import prefer_csv_payload_sha
from mymlfw.submit.checks import check_scale_report


def _sha_candidates(path: Path) -> set[str]:
    """Accept inner CSV SHA and full-file SHA during zip digest migration."""
    from mymlfw.kaggle_notebook import payload_sha256

    payload = prefer_csv_payload_sha(path)
    digests = {payload["sha256"], payload_sha256(path)}
    return digests


def _sha256(path: Path) -> str:
    """Prefer inner CSV SHA for single-CSV zips (matches ``probe sha`` / Kaggle extract)."""
    return prefer_csv_payload_sha(path)["sha256"]


def _load_json(path) -> dict:
    return json.loads(Path(path).read_text())


def preflight(
    *,
    ledger,
    experiment_id: str,
    artifact,
    gate,
    leak,
    runtime,
    kernel,
    scale_report=None,
    require_scale_report: bool = False,
    min_rows_per_sec: float | None = None,
    previous_hashes=None,
    extra_checks=None,
) -> dict:
    rows = load_ledger(ledger)
    row = next((item for item in rows if item["experiment_id"] == experiment_id), None)
    if row is None:
        raise MymlfwError("UNKNOWN_EXPERIMENT", "Register the probe before preflight.", experiment_id=experiment_id)
    if row["verdict"] in {
        "kill",
        "confirmed-large-gap",
        "noise",
        "DUPLICATE_CODE",
    } or str(row["verdict"]).endswith("_trap") or str(row["verdict"]) in {
        "soft_proxy_vs_exact_metric",
        "fold_subsample_invalid",
        "sibling_odds_rebrand",
        "typo_micro_variant",
        "o3_o4_mps_fail",
        "areeb_mix3",
        "duplicate_code_sha",
        "noise_band",
        "td_uniqueness_trap",
    }:
        raise MymlfwError(
            "PROBE_CLOSED",
            "This probe is closed (kill / gap / noise / duplicate / typed trap). "
            "Register a new variable.",
            verdict=row["verdict"],
            note=row["note"],
        )
    if row["change_count"] != "1":
        raise MymlfwError("SECOND_VARIABLE", "change_count must be 1.", note=row["note"])
    if not row["baseline_id"] or not row["variable"]:
        raise MymlfwError("MISSING_BASELINE", "baseline_id and variable are required.", note=row["note"])
    if row["expected_band_low"] == "" or row["expected_band_high"] == "":
        raise MymlfwError("MISSING_BAND", "Pre-register both band edges.", note=row["note"])
    digests = _sha_candidates(Path(artifact))
    digest = _sha256(artifact)
    pin_hash = row["artifact_sha256"] == ""
    if row["artifact_sha256"] and row["artifact_sha256"] not in digests:
        raise MymlfwError(
            "HASH_MISMATCH",
            "The ledger artifact hash does not match the file.",
            expected=row["artifact_sha256"],
            got=digest,
            accepted=sorted(digests),
        )
    for label, path in (("gate", gate), ("leak", leak), ("runtime", runtime)):
        document = _load_json(path)
        recorded = str(document.get("artifact_sha256", ""))
        if recorded and recorded not in digests:
            raise MymlfwError(
                "HASH_MISMATCH",
                f"{label} artifact hash does not match the submission.",
                file=label,
                expected=recorded,
                got=digest,
                accepted=sorted(digests),
            )
    kernel_doc = _load_json(kernel) if not isinstance(kernel, dict) else kernel
    internet = kernel_doc.get("enable_internet", True)
    if str(internet).lower() != "false":
        raise MymlfwError(
            "INTERNET_ENABLED",
            "Set enable_internet to false in kernel-metadata.json.",
            enable_internet=internet,
        )
    # SiClink / NTL: assert Output name + competition submit link when present in metadata
    output_name = kernel_doc.get("output_name") or kernel_doc.get("Output")
    if "output_name" in kernel_doc or "Output" in kernel_doc:
        if not output_name:
            raise MymlfwError(
                "KERNEL_OUTPUT_NAME",
                "kernel-metadata.json Output / output_name must be non-empty.",
            )
    if "competition_sources" in kernel_doc or "competition" in kernel_doc:
        competition = kernel_doc.get("competition_sources")
        if competition is None:
            competition = kernel_doc.get("competition")
        if competition is None or competition == "" or competition == []:
            raise MymlfwError(
                "KERNEL_COMPETITION",
                "kernel-metadata.json competition / competition_sources must be set for submit.",
            )
    if previous_hashes is not None and pin_hash is False:
        # refuse overwriting submit zip hash with a known starter baseline marker
        starter = kernel_doc.get("starter_baseline_sha256")
        if starter and digest == str(starter):
            raise MymlfwError(
                "STARTER_BASELINE_OVERWRITE",
                "Refuse submitting the starter baseline zip as the fire artifact.",
                sha256=digest,
            )
    if previous_hashes is not None:
        text = Path(previous_hashes).read_text()
        if any(d and d in text for d in digests):
            raise MymlfwError(
                "DUPLICATE_HASH",
                "This artifact matches a hash that was already scored or killed.",
                sha256=digest,
                accepted=sorted(digests),
            )
    if scale_report is None and require_scale_report:
        raise MymlfwError(
            "SCALE_REPORT_REQUIRED",
            "Run python -m mymlfw simulate-test and pass --scale-report.",
        )
    if scale_report is not None:
        report = _load_json(scale_report) if not isinstance(scale_report, dict) else scale_report
        check_scale_report(report, min_rows_per_sec=min_rows_per_sec)
    for check in extra_checks or []:
        check()
    if pin_hash:
        set_artifact_sha(ledger, experiment_id, digest)
    return {"ok": True, "sha256": digest}
