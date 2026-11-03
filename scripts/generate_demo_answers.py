#!/usr/bin/env python3
"""Replace data/mongo-init/*_results.json with synthetic demo rows.

These are not NSRR/clinical values. Paths match scripts/generate_demo_edfs.py
(30 s stubs → 1 epoch hypnograms).
"""
from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "data" / "mongo-init"

COHORTS = [
    "abc",
    "apples",
    "cfs",
    "mesa",
    "mros",
    "shhs",
    "sof",
    "wsc",
]

N_PER_COHORT = 10
OSA = ["normal", "mild", "moderate", "severe", "mild", "normal", "moderate", "mild", "normal", "severe"]
SEX = ["Female", "Male"] * 5


def hypnogram(stage: int) -> str:
    # One 30 s epoch — matches default demo EDF duration.
    return json.dumps([int(stage)])


def make_row(db: str, i: int) -> dict:
    idx = i + 1
    age = 25 + (i * 3) % 40  # always adult (>18)
    weight = 55.0 + i * 2.5
    height = 160.0 + (i % 5) * 3.0
    bmi = round(weight / ((height / 100.0) ** 2), 2)
    ahi = round(1.5 + i * 2.3, 2)
    stage5 = i % 5
    stage3 = 0 if stage5 == 0 else (1 if stage5 in (1, 2) else 2)
    return {
        "db_name": db,
        "subject_id": f"DEMO{idx:04d}",
        "visit_num": 1,
        "race": "other",
        "age": float(age),
        "sex": SEX[i],
        "weight": weight,
        "height": height,
        "bmi": bmi,
        "osa_severity": OSA[i],
        "edf_path": f"{db}/demo-{db}-{idx:03d}.edf",
        "parameter_value": {
            "trt": 30.0,
            "tst": 30.0,
            "waso": 0.0,
            "sleep_efficiency": 100.0,
            "sleep_latency": 0.0,
            "sleep_r_latency_from_sleep_onset": 0.0,
            "s1": 0.0,
            "s2": 30.0 if stage5 == 2 else 0.0,
            "s3": 30.0 if stage5 == 3 else 0.0,
            "r": 30.0 if stage5 == 4 else 0.0,
            "s1_tst": 0.0,
            "s2_tst": 100.0 if stage5 == 2 else 0.0,
            "s3_tst": 100.0 if stage5 == 3 else 0.0,
            "sr_tst": 100.0 if stage5 == 4 else 0.0,
            "ahi": ahi,
            "oa_idx": round(ahi * 0.6, 2),
            "ca_idx": round(ahi * 0.1, 2),
            "oahi_idx": ahi,
            "cahi_idx": round(ahi * 0.9, 2),
            "total_hypopnea_idx": round(ahi * 0.3, 2),
            "avg_hr_tst": 60.0 + i,
            "sleep_stage_5": hypnogram(stage5),
            "sleep_stage_3": hypnogram(stage3),
        },
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for db in COHORTS:
        rows = [make_row(db, i) for i in range(N_PER_COHORT)]
        path = OUT_DIR / f"{db}_results.json"
        path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path} ({len(rows)} dummy rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
