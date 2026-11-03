"""
app/api/v2/login/login.py — /login/user, /login/admin 엔드포인트 통합 테스트
DB는 AsyncMock으로 모킹하여 실제 MongoDB 없이 실행 가능.
"""
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock, MagicMock
from app.main import app
from app.utils.password_utils import hash_password

client = TestClient(app)

# ── 공통 픽스처 ───────────────────────────────────────────────────────────────

VALID_PW = "Test1234!"
HASHED_PW = hash_password(VALID_PW)

MOCK_USER = {
    "_id": "user001",
    "login_id": "testuser1",
    "login_pw": HASHED_PW,
}

MOCK_ADMIN = {
    "_id": "admin001",
    "login_id": "adminuser1",
    "login_pw": HASHED_PW,
}


# ── /login/user ───────────────────────────────────────────────────────────────

class TestLoginUser:

    @patch("app.api.v2.login.login.store_user_session")
    @patch("app.api.v2.login.login.get_database")
    def test_success_returns_200_and_token(self, mock_get_db, mock_store):
        """정상 로그인 → 200 + token 반환."""
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER
        mock_get_db.return_value = mock_db

        response = client.post("/login/user", json={"login_id": "testuser1", "login_pw": VALID_PW})

        assert response.status_code == 200
        data = response.json()
        assert data["data"]["token_type"] == "bearer"
        assert "token" in data["data"]

    @patch("app.api.v2.login.login.get_database")
    def test_missing_both_fields_returns_400(self, mock_get_db):
        """login_id, login_pw 모두 빈 문자열 → 400."""
        response = client.post("/login/user", json={"login_id": "", "login_pw": ""})
        assert response.status_code == 400

    @patch("app.api.v2.login.login.get_database")
    def test_missing_login_id_returns_400(self, mock_get_db):
        """login_id 누락 → 400."""
        response = client.post("/login/user", json={"login_id": "", "login_pw": VALID_PW})
        assert response.status_code == 400

    @patch("app.api.v2.login.login.get_database")
    def test_missing_login_pw_returns_400(self, mock_get_db):
        """login_pw 누락 → 400."""
        response = client.post("/login/user", json={"login_id": "testuser1", "login_pw": ""})
        assert response.status_code == 400

    @patch("app.api.v2.login.login.get_database")
    def test_invalid_id_format_returns_422(self, mock_get_db):
        """ID 형식 오류 (특수문자 포함) → 422."""
        mock_db = AsyncMock()
        mock_get_db.return_value = mock_db
        response = client.post("/login/user", json={"login_id": "ab@cd!", "login_pw": VALID_PW})
        assert response.status_code == 422

    @patch("app.api.v2.login.login.get_database")
    def test_id_too_short_returns_422(self, mock_get_db):
        """ID 4자 이하 → 422."""
        mock_db = AsyncMock()
        mock_get_db.return_value = mock_db
        response = client.post("/login/user", json={"login_id": "abc", "login_pw": VALID_PW})
        assert response.status_code == 422

    @patch("app.api.v2.login.login.get_database")
    def test_user_not_found_returns_404(self, mock_get_db):
        """DB에 없는 사용자 → 404."""
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = None
        mock_get_db.return_value = mock_db

        response = client.post("/login/user", json={"login_id": "nouser1", "login_pw": VALID_PW})
        assert response.status_code == 404

    @patch("app.api.v2.login.login.get_database")
    def test_invalid_password_format_returns_422(self, mock_get_db):
        """비밀번호 형식 오류 (규칙 미충족) → 422."""
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER
        mock_get_db.return_value = mock_db

        response = client.post("/login/user", json={"login_id": "testuser1", "login_pw": "short"})
        assert response.status_code == 422

    @patch("app.api.v2.login.login.get_database")
    def test_wrong_password_returns_401(self, mock_get_db):
        """비밀번호 불일치 → 401."""
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER
        mock_get_db.return_value = mock_db

        response = client.post("/login/user", json={"login_id": "testuser1", "login_pw": "WrongPw1!"})
        assert response.status_code == 401

    @patch("app.api.v2.login.login.store_user_session")
    @patch("app.api.v2.login.login.get_database")
    def test_success_calls_store_session(self, mock_get_db, mock_store):
        """성공 시 store_user_session 호출 여부 확인."""
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER
        mock_get_db.return_value = mock_db

        client.post("/login/user", json={"login_id": "testuser1", "login_pw": VALID_PW})

        mock_store.assert_called_once()


