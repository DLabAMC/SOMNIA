# Demo submission package

Minimal CPU algorithm used to smoke-test the public evaluation pipeline.

## Pack

```bash
cd examples/demo_submit
zip -j ../../submission.zip main.py requirements.txt
```

## Notes

- `main(eeg_c3_m2, eeg_c4_m1)` / `return sleep_stage_5` (epoch list 0–4) match SHHS seed mappings.
- Keep the required `__main__` block in `main.py` (validation compares a normalized copy of that snippet).
- Prefer **manual sample size = 2** with the trimmed Mongo seed.

See the root [README](../../README.md#submission-evaluation-cpu--public) for the full UI/API flow.
