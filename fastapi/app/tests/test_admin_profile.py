import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock, AsyncMock
from app.main import app
from app.core.auth import get_current_admin

client = TestClient(app)

# ── 성공 케이스 ───────────────────────────────────────────────────────────────

@patch("app.api.v2.admin.admin.get_database")
def test_get_admin_profile_success(mock_get_database):
    """관리자 프로필 조회 성공 → 200 + 제출 상태별 카운트 반환."""
    mock_db = AsyncMock()

    # aggregate().to_list() 응답 형식
    agg_result = [{
        "total": 123,
        "counts": [
            {"status": 0, "count": 20},   # error
            {"status": 1, "count": 23},   # progress
            {"status": 2, "count": 80},   # done
        ]
    }]
    mock_db.submits.aggregate = MagicMock()
    mock_db.submits.aggregate.return_value.to_list = AsyncMock(return_value=agg_result)
    mock_get_database.return_value = mock_db

    # dependency_overrides로 get_current_admin 교체
    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get("/admin/profile")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == 200
    assert data["message"] == "OK"
    assert data["data"]["total"] == 123
    assert data["data"]["progress"] == 23
    assert data["data"]["done"] == 80
    assert data["data"]["error"] == 20


# ── 미인증 케이스 ─────────────────────────────────────────────────────────────

def test_get_admin_profile_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    # dependency_overrides 없이 요청 → 실제 get_current_admin이 401 반환
    response = client.get("/admin/profile")
    assert response.status_code == 401
    data = response.json()
    assert data["detail"]["status"] == 401
    assert data["detail"]["error"]["code"] == "TOKEN_MISSING"


# ── 서버 내부 오류 케이스 ─────────────────────────────────────────────────────

@patch("app.api.v2.admin.admin.get_database")
def test_get_admin_profile_internal_error(mock_get_database):
    """DB 오류 발생 시 → 500."""
    mock_db = AsyncMock()
    mock_db.submits.aggregate = MagicMock(side_effect=Exception("Database error"))
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get("/admin/profile")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    data = response.json()
    assert data["status"] == 500
    assert data["error"]["code"] == "500"
    assert "Database error" in data["error"]["details"]
