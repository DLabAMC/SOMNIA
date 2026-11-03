from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from app.main import app
from app.core.auth import get_current_admin

client = TestClient(app)

mock_notifications = [
    {
        "_id": "64fa1b2e3c2aeb3e97000123",
        "from_id": "SYS",
        "to_id": "user123",
        "sent_time": datetime(2024, 10, 11, 10, 4, 3).isoformat(),
        "message": "알림 내용입니다.",
    },
    {
        "_id": "64fa1b2e3c2aeb3e97000124",
        "from_id": "admin123",
        "to_id": "user123",
        "sent_time": datetime(2024, 10, 12, 10, 4, 3).isoformat(),
        "message": "다른 알림 내용입니다.",
    },
]


# ── 성공 케이스 ───────────────────────────────────────────────────────────────

@patch("app.api.v2.notification.notifications.get_database")
def test_get_admin_all_notifications_success(mock_get_database):
    """관리자 전체 알림 목록 조회 성공 → 200."""
    mock_db = AsyncMock()
    mock_db.notifications.count_documents = AsyncMock(return_value=len(mock_notifications))
    mock_db.notifications.find = MagicMock()
    (mock_db.notifications.find.return_value
        .sort.return_value
        .skip.return_value
        .limit.return_value
        .to_list) = AsyncMock(return_value=mock_notifications)

    # users.find().to_list() and admins.find().to_list()
    mock_db.users.find = MagicMock()
    mock_db.users.find.return_value.to_list = AsyncMock(
        return_value=[{"login_id": "user123"}]
    )
    mock_db.admins.find = MagicMock()
    mock_db.admins.find.return_value.to_list = AsyncMock(
        return_value=[{"login_id": "admin123"}]
    )
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get(
            "/notification/admin/all",
            params={
                "sort": "asc",
                "startdate": "20241010",
                "enddate": "20241020",
                "page": 1,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["status"] == 200
    assert response_data["data"]["total_count"] == len(mock_notifications)
    assert len(response_data["data"]["content"]) == len(mock_notifications)


# ── 미인증 케이스 ─────────────────────────────────────────────────────────────

def test_get_admin_all_notifications_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    response = client.get("/notification/admin/all")
    assert response.status_code == 401
    response_data = response.json()
    assert response_data["detail"]["status"] == 401
