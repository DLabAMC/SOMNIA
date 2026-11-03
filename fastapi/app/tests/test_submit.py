from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from app.main import app
from app.core.auth import get_current_user

client = TestClient(app)


def _make_agg_mocks(submits, total_count):
    """aggregate 두 번 호출(데이터 + 카운트) 에 대한 side_effect 생성.
    aggregate()는 await 없이 호출되므로 MagicMock 사용, to_list()만 AsyncMock.
    """
    mock_agg_data = MagicMock()
    mock_agg_data.to_list = AsyncMock(return_value=submits)

    mock_agg_count = MagicMock()
    mock_agg_count.to_list = AsyncMock(return_value=[{"total_count": total_count}])

    return [mock_agg_data, mock_agg_count]


# ── 정상 조회 ─────────────────────────────────────────────────────────────────

@patch("app.api.v2.submit.submit.get_database")
def test_get_submission_list_valid(mock_get_database):
    """유효한 요청 → 200 + 페이지네이션 응답."""
    mock_db = AsyncMock()
    mock_submits = [{
        "submit_num": "S12345",
        "submit_title": "Test Submission",
        "submit_description": "This is a test.",
        "submit_time": datetime(2024, 11, 13, 10, 0, 0).isoformat(),
        "progress_status": 1,
    }]
    mock_db.submits.aggregate = MagicMock(side_effect=_make_agg_mocks(mock_submits, 1))
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user123"}
    try:
        response = client.get("/submit/list", params={"sort": "desc", "page": 1})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_count"] == 1
    assert len(data["content"]) == 1
    assert data["content"][0]["submit_num"] == "S12345"


# ── 파라미터 유효성 오류 ──────────────────────────────────────────────────────

def test_get_submission_list_invalid_sort():
    """sort 값 오류 → 422."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user123"}
    try:
        response = client.get("/submit/list", params={"sort": "invalid"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_get_submission_list_unexpected_param():
    """허용되지 않은 파라미터 → 400."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user123"}
    try:
        response = client.get("/submit/list", params={"sort": "desc", "unknown_field": "x"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400


# ── 미인증 ────────────────────────────────────────────────────────────────────

def test_get_submission_list_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    response = client.get("/submit/list", params={"sort": "desc"})
    assert response.status_code == 401
    data = response.json()
    assert data["detail"]["status"] == 401
