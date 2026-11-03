# OpenDB / NSRR data guide

This public snapshot does **not** include ASAN/AMC clinical EDF or mongo dumps.

## Datasets in scope (public)

Seed metadata under `data/mongo-init/` covers open cohorts such as:

ABC, APPLES, CFS, MESA, MrOS, SHHS, SOF, WSC

Each `*_results.json` in this snapshot is **synthetic demo metadata** (10 rows per cohort): fake `subject_id`s, demographics, metrics, and short hypnograms. Regenerate with `python scripts/generate_demo_answers.py`. They are not NSRR/clinical exports.

Actual EDF signal files are **not** shipped. For real metrics, obtain data under each dataset’s license (typically via [NSRR](https://sleepdata.org/) after approved access) and replace these seeds (and EDFs) accordingly.

## Layout expected by the worker

Set `EXTERNAL_MOUNT_PATH` (host) so that inside the container:

```text
$EDF_TRANSFORM_DIR/
  <db_name>/
    <record>.edf
    ...
```

Default: `EDF_TRANSFORM_DIR=/shared/data/edf_transform_v4`  
with compose mounting `${EXTERNAL_MOUNT_PATH}` → `/shared`.

Example on the host:

```text
./data/edf/data/edf_transform_v4/shhs/shhs1-200001.edf
./data/edf/data/edf_transform_v4/mesa/...
```

The evaluation runner must be available at `/shared/run_test.py` (repo file [`shared/run_test.py`](../shared/run_test.py), mounted by `docker-compose.oss.yml`).

## Demo EDF stubs (pipeline smoke)

Without NSRR access you can still exercise the submit → worker → performance path:

```bash
pip install pyedflib numpy
python scripts/generate_demo_edfs.py
```

This creates short synthetic EDFs for every `edf_path` in the demo seed JSON files.  
**Not for scientific results** — only for verifying that evaluation plumbing works.

If you regenerated answer seeds, re-run this script so EDF paths stay in sync.

## Real NSRR / OpenDB files

1. Obtain approved access from NSRR (or the relevant open cohort source)
2. Place files so relative paths match seed `edf_path` values (e.g. `shhs/shhs1-200001.edf`)
3. Keep ASAN/AMC clinical data out of any public fork

## What is excluded

| Item | Reason |
|------|--------|
| ASAN / AMC clinical dumps | Not part of public Code Availability |
| `paper_analysis/` | Separate analysis/repro code |
| Offline `**/packages/` wheels | Too large; use network PyPI for OSS or lab wheel dirs offline |
| Real NSRR EDF binaries | License / size; user-provided |

## Demo without EDF

You can bring up API/UI/Mongo/Redis with `docker-compose.oss.yml` using only `data/mongo-init` seeds. Submission evaluation that reads EDF will fail until stub or real files are placed as above.
