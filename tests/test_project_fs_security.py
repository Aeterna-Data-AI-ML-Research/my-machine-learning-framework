"""Server-side project filesystem roots + submit-wait identity."""

from __future__ import annotations

from pathlib import Path

import pytest

from mymlfw.errors import MymlfwError


def test_project_fs_root_rejects_client_escape(tmp_path: Path, monkeypatch) -> None:
    from mymlfw.saas.project_fs import confine_under_root, resolve_project_workdir

    base = tmp_path / "vault"
    proj = base / "proj_abc"
    proj.mkdir(parents=True)
    monkeypatch.setenv("MYMLFW_VAULT_ROOT", str(base))

    root = resolve_project_workdir("proj_abc")
    assert root == proj.resolve()

    # Relative contest_dir stays under root
    sub = resolve_project_workdir("proj_abc", "artifacts")
    assert sub == (proj / "artifacts").resolve()

    # Absolute path outside root refused
    with pytest.raises(MymlfwError) as exc:
        resolve_project_workdir("proj_abc", str(tmp_path / "other"))
    assert exc.value.error_code == "PROJECT_FS"

    with pytest.raises(MymlfwError):
        confine_under_root("/etc/passwd", root)


def test_submit_wait_requires_submission_ref() -> None:
    from mymlfw.kaggle_submit_wait import _parse_matched_public_score

    csv_text = "fileName,publicScore,ref\nold.csv,0.9,111\nnew.csv,0.5,222\n"
    score, matched = _parse_matched_public_score(csv_text, submission_ref="222")
    assert matched is True
    assert score == pytest.approx(0.5)

    # Wrong id must not match the first row
    score2, matched2 = _parse_matched_public_score(csv_text, submission_ref="999")
    assert matched2 is False
    assert score2 is None


def test_debiased_without_baselines_does_not_promote() -> None:
    from mymlfw.gates.debiased import debiased_promote

    y = ["a", "b", "a", "b"]
    p = ["a", "b", "a", "b"]
    report = debiased_promote(
        full_panel=(y, p),
        imb_panel=(y, p),
        baseline_full=None,
        baseline_imb=None,
    )
    assert report["promote"] is False
    assert report["reason"] == "baselines_required_for_bp_gate"
    assert report["bp_full"] is None
    assert report["bp_imb"] is None
