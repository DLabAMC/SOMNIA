"""
Integration Tests — POST /submit, GET /submit_detail/{submit_num},
                    GET /submit/list/admin/progress
=================================================================
Requirements Covered:
    RQ-INT-08  POST /submit shall accept valid form+files and enqueue RQ job
    RQ-INT-09  POST /submit — auto mode missing non-inferiority params returns 500
               (route bug D-02: HTTPException raised inside try/except → caught → 500)
    RQ-INT-10  POST /submit — manual mode missing target_sample_size returns 500
               (route bug D-03: same pattern as D-02)
    RQ-INT-11  GET /submit_detail/{submit_num} shall return log data for the submit
    RQ-INT-12  GET /submit_detail/{submit_num} shall return 404 when submit_num has no log
    RQ-INT-13  GET /submit/list/admin/progress shall return in-progress submissions
"""

import io
import json
from unittest.mock import AsyncMock, MagicMock, patch
from bson import ObjectId
from fastapi.testclient import TestClient
from app.main import app
from app.core.auth import get_current_user, get_current_admin

MOCK_USER  = {"user_id": "testuser01"}
MOCK_ADMIN = {"admin_id": "admin01"}

PATCH_DB      = "app.api.v2.submit.submit.get_database"
PATCH_SN      = "app.api.v2.submit.submit.generate_submit_number"
PATCH_SAVE    = "app.api.v2.submit.submit.save_uploaded_files"
PATCH_JOB     = "app.api.v2.submit.submit.enqueue_job"
PATCH_CANCELED = "app.api.v2.submit.submit.is_job_canceled"
PATCH_QUEUE   = "app.api.v2.submit.submit.task_queue"
PATCH_MKDIRS  = "app.api.v2.submit.submit.os.makedirs"
PATCH_EXISTS  = "app.api.v2.submit.submit.os.path.exists"
PATCH_FETCH   = "app.api.v2.submit.submit.fetch_admin_tasks"


def _make_mock_db():
    mock_db = AsyncMock()
    fake_id = ObjectId()
    mock_db.submits.find_one = AsyncMock(return_value=None)
    mock_db.submits.insert_one = AsyncMock(return_value=MagicMock(inserted_id=fake_id))
    mock_db.submits.update_one = AsyncMock(return_value=MagicMock())
    mock_db.logs.find_one = AsyncMock(return_value=None)
    mock_db.logs.insert_one = AsyncMock(return_value=MagicMock())
    mock_db.logs.update_one = AsyncMock(return_value=MagicMock())
    return mock_db, fake_id


def _make_mock_job(job_id="job-abc-123"):
    mock_job = MagicMock()
    mock_job.id = job_id
    return mock_job


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-08: POST /submit — 정상 제출 (manual mode)
# ─────────────────────────────────────────────────────────────────────────────
def test_post_submit_manual_mode_success():
    """유효한 form+파일 제출 (manual mode) → 200 + submit_id/submit_num/job_id 반환."""
    mock_db, _ = _make_mock_db()

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_SN, new_callable=AsyncMock, return_value="S2024001"), \
             patch(PATCH_SAVE, new_callable=AsyncMock, return_value=("data.txt", "main.py")), \
             patch(PATCH_JOB, new_callable=AsyncMock, return_value=_make_mock_job()), \
             patch(PATCH_CANCELED, new_callable=AsyncMock, return_value=False), \
             patch(PATCH_QUEUE, MagicMock(jobs=[])), \
             patch(PATCH_EXISTS, return_value=False), \
             patch(PATCH_MKDIRS):

            with TestClient(app) as client:
                response = client.post(
                    "/submit",
                    data={
                        "submit_title": "테스트 제출",
                        "submit_description": "통합 테스트용 제출",
                        "input_var_list": json.dumps(["AHI"]),
                        "output_var_list": json.dumps(["pred_AHI"]),
                        "selected_subgroups": json.dumps(["age", "bmi"]),
                        "sampling_mode": "manual",
                        "target_sample_size": "100",
                    },
                    files={"uploadedFiles": ("main.py", io.BytesIO(b"def main(): pass"), "text/plain")},
                )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == 200
        assert "submit_num" in data["data"]
        assert "job_id" in data["data"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-09: POST /submit — auto mode, 비열등성 파라미터 누락
# NOTE: D-02 수정됨 — HTTPException(400)이 정상적으로 400을 반환
# ─────────────────────────────────────────────────────────────────────────────
def test_post_submit_auto_mode_missing_params_returns_500():
    """auto 모드에서 비열등성 파라미터 누락 → 400. (D-02 수정: HTTPException 핸들러 추가)"""
    mock_db, _ = _make_mock_db()

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_SN, new_callable=AsyncMock, return_value="S2024002"), \
             patch(PATCH_QUEUE, MagicMock(jobs=[])), \
             patch(PATCH_EXISTS, return_value=False), \
             patch(PATCH_MKDIRS):

            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post(
                    "/submit",
                    data={
                        "submit_title": "Auto 테스트",
                        "submit_description": "파라미터 누락 테스트",
                        "input_var_list": json.dumps(["AHI"]),
                        "output_var_list": json.dumps(["pred_AHI"]),
                        "selected_subgroups": json.dumps(["age"]),
                        "sampling_mode": "auto",
                        # alpha, power, sigma, delta, primary_parameter 모두 누락
                    },
                    files={"uploadedFiles": ("main.py", io.BytesIO(b"def main(): pass"), "text/plain")},
                )

        # D-02 수정됨: HTTPException(400)이 올바르게 전파됨
        assert response.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-10: POST /submit — manual mode, target_sample_size 없음
