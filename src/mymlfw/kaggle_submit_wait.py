"""Optional: competitions submit then wait for public score → ledger."""

from __future__ import annotations

import csv
import re
import subprocess
import time
from io import StringIO
from pathlib import Path
from typing import Any

from mymlfw.campaign.ledger import load_ledger, record_public_score
from mymlfw.errors import MymlfwError
from mymlfw.kaggle_notebook import prefer_csv_payload_sha

_SUBMIT_REF = re.compile(r"(?:Successfully submitted|Submission)\s*(?:to\s+\S+\s*)?(?:#|id[=:]?\s*)?(\d+)", re.I)
_SCORE_KEYS = ("publicScore", "public_score", "PublicScore")


def submit_and_wait(
    *,
    competition: str,
    file_path,
    ledger_path,
    experiment_id: str,
    message: str = "mymlfw submit-wait",
    kernel: str | None = None,
    poll_seconds: float = 30.0,
    timeout_seconds: float = 900.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Shell out to ``kaggle competitions submit`` then poll submissions list.

    Requires the official ``kaggle`` CLI on PATH. Writes public score back via
    ``record_public_score``. Prefer CSV payload SHA for zip artifacts.
    """
    path = Path(file_path)
    if not path.is_file():
        raise MymlfwError("BAD_SUBMIT", "Submission file missing.", path=str(path))
    rows = load_ledger(ledger_path)
    if not any(str(r.get("experiment_id")) == str(experiment_id) for r in rows):
        raise MymlfwError(
            "UNKNOWN_EXPERIMENT",
            "Register the probe before submit-wait.",
            experiment_id=experiment_id,
            ledger=str(ledger_path),
        )
    sha = prefer_csv_payload_sha(path)
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "competition": competition,
            "file": str(path),
            "payload_sha": sha,
            "kernel": kernel,
            "experiment_id": experiment_id,
        }
    cmd = [
        "kaggle",
        "competitions",
        "submit",
        "-c",
        competition,
        "-f",
        str(path),
        "-m",
        message,
    ]
    if kernel:
        cmd.extend(["-k", kernel])
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MymlfwError(
            "KAGGLE_CLI",
            "Install the kaggle CLI and authenticate before submit-wait.",
            suggested_fix="pip install kaggle && kaggle config set -n …",
        ) from exc
    if proc.returncode != 0:
        raise MymlfwError(
            "KAGGLE_SUBMIT",
            "kaggle competitions submit failed.",
            stderr=(proc.stderr or "")[:500],
            stdout=(proc.stdout or "")[:500],
        )
    submit_ref = _extract_submission_ref(proc.stdout or "", proc.stderr or "")
    if not submit_ref:
        raise MymlfwError(
            "KAGGLE_SUBMIT_REF",
            "kaggle submit did not return a submission id — refuse score polling "
            "to avoid attaching another row's public score.",
            stdout=(proc.stdout or "")[:300],
            stderr=(proc.stderr or "")[:300],
        )
    deadline = time.monotonic() + float(timeout_seconds)
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        list_cmd = [
            "kaggle",
            "competitions",
            "submissions",
            "-c",
            competition,
            "-v",
            "--csv",
        ]
        listed = subprocess.run(list_cmd, check=False, capture_output=True, text=True)
        text = listed.stdout or ""
        score, matched = _parse_matched_public_score(
            text,
            submission_ref=submit_ref,
        )
        last = {
            "raw_head": text[:400],
            "public_score": score,
            "matched": matched,
            "submission_ref": submit_ref,
        }
        if score is not None and matched:
            row = record_public_score(ledger_path, experiment_id, float(score))
            return {
                "ok": True,
                "public_score": float(score),
                "payload_sha": sha,
                "submission_ref": submit_ref,
                "ledger_row": {
                    "experiment_id": row.get("experiment_id"),
                    "verdict": row.get("verdict"),
                    "public_score": row.get("public_score"),
                },
                "submit_stdout": (proc.stdout or "")[:300],
            }
        time.sleep(float(poll_seconds))
    raise MymlfwError(
        "KAGGLE_SCORE_TIMEOUT",
        "Timed out waiting for public score of the submitted file.",
        last=last,
        timeout_seconds=timeout_seconds,
    )


def _extract_submission_ref(*texts: str) -> str | None:
    for text in texts:
        m = _SUBMIT_REF.search(text or "")
        if m:
            return m.group(1)
    return None


def _parse_matched_public_score(
    csv_text: str,
    *,
    submission_ref: str,
) -> tuple[float | None, bool]:
    """Return (score, matched) only for the submission id we just sent."""
    if not submission_ref:
        return None, False
    lines = [ln for ln in (csv_text or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        return None, False
    try:
        rows = list(csv.DictReader(StringIO(csv_text)))
    except Exception:  # noqa: BLE001
        return None, False
    if not rows:
        return None, False

    def _score_of(row: dict[str, Any]) -> float | None:
        for key in _SCORE_KEYS:
            if key in row and row[key] not in (None, "", "None"):
                try:
                    val = float(row[key])
                except (TypeError, ValueError):
                    return None
                if val != val or val in (float("inf"), float("-inf")):  # NaN/Inf
                    return None
                return val
        return None

    def _matches(row: dict[str, Any]) -> bool:
        for key in ("ref", "submissionId", "submission_id", "id", "Id"):
            if str(row.get(key) or "") == str(submission_ref):
                return True
        # Fallback: exact token in a dedicated-looking field blob only when
        # the id appears as its own CSV cell value.
        return any(str(v) == str(submission_ref) for v in row.values())

    for row in rows:
        if _matches(row):
            score = _score_of(row)
            if score is None:
                return None, True  # matched row still pending score
            return score, True
    return None, False
