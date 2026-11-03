#!/usr/bin/env python3
"""RQ-SYS-02: concurrent platform submits from two users (VV manual test)."""
from __future__ import annotations

import json
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import httpx
import jwt

BASE_URL = "http://localhost:8000"
SECRET = "test"
BUNDLE = Path("/paper_analysis/outputs/bundles/SimpleCNN")
TARGET_N = 32  # smaller N for concurrent VV; isolation is the focus


def _token(user_id: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=2)
    return jwt.encode({"user_id": user_id, "exp": exp}, SECRET, algorithm="HS256")


def _zip_bytes() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in ("main.py", "requirements.txt", "best_model.pth", "platform_preprocess.py"):
            p = BUNDLE / name
            if not p.is_file() and name == "platform_preprocess.py":
                p = BUNDLE.parent / name
            if p.is_file():
                zf.write(p, name)
    return buf.getvalue()


def _submit_as(user_id: str, zip_bytes: bytes) -> dict:
    headers = {"Authorization": f"Bearer {_token(user_id)}"}
    zip_name = "simplecnn_bundle.zip"
    with httpx.Client(timeout=180.0) as client:
        vr = client.post(
            f"{BASE_URL}/submit/validation",
            headers=headers,
            files={"archive": (zip_name, zip_bytes, "application/zip")},
        )
        vr.raise_for_status()
        data = (vr.json().get("data") or {})
        form = {
            "submit_title": f"vv_concurrent_{user_id}",
            "submit_description": f"RQ-SYS-02 concurrent VV user={user_id} N={TARGET_N}",
            "input_var_list": json.dumps(data.get("input_var_list") or ["eeg_c4_m1", "eog_loc"]),
            "output_var_list": json.dumps(data.get("output_var_list") or ["sleep_stage_5"]),
            "selected_subgroups": json.dumps(["bmi", "severity", "race"]),
            "target_sample_size": str(TARGET_N),
            "sampling_mode": "manual",
            "age_cohort": "adult",
            "primary_parameter": "",
            "alpha": "",
            "power": "",
            "sigma": "",
            "delta": "",
            "used_preset": "false",
            "preset_key": "",
        }
        sr = client.post(
            f"{BASE_URL}/submit",
            headers=headers,
            data=form,
            files=[("uploadedFiles", (zip_name, zip_bytes, "application/zip"))],
        )
        if sr.status_code not in (200, 201):
            return {"user_id": user_id, "error": sr.text[:500], "status_code": sr.status_code}
        body = sr.json()
        submit_num = (body.get("data") or {}).get("submit_num") or body.get("submit_num")
        return {"user_id": user_id, "submit_num": submit_num, "status_code": sr.status_code}


def _list_submit_nums(user_id: str) -> set[str]:
    headers = {"Authorization": f"Bearer {_token(user_id)}"}
    with httpx.Client(timeout=60.0) as client:
        r = client.get(
            f"{BASE_URL}/submit/list",
            headers=headers,
            params={"sort": "desc", "page": 1, "filter": "012"},
        )
        r.raise_for_status()
        items = (r.json().get("data") or {}).get("content") or []
        return {x.get("submit_num") for x in items if x.get("submit_num")}


def main() -> int:
    if not (BUNDLE / "main.py").is_file():
        print(f"Bundle missing: {BUNDLE}", file=sys.stderr)
        return 1
    zip_bytes = _zip_bytes()
    users = ("Fakeuser1", "Fakebus1")
    t0 = time.time()
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(_submit_as, u, zip_bytes): u for u in users}
        for fut in as_completed(futs):
            results.append(fut.result())
    elapsed = time.time() - t0
    submit_nums = [r.get("submit_num") for r in results if r.get("submit_num")]
    print("Submit results:")
    print(json.dumps(results, indent=2))
    if len(submit_nums) != 2 or len(set(submit_nums)) != 2:
        print("FAIL: expected 2 unique submit_nums", file=sys.stderr)
        return 1
    if any(r.get("error") for r in results):
        print("FAIL: submit error", file=sys.stderr)
        return 1
    lists = {u: _list_submit_nums(u) for u in users}
    print("List isolation check:")
    print(json.dumps({u: sorted(s) for u, s in lists.items()}, indent=2))
    cross = False
    for u in users:
        other = "Fakebus1" if u == "Fakeuser1" else "Fakeuser1"
        other_num = next(r["submit_num"] for r in results if r["user_id"] == other)
        if other_num in lists[u]:
            print(f"FAIL: {u} can see {other}'s submit {other_num}", file=sys.stderr)
            cross = True
    if cross:
        return 1
    print(f"PASS RQ-SYS-02: unique ids {submit_nums}, no cross-user leakage ({elapsed:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
