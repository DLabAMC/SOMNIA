from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from app.main import app
from app.core.auth import get_current_admin

client = TestClient(app)
# raise_server_exceptions=False: 서버 예외를 500으로 반환 (루트 버그 테스트용)
client_no_raise = TestClient(app, raise_server_exceptions=False)

mock_submits = [
    {
        "submit_num": "S241028003",
        "submit_title": "제출명",
        "submit_description": "제출 설명",
        "submit_time": datetime(2024, 10, 28, 10, 4, 3).isoformat(),
        "progress_status": 1,
        "user_id": "user123",
    },
    {
        "submit_num": "S241028004",
        "submit_title": "다른 제출명",
        "submit_description": "다른 제출 설명",
        "submit_time": datetime(2024, 10, 29, 10, 4, 3).isoformat(),
        "progress_status": 2,
        "user_id": "user124",
    },
]


class _AsyncCursor:
    """Minimal async iterator for db.logs.find() in reconcile_progress_status_with_logs."""

    def __init__(self, docs=None):
        self._docs = list(docs or [])

    def __aiter__(self):
        self._i = 0
        return self

    async def __anext__(self):
        if self._i >= len(self._docs):
            raise StopAsyncIteration
        doc = self._docs[self._i]
        self._i += 1
        return doc


def _mock_db_with_tasks(tasks, count, progress_count):
    mock_db = AsyncMock()
    mock_db.submits.aggregate = MagicMock(
        side_effect=_make_task_agg_mocks(tasks, count, progress_count)
    )
    mock_db.logs.find = MagicMock(return_value=_AsyncCursor())
    mock_db.submits.update_one = AsyncMock()
    return mock_db


def _make_task_agg_mocks(tasks, count, progress_count):
    """fetch_admin_tasks 3번 aggregate 호출(tasks/count/progress_count)에 대한 side_effect.
    aggregate()는 await 없이 호출되므로 MagicMock, to_list()만 AsyncMock.
    """
    mock_tasks = MagicMock()
    mock_tasks.to_list = AsyncMock(return_value=tasks)

    mock_count = MagicMock()
    mock_count.to_list = AsyncMock(
        return_value=[{"total_count": count}] if count > 0 else []
    )

    mock_progress = MagicMock()
    mock_progress.to_list = AsyncMock(
        return_value=[{"total_progress_count": progress_count}] if progress_count > 0 else []
    )

    return [mock_tasks, mock_count, mock_progress]


# ── 성공 케이스 ───────────────────────────────────────────────────────────────

@patch("app.api.v2.submit.submit.get_database")
def test_get_admin_task_list_success(mock_get_database):
    """관리자 제출 리스트 조회 성공 → 200."""
    mock_get_database.return_value = _mock_db_with_tasks(mock_submits, 2, 1)

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get(
            "/submit/list/admin",
            params={
                "sort": "desc",
                "startdate": "20241001",
                "enddate": "20241031",
                "filter": "12",
                "search": "submitTitle",
                "keyword": "제출명",
                "page": 1,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["status"] == 200
    assert response_data["message"] == "OK"
    assert response_data["data"]["total_count"] == 2
    assert len(response_data["data"]["content"]) == 2
    assert response_data["data"]["content"][0]["submit_num"] == "S241028003"


# ── 미인증 케이스 ─────────────────────────────────────────────────────────────

def test_get_admin_task_list_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    response = client.get("/submit/list/admin")
    assert response.status_code == 401
    response_data = response.json()
    assert response_data["detail"]["status"] == 401


# ── 파라미터 유효성 오류 ──────────────────────────────────────────────────────

def test_get_admin_task_list_invalid_params():
    """날짜 형식 오류 → 422. (D-01 수정: except HTTPException 핸들러 추가)"""
    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client_no_raise.get(
            "/submit/list/admin",
            params={
                "sort": "desc",
                "startdate": "invalid_date",
                "enddate": "20241031",
                "page": 1,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


# ── 날짜 한쪽만 전달 ──────────────────────────────────────────────────────────

@patch("app.api.v2.submit.submit.get_database")
def test_get_admin_task_list_missing_date(mock_get_database):
    """startdate만 전달(enddate 생략) → 날짜 필터 미적용, 200 반환."""
    mock_get_database.return_value = _mock_db_with_tasks([], 0, 0)

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get(
            "/submit/list/admin",
            params={"sort": "asc", "startdate": "20241001", "page": 1},
        )
    finally:
        app.dependency_overrides.clear()

    # Route ignores single-date input; returns 200 with empty results
    assert response.status_code == 200
    response_data = response.json()
    assert response_data["status"] == 200
    assert response_data["data"]["total_count"] == 0
