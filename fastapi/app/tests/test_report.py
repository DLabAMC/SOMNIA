"""
Integration Tests — GET /report/{submit_num}, GET /report/admin/{submit_num}
=============================================================================
Requirements Covered:
    RQ-API-48  GET /report/{submit_num} shall return 200 with performance results for matching submit
    RQ-API-49  GET /report/{submit_num} shall return 500 when submit not found (HTTPException inside try/except)
    RQ-API-50  GET /report/{submit_num} shall return 401 when user is not authenticated
    RQ-API-51  GET /report/admin/{submit_num} shall return 200 with performance results for admin
    RQ-API-52  GET /report/admin/{submit_num} shall return 500 when submit not found
    RQ-API-53  GET /report/admin/{submit_num} shall return 401 when admin is not authenticated
"""

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.core.auth import get_current_user, get_current_admin

PATCH_DB = "app.api.v2.evaluation.get_database"

MOCK_SUBMIT = {
    "_id": "abc",
    "user_id": "testuser1",
    "submit_list": [
        {
            "submit_num": "S2024001",
            "selected_subgroups": ["age"],
            "target_sample_size": 100,
            "sampling_mode": "auto",
            "performance_result_age": {"auroc": 0.85},
            "performance_result_overall": {"auroc": 0.87},
            "adult_count": 50,
            "child_count": 50,
        }
    ],
}

MOCK_LOG = {
    "_id": "log1",
    "user_id": "testuser1",
    "log_list": [
        {
            "submit_num": "S2024001",
            "group_summaries": {},
            "total_summaries": {},
        }
    ],
}

MOCK_USER = {
    "login_id": "testuser1",
    "name": "테스트유저",
    "user_type": "personal",
    "organization": "TestOrg",
}


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-48: GET /report/{submit_num} — 정상 조회 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_success():
    """인증된 사용자가 본인의 submit_num 조회 → 200 + performance_results 포함."""
    mock_db = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_db)
    mock_db.find_one = AsyncMock(side_effect=[MOCK_SUBMIT, MOCK_LOG, MOCK_USER])
    mock_db.submits = mock_db
    mock_db.logs = mock_db
    mock_db.users = mock_db

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/report/S2024001")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert "performance_results" in data
    assert "extra_info" in data


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-49: GET /report/{submit_num} — submit 없음 → 500 (D-0x: HTTPException inside try/except)
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_not_found_returns_500():
    """submit_list 없는 경우 HTTPException(404)이 try/except에 잡혀 500 반환."""
    mock_db = AsyncMock()
    mock_db.__getitem__ = MagicMock(return_value=mock_db)
    mock_db.find_one = AsyncMock(return_value=None)

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    client_no_raise = TestClient(app, raise_server_exceptions=False)
    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/report/S9999999")

    app.dependency_overrides.clear()

    assert response.status_code == 500


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-50: GET /report/{submit_num} — 미인증 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_unauthenticated_returns_401():
    """Authorization 헤더 없이 접근 → 401."""
    with TestClient(app) as client:
        response = client.get("/report/S2024001")

    assert response.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-51: GET /report/admin/{submit_num} — 관리자 정상 조회 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_admin_success():
    """인증된 관리자가 submit_num 조회 → 200 + performance_results 포함."""
    mock_db = AsyncMock()
    mock_db.submits = AsyncMock()
    mock_db.logs = AsyncMock()
    mock_db.users = AsyncMock()
    mock_db.submits.find_one = AsyncMock(return_value=MOCK_SUBMIT)
    mock_db.logs.find_one = AsyncMock(return_value=MOCK_LOG)
    mock_db.users.find_one = AsyncMock(return_value=MOCK_USER)

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/report/admin/S2024001")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert "performance_results" in data
    assert "extra_info" in data


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-52: GET /report/admin/{submit_num} — submit 없음 → 500
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_admin_not_found_returns_500():
    """존재하지 않는 submit_num → HTTPException이 try/except에 잡혀 500 반환."""
    mock_db = AsyncMock()
    mock_db.submits = AsyncMock()
    mock_db.submits.find_one = AsyncMock(return_value=None)

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/report/admin/S9999999")

    app.dependency_overrides.clear()

    assert response.status_code == 500


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-53: GET /report/admin/{submit_num} — 미인증 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_get_report_admin_unauthenticated_returns_401():
    """Authorization 헤더 없이 접근 → 401."""
    with TestClient(app) as client:
        response = client.get("/report/admin/S2024001")

    assert response.status_code == 401
