"""Worker /tmp hygiene: stale job venvs and numpy temps."""

from __future__ import annotations

import logging
import os
import re
import shutil
import time

logger = logging.getLogger(__name__)

_TMP = "/tmp"
_VENV_PREFIX = "venv_"
_NPY_MAX_AGE_HOURS = int(os.environ.get("WORKER_TMP_NPY_MAX_AGE_HOURS", "24"))
_VENV_MAX_AGE_HOURS = int(os.environ.get("WORKER_TMP_VENV_MAX_AGE_HOURS", "1"))
_OTHER_MAX_AGE_HOURS = int(os.environ.get("WORKER_TMP_OTHER_MAX_AGE_HOURS", "72"))


def _safe_unlink(path: str) -> bool:
    try:
        os.unlink(path)
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Failed to remove %s: %s", path, exc)
        return False


def _safe_rmtree(path: str) -> bool:
    try:
        shutil.rmtree(path, ignore_errors=False)
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Failed to remove %s: %s", path, exc)
        return False


def cleanup_stale_worker_tmp(
    *,
    npy_max_age_hours: int | None = None,
    venv_max_age_hours: int | None = None,
    other_max_age_hours: int | None = None,
) -> dict[str, int]:
    """Remove old /tmp artifacts from submission jobs (npy, venv, cohort/test venv)."""
    if not os.path.isdir(_TMP):
        return {"npy": 0, "venv": 0, "other": 0}

    npy_cutoff = time.time() - (npy_max_age_hours or _NPY_MAX_AGE_HOURS) * 3600
    venv_cutoff = time.time() - (venv_max_age_hours or _VENV_MAX_AGE_HOURS) * 3600
    other_cutoff = time.time() - (other_max_age_hours or _OTHER_MAX_AGE_HOURS) * 3600
    counts = {"npy": 0, "venv": 0, "other": 0}

    try:
        names = os.listdir(_TMP)
    except OSError as exc:
        logger.warning("Cannot list %s: %s", _TMP, exc)
        return counts

    for name in names:
        path = os.path.join(_TMP, name)
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue

        if name.startswith("tmp") and name.endswith(".npy") and os.path.isfile(path):
            if mtime < npy_cutoff:
                if _safe_unlink(path):
                    counts["npy"] += 1
            continue

        if name.startswith(_VENV_PREFIX) and os.path.isdir(path):
            if mtime < venv_cutoff:
                if _safe_rmtree(path):
                    counts["venv"] += 1
            continue

        if name in ("cohort_venv", "test_venv") and os.path.isdir(path):
            if mtime < other_cutoff:
                if _safe_rmtree(path):
                    counts["other"] += 1

    if any(counts.values()):
        logger.info("Stale /tmp cleanup: %s", counts)
    return counts


def remove_job_venv(submit_id: str, submit_num) -> None:
    """Drop venv for a specific job if it still exists."""
    path = os.path.join(_TMP, f"{_VENV_PREFIX}{submit_id}_{submit_num}")
    if os.path.isdir(path):
        _safe_rmtree(path)


def remove_paths_matching(prefix: str, suffix: str = "") -> int:
    """Utility for tests; not used in production hot path."""
    removed = 0
    pattern = re.compile(rf"^{re.escape(prefix)}.*{re.escape(suffix)}$")
    for name in os.listdir(_TMP):
        if pattern.match(name):
            path = os.path.join(_TMP, name)
            if os.path.isfile(path) and _safe_unlink(path):
                removed += 1
            elif os.path.isdir(path) and _safe_rmtree(path):
                removed += 1
    return removed
