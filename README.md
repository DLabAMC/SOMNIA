# SOMNIA Platform

Sleep-algorithm submission and evaluation platform (FastAPI + React + MongoDB + Redis).

This repository is the runnable Code Availability snapshot for the associated paper.

## Requirements

- Docker and Docker Compose
- Outbound network to pull base images and install from PyPI / npm (public demo path)
- Optional NVIDIA GPU / CUDA only for the lab compose path (not required for the public OSS stack)

For air-gapped hosts, use `docker-compose.yml` with local wheels (see `[docs/BUILD.md](./docs/BUILD.md)`).

## Quick start (recommended)

Any machine with Docker and internet can run the portable stack. No prebuilt lab images, local wheel trees, or NVIDIA runtime are required.

```bash
cd somnia_platform

cp .env.example .env
# Set at least: SECRET_KEY, REDIS_PASSWORD, and Mongo passwords.
# For the demo, keep Mongo app credentials identical to the ROOT user (root).

mkdir -p data/edf/data/edf_transform_v4

docker compose -f docker-compose.oss.yml up --build
# On older Docker installs, use: docker-compose -f docker-compose.oss.yml up --build
```


| Service  | URL                                                      |
| -------- | -------------------------------------------------------- |
| Frontend | [http://localhost:3000](http://localhost:3000)           |
| API      | [http://localhost:8000](http://localhost:8000)           |
| API docs | [http://localhost:8000/docs](http://localhost:8000/docs) |


Stop with `Ctrl+C` or:

```bash
docker compose -f docker-compose.oss.yml down
```

To re-seed Mongo from scratch (init scripts run only on an empty volume):

```bash
docker compose -f docker-compose.oss.yml down -v
docker compose -f docker-compose.oss.yml up --build
```

## Demo accounts

Seed password for all accounts: `Demo1234!`  
(Must satisfy the platform rule: 8–16 chars with upper, lower, digit, and special character.)


| Role          | ID           | Password    |
| ------------- | ------------ | ----------- |
| Personal user | `Fakeuser1`  | `Demo1234!` |
| Business user | `Fakebus1`   | `Demo1234!` |
| Admin         | `Fakeadmin1` | `Demo1234!` |


## Demo seed data (not real clinical / NSRR)

**EDF files are not shipped.** After clone, generate synthetic smoke-test stubs (sine waves only; not clinical/NSRR):

```bash
pip install numpy pyedflib
python scripts/generate_demo_edfs.py
```

See `SHIPPING.md` and `data/edf/data/edf_transform_v4/README.md`.

Mongo first-boot seeds under `data/mongo-init/` use **synthetic dummy rows only**:


| Path                                   | What it is                                                                                                             |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| `*_results.json`                       | Fake answer metadata (10 rows per cohort): `DEMO0001…` IDs, demo `edf_path`s, placeholder metrics / 1-epoch hypnograms |
| `fake_users.json` / `fake_admins.json` | Demo login accounts above                                                                                              |


They are **not** trimmed NSRR/OpenDB exports and must not be treated as scientific ground truth.  
Regenerate answer JSON with:

```bash
python scripts/generate_demo_answers.py
```

Then (re)create matching stub EDFs with `python scripts/generate_demo_edfs.py`.  
For real evaluation data, see `[docs/OPENDB_DATA.md](./docs/OPENDB_DATA.md)`.

## Submission evaluation (CPU / public)

The OSS image installs **CPU PyTorch** from the official CPU wheel index. No NVIDIA runtime is required. The worker uses `[shared/run_test.py](./shared/run_test.py)` (mounted at `/shared/run_test.py`).

Verified end-to-end on this codebase: zip upload → validation → RQ worker → sampling → `run_test.py` → performance step (`Job OK`).

### 0. Stack prerequisites

```bash
cp .env.example .env   # fill secrets
mkdir -p data/edf/data/edf_transform_v4
docker compose -f docker-compose.oss.yml up --build
# wait until http://localhost:8000/ returns Hello World and the UI loads
```

### 1. Generate demo EDF stubs

Seed JSON alone is enough for login/lists. `*_results.json` files are **synthetic dummies** (not NSRR exports); regenerate with `python scripts/generate_demo_answers.py`. Evaluation needs files on disk matching each `edf_path`.

```bash
pip install pyedflib numpy
python scripts/generate_demo_edfs.py
```

Writes tiny placeholder EDFs under `./data/edf/data/edf_transform_v4/...` (not clinically meaningful).  
For real metrics, replace seeds/EDFs with licensed NSRR/OpenDB data (`[docs/OPENDB_DATA.md](./docs/OPENDB_DATA.md)`).

### 2. Build the submission zip

The UI accepts a **single `.zip`**. Archive root must contain `main.py` and `requirements.txt` (not nested in a subfolder).

```bash
cd examples/demo_submit
zip -j ../../submission.zip main.py requirements.txt
cd ../..
```

`main()` rules (enforced by `POST /submit/validation`):


| Rule           | Detail                                                                                                  |
| -------------- | ------------------------------------------------------------------------------------------------------- |
| Function name  | `def main(...)`                                                                                         |
| Argument names | Must be in platform `input_name_list` **and** present in the cohort’s `dbparameters.input_mapping_dict` |
| Return names   | Named returns (e.g. `return ahi,`) must be in `output_name_list`                                        |
| Boilerplate    | Exact `__main__` block that loads `sys.argv[1]` via `np.load` and prints `RESULT_START...RESULT_END`    |


Example in this repo predicts a **5-class sleep hypnogram** (`sleep_stage_5`):

- inputs: `eeg_c3_m2`, `eeg_c4_m1` (derived from stub EDF `eeg_c3`/`eeg_m2`/`eeg_c4`/`eeg_m1`)
- output: `sleep_stage_5` — list of epoch labels `0=W, 1=N1, 2=N2, 3=N3, 4=REM` (return the list directly, not a 1-tuple)

Using bare `eeg_c3` / `eeg_c4` fails sampling for SHHS (those keys are not in SHHS `input_mapping_dict`).

### 3. UI flow (recommended)

1. Open [http://localhost:3000](http://localhost:3000) and log in as `Fakeuser1` / `Demo1234!`
2. Go to **Submit** → upload `submission.zip` on the file step
3. On the parameters step:
  - Title / description: any text
  - Age cohort: **Adult**
  - Sampling: **Manual**, sample size **2** (demo seeds: 10 dummy rows per cohort)
  - Optional: restrict dataset to **SHHS** if the UI exposes a dataset filter
  - Subgroups: leave empty / none for the smoke demo
4. Confirm → you are redirected to the submit detail / progress page
5. Wait until the worker finishes (status progresses through venv → sampling → user code → evaluation)

Typical worker log markers (English UI; Korean variants may appear if the UI language is KO):

```text
Step 1: Setting up virtual environment
Virtual environment setup complete
Data sampling complete
User code execution completed
User code evaluation completed
Job OK
```

### 4. API flow (same steps, scriptable)

```bash
# login
TOKEN=$(curl -sS -X POST http://localhost:8000/login/user \
  -H 'Content-Type: application/json' \
  -d '{"login_id":"Fakeuser1","login_pw":"Demo1234!"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["data"]["token"])')

# validate zip
curl -sS -X POST http://localhost:8000/submit/validation \
  -H "Authorization: Bearer $TOKEN" \
  -F "archive=@submission.zip"

# enqueue evaluation (manual n=2, SHHS only)
curl -sS -X POST http://localhost:8000/submit \
  -H "Authorization: Bearer $TOKEN" \
  -F "submit_title=Demo CPU submit" \
  -F "submit_description=OSS smoke" \
  -F "uploadedFiles=@submission.zip;type=application/zip" \
  -F 'input_var_list=["eeg_c3_m2","eeg_c4_m1"]' \
  -F 'output_var_list=["sleep_stage_5"]' \
  -F 'selected_subgroups=[]' \
  -F "sampling_mode=manual" \
  -F "target_sample_size=2" \
  -F "age_cohort=adult" \
  -F 'filter_db_names=["shhs"]' \
  -F "used_preset=false" -F "preset_key="
```

Then open `/submit/<submit_num>` in the UI or poll `GET /submit/list` with the same bearer token.

### Pitfalls (seen during verification)


| Symptom                                       | Cause / fix                                                                               |
| --------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Validation `INVALID_PARAMETERS`               | Channel/metric names not in platform schema                                               |
| Empty sampled data / sampling failed          | Inputs not mapped for that cohort (e.g. `eeg_c3` on SHHS) or no EDFs / wrong `age_cohort` |
| `packages` / `einops` / `return False` errors | Fixed for OSS: missing local wheels → PyPI / skip lab-only extras                         |
| `Read-only file system: /shared/run_test.py`  | OSS mounts the runner `:ro`; worker skips `chmod`                                         |
| `.cuda()` in user code                        | Not supported on CPU OSS; use lab GPU compose                                             |
| Auto sample size huge                         | Use **manual** + small `n` with the 10-row dummy seeds                                    |


### What works on OSS without EDF

- Frontend UI, API health check, login, lists, signup UI

### What needs EDF (demo stubs or NSRR)

- End-to-end submission evaluation (venv → `run_test.py` → performance)

## GPU / lab (optional)

Use this path on air-gapped or CUDA hosts (same pattern as an internal production/lab deploy).

1. Place offline wheels under
  `fastapi/app/api/v2/submit/tasks/packages/` and  
   `fastapi/app/api/v2/submit/tasks/cuda118_packages/`  
   (gitignored; do not commit)
2. Point `EXTERNAL_MOUNT_PATH` at a host tree that contains:
  - `data/edf_transform_v4/<cohort>/*.edf`
  - `run_test.py` at the mount root (or keep using the repo’s `shared/run_test.py` if you bind-mount it the same way as OSS)
3. In `.env` set for example:
  - `DOCKER_RUNTIME=nvidia` (default in lab compose)
  - `NVIDIA_VISIBLE_DEVICES=0`
  - `CUDA_HOST_PATH=/usr/local/cuda-11.8` (host path mounted to `/usr/local/cuda`)
4. Run:

```bash
docker compose -f docker-compose.yml up --build
```

Details: `[docs/BUILD.md](./docs/BUILD.md)`

## Environment variables

Copy `[.env.example](./.env.example)`. Minimum values required to boot:


| Variable                                       | Description                                                        |
| ---------------------------------------------- | ------------------------------------------------------------------ |
| `SECRET_KEY`                                   | JWT signing key (required; no default in code)                     |
| `REDIS_PASSWORD`                               | Redis password (required)                                          |
| `MONGO_ROOT_*` / `MONGO_ADMIN_*` / `MONGODB_*` | DB credentials; demo uses `root` for both ROOT and app login       |
| `REACT_APP_ENDPOINT_URL`                       | API URL used by the browser (default `http://localhost:8000`)      |
| `EXTERNAL_MOUNT_PATH`                          | Host path mounted for EDF data (default `./data/edf`)              |
| `MAIL_*`                                       | Optional; omit → mail endpoints return 503 (login/list still work) |
| `BUSINESS_API_KEY`                             | Optional; omit → business-number check is skipped                  |


## Repository layout

```text
fastapi/                 API and RQ worker
farm-react/              Frontend (Create React App)
shared/run_test.py       Evaluation runner (mounted at /shared/run_test.py)
scripts/                 Demo generators (answers + EDF stubs)
examples/demo_submit/    Minimal CPU algorithm for smoke tests
data/mongo-init/         First-boot DB seed (synthetic dummy *_results.json)
docker-compose.oss.yml   Portable / online stack (CPU submit OK)
docker-compose.yml       Lab stack (GPU / offline wheels)
docs/                    Data and build notes
```

## Troubleshooting

`**pip` / `npm` install fails during build**  
Needs outbound network to Docker Hub, PyPI, and npm. On air-gapped hosts use the lab compose file and local wheels.

**Build fails with `SSL: CERTIFICATE_VERIFY_FAILED` (PyPI / npm)**  
The host or proxy CA trust store is incomplete. Fix corporate/root CA installation on the Docker host, or build on a machine with normal HTTPS to PyPI/npm. Do not commit `PIP_TRUSTED_HOST` workarounds into the public Dockerfiles. Air-gapped alternative: lab compose + local wheels.

**Mongo authentication fails**  
Ensure `MONGODB_USER` / `MONGODB_PASSWORD` match `MONGO_ROOT_*`.  
The official Mongo image creates only the ROOT user.

**Seed data missing**  
Init scripts run only on the first start of an empty data volume. Use `down -v` then `up` again.

**Mail not sending**  
Unset `MAIL_USERNAME` / `MAIL_PASSWORD` / `MAIL_FROM` intentionally returns HTTP 503.

**Submission evaluation fails**  
Confirm (1) `shared/run_test.py` is mounted, (2) EDFs exist under `data/edf/data/edf_transform_v4/`, (3) worker container is running. CPU OSS cannot run CUDA-only user code.

**Port 3000 / 8000 already in use**  
Stop the other stack or change published ports in `docker-compose.oss.yml`.

## Publishing notes

Before the first public push:

1. Never commit `.env` (local secrets). Only `.env.example` belongs in git.
2. Rotate any previously exposed SMTP / API credentials (even if they are no longer in the tree).
3. Confirm Terms / Privacy copy with your institution if you are not shipping the demo placeholders.
4. Choose an OSI license if you want reuse beyond Code Availability; until then see `[LICENSE](./LICENSE)`.

Public docs in this snapshot: `[docs/BUILD.md](./docs/BUILD.md)`, `[docs/OPENDB_DATA.md](./docs/OPENDB_DATA.md)`, `[docs/PLATFORM_IA.md](./docs/PLATFORM_IA.md)`.

## License

See `[LICENSE](./LICENSE)`.