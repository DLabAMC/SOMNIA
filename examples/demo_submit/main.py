"""Minimal CPU demo: sleep-stage hypnogram (sleep_stage_5).

Package as a zip with this file at the archive root together with requirements.txt:

  cd examples/demo_submit
  zip -j ../../submission.zip main.py requirements.txt

Uses SHHS-compatible derived channels. Returns an epoch-wise 5-class hypnogram
(0=W, 1=N1, 2=N2, 3=N3, 4=REM) — demo only, not a real sleep model.
"""
from __future__ import annotations

import json
import sys

import numpy as np

# Assumed sampling rate of demo stub EDFs from scripts/generate_demo_edfs.py
_DEMO_FS_HZ = 100
_EPOCH_SEC = 30


def main(eeg_c3_m2, eeg_c4_m1):
    """Predict a short 5-stage hypnogram from EEG length (placeholder model)."""
    sig = np.asarray(eeg_c3_m2).ravel()
    _ = np.asarray(eeg_c4_m1).ravel()

    epoch_samples = _DEMO_FS_HZ * _EPOCH_SEC
    n_epochs = max(1, int(len(sig) // epoch_samples))
    # Simple cycling pattern for smoke tests (W / N1 / N2 / N3 / REM)
    pattern = [0, 1, 2, 2, 3, 2, 4, 2]
    sleep_stage_5 = [pattern[i % len(pattern)] for i in range(n_epochs)]
    # Must be a bare list return (not a 1-tuple) so __main__ iterates epochs, not one nested list.
    return sleep_stage_5


if __name__ == "__main__":
    file_path = sys.argv[1]
    data = np.load(file_path, allow_pickle=True)
    if isinstance(data, np.ndarray) and data.dtype != object:
        result = main(data)
    else:
        result = main(*data)

    result = [
        "INVALID"
        if value is None
        or (isinstance(value, (float, int)) and (np.isnan(value) or np.isinf(value)))
        else value
        for value in result
    ]

    print(f"RESULT_START{json.dumps(result)}RESULT_END")
