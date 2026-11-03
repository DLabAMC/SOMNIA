#!/usr/bin/env python3
"""Create tiny placeholder EDFs for every edf_path in data/mongo-init/*_results.json.

These stubs are for pipeline smoke tests only (not clinically meaningful).
For real evaluation, place NSRR/OpenDB files in the same layout — see docs/OPENDB_DATA.md.

Usage (from repo root, with pyedflib installed):
  python scripts/generate_demo_edfs.py
  # or: docker compose -f docker-compose.oss.yml run --rm fastapi \\
  #        python /app/../scripts/...  (prefer host/venv with pyedflib)

Default output root: ./data/edf/data/edf_transform_v4
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    import numpy as np
    import pyedflib
except ImportError as exc:
    print("Need numpy and pyedflib:", exc, file=sys.stderr)
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED_DIR = REPO_ROOT / "data" / "mongo-init"
DEFAULT_OUT = REPO_ROOT / "data" / "edf" / "data" / "edf_transform_v4"

# Channels commonly requested by sleep algorithms / run_test validation
CHANNEL_LABELS = [
    "eeg_c3",
    "eeg_c4",
    "eeg_m1",
    "eeg_m2",
    "eeg_o1",
    "eeg_o2",
    "eeg_f3",
    "eeg_f4",
    "eog_l",
    "eog_r",
    "emg",
    "ecg",
]


def collect_edf_paths(seed_dir: Path) -> list[str]:
    paths: set[str] = set()
    for path in sorted(seed_dir.glob("*_results.json")):
        with path.open(encoding="utf-8") as fh:
            rows = json.load(fh)
        if not isinstance(rows, list):
            continue
        for row in rows:
            edf = row.get("edf_path")
            if isinstance(edf, str) and edf.endswith(".edf"):
                paths.add(edf.replace("\\", "/").lstrip("/"))
    return sorted(paths)


def write_tiny_edf(dest: Path, duration_sec: float = 30.0, fs: int = 100) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    n_samples = int(duration_sec * fs)
    n_channels = len(CHANNEL_LABELS)
    signal_headers = []
    for label in CHANNEL_LABELS:
        signal_headers.append(
            {
                "label": label,
                "dimension": "uV",
                "sample_frequency": fs,
                "physical_min": -500.0,
                "physical_max": 500.0,
                "digital_min": -32768,
                "digital_max": 32767,
                "transducer": "",
                "prefilter": "",
            }
        )
    t = np.arange(n_samples, dtype=np.float64) / fs
    signals = []
    for i in range(n_channels):
        signals.append((10.0 * np.sin(2 * np.pi * (0.5 + 0.1 * i) * t)).astype(np.float64))

    if dest.exists():
        dest.unlink()
    with pyedflib.EdfWriter(str(dest), n_channels, file_type=pyedflib.FILETYPE_EDFPLUS) as writer:
        writer.setSignalHeaders(signal_headers)
        writer.writeSamples(signals)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-dir", type=Path, default=DEFAULT_SEED_DIR)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--force", action="store_true", help="Overwrite existing files")
    args = parser.parse_args()

    edf_paths = collect_edf_paths(args.seed_dir)
    if not edf_paths:
        print(f"No edf_path entries found under {args.seed_dir}", file=sys.stderr)
        return 1

    created = 0
    skipped = 0
    for rel in edf_paths:
        dest = args.out_dir / rel
        if dest.exists() and not args.force:
            skipped += 1
            continue
        write_tiny_edf(dest)
        created += 1
        print(f"wrote {dest}")

    print(f"Done: created={created} skipped={skipped} total_paths={len(edf_paths)}")
    print(f"EDF root: {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
