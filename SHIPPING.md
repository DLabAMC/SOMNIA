# Shipping / Git notes

## Quick start (public network)

```bash
cp .env.example .env   # set SECRET_KEY, Redis, Mongo passwords
docker compose -f docker-compose.oss.yml up --build
```

- UI: http://localhost:3000  API: http://localhost:8000
- Demo login: `Fakeuser1` / `Demo1234!`
- **EDFs are not in this package.** For smoke evaluation only:
  `pip install numpy pyedflib && python scripts/generate_demo_edfs.py`
  (writes synthetic sine-wave stubs; not clinical/NSRR data)
- Example submission: `examples/demo_submit/` (see README).

## Do not commit

- `.env` (use `.env.example` only)
- Generated files under `data/edf/data/edf_transform_v4/*.edf`
- `data/edf/user_submit/`, Redis/Mongo volumes
- `node_modules/`, wheel trees, GPU lab packages

## Air-gapped

Not this package path. Use lab compose + offline wheels (`docs/BUILD.md`).
