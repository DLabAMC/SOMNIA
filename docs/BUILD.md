# Build notes (lab vs public)

## Public / online (recommended for GitHub clone)

Portable demo: Docker + internet. CPU PyTorch is installed from the PyTorch CPU index (see `fastapi/requirements.oss.txt`). No local wheels and no NVIDIA runtime.

```bash
cp .env.example .env   # fill SECRET_KEY, REDIS_PASSWORD, Mongo passwords
mkdir -p data/edf/data/edf_transform_v4
pip install pyedflib numpy && python scripts/generate_demo_edfs.py   # optional, for submit smoke
docker compose -f docker-compose.oss.yml up --build
# Older installs: docker-compose -f docker-compose.oss.yml up --build
```

- Image build file: `fastapi.dockerfile.oss` (creates `/shared` dirs; copies `shared/run_test.py`)
- Compose also bind-mounts `./shared/run_test.py` → `/shared/run_test.py`
- Deps: `fastapi/requirements.oss.txt` (PyPI + CPU torch)
- Mongo seed: `data/mongo-init/*_results.json` are **10-record samples per cohort**
- ASAN/AMC clinical data is not included

### Scope

| Works on OSS | Needs extra setup |
|--------------|-------------------|
| API health, login, lists, signup UI | Demo EDFs (`scripts/generate_demo_edfs.py`) or real NSRR files |
| CPU submission evaluation | User algorithm must be CPU-safe |
| Demo accounts | — |

If `docker compose -f docker-compose.oss.yml build` fails with `SSL: CERTIFICATE_VERIFY_FAILED` against PyPI, fix host CA/proxy trust or build elsewhere. Air-gapped: use the lab path below.

## Lab / air-gapped / GPU

```bash
# Place offline wheels first (not in git):
#   fastapi/app/api/v2/submit/tasks/packages/
#   fastapi/app/api/v2/submit/tasks/cuda118_packages/
#
# Mount a data root that contains EDFs + (usually) run_test.py:
#   EXTERNAL_MOUNT_PATH=/path/to/shared_root
#   # expects: $EXTERNAL_MOUNT_PATH/data/edf_transform_v4/<cohort>/*.edf
#
# GPU env examples in .env:
#   DOCKER_RUNTIME=nvidia
#   NVIDIA_VISIBLE_DEVICES=0
#   CUDA_HOST_PATH=/usr/local/cuda-11.8

docker compose -f docker-compose.yml up --build
```

- Image build file: `fastapi.dockerfile` (COPY local `.whl`, `--no-index`)
- Do **not** commit wheel trees
- `**/packages/` and `**/cuda118_packages/` are in `.gitignore` and `.dockerignore`
- Lab compose uses `runtime: ${DOCKER_RUNTIME:-nvidia}` and mounts `${CUDA_HOST_PATH}` → `/usr/local/cuda`

### Obtaining wheels outside the air gap

On a networked machine with the same Python (3.10) / platform:

```bash
pip download -r fastapi/requirements.oss.txt -d ./packages
# plus CUDA 11.8 torch wheels from https://download.pytorch.org if needed
```

Copy into the air-gapped host paths expected by `fastapi.dockerfile`.

### virtualenv behavior

`fastapi/app/api/v2/submit/tasks/virtualenv.py`:

1. Prefer local `packages/` + `cuda118_packages/` when present (lab)
2. If those are missing and torch is not importable, install **CPU torch** from PyPI
3. Skip `/usr/local/cuda` symlink setup when that directory is absent (OSS/CPU)
