# Demo EDF stubs (not shipped)

This directory is intentionally empty in the public package.

Generate tiny **synthetic** placeholder EDFs (sine waves only; not clinical / NSRR data):

```bash
# from repo root, with numpy + pyedflib
pip install numpy pyedflib
python scripts/generate_demo_edfs.py
```

For real evaluation data, see `docs/OPENDB_DATA.md`.
