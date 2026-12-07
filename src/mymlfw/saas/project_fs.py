"""Server-authoritative per-project filesystem roots for MCP host IO."""

from __future__ import annotations

import json
import os
from pathlib import Path

from mymlfw.errors import MymlfwError


def project_fs_root(project_id: str) -> Path:
    """Resolve the trusted root for a project on the MCP/API host.

    Order:
    1. ``MYMLFW_PROJECT_FS_ROOTS`` JSON map ``{project_id: "/abs/path"}``
    2. ``MYMLFW_VAULT_ROOT`` / ``MYMLFW_PROJECT_FS_ROOT`` + ``/{project_id}``

    Callers must not treat a client-supplied ``contest_dir`` as the trust root.
    """
    pid = str(project_id or "").strip()
    if not pid or any(ch in pid for ch in ("/", "\\", "\0", "..")):
        raise MymlfwError(
            "PROJECT_FS",
            "project_id must be a safe id without path separators.",
            project_id=project_id,
        )
    raw_map = os.environ.get("MYMLFW_PROJECT_FS_ROOTS", "").strip()
    if raw_map:
        try:
            mapping = json.loads(raw_map)
        except json.JSONDecodeError as exc:
            raise MymlfwError(
                "PROJECT_FS",
                "MYMLFW_PROJECT_FS_ROOTS must be a JSON object of project_id→path.",
            ) from exc
        if isinstance(mapping, dict) and pid in mapping:
            return Path(str(mapping[pid])).expanduser().resolve()
    base = (
        os.environ.get("MYMLFW_VAULT_ROOT", "").strip()
        or os.environ.get("MYMLFW_PROJECT_FS_ROOT", "").strip()
    )
    if not base:
        raise MymlfwError(
            "PROJECT_FS",
            "Set MYMLFW_PROJECT_FS_ROOTS or MYMLFW_VAULT_ROOT for project file access.",
            project_id=pid,
        )
    return (Path(base).expanduser().resolve() / pid)


def confine_under_root(path: str | Path, root: Path) -> Path:
    """Resolve ``path`` and refuse anything outside ``root`` (symlink-safe)."""
    root_r = Path(root).expanduser().resolve()
    cand = Path(path).expanduser()
    if not cand.is_absolute():
        cand = root_r / cand
    resolved = cand.resolve()
    try:
        resolved.relative_to(root_r)
    except ValueError as exc:
        raise MymlfwError(
            "PROJECT_FS",
            "Refuse path outside project filesystem root.",
            path=str(path),
            root=str(root_r),
        ) from exc
    return resolved


def resolve_project_workdir(project_id: str, contest_dir: str | None = None) -> Path:
    """Trusted workdir: server root, optionally a subdirectory named by contest_dir.

    If ``contest_dir`` is absolute, it must resolve under the server root.
    Relative values are joined under the server root.
    """
    root = project_fs_root(project_id)
    if not contest_dir:
        return root
    return confine_under_root(contest_dir, root)