# ── /login/admin ──────────────────────────────────────────────────────────────

class TestLoginAdmin:

    @patch("app.api.v2.login.login.get_database")
    def test_success_returns_200_and_token(self, mock_get_db):
        """관리자 정상 로그인 → 200 + token 반환."""
        mock_db = AsyncMock()
        mock_db.admins.find_one.return_value = MOCK_ADMIN
        mock_get_db.return_value = mock_db

        response = client.post("/login/admin", json={"login_id": "adminuser1", "login_pw": VALID_PW})

        assert response.status_code == 200
        data = response.json()
        assert data["data"]["token_type"] == "bearer"
        assert "token" in data["data"]

    @patch("app.api.v2.login.login.get_database")
    def test_missing_both_fields_returns_400(self, mock_get_db):
        """login_id, login_pw 모두 빈 문자열 → 400."""
        response = client.post("/login/admin", json={"login_id": "", "login_pw": ""})
        assert response.status_code == 400

    @patch("app.api.v2.login.login.get_database")
    def test_missing_login_id_returns_400(self, mock_get_db):
        """login_id 누락 → 400."""
        response = client.post("/login/admin", json={"login_id": "", "login_pw": VALID_PW})
        assert response.status_code == 400

    @patch("app.api.v2.login.login.get_database")
    def test_invalid_id_format_returns_409(self, mock_get_db):
        """관리자 ID 형식 오류 → 409 (admin 고유 응답)."""
        mock_db = AsyncMock()
        mock_get_db.return_value = mock_db
        response = client.post("/login/admin", json={"login_id": "ab@cd!", "login_pw": VALID_PW})
        assert response.status_code == 409

    @patch("app.api.v2.login.login.get_database")
    def test_admin_not_found_returns_404(self, mock_get_db):
        """DB에 없는 관리자 → 404."""
        mock_db = AsyncMock()
        mock_db.admins.find_one.return_value = None
        mock_get_db.return_value = mock_db

        response = client.post("/login/admin", json={"login_id": "noadmin1", "login_pw": VALID_PW})
        assert response.status_code == 404

    @patch("app.api.v2.login.login.get_database")
    def test_invalid_password_format_returns_422(self, mock_get_db):
        """비밀번호 형식 오류 → 422."""
        mock_db = AsyncMock()
        mock_db.admins.find_one.return_value = MOCK_ADMIN
        mock_get_db.return_value = mock_db

        response = client.post("/login/admin", json={"login_id": "adminuser1", "login_pw": "short"})
        assert response.status_code == 422

    @patch("app.api.v2.login.login.get_database")
    def test_wrong_password_returns_401(self, mock_get_db):
        """비밀번호 불일치 → 401."""
        mock_db = AsyncMock()
        mock_db.admins.find_one.return_value = MOCK_ADMIN
        mock_get_db.return_value = mock_db

        response = client.post("/login/admin", json={"login_id": "adminuser1", "login_pw": "WrongPw1!"})
        assert response.status_code == 401

    @patch("app.api.v2.login.login.get_database")
    def test_id_too_long_returns_409(self, mock_get_db):
        """ID 21자 이상 → 409 (admin ID 형식 오류)."""
        mock_db = AsyncMock()
        mock_get_db.return_value = mock_db
        long_id = "a" * 21
        response = client.post("/login/admin", json={"login_id": long_id, "login_pw": VALID_PW})
        assert response.status_code == 409