# NOTE: D-03 수정됨 — HTTPException(422)이 정상적으로 422를 반환
# ─────────────────────────────────────────────────────────────────────────────
def test_post_submit_manual_mode_missing_sample_size_returns_500():
    """manual 모드에서 target_sample_size 미입력 → 422. (D-03 수정: HTTPException 핸들러 추가)"""
    mock_db, _ = _make_mock_db()

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_SN, new_callable=AsyncMock, return_value="S2024003"), \
             patch(PATCH_QUEUE, MagicMock(jobs=[])), \
             patch(PATCH_EXISTS, return_value=False), \
             patch(PATCH_MKDIRS):

            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.post(
                    "/submit",
                    data={
                        "submit_title": "샘플사이즈 없음",
                        "submit_description": "manual 모드 오류 테스트",
                        "input_var_list": json.dumps(["AHI"]),
                        "output_var_list": json.dumps(["pred_AHI"]),
                        "selected_subgroups": json.dumps(["age"]),
                        "sampling_mode": "manual",
                        # target_sample_size 누락
                    },
                    files={"uploadedFiles": ("main.py", io.BytesIO(b"def main(): pass"), "text/plain")},
                )

        # D-03 수정됨: HTTPException(422)이 올바르게 전파됨
        assert response.status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-08 (auth): POST /submit — 미인증 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_post_submit_unauthorized_returns_401():
    """토큰 없이 POST /submit → 401."""
    with TestClient(app) as client:
        response = client.post(
            "/submit",
            data={
                "submit_title": "테스트",
                "submit_description": "인증 없음",
                "input_var_list": "[]",
                "output_var_list": "[]",
                "selected_subgroups": "[]",
                "sampling_mode": "manual",
                "target_sample_size": "10",
            },
            files={"uploadedFiles": ("main.py", io.BytesIO(b""), "text/plain")},
        )
    assert response.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-11: GET /submit_detail/{submit_num} — 정상 조회
# ─────────────────────────────────────────────────────────────────────────────
def test_get_submit_detail_success():
    """유효한 submit_num → 200 + log_data 반환."""
    mock_log = {
        "log_list": [
            {
                "submit_num": "S2024001",
                "parameter_value": "100",
                "status_log": [
                    {"timestamp": "2024-10-01T10:00:00", "status": "started", "message": "작업 시작"}
                ],
            }
        ]
    }
    mock_db = AsyncMock()
    mock_db.logs.find_one = AsyncMock(return_value=mock_log)

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db):
            with TestClient(app) as client:
                response = client.get("/submit/submit_detail/S2024001")

        assert response.status_code == 200
        data = response.json()
        assert "log_data" in data
        assert data["log_data"]["parameter_value"] == "100"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-12: GET /submit_detail/{submit_num} — log_list에 submit_num 없음 → 404
# (find_one은 성공하지만 matching_log 없음 → JSONResponse(404) 직접 반환)
# ─────────────────────────────────────────────────────────────────────────────
def test_get_submit_detail_no_matching_log_returns_404():
    """log_list가 비어 있어 matching_log 없음 → 404 (JSONResponse 직접 반환)."""
    mock_log = {"log_list": []}   # find_one 성공, 하지만 matching_log 없음
    mock_db = AsyncMock()
    mock_db.logs.find_one = AsyncMock(return_value=mock_log)

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db):
            with TestClient(app) as client:
                response = client.get("/submit/submit_detail/NOTEXIST999")

        assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-13: GET /submit/list/admin/progress — 정상 조회
# ─────────────────────────────────────────────────────────────────────────────
def test_get_admin_progress_list_success():
    """관리자 진행 중 제출 목록 → 200 + 페이지네이션 구조."""
    mock_tasks_data = [
        {"user_id": "testuser01", "submit_num": "S2024001", "submit_title": "진행 중", "progress_status": 1}
    ]

    # fetch_admin_tasks returns (tasks, total_count, total_progress_count, total_pages)
    # 첫 번째 호출(progress_only=False): total_count 반환용
    # 두 번째 호출(progress_only=True): tasks + total_progress_count 반환용
    mock_db = AsyncMock()

    app.dependency_overrides[get_current_admin] = lambda: MOCK_ADMIN
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_FETCH, new_callable=AsyncMock,
                   side_effect=[
                       ([], 3, 0, 1),            # 첫 번째: total_count=3
                       (mock_tasks_data, 0, 1, 1), # 두 번째: tasks + progress_count=1
                   ]):

            with TestClient(app) as client:
                response = client.get("/submit/list/admin/progress", params={"sort": "desc"})

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == 200
        assert data["data"]["total_count"] == 3
        assert data["data"]["total_progress_count"] == 1
        assert len(data["data"]["content"]) == 1
    finally:
        app.dependency_overrides.pop(get_current_admin, None)
