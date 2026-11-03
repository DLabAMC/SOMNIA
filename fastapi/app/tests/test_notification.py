import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
from app.main import app
from app.core.auth import get_current_admin

client = TestClient(app)


@patch("app.api.v2.notification.notifications.get_database")
def test_send_notification_success(mock_get_database):
    """알림 전송 성공 → 200."""
    mock_db = AsyncMock()
    mock_db.admins.find_one.return_value = {"login_id": "admin12"}
    mock_db.users.find_one.return_value = {"login_id": "user123"}
    mock_db.notifications.insert_one.return_value = None
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin12"}
    try:
        response = client.post(
            "/notification",
            json={
                "from_id": "admin12",
                "to_id": "user123",
                "message": "알림 내용이 여기에 들어갑니다."
            }
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == 200
    assert data["message"] == "OK"


def test_send_notification_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    response = client.post(
        "/notification",
        json={
            "from_id": "admin12",
            "to_id": "user123",
            "message": "알림 내용이 여기에 들어갑니다."
        }
    )
    assert response.status_code == 401
    data = response.json()
    assert data["detail"]["status"] == 401
    assert data["detail"]["error"]["code"] == "TOKEN_MISSING"


@patch("app.api.v2.notification.notifications.get_database")
def test_send_notification_admin_not_found(mock_get_database):
    """존재하지 않는 발신자 → 404."""
    mock_db = AsyncMock()
    mock_db.admins.find_one.return_value = None
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin12"}
    try:
        response = client.post(
            "/notification",
            json={
                "from_id": "admin12",
                "to_id": "user123",
                "message": "알림 내용이 여기에 들어갑니다."
            }
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    data = response.json()
    assert data["status"] == 404
    assert data["error"]["code"] == "NOT_FOUND"


@patch("app.api.v2.notification.notifications.get_database")
def test_send_notification_user_not_found(mock_get_database):
    """존재하지 않는 수신자 → 404."""
    mock_db = AsyncMock()
    mock_db.admins.find_one.return_value = {"login_id": "admin12"}
    mock_db.users.find_one.return_value = None
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin12"}
    try:
        response = client.post(
            "/notification",
            json={
                "from_id": "admin12",
                "to_id": "invali",
                "message": "알림 내용이 여기에 들어갑니다."
            }
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    data = response.json()
    assert data["status"] == 404
    assert data["error"]["code"] == "NOT_FOUND"
