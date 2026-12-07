"""CLI. Failures are one JSON object on stderr."""

from __future__ import annotations

import argparse
import json
import sys
import traceback

from mymlfw import __version__
from mymlfw.errors import MymlfwError


def _file_sha256(path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mymlfw", exit_on_error=False)
    parser.add_argument("--debug", action="store_true")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("version", exit_on_error=False)

    profile = sub.add_parser("profile-data", exit_on_error=False)
    profile.add_argument("--dir", required=True)
    profile.add_argument("--out", default=None)
    profile.add_argument(
        "--recommend",
        action="store_true",
        help="Recommendations are always written. This flag is accepted for callers that pass it.",
    )

    probe = sub.add_parser("probe", exit_on_error=False)
    probe_sub = probe.add_subparsers(dest="probe_cmd")
    register = probe_sub.add_parser("register", exit_on_error=False)
    register.add_argument("--ledger", required=True)
    register.add_argument("--experiment-id", required=True)
    register.add_argument("--baseline-id", default="")
    register.add_argument("--variable", required=True)
    register.add_argument("--change-count", type=int, default=1)
    register.add_argument("--band-low", type=float, required=True)
    register.add_argument("--band-high", type=float, required=True)
    register.add_argument("--note", default="")
    update_cv = probe_sub.add_parser("update-cv", exit_on_error=False)
    update_cv.add_argument("--ledger", required=True)
    update_cv.add_argument("--experiment-id", required=True)
    update_cv.add_argument("--cv-mean", type=float, required=True)
    update_cv.add_argument("--cv-std", type=float, default=None)
    score = probe_sub.add_parser("score", exit_on_error=False)
    score.add_argument("--ledger", required=True)
    score.add_argument("--experiment-id", required=True)
    score.add_argument("--public-score", type=float, required=True)
    score.add_argument(
        "--noise-band",
        type=float,
        default=None,
        help="If |public-cv| < band, verdict=noise unless debiased gate also clears.",
    )
    score.add_argument(
        "--debiased-ok",
        action="store_true",
        help="Debiased Full∧Imb gate already passed (with --noise-band).",
    )
    verdict = probe_sub.add_parser("verdict", exit_on_error=False)
    verdict.add_argument("--ledger", required=True)
    verdict.add_argument("--experiment-id", required=True)
    verdict.add_argument("--verdict", required=True)
    verdict.add_argument("--note", default=None)
    sha = probe_sub.add_parser("sha", exit_on_error=False)
    sha.add_argument("--ledger", required=True)
    sha.add_argument("--experiment-id", required=True)
    sha.add_argument(
        "--code",
        action="store_true",
        help="Store notebook/code SHA in code_sha256 (duplicate → DUPLICATE_CODE).",
    )
    sha.add_argument("--artifact", required=True)

    blend = sub.add_parser("blend", exit_on_error=False)
    blend_sub = blend.add_subparsers(dest="blend_cmd")
    optimize = blend_sub.add_parser("optimize", exit_on_error=False)
    optimize.add_argument("--oof", action="append", required=True)
    optimize.add_argument("--labels", required=True)
    optimize.add_argument("--manifest", required=True)
    optimize.add_argument("--l2", type=float, default=0.05)
    optimize.add_argument(
        "--metric",
        default="log_loss",
        help="Built-in (log_loss|accuracy|balanced_accuracy) or registered / path:callable scorer.",
    )
    optimize.add_argument(
        "--scorer",
        default=None,
        help="Alias for --metric when using a plugin id or module.path:callable.",
    )
    reorder = blend_sub.add_parser("reorder-classes", exit_on_error=False)
    reorder.add_argument("--target", required=True)
    reorder.add_argument("--source", required=True)
    reorder.add_argument("--out", required=True)
    diversity = blend_sub.add_parser("diversity", exit_on_error=False)
    diversity.add_argument("--oof", action="append", required=True)
    diversity.add_argument("--cv", action="append", required=True, type=float)
    diversity.add_argument("--strict", action="store_true")

    diagnose = sub.add_parser("diagnose-oof", exit_on_error=False)
    diagnose.add_argument("--oof", required=True)
    diagnose.add_argument("--train", required=True)
    diagnose.add_argument("--out", required=True)

    shift = sub.add_parser("check-shift", exit_on_error=False)
    shift.add_argument("--train", required=True)
    shift.add_argument("--test", required=True)
    shift.add_argument("--numeric", required=True)

    simulate = sub.add_parser("simulate-test", exit_on_error=False)
    simulate.add_argument("--train", required=True)
    simulate.add_argument("--rows", type=int, default=25000)
    simulate.add_argument("--out", required=True)
    simulate.add_argument("--sample-seconds", type=float, default=1.0)

    pack = sub.add_parser("pack-deps", exit_on_error=False)
    pack.add_argument("--requirements", required=True)
    pack.add_argument("--out", required=True)
    pack.add_argument("--dry-run", action="store_true")

    pre = sub.add_parser("preflight", exit_on_error=False)
    pre.add_argument("--ledger", required=True)
    pre.add_argument("--experiment-id", required=True)
    pre.add_argument("--artifact", required=True)
    pre.add_argument("--gate", required=True)
    pre.add_argument("--leak", required=True)
    pre.add_argument("--runtime", required=True)
    pre.add_argument("--kernel", required=True)
    pre.add_argument("--scale-report", default=None)
    pre.add_argument("--require-scale-report", action="store_true")
    pre.add_argument("--previous-hashes", default=None)

    submit = sub.add_parser("submit", exit_on_error=False)
    submit_sub = submit.add_subparsers(dest="submit_cmd")
    check = submit_sub.add_parser("check", exit_on_error=False)
    check.add_argument(
        "--kind",
        choices=("id_label", "ranked", "kaggle_png_csv_zip"),
        required=True,
    )
    check.add_argument("--file", required=True)
    check.add_argument("--label-col", default="label")
    check.add_argument("--classes", default="")
    check.add_argument("--max-k", type=int, default=25)
    check.add_argument("--n-ids", type=int, default=30200)
    check.add_argument("--png-col", default="prediction")

    kernel = sub.add_parser("kernel", exit_on_error=False)
    kernel_sub = kernel.add_subparsers(dest="kernel_cmd")
    build = kernel_sub.add_parser("build", exit_on_error=False)
    build.add_argument("--src", required=True)
    build.add_argument("--out", required=True)
    build.add_argument("--payload", action="append", required=True)

    cloud = sub.add_parser("cloud", exit_on_error=False)
    cloud_sub = cloud.add_subparsers(dest="cloud_cmd")
    cloud_connect = cloud_sub.add_parser("connect", exit_on_error=False)
    cloud_connect.add_argument("--provider", choices=("runpod", "aws"), required=True)
    cloud_connect.add_argument("--api-key", default=None)
    cloud_connect.add_argument("--role-arn", default=None)
    cloud_connect.add_argument("--region", default="us-east-1")
    cloud_disconnect = cloud_sub.add_parser("disconnect", exit_on_error=False)
    cloud_disconnect.add_argument("--provider", choices=("runpod", "aws"), required=True)
    cloud_sub.add_parser("list", exit_on_error=False)
    cloud_gpus = cloud_sub.add_parser("gpus", exit_on_error=False)
    cloud_gpus.add_argument("--provider", choices=("runpod", "aws"), required=True)
    launch = cloud_sub.add_parser("launch", exit_on_error=False)
    # SaaS provider launch (feature flag cloud_runners).
    launch.add_argument("--provider", choices=("runpod", "aws"), default=None)
    launch.add_argument("--gpu-type", default=None)
    launch.add_argument("--quote-only", action="store_true")
    launch.add_argument("--spot", action="store_true", default=True)
    # Legacy contest render_launch path (requires --out + ledger fields).
    launch.add_argument("--project", default=None)
    launch.add_argument("--role", default=None)
    launch.add_argument("--gpu", default=None)
    launch.add_argument("--command", dest="shell_command", default=None)
    launch.add_argument("--idle-kill", type=int, default=None)
    launch.add_argument("--max-runtime", type=int, default=None)
    launch.add_argument("--ledger", default=None)
    launch.add_argument("--experiment-id", default=None)
    launch.add_argument("--baseline-id", default=None)
    launch.add_argument("--variable", default=None)
    launch.add_argument("--band-low", type=float, default=None)
    launch.add_argument("--band-high", type=float, default=None)
    launch.add_argument("--note", default="")
    launch.add_argument("--out", default=None)
    cloud_stop = cloud_sub.add_parser("stop", exit_on_error=False)
    cloud_stop.add_argument("--runner-id", required=True)
    cloud_terminate = cloud_sub.add_parser("terminate", exit_on_error=False)
    cloud_terminate.add_argument("--runner-id", required=True)

    train = sub.add_parser("train", exit_on_error=False)
    train_sub = train.add_subparsers(dest="train_cmd")
    lora = train_sub.add_parser("lora", exit_on_error=False)
    lora.add_argument("--dry-run", action="store_true")
    lora.add_argument("--smoke", action="store_true")
    lora.add_argument("--config", default=None)
    lora.add_argument("--train", default=None)
    lora.add_argument("--ledger", default=None)
    lora.add_argument("--experiment-id", default=None)
    lora.add_argument("--baseline-id", default=None)
    lora.add_argument("--variable", default=None)
    lora.add_argument("--band-low", type=float, default=None)
    lora.add_argument("--band-high", type=float, default=None)
    lora.add_argument("--note", default="")
    lora.add_argument("--soft-targets", default=None)
    lora.add_argument("--kl-alpha", type=float, default=0.5)
    lora.add_argument("--out", default=None)
    soup = train_sub.add_parser("soup", exit_on_error=False)
    soup.add_argument("--adapter", action="append", required=True)
    soup.add_argument("--weight", action="append", required=True, type=float)
    soup.add_argument("--out", required=True)
    grpo = train_sub.add_parser("grpo", exit_on_error=False)
    grpo.add_argument("--groups", required=True)

    contest = sub.add_parser("new-contest", exit_on_error=False)
    contest.add_argument("name")
    contest.add_argument("--dest", required=True)

    recipes = sub.add_parser("recipes", exit_on_error=False)
    recipes.add_argument("--match", default="")
    recipes.add_argument("--show", default="")

    playbook = sub.add_parser("playbook", exit_on_error=False)
    playbook_sub = playbook.add_subparsers(dest="playbook_cmd", required=True)
    pb_strategies = playbook_sub.add_parser("strategies", exit_on_error=False)
    pb_strategies.add_argument(
        "--modality",
        default="tabular",
        choices=["tabular", "text", "vision", "sequential", "neural"],
    )
    pb_strategies.add_argument(
        "--json",
        action="store_true",
        help="Print the strategy ladder as JSON",
    )
    pb_shifts = playbook_sub.add_parser("shifts", exit_on_error=False)
    pb_shifts.add_argument(
        "--modality",
        default="tabular",
        choices=["tabular", "text", "vision", "sequential", "neural"],
    )
    pb_shifts.add_argument(
        "--kind",
        default="standalone",
        choices=["kaggle", "standalone"],
    )
    pb_shifts.add_argument("--json", action="store_true")
    pb_roadmap = playbook_sub.add_parser("roadmap", exit_on_error=False)
    pb_roadmap.add_argument(
        "--modality",
        default="tabular",
        choices=["tabular", "text", "vision", "sequential", "neural"],
    )
    pb_roadmap.add_argument(
        "--kind",
        default="standalone",
        choices=["kaggle", "standalone"],
    )
    pb_roadmap.add_argument(
        "--baseline",
        default="lightgbm",
        choices=["lightgbm", "logistic", "xgboost", "catboost"],
    )
    pb_roadmap.add_argument(
        "--validation",
        default="skf5",
        choices=["skf5", "time_group", "group_kfold"],
    )
    pb_roadmap.add_argument(
        "--shift",
        action="append",
        default=[],
        help="Paradigm shift id (repeatable)",
    )
    pb_roadmap.add_argument("--json", action="store_true")
    pb_catalog = playbook_sub.add_parser("catalog", exit_on_error=False)
    pb_catalog.add_argument(
        "--modality",
        default="tabular",
        choices=["tabular", "text", "vision", "sequential", "neural"],
    )
    pb_catalog.add_argument(
        "--kind",
        default="standalone",
        choices=["kaggle", "standalone"],
    )

    archive = sub.add_parser("archive-contest", exit_on_error=False)
    archive.add_argument("--ledger", required=True)
    archive.add_argument("--playbook", required=True)
    archive.add_argument("--recipe", default=None)

    remember = sub.add_parser("remember", exit_on_error=False)
    remember.add_argument("--tag", required=True)
    remember.add_argument("--rule", required=True)
    remember.add_argument("--evidence", default="")
    remember.add_argument("--notes", default=None)
    remember.add_argument("--db", default=None)

    episode = sub.add_parser("episode", exit_on_error=False)
    episode_sub = episode.add_subparsers(dest="episode_command", required=True)
    episode_add = episode_sub.add_parser("add", exit_on_error=False)
    episode_add.add_argument("--contest", required=True)
    episode_add.add_argument("--task", required=True)
    episode_add.add_argument("--actions", required=True)
    episode_add.add_argument("--outcome", required=True)
    episode_add.add_argument("--lesson", required=True)
    episode_add.add_argument("--evidence", default="")
    episode_add.add_argument("--tag", default="")
    episode_add.add_argument("--supersedes", default=None)
    episode_add.add_argument("--db", default=None)
    episode_recall = episode_sub.add_parser("recall", exit_on_error=False)
    episode_recall.add_argument("--task", required=True)
    episode_recall.add_argument("--data-dir", default=None)
    episode_recall.add_argument("--db", default=None)

    ingest_cmd = sub.add_parser("ingest", exit_on_error=False)
    ingest_cmd.add_argument("--path", default=None)
    ingest_cmd.add_argument("--mode", choices=("docs", "repo", "auto"), default="auto")
    ingest_cmd.add_argument("--tag", default="")
    ingest_cmd.add_argument("--db", default=None)
    ingest_cmd.add_argument("--sync", action="store_true")

    search_cmd = sub.add_parser("search", exit_on_error=False)
    search_cmd.add_argument("text", nargs="?", default=None)
    search_cmd.add_argument("--query", default=None)
    search_cmd.add_argument("--type", dest="chunk_type", default="code_pattern")
    search_cmd.add_argument("--db", default=None)

    advise_cmd = sub.add_parser("advise", exit_on_error=False)
    advise_cmd.add_argument("--dir", required=True)
    advise_cmd.add_argument("--db", default=None)
    advise_cmd.add_argument("--task", default="next experiment")
    advise_cmd.add_argument("--clean", action="store_true")
    advise_cmd.add_argument("--id", default=None)

    analyze_cmd = sub.add_parser("analyze", exit_on_error=False)
    analyze_cmd.add_argument("--dir", required=True)
    analyze_cmd.add_argument("--db", default=None)
    analyze_cmd.add_argument("--task", default="")
    analyze_cmd.add_argument("--out", default=None)

    promote = sub.add_parser("promote-plugin", exit_on_error=False)
    promote.add_argument("plugin")
    promote.add_argument("--category", required=True)
    promote.add_argument("--dest", default=None)
    promote.add_argument("--tests-dest", default=None)

    sub.add_parser("sync-docs", exit_on_error=False)

    credits = sub.add_parser("credits", exit_on_error=False)
    credits_sub = credits.add_subparsers(dest="credits_cmd")
    for name in ("list", "scan", "add", "export"):
        c = credits_sub.add_parser(name, exit_on_error=False)
        c.add_argument("--project", default="prj_local")
        c.add_argument("--name", default="numpy")
        c.add_argument("--spdx", default="MIT")

    kaggle = sub.add_parser("kaggle", exit_on_error=False)
    kaggle_sub = kaggle.add_subparsers(dest="kaggle_cmd")
    kaggle_intel = kaggle_sub.add_parser("intel", exit_on_error=False)
    kaggle_intel.add_argument("--competition", required=True)
    kaggle_pkg = kaggle_sub.add_parser("package", exit_on_error=False)
    kaggle_pkg.add_argument("--file", action="append", required=True, dest="files")
    kaggle_pkg.add_argument("--final2", action="append", default=[])
    kaggle_verify = kaggle_sub.add_parser("verify-notebook", exit_on_error=False)
    kaggle_verify.add_argument("--ref", required=True, help="Reference notebook path")
    kaggle_verify.add_argument("--vs", required=True, dest="cand", help="Candidate notebook path")
    kaggle_wait = kaggle_sub.add_parser("submit-wait", exit_on_error=False)
    kaggle_wait.add_argument("--competition", required=True)
    kaggle_wait.add_argument("--file", required=True)
    kaggle_wait.add_argument("--ledger", required=True)
    kaggle_wait.add_argument("--experiment-id", required=True)
    kaggle_wait.add_argument("--message", default="mymlfw submit-wait")
    kaggle_wait.add_argument("-k", "--kernel", default=None)
    kaggle_wait.add_argument("--poll", type=float, default=30.0)
    kaggle_wait.add_argument("--timeout", type=float, default=900.0)
    kaggle_wait.add_argument("--dry-run", action="store_true")

    multitask = sub.add_parser("multitask", exit_on_error=False)
    multitask_sub = multitask.add_subparsers(dest="multitask_cmd")
    mt_set = multitask_sub.add_parser("set-score", exit_on_error=False)
    mt_set.add_argument("--path", required=True)
    mt_set.add_argument("--task", required=True)
    mt_set.add_argument("--score", type=float, required=True)
    mt_set.add_argument("--n", type=int, default=None)
    mt_set.add_argument("--group", default=None)
    mt_splice = multitask_sub.add_parser("splice", exit_on_error=False)
    mt_splice.add_argument("--path", required=True)
    mt_splice.add_argument("--task", required=True)
    mt_splice.add_argument("--group", required=True)
    mt_splice.add_argument("--score", type=float, required=True)
    mt_splice.add_argument("--n", type=int, default=None)
    mt_promo = multitask_sub.add_parser("promote-check", exit_on_error=False)
    mt_promo.add_argument("--path", required=True)
    mt_promo.add_argument("--baseline", type=float, required=True)
    mt_promo.add_argument("--min-delta", type=float, default=0.001)
    mt_promo.add_argument(
        "--min-z",
        type=float,
        default=None,
        help=(
            "Require z >= this value. Prefers JSON field paired_sample_deltas "
            "(per-sample ocf_cand-ocf_base, optional fold_deltas=[d0,d1], "
            "paired_n_boot, paired_boot_seed); else fold_scores. "
            "Refuses NaN/Inf and missing series."
        ),
    )
    mt_promo.add_argument("--require-n", type=int, default=None)

    canary = sub.add_parser("canary", exit_on_error=False)
    canary_sub = canary.add_subparsers(dest="canary_cmd")
    canary_dual = canary_sub.add_parser("dual", exit_on_error=False)
    canary_dual.add_argument("--panel", required=True, help="Panel truth parquet/csv")
    canary_dual.add_argument("--hubs", required=True, help="HUBS truth parquet/csv")
    canary_dual.add_argument("--submission", required=True, help="Ranked CSV")
    canary_dual.add_argument("--baseline-panel-mrr", type=float, default=None)
    canary_dual.add_argument("--baseline-hubs-mrr", type=float, default=None)
    canary_dual.add_argument("--k", type=int, default=25)
    canary_diff = canary_sub.add_parser("diff", exit_on_error=False)
    canary_diff.add_argument("--a", required=True, dest="path_a")
    canary_diff.add_argument("--b", required=True, dest="path_b")
    canary_night = canary_sub.add_parser("night-shift", exit_on_error=False)
    canary_night.add_argument("--panel", required=True)
    canary_night.add_argument("--hubs", required=True)
    canary_night.add_argument("--submission", required=True)
    canary_night.add_argument("--out", required=True, help="Digest output dir")
    canary_night.add_argument("--label", default="R0", help="R0/R1/R2/R3")
    canary_night.add_argument("--baseline-panel-mrr", type=float, default=None)
    canary_night.add_argument("--baseline-hubs-mrr", type=float, default=None)

    expdir = sub.add_parser("experiment-dir", exit_on_error=False)
    expdir_sub = expdir.add_subparsers(dest="expdir_cmd")
    expdir_alloc = expdir_sub.add_parser("allocate", exit_on_error=False)
    expdir_alloc.add_argument("--parent", required=True)
    expdir_alloc.add_argument("--stem", required=True)
    expdir_check = expdir_sub.add_parser("check", exit_on_error=False)
    expdir_check.add_argument("--path", required=True)

    lever_reg = sub.add_parser("lever-registry", exit_on_error=False)
    lever_reg_sub = lever_reg.add_subparsers(dest="lever_reg_cmd")
    lever_sync = lever_reg_sub.add_parser("sync-kills", exit_on_error=False)
    lever_sync.add_argument("--registry", required=True)
    lever_sync.add_argument("--ledger", required=True)

    gate = sub.add_parser("gate", exit_on_error=False)
    gate_sub = gate.add_subparsers(dest="gate_cmd")
    gate_deb = gate_sub.add_parser("debiased", exit_on_error=False)
    gate_deb.add_argument("--full", required=True, help="Full panel .npz (y_true,y_pred)")
    gate_deb.add_argument("--imb", required=True, help="Imbalanced panel .npz")
    gate_deb.add_argument("--baseline-full", type=float, default=None)
    gate_deb.add_argument("--baseline-imb", type=float, default=None)
    gate_deb.add_argument("--min-bp", type=float, default=100.0)
    gate_deb.add_argument("--out", default=None, help="Write gate JSON snapshot")
    gate_pin = gate_sub.add_parser("pin-check", exit_on_error=False)
    gate_pin.add_argument("--dir", required=True, dest="contest_dir")
    gate_pin.add_argument("--config", default=None)
    gate_pin.add_argument("--mount", action="append", default=[])
    gate_pin.add_argument("--post-mode", default=None)
    gate_pin.add_argument("--post", type=float, default=None)
    gate_pin.add_argument("--overwrite", action="append", default=[])
    gate_cloud = gate_sub.add_parser("cloud-local", exit_on_error=False)
    gate_cloud.add_argument("--record", required=True, help="Local MPS Fold-0 probe JSON")
    gate_cloud.add_argument("--min-params", type=int, default=300_000)
    gate_cloud.add_argument("--min-delta", type=float, default=0.5)

    fire = sub.add_parser("fire", exit_on_error=False)
    fire_sub = fire.add_subparsers(dest="fire_cmd")
    fire_status = fire_sub.add_parser("status", exit_on_error=False)
    fire_status.add_argument("--state", required=True)
    fire_plan = fire_sub.add_parser("assert", exit_on_error=False)
    fire_plan.add_argument("--state", required=True)
    fire_plan.add_argument("--kernel-id", required=True)
    fire_plan.add_argument("--code-sha", default=None)
    fire_plan.add_argument("--identical-to-live", action="store_true")

    gitp = sub.add_parser("git", exit_on_error=False)
    gitp.add_argument("--installation-id", default="")
    git_sub = gitp.add_subparsers(dest="git_cmd")
    git_sub.add_parser("link", exit_on_error=False)
    git_sub.add_parser("sync", exit_on_error=False)

    writeup = sub.add_parser("writeup", exit_on_error=False)
    writeup.add_argument("--title", default="Campaign writeup")
    writeup.add_argument("--summary", default="")

    authp = sub.add_parser("auth", exit_on_error=False)
    authp.add_argument("auth_cmd", nargs="?", default="whoami")

    orgp = sub.add_parser("org", exit_on_error=False)
    orgp.add_argument("org_cmd", nargs="?", default="current")

    goalp = sub.add_parser("goal", exit_on_error=False)
    goalp.add_argument("goal_cmd", nargs="?", default="list")

    project_cmd = sub.add_parser("project", exit_on_error=False)
    project_sub = project_cmd.add_subparsers(dest="project_cmd")
    project_dash = project_sub.add_parser("dashboard", exit_on_error=False)
    project_dash.add_argument("--project", required=True)
    project_dash.add_argument(
        "--api",
        default=None,
        help="API base URL (default MYMLFW_API or http://127.0.0.1:8000)",
    )
    project_dash.add_argument(
        "--token",
        default=None,
        help="Bearer token (default MYMLFW_TOKEN)",
    )

    runner = sub.add_parser("runner", exit_on_error=False)
    runner_sub = runner.add_subparsers(dest="runner_cmd")
    runner_start = runner_sub.add_parser("start", exit_on_error=False)
    runner_start.add_argument(
        "--once",
        action="store_true",
        help="Single heartbeat + claim, then exit.",
    )
    runner_start.add_argument("--poll-seconds", type=float, default=5.0)
    runner_sub.add_parser("status", exit_on_error=False)

    ensemble = sub.add_parser("ensemble", exit_on_error=False)
    ensemble.add_argument("--project", required=True)
    ensemble.add_argument(
        "--mode",
        choices=("linear", "rank", "logit", "geometric", "auto"),
        default="auto",
    )
    ensemble.add_argument(
        "--oof",
        action="append",
        default=[],
        help="Local .npz with predictions/labels/folds (repeatable).",
    )
    ensemble.add_argument("--metric", choices=("auc", "log_loss", "mse"), default="auc")
    ensemble.add_argument("--promote", action="store_true")
    ensemble.add_argument("--no-polish", action="store_true")
    ensemble.add_argument(
        "--api",
        default=None,
        help="API base URL (default MYMLFW_API or http://127.0.0.1:8000)",
    )
    ensemble.add_argument(
        "--token",
        default=None,
        help="Bearer token (default MYMLFW_TOKEN)",
    )

    autopilot = sub.add_parser("autopilot", exit_on_error=False)
    autopilot_sub = autopilot.add_subparsers(dest="autopilot_cmd")
    ap_start = autopilot_sub.add_parser("start", exit_on_error=False)
    ap_start.add_argument("--project", required=True)
    ap_start.add_argument(
        "--mode",
        choices=(
            "grandmaster_sweep",
            "feature_evolution",
            "paradigm_explorer",
            "loss_and_postproc",
        ),
        default="grandmaster_sweep",
    )
    ap_start.add_argument("--hours", type=float, default=8.0)
    ap_start.add_argument("--max-probes", type=int, default=64)
    ap_start.add_argument("--max-gpu-hours", type=float, default=8.0)
    ap_start.add_argument(
        "--max-llm-usd",
        type=float,
        default=5.0,
        help="LLM budget in dollars (stored as max_llm_cost_micros).",
    )
    ap_start.add_argument("--workspace", default="org_local")
    ap_start.add_argument(
        "--local",
        action="store_true",
        help=(
            "Use in-process store (no API). Requires MYMLFW_NIGHT_SHIFT=1 "
            "(does not bypass org feature_flags when calling the API)."
        ),
    )
    ap_status = autopilot_sub.add_parser("status", exit_on_error=False)
    ap_status.add_argument("--project", required=True)
    ap_status.add_argument("--session", default=None)
    ap_status.add_argument("--workspace", default="org_local")
    ap_status.add_argument("--local", action="store_true")
    ap_pause = autopilot_sub.add_parser("pause", exit_on_error=False)
    ap_pause.add_argument("--project", required=True)
    ap_pause.add_argument("--session", default=None)
    ap_pause.add_argument("--workspace", default="org_local")
    ap_pause.add_argument("--local", action="store_true")
    ap_resume = autopilot_sub.add_parser("resume", exit_on_error=False)
    ap_resume.add_argument("--project", required=True)
    ap_resume.add_argument("--session", default=None)
    ap_resume.add_argument("--workspace", default="org_local")
    ap_resume.add_argument("--local", action="store_true")
    ap_digest = autopilot_sub.add_parser("digest", exit_on_error=False)
    ap_digest.add_argument("--project", required=True)
    ap_digest.add_argument("--session", default=None)
    ap_digest.add_argument("--workspace", default="org_local")
    ap_digest.add_argument("--local", action="store_true")
    for _ap in (ap_start, ap_status, ap_pause, ap_resume, ap_digest):
        _ap.add_argument(
            "--api",
            default=None,
            help="API base URL (default MYMLFW_API or http://127.0.0.1:8000)",
        )
        _ap.add_argument(
            "--token",
            default=None,
            help="Bearer token (default MYMLFW_TOKEN)",
        )

    return parser


def _dispatch(args) -> int:
    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "credits":
        from mymlfw.saas.provenance import (
            export_credits_bundle,
            render_provenance_ascii_board,
            sync_harvest_on_complete,
        )

        src = f"import {getattr(args, 'name', 'numpy')}\n"
        project = getattr(args, "project", "prj_local")
        credits, _jobs = sync_harvest_on_complete(
            workspace_id="org_cli", project_id=project, source=src
        )
        if getattr(args, "credits_cmd", None) == "export":
            print(json.dumps(export_credits_bundle(credits, title=project)))
        else:
            print(render_provenance_ascii_board(credits))
        return 0
    if args.command == "canary":
        if args.canary_cmd == "dual":
            from mymlfw.gates.canary import dual_canary

            report = dual_canary(
                panel_path=args.panel,
                hubs_path=args.hubs,
                submission_path=args.submission,
                baseline_panel_mrr=args.baseline_panel_mrr,
                baseline_hubs_mrr=args.baseline_hubs_mrr,
                k=args.k,
            )
            print(json.dumps(report))
            return 0 if report.get("verdict") == "SHIP" else 1
        if args.canary_cmd == "diff":
            from mymlfw.gates.canary import diff_ranked_submissions

            print(json.dumps(diff_ranked_submissions(args.path_a, args.path_b)))
            return 0
        if args.canary_cmd == "night-shift":
            from mymlfw.campaign.night_shift_score import run_score_only_canary

            digest = run_score_only_canary(
                panel_path=args.panel,
                hubs_path=args.hubs,
                submission_path=args.submission,
                out_dir=args.out,
                label=args.label,
                baseline_panel_mrr=args.baseline_panel_mrr,
                baseline_hubs_mrr=args.baseline_hubs_mrr,
            )
            print(json.dumps(digest))
            return 0
        raise MymlfwError(
            "CANARY_CMD",
            "Unknown canary subcommand.",
            suggested_fix="Use dual, diff, or night-shift.",
        )
    if args.command == "experiment-dir":
        from mymlfw.campaign.immutable_dirs import (
            allocate_version_dir,
            assert_immutable_experiment_dir,
        )

        if args.expdir_cmd == "allocate":
            path = allocate_version_dir(args.parent, args.stem)
            print(json.dumps({"path": str(path), "stem": path.name}))
            return 0
        if args.expdir_cmd == "check":
            assert_immutable_experiment_dir(args.path)
            print(json.dumps({"ok": True, "path": args.path}))
            return 0
        raise MymlfwError(
            "EXPDIR_CMD",
            "Unknown experiment-dir subcommand.",
            suggested_fix="Use allocate or check.",
        )
    if args.command == "lever-registry":
        if args.lever_reg_cmd == "sync-kills":
            from mymlfw.campaign.lever_registry import (
                load_lever_registry,
                save_lever_registry,
                sync_kills_from_ledger,
            )

            data = load_lever_registry(args.registry)
            data = sync_kills_from_ledger(data, args.ledger)
            save_lever_registry(args.registry, data)
            print(json.dumps({"killed": data.get("killed", []), "n": len(data.get("killed") or [])}))
            return 0
        raise MymlfwError(
            "LEVER_REG_CMD",
            "Unknown lever-registry subcommand.",
            suggested_fix="Use sync-kills.",
        )
    if args.command == "gate":
        if args.gate_cmd == "debiased":
            from mymlfw.gates.debiased import debiased_promote
            from mymlfw.gates.pin import write_gate_snapshot

            report = debiased_promote(
                full_panel=args.full,
                imb_panel=args.imb,
                baseline_full=args.baseline_full,
                baseline_imb=args.baseline_imb,
                min_bp=args.min_bp,
            )
            if args.out:
                write_gate_snapshot(args.out, report)
            print(json.dumps(report))
            return 0 if report.get("promote") else 1
        if args.gate_cmd == "pin-check":
            from mymlfw.gates.pin import check_ntl_pin_laws

            report = check_ntl_pin_laws(
                contest_dir=args.contest_dir,
                mount_specs=args.mount,
                post_mode=args.post_mode,
                post_value=args.post,
                overwrite_paths=args.overwrite,
                pin_config=args.config,
            )
            print(json.dumps(report))
            return 0 if report.get("ok") else 1
        if args.gate_cmd == "cloud-local":
            from mymlfw.gates.cloud import assert_local_champion_gate

            report = assert_local_champion_gate(
                args.record, min_params=args.min_params, min_delta=args.min_delta
            )
            print(json.dumps(report))
            return 0
        raise MymlfwError(
            "GATE_CMD",
            "Unknown gate subcommand.",
            suggested_fix="Use debiased, pin-check, or cloud-local.",
        )
    if args.command == "fire":
        from mymlfw.campaign.fire_planner import (
            assert_can_fire,
            load_fire_state,
            plan_snapshot,
        )

        state = load_fire_state(args.state)
        if args.fire_cmd == "status":
            print(json.dumps(plan_snapshot(state)))
            return 0
        if args.fire_cmd == "assert":
            report = assert_can_fire(
                state,
                kernel_id=args.kernel_id,
                code_sha=args.code_sha,
                identical_to_live=bool(args.identical_to_live),
            )
            print(json.dumps(report))
            return 0
        raise MymlfwError(
            "FIRE_CMD",
            "Unknown fire subcommand.",
            suggested_fix="Use status or assert.",
        )
    if args.command == "kaggle":
        from mymlfw.saas.kaggle_service import intel_panel, package_submission

        if args.kaggle_cmd == "verify-notebook":
            from mymlfw.kaggle_notebook import verify_notebook

            report = verify_notebook(ref_path=args.ref, cand_path=args.cand)
            print(json.dumps(report))
            return 0
        if args.kaggle_cmd == "submit-wait":
            from mymlfw.kaggle_submit_wait import submit_and_wait

            report = submit_and_wait(
                competition=args.competition,
                file_path=args.file,
                ledger_path=args.ledger,
                experiment_id=args.experiment_id,
                message=args.message,
                kernel=args.kernel,
                poll_seconds=args.poll,
                timeout_seconds=args.timeout,
                dry_run=bool(args.dry_run),
            )
            print(json.dumps(report))
            return 0
        if args.kaggle_cmd == "package":
            print(
                json.dumps(
                    package_submission(
                        files=list(args.files),
                        final2=list(args.final2 or []),
                    )
                )
            )
        elif args.kaggle_cmd == "intel":
            print(json.dumps(intel_panel(competition=args.competition)))
        else:
            print(
                json.dumps(
                    {
                        "error_code": "USAGE",
                        "suggested_fix": "mymlfw kaggle intel --competition SLUG | kaggle package --file sub.csv",
                    }
                ),
                file=sys.stderr,
            )
            return 2
        return 0
    if args.command == "git":
        from mymlfw.saas.git_sync import git_sync_plan

        if not args.installation_id:
            print(
                json.dumps(
                    {
                        "error_code": "GITHUB_APP_REQUIRED",
                        "suggested_fix": "Pass --installation-id from the GitHub App install.",
                    }
                ),
                file=sys.stderr,
            )
            return 2
        print(json.dumps(git_sync_plan(installation_id=args.installation_id, pat_fallback=False)))
        return 0
    if args.command == "writeup":
        from mymlfw.saas.writeup import render_writeup

        print(render_writeup(title=args.title, summary=args.summary, credits=[]))
        return 0
    if args.command in {"auth", "org", "goal"}:
        print(
            json.dumps(
                {
                    "error_code": "USE_HTTP_API",
                    "suggested_fix": (
                        f"Call the Campaign API for {args.command}; "
                        "the CLI does not mint a local success."
                    ),
                }
            ),
            file=sys.stderr,
        )
        return 2
    if args.command == "profile-data":
        from mymlfw.campaign.profile import profile_dir

        path = profile_dir(args.dir, args.out)
        print(path)
        return 0
    if args.command == "probe" and args.probe_cmd == "register":
        from mymlfw.campaign.ledger import register_probe

        row = register_probe(
            args.ledger,
            experiment_id=args.experiment_id,
            baseline_id=args.baseline_id,
            variable=args.variable,
            change_count=args.change_count,
            expected_band_low=args.band_low,
            expected_band_high=args.band_high,
            note=args.note,
        )
        print(json.dumps({"experiment_id": row["experiment_id"], "verdict": row["verdict"]}))
        return 0
    if args.command == "probe" and args.probe_cmd == "update-cv":
        from mymlfw.campaign.ledger import update_cv

        row = update_cv(args.ledger, args.experiment_id, args.cv_mean, args.cv_std)
        print(json.dumps({"experiment_id": row["experiment_id"], "cv_mean": row["cv_mean"], "cv_delta": row["cv_delta"]}))
        return 0
    if args.command == "probe" and args.probe_cmd == "score":
        from mymlfw.campaign.ledger import record_public_score

        row = record_public_score(
            args.ledger,
            args.experiment_id,
            args.public_score,
            noise_band=args.noise_band,
            debiased_promote_ok=bool(args.debiased_ok),
        )
        print(
            json.dumps(
                {
                    "experiment_id": row["experiment_id"],
                    "verdict": row["verdict"],
                    "cv_lb_gap": row["cv_lb_gap"],
                    "suggested_verdict": row.get("suggested_verdict"),
                }
            )
        )
        return 0
    if args.command == "probe" and args.probe_cmd == "verdict":
        from mymlfw.campaign.ledger import set_verdict

        row = set_verdict(args.ledger, args.experiment_id, args.verdict, args.note)
        print(json.dumps({"experiment_id": row["experiment_id"], "verdict": row["verdict"]}))
        return 0
    if args.command == "probe" and args.probe_cmd == "sha":
        from mymlfw.campaign.ledger import set_artifact_sha, set_code_sha
        from mymlfw.kaggle_notebook import notebook_code_sha, prefer_csv_payload_sha

        # Prefer inner CSV SHA when Kaggle auto-extracts *.zip
        payload = prefer_csv_payload_sha(args.artifact)
        digest = payload["sha256"]
        if getattr(args, "code", False):
            # Match kaggle verify-notebook: hash code cells only for notebooks.
            artifact_path = str(args.artifact)
            if artifact_path.endswith(".ipynb"):
                digest = notebook_code_sha(args.artifact)
                payload = {
                    "path": artifact_path,
                    "sha256": digest,
                    "kind": "notebook_code",
                }
            row = set_code_sha(args.ledger, args.experiment_id, digest)
            print(
                json.dumps(
                    {
                        "experiment_id": row["experiment_id"],
                        "code_sha256": row.get("code_sha256"),
                        "verdict": row.get("verdict"),
                        "payload": payload,
                    }
                )
            )
        else:
            row = set_artifact_sha(args.ledger, args.experiment_id, digest)
            print(
                json.dumps(
                    {
                        "experiment_id": row["experiment_id"],
                        "artifact_sha256": row["artifact_sha256"],
                        "payload": payload,
                    }
                )
            )
        return 0
    if args.command == "multitask":
        from mymlfw.campaign.multitask import (
            assert_promote_gates,
            load_multitask,
            save_multitask,
            set_task_score,
            splice_task_group,
        )

        data = load_multitask(args.path)
        if args.multitask_cmd == "set-score":
            data = set_task_score(
                data,
                task_id=args.task,
                score=args.score,
                n=args.n,
                group=args.group,
            )
            save_multitask(args.path, data)
            print(json.dumps({"equal_mean": data.get("equal_mean"), "tasks": data.get("tasks")}))
            return 0
        if args.multitask_cmd == "splice":
            data = splice_task_group(
                data,
                task_id=args.task,
                group=args.group,
                score=args.score,
                n=args.n,
            )
            save_multitask(args.path, data)
            print(
                json.dumps(
                    {
                        "equal_mean": data.get("equal_mean"),
                        "tasks": data.get("tasks"),
                        "n_splices": len(data.get("splices") or []),
                    }
                )
            )
            return 0
        if args.multitask_cmd == "promote-check":
            report = assert_promote_gates(
                data,
                baseline_equal_mean=args.baseline,
                min_delta=args.min_delta,
                min_z=args.min_z,
                require_full_fold_n=args.require_n,
            )
            print(json.dumps(report))
            return 0
        raise MymlfwError(
            "MULTITASK_CMD",
            "Unknown multitask subcommand.",
            suggested_fix="Use set-score, splice, or promote-check.",
        )
    if args.command == "blend" and args.blend_cmd == "optimize":
        from pathlib import Path as _Path

        import numpy as np
        import pandas as pd

        from mymlfw.blend import load_npz, optimize_weights
        from mymlfw.blend.optimize import score_bundle
        from mymlfw.submit.manifest import write_manifest

        bundles = [load_npz(path) for path in args.oof]
        metric_name = args.scorer or args.metric
        labels_path = _Path(args.labels)
        pool = "log_linear"
        if metric_name == "png_parity":
            if labels_path.suffix.lower() not in {".npz", ".npy"}:
                raise MymlfwError(
                    "PNG_LABELS",
                    "png_parity optimize needs --labels as .npz/.npy pixel arrays "
                    "(not a CSV class column).",
                )
            raw = np.load(labels_path, allow_pickle=False)
            if hasattr(raw, "files"):
                key = "y" if "y" in raw.files else raw.files[0]
                y = np.asarray(raw[key])
            else:
                y = np.asarray(raw)
            pool = "linear"
        else:
            labels = pd.read_csv(args.labels)
            column = "label" if "label" in labels.columns else labels.columns[-1]
            y = labels[column].to_numpy()
        weights = optimize_weights(
            bundles,
            y,
            lambda truth, bundle: score_bundle(truth, bundle, metric_name),
            l2=args.l2,
            pool=pool,
        )
        write_manifest(args.manifest, weights, pool, artifact_sha256="")
        print(args.manifest)
        return 0
    if args.command == "blend" and args.blend_cmd == "reorder-classes":
        from mymlfw.blend.reorder import reorder_classes

        reorder_classes(args.target, args.source, args.out)
        print(args.out)
        return 0
    if args.command == "blend" and args.blend_cmd == "diversity":
        from mymlfw.blend import diversity_matrix, load_npz

        if len(args.oof) != len(args.cv):
            raise MymlfwError(
                "DIVERSITY_COUNT",
                "Pass one --cv value for each --oof file.",
                oof=len(args.oof),
                cv=len(args.cv),
            )
        report = diversity_matrix([load_npz(path) for path in args.oof], args.cv, strict=args.strict)
        warnings = report["warnings"]
        print(json.dumps({"warnings": warnings}))
        return 0
    if args.command == "diagnose-oof":
        from mymlfw.blend import diagnose_oof

        diagnose_oof(args.oof, args.train, args.out)
        print(args.out)
        return 0
    if args.command == "check-shift":
        from mymlfw.blend import check_shift

        numeric = [part.strip() for part in args.numeric.split(",") if part.strip()]
        result = check_shift(args.train, args.test, numeric)
        print(json.dumps(result))
        return 0
    if args.command == "simulate-test":
        from mymlfw.kernel import simulate_test

        def hook(n_sample, frame):
            return args.sample_seconds, 1.0

        report = simulate_test(args.train, args.rows, hook, args.out)
        print(json.dumps({"projected_seconds": report["projected_seconds"]}))
        return 0
    if args.command == "pack-deps":
        from mymlfw.kernel import pack_deps

        plan = pack_deps(args.requirements, args.out, dry_run=True if args.dry_run or True else False)
        if not args.dry_run:
            plan = pack_deps(args.requirements, args.out, dry_run=False)
        print(plan["cmd"])
        print(plan["snippet"])
        return 0
    if args.command == "preflight":
        from mymlfw.submit import preflight

        result = preflight(
            ledger=args.ledger,
            experiment_id=args.experiment_id,
            artifact=args.artifact,
            gate=args.gate,
            leak=args.leak,
            runtime=args.runtime,
            kernel=args.kernel,
            scale_report=args.scale_report,
            require_scale_report=args.require_scale_report,
            previous_hashes=args.previous_hashes,
        )
        print(json.dumps(result))
        return 0
    if args.command == "submit" and args.submit_cmd == "check":
        import pandas as pd

        from mymlfw.submit import check_id_label, check_ranked_topk

        if args.kind == "kaggle_png_csv_zip":
            from mymlfw.submit.png_zip import check_kaggle_png_csv_zip

            report = check_kaggle_png_csv_zip(
                args.file, n_ids=args.n_ids, png_col=args.png_col
            )
            print(json.dumps(report))
            return 0
        frame = pd.read_csv(args.file)
        if args.kind == "id_label":
            classes = [part.strip() for part in args.classes.split(",") if part.strip()]
            check_id_label(frame, args.label_col, classes)
        else:
            check_ranked_topk(frame, max_k=args.max_k)
        print(json.dumps({"ok": True, "rows": int(len(frame))}))
        return 0
    if args.command == "kernel" and args.kernel_cmd == "build":
        from mymlfw.kernel import build_notebook

        manifest = build_notebook(args.src, args.out, args.payload)
        print(json.dumps({"notebook_sha256": manifest["notebook_sha256"]}))
        return 0
    if args.command == "cloud":
        from mymlfw.saas.providers import cli as cloud_cli

        if args.cloud_cmd == "connect":
            print(
                cloud_cli.cloud_connect(
                    provider=args.provider,
                    api_key=args.api_key,
                    role_arn=args.role_arn,
                    region=args.region,
                )
            )
            return 0
        if args.cloud_cmd == "disconnect":
            print(cloud_cli.cloud_disconnect(provider=args.provider))
            return 0
        if args.cloud_cmd == "list":
            print(cloud_cli.cloud_list())
            return 0
        if args.cloud_cmd == "gpus":
            print(cloud_cli.cloud_gpus(provider=args.provider))
            return 0
        if args.cloud_cmd == "stop":
            print(cloud_cli.cloud_stop(runner_id=args.runner_id))
            return 0
        if args.cloud_cmd == "terminate":
            print(cloud_cli.cloud_terminate(runner_id=args.runner_id))
            return 0
        if args.cloud_cmd == "launch":
            if args.provider:
                if not args.gpu_type:
                    raise MymlfwError("USAGE", "Pass --gpu-type with --provider")
                print(
                    cloud_cli.cloud_launch(
                        provider=args.provider,
                        gpu_type=args.gpu_type,
                        quote_only=args.quote_only,
                        spot=args.spot,
                    )
                )
                return 0
            # Legacy contest render_launch path.
            missing = [
                name
                for name, val in (
                    ("--project", args.project),
                    ("--role", args.role),
                    ("--gpu", args.gpu),
                    ("--command", args.shell_command),
                    ("--idle-kill", args.idle_kill),
                    ("--max-runtime", args.max_runtime),
                    ("--ledger", args.ledger),
                    ("--experiment-id", args.experiment_id),
                    ("--baseline-id", args.baseline_id),
                    ("--variable", args.variable),
                    ("--band-low", args.band_low),
                    ("--band-high", args.band_high),
                    ("--out", args.out),
                )
                if val is None
            ]
            if missing:
                raise MymlfwError(
                    "USAGE",
                    "Legacy cloud launch requires ledger flags, or pass --provider/--gpu-type",
                    missing=missing,
                )
            from pathlib import Path

            from mymlfw.cloud import JobSpec, render_launch

            spec = JobSpec(
                project=args.project,
                role=args.role,
                gpu=args.gpu,
                command=args.shell_command,
                idle_kill_minutes=args.idle_kill,
                max_runtime_minutes=args.max_runtime,
                experiment_id=args.experiment_id,
                baseline_id=args.baseline_id,
                variable=args.variable,
                expected_band_low=args.band_low,
                expected_band_high=args.band_high,
                note=args.note,
            )
            script = render_launch(spec, args.ledger)
            destination = Path(args.out)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(script)
            destination.chmod(0o755)
            print(destination)
            return 0
        raise MymlfwError(
            "USAGE",
            "Use: mymlfw cloud connect|list|gpus|launch|stop|terminate|disconnect",
        )
    if args.command == "train" and args.train_cmd == "lora":
        report = {}
        if args.dry_run:
            missing = [
                name
                for name in ("train", "ledger", "experiment_id", "baseline_id", "variable", "band_low", "band_high")
                if getattr(args, name) in (None, "")
            ]
            if missing:
                raise MymlfwError("USAGE", "Pass the ledger and data flags with --dry-run.", missing=missing)
            from mymlfw.train.lora import lora_dry_run

            report = lora_dry_run(
                args.train,
                args.ledger,
                experiment_id=args.experiment_id,
                baseline_id=args.baseline_id,
                variable=args.variable,
                expected_band_low=args.band_low,
                expected_band_high=args.band_high,
                note=args.note,
                soft_targets=args.soft_targets,
                kl_alpha=args.kl_alpha,
                out_dir=args.out,
                config=args.config,
            )
        if args.smoke:
            try:
                from mymlfw.train.lora import smoke_backward

                report["smoke"] = smoke_backward()
            except ImportError as exc:
                raise MymlfwError(
                    "TRAIN_EXTRA",
                    "Install the train extra: pip install -e '.[train]'.",
                    note=str(exc),
                ) from exc
        if not args.dry_run and not args.smoke:
            raise MymlfwError(
                "DRY_RUN_REQUIRED",
                "Pass --dry-run or --smoke. Weight downloads are outside the test suite.",
            )
        print(json.dumps(report))
        return 0
    if args.command == "train" and args.train_cmd == "soup":
        from mymlfw.train.soup import soup_adapters

        path = soup_adapters(args.adapter, args.weight, args.out)
        print(path)
        return 0
    if args.command == "train" and args.train_cmd == "grpo":
        from pathlib import Path

        from mymlfw.train.grpo import score_groups

        rows = json.loads(Path(args.groups).read_text())
        print(json.dumps(score_groups(rows)))
        return 0
    if args.command == "new-contest":
        from mymlfw.scaffold import new_contest

        path = new_contest(args.name, args.dest)
        print(path)
        return 0
    if args.command == "recipes":
        from mymlfw.scaffold import list_recipes, show_recipe

        if args.show:
            text = show_recipe(args.show)
            print(text, end="" if text.endswith("\n") else "\n")
            return 0
        for card in list_recipes(args.match):
            print(f"{card['id']}: {card['summary']}")
        return 0
    if args.command == "playbook":
        from mymlfw.playbook import (
            build_seed_roadmap,
            modality_strategies,
            paradigm_shifts,
            playbook_catalog,
        )

        if args.playbook_cmd == "strategies":
            rows = modality_strategies(args.modality)
            if args.json:
                print(json.dumps({"modality": args.modality, "strategies": rows}))
            else:
                for row in rows:
                    print(f"[{row['tier']}] {row['id']}: {row['title']}")
                    print(f"  {row['detail']}")
            return 0
        if args.playbook_cmd == "shifts":
            rows = paradigm_shifts(modality=args.modality, kind=args.kind)
            if args.json:
                print(
                    json.dumps(
                        {
                            "modality": args.modality,
                            "kind": args.kind,
                            "paradigm_shifts": rows,
                        }
                    )
                )
            else:
                for row in rows:
                    print(f"{row['id']}: {row['title']}")
                    print(f"  {row['detail']}")
            return 0
        if args.playbook_cmd == "roadmap":
            items = build_seed_roadmap(
                modality=args.modality,
                kind=args.kind,
                baseline=args.baseline,
                validation=args.validation,
                shifts=args.shift,
            )
            if args.json:
                print(json.dumps({"strategies": items}))
            else:
                for item in items:
                    print(f"p{item['priority']}: {item['title']}")
                    for line in item["plan"].splitlines():
                        print(f"  {line}")
                    print()
            return 0
        if args.playbook_cmd == "catalog":
            print(
                json.dumps(
                    playbook_catalog(modality=args.modality, kind=args.kind),
                    indent=2,
                )
            )
            return 0
        raise MymlfwError(
            "PLAYBOOK_CMD",
            "Unknown playbook subcommand.",
            suggested_fix="Use strategies, shifts, roadmap, or catalog.",
        )
    if args.command == "archive-contest":
        from mymlfw.scaffold import archive_contest

        path = archive_contest(args.ledger, args.playbook, recipe=args.recipe)
        print(path)
        return 0
    if args.command == "remember":
        from mymlfw.scaffold import remember

        result = remember(args.tag, args.rule, args.evidence, notes=args.notes, db=args.db)
        if result["status"] == "duplicate":
            print("duplicate")
        else:
            print(result["path"])
        return 0
    if args.command == "episode":
        from mymlfw.rag.episodes import add_episode, recall_text

        if args.episode_command == "add":
            result = add_episode(
                args.contest,
                args.task,
                args.actions,
                args.outcome,
                args.lesson,
                evidence=args.evidence,
                tags=args.tag,
                supersedes=args.supersedes,
                db=args.db,
            )
            print("duplicate" if result["status"] == "duplicate" else result["id"])
            return 0
        print(recall_text(args.task, db=args.db, data_dir=args.data_dir))
        return 0
    if args.command == "ingest":
        from mymlfw.rag.ingest import ingest

        print(json.dumps(ingest(args.path, mode=args.mode, tags=args.tag, db=args.db, sync=args.sync)))
        return 0
    if args.command == "search":
        from mymlfw.rag.ingest import search

        query = args.query or args.text
        if not query:
            raise MymlfwError("USAGE", "Pass a search query.")
        print(json.dumps(search(query, chunk_type=args.chunk_type, db=args.db)))
        return 0
    if args.command == "advise":
        from mymlfw.rag.advise import advise, clean

        if args.clean:
            if not args.id:
                raise MymlfwError("ADVICE_ID", "Pass --id with the short id from the advise branch.")
            print(json.dumps(clean(args.dir, args.id)))
            return 0
        print(json.dumps(advise(args.dir, db=args.db, task=args.task)))
        return 0
    if args.command == "analyze":
        from mymlfw.rag.analyze import analyze

        print(json.dumps(analyze(args.dir, db=args.db, task=args.task, out=args.out)))
        return 0
    if args.command == "promote-plugin":
        from mymlfw.scaffold import promote_plugin

        path = promote_plugin(args.plugin, args.category, dest=args.dest, tests_dest=args.tests_dest)
        print(path)
        return 0
    if args.command == "sync-docs":
        from mymlfw.scaffold import sync_llms_index

        path = sync_llms_index()
        print(path)
        return 0
    if args.command == "project" and args.project_cmd == "dashboard":
        import os
        import urllib.error
        import urllib.request

        base = (
            args.api
            or os.environ.get("MYMLFW_API")
            or "http://127.0.0.1:8000"
        ).rstrip("/")
        token = args.token or os.environ.get("MYMLFW_TOKEN") or ""
        url = f"{base}/v1/projects/{args.project}/dashboard"
        req = urllib.request.Request(url, method="GET")
        req.add_header("X-Mymlfw-Client-Version", __version__)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                print(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise MymlfwError(
                "DASHBOARD_HTTP",
                "Pass --token / MYMLFW_TOKEN and a valid --project.",
                status=exc.code,
                note=body,
            ) from exc
        except urllib.error.URLError as exc:
            raise MymlfwError(
                "DASHBOARD_UNREACHABLE",
                "Start the API (make dev) or pass --api.",
                note=str(exc.reason),
            ) from exc
        return 0
    if args.command == "runner":
        from mymlfw.runner.cli import print_json, runner_start, runner_status

        if args.runner_cmd == "status":
            print_json(runner_status())
            return 0
        if args.runner_cmd == "start":
            print_json(runner_start(once=args.once, poll_seconds=args.poll_seconds))
            return 0
        raise MymlfwError("USAGE", "Use: mymlfw runner start|status")
    if args.command == "ensemble":
        import os

        import numpy as np

        from mymlfw.saas.ensemble import (
            EnsembleError,
            OofCandidate,
            optimize_ensemble,
            plan_ensemble,
            promote_blend_to_experiment,
            render_ensemble_ascii_board,
        )

        if args.oof:
            cands: list[OofCandidate] = []
            y = None
            folds = None
            for path in args.oof:
                data = np.load(path, allow_pickle=False)
                pred = data["predictions"]
                name = str(data["name"]) if "name" in data.files else path
                oof_id = str(data["oof_id"]) if "oof_id" in data.files else None
                split_hash = (
                    str(data["split_hash"]) if "split_hash" in data.files else None
                )
                cands.append(
                    OofCandidate(
                        name=name,
                        predictions=pred,
                        oof_id=oof_id,
                        split_hash=split_hash,
                    )
                )
                if y is None and "labels" in data.files:
                    y = data["labels"]
                if folds is None and "folds" in data.files:
                    folds = data["folds"]
            if y is None or folds is None:
                raise MymlfwError(
                    "ENSEMBLE_OOF",
                    "Each --oof stack needs labels and folds in at least one .npz.",
                )
            try:
                result = optimize_ensemble(
                    cands,
                    y=y,
                    folds=folds,
                    mode=args.mode,
                    metric=args.metric,
                    polish=not args.no_polish,
                )
            except EnsembleError as exc:
                raise MymlfwError(exc.code.upper(), exc.message, **exc.extra) from exc
            payload = result.to_dict()
            print(render_ensemble_ascii_board(result), file=sys.stderr)
            if args.promote:
                parent_ids = [
                    cid or f"oof_local_{i}" for i, cid in enumerate(result.candidate_oof_ids)
                ]
                promo = promote_blend_to_experiment(
                    parent_oof_ids=parent_ids,
                    weights=result.weights.tolist(),
                    mode=result.mode,
                    project_id=args.project,
                    nested_cv_score=result.nested_cv_score,
                    fold_scores=result.fold_scores,
                )
                payload["promote"] = promo
            print(json.dumps(payload))
            return 0

        # Thin API wrapper when no local --oof files
        import urllib.error
        import urllib.request

        base = (
            args.api
            or os.environ.get("MYMLFW_API")
            or "http://127.0.0.1:8000"
        ).rstrip("/")
        token = args.token or os.environ.get("MYMLFW_TOKEN") or ""
        plan = plan_ensemble([], mode=args.mode)
        # Without oof ids, just print plan shape via API with empty body oof_ids
        body = json.dumps({"mode": args.mode, "oof_ids": []}).encode("utf-8")
        url = f"{base}/v1/projects/{args.project}/ensemble"
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("X-Mymlfw-Client-Version", __version__)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            print(raw)
            _ = plan
        except urllib.error.HTTPError as exc:
            note = exc.read().decode("utf-8", errors="replace")
            raise MymlfwError(
                "ENSEMBLE_HTTP",
                "Pass --token / MYMLFW_TOKEN, --oof files, or a reachable --api.",
                status=exc.code,
                note=note,
            ) from exc
        except urllib.error.URLError as exc:
            raise MymlfwError(
                "ENSEMBLE_UNREACHABLE",
                "Start the API (make dev), pass --api, or provide --oof .npz files.",
                note=str(exc.reason),
            ) from exc
        return 0
    if args.command == "autopilot":
        import os
        import urllib.error
        import urllib.request

        from mymlfw.saas.autopilot import (
            AutopilotError,
            digest_autopilot,
            get_autopilot_status,
            pause_autopilot,
            resume_autopilot,
            start_autopilot,
            usd_to_micros,
        )

        cmd = args.autopilot_cmd
        if cmd is None:
            raise MymlfwError(
                "USAGE",
                "Use: mymlfw autopilot start|status|pause|resume|digest",
            )

        def _local_night_shift() -> bool:
            raw = os.environ.get("MYMLFW_NIGHT_SHIFT", "0").strip().lower()
            return raw in {"1", "true", "yes", "on"}

        def _local_dispatch() -> int:
            try:
                if cmd == "start":
                    out = start_autopilot(
                        workspace_id=args.workspace,
                        project_id=args.project,
                        mode=args.mode,
                        hours=args.hours,
                        max_probes=args.max_probes,
                        max_gpu_hours=args.max_gpu_hours,
                        max_llm_cost_micros=usd_to_micros(args.max_llm_usd),
                        night_shift_enabled=_local_night_shift(),
                    )
                elif cmd == "status":
                    out = get_autopilot_status(
                        project_id=args.project,
                        session_id=args.session,
                        workspace_id=getattr(args, "workspace", None) or "org_local",
                    )
                elif cmd == "pause":
                    out = pause_autopilot(
                        project_id=args.project,
                        session_id=args.session,
                        workspace_id=getattr(args, "workspace", None) or "org_local",
                    )
                elif cmd == "resume":
                    out = resume_autopilot(
                        project_id=args.project,
                        session_id=args.session,
                        night_shift_enabled=_local_night_shift(),
                        workspace_id=getattr(args, "workspace", None) or "org_local",
                    )
                elif cmd == "digest":
                    out = digest_autopilot(
                        project_id=args.project,
                        session_id=args.session,
                        workspace_id=getattr(args, "workspace", None) or "org_local",
                    )
                    board = out.get("ascii_board")
                    if board:
                        print(board, file=sys.stderr)
                else:
                    raise MymlfwError("USAGE", f"Unknown autopilot subcommand {cmd}")
            except AutopilotError as exc:
                raise MymlfwError(exc.code.upper(), exc.message, **exc.extra) from exc
            print(json.dumps(out, default=str))
            return 0

        use_local = bool(getattr(args, "local", False))
        if use_local:
            return _local_dispatch()

        base = (
            args.api
            or os.environ.get("MYMLFW_API")
            or "http://127.0.0.1:8000"
        ).rstrip("/")
        token = args.token or os.environ.get("MYMLFW_TOKEN") or ""
        path_map = {
            "start": ("POST", f"/v1/projects/{args.project}/autopilot/start"),
            "status": ("GET", f"/v1/projects/{args.project}/autopilot/status"),
            "pause": ("POST", f"/v1/projects/{args.project}/autopilot/pause"),
            "resume": ("POST", f"/v1/projects/{args.project}/autopilot/resume"),
            "digest": ("GET", f"/v1/projects/{args.project}/autopilot/digest"),
        }
        method, path = path_map[cmd]
        if getattr(args, "session", None):
            sep = "&" if "?" in path else "?"
            path = f"{path}{sep}session_id={args.session}"
        body = None
        if cmd == "start":
            body = json.dumps(
                {
                    "mode": args.mode,
                    "hours": args.hours,
                    "max_probes": args.max_probes,
                    "max_gpu_hours": args.max_gpu_hours,
                    "max_llm_usd": args.max_llm_usd,
                }
            ).encode("utf-8")
        url = f"{base}{path}"
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("X-Mymlfw-Client-Version", __version__)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            if cmd == "digest":
                try:
                    payload = json.loads(raw)
                    board = payload.get("ascii_board")
                    if board:
                        print(board, file=sys.stderr)
                except json.JSONDecodeError:
                    pass
            print(raw)
            return 0
        except urllib.error.HTTPError as exc:
            note = exc.read().decode("utf-8", errors="replace")
            raise MymlfwError(
                "AUTOPILOT_HTTP",
                "Pass --token / MYMLFW_TOKEN, --local, or a reachable --api.",
                status=exc.code,
                note=note,
            ) from exc
        except urllib.error.URLError as exc:
            raise MymlfwError(
                "AUTOPILOT_UNREACHABLE",
                "Start the API (make dev), pass --api, or use --local.",
                note=str(exc.reason),
            ) from exc
    raise MymlfwError("UNKNOWN_COMMAND", "Run python -m mymlfw version.")


def main(argv=None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
        return _dispatch(args)
    except MymlfwError as exc:
        payload = exc.to_dict()
        if getattr(locals().get("args", None), "debug", False) or (argv and "--debug" in argv) or "--debug" in sys.argv:
            payload["traceback"] = traceback.format_exc()
        print(json.dumps(payload), file=sys.stderr)
        return 1
    except argparse.ArgumentError as exc:
        payload = {
            "error_code": "USAGE",
            "suggested_fix": "Run python -m mymlfw version.",
            "note": str(exc),
        }
        if "--debug" in sys.argv or (argv and "--debug" in argv):
            payload["traceback"] = traceback.format_exc()
        print(json.dumps(payload), file=sys.stderr)
        return 1
    except Exception as exc:
        payload = {
            "error_code": "UNHANDLED",
            "suggested_fix": "Re-run with --debug.",
            "note": str(exc),
        }
        if "--debug" in sys.argv or (argv and "--debug" in argv):
            payload["traceback"] = traceback.format_exc()
        print(json.dumps(payload), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
