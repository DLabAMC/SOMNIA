"""
Integration Tests — GET /notification/user, GET /notification/count/user, GET /notification/user/read
======================================================================================================
Requirements Covered:
    RQ-API-63  GET /notification/user shall return 200 with paginated notification list
    RQ-API-64  GET /notification/user shall return 422 for invalid sort parameter
    RQ-API-65  GET /notification/user shall return 400 for unexpected query parameter
    RQ-API-66  GET /notification/count/user shall return 200 with unread notification count
    RQ-API-67  GET /notification/user/read shall return 200 and mark all notifications as read
    RQ-API-68  GET /notification/count/admin shall return 200 with admin unread notification count
"""

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.core.auth import get_current_user, get_current_admin

PATCH_DB = "app.api.v2.notification.notifications.get_database"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-63: GET /notification/user — 정상 조회 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_get_user_notifications_success():
    """인증된 사용자의 알림 리스트 → 200."""
    mock_db = AsyncMock()
    mock_db.notifications.count_documents = AsyncMock(return_value=1)

    # find().sort().skip().limit().to_list() 체인 모킹
    mock_cursor = MagicMock()
    mock_cursor.sort = MagicMock(return_value=mock_cursor)
    mock_cursor.skip = MagicMock(return_value=mock_cursor)
    mock_cursor.limit = MagicMock(return_value=mock_cursor)
    mock_cursor.to_list = AsyncMock(return_value=[
        {
            "from_id": "admin1",
            "to_id": "testuser1",
            "sent_time": "2024-01-01T00:00:00+09:00",
            "message": "테스트 알림",
            "status": 0,
        }
    ])
    mock_db.notifications.find = MagicMock(return_value=mock_cursor)

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/notification/user")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == 200
    assert "total_count" in data["data"]
    assert "content" in data["data"]


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-64: GET /notification/user — 잘못된 sort 값 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_get_user_notifications_invalid_sort_returns_422():
    """sort=invalid → 422."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with TestClient(app) as client:
        response = client.get("/notification/user?sort=invalid")

    app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-65: GET /notification/user — 허용되지 않은 파라미터 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_get_user_notifications_unexpected_param_returns_400():
    """허용되지 않은 쿼리 파라미터 → 400."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with TestClient(app) as client:
        response = client.get("/notification/user?unknown=abc")

    app.dependency_overrides.clear()

    assert response.status_code == 400


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-66: GET /notification/count/user — 읽지 않은 알림 수 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_get_notification_count_user_success():
    """인증된 사용자의 읽지 않은 알림 수 → 200."""
    mock_db = AsyncMock()
    mock_db.notifications.count_documents = AsyncMock(return_value=3)

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/notification/count/user")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["data"]["new_notification_count"] == 3


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-67: GET /notification/user/read — 알림 읽음 처리 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_user_notification_read_success():
    """인증된 사용자의 모든 알림 읽음 처리 → 200."""
    mock_db = AsyncMock()
    mock_db.notifications.update_many = AsyncMock()

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/notification/user/read")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-68: GET /notification/count/admin — 관리자 읽지 않은 알림 수 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_get_notification_count_admin_success():
    """인증된 관리자의 읽지 않은 알림 수 → 200."""
    mock_db = AsyncMock()
    mock_db.notifications.count_documents = AsyncMock(return_value=5)

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.get("/notification/count/admin")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["data"]["new_notification_count"] == 5
