"""
app/services/auth_service.py — authenticate_user / login_user 유닛 테스트
DB는 AsyncMock으로 모킹하여 실제 MongoDB 없이 실행 가능.
"""
import pytest
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException

from app.utils.password_utils import hash_password


# ── 공통 픽스처 ───────────────────────────────────────────────────────────────

VALID_PW = "Test1234!"
HASHED_PW = hash_password(VALID_PW)

MOCK_USER = {
    "_id": "user001",
    "login_id": "testuser",
    "login_pw": HASHED_PW,
}


# ── authenticate_user ─────────────────────────────────────────────────────────

class TestAuthenticateUser:

    @pytest.mark.asyncio
    async def test_success_returns_user(self):
        """올바른 자격증명 → user 딕셔너리 반환."""
        from app.services.auth_service import authenticate_user
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER

        result = await authenticate_user(mock_db, "testuser", VALID_PW)

        assert result["login_id"] == "testuser"

    @pytest.mark.asyncio
    async def test_user_not_found_raises_401(self):
        """DB에 없는 사용자 → 401."""
        from app.services.auth_service import authenticate_user
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = None

        with pytest.raises(HTTPException) as exc_info:
            await authenticate_user(mock_db, "nouser", VALID_PW)

        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_wrong_password_raises_401(self):
        """비밀번호 불일치 → 401."""
        from app.services.auth_service import authenticate_user
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER

        with pytest.raises(HTTPException) as exc_info:
            await authenticate_user(mock_db, "testuser", "WrongPw1!")

        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_returned_user_has_required_fields(self):
        """반환된 user 딕셔너리에 필수 키(_id, login_id) 포함 여부."""
        from app.services.auth_service import authenticate_user
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER

        result = await authenticate_user(mock_db, "testuser", VALID_PW)

        assert "_id" in result
        assert "login_id" in result

    @pytest.mark.asyncio
    async def test_find_one_called_with_login_id(self):
        """db.users.find_one 이 login_id로 조회하는지 확인."""
        from app.services.auth_service import authenticate_user
        mock_db = AsyncMock()
        mock_db.users.find_one.return_value = MOCK_USER

        await authenticate_user(mock_db, "testuser", VALID_PW)

        mock_db.users.find_one.assert_called_once_with({"login_id": "testuser"})


# ── login_user ────────────────────────────────────────────────────────────────

class TestLoginUser:

    @pytest.mark.asyncio
    async def test_returns_token_response(self):
        """login_user 성공 시 access_token, token_type 포함한 dict 반환."""
        from app.services.auth_service import login_user

        with patch("app.services.auth_service.get_database") as mock_get_db, \
             patch("app.services.auth_service.authenticate_user") as mock_auth:

            mock_db = AsyncMock()
            mock_get_db.return_value = mock_db
            mock_auth.return_value = MOCK_USER

            result = await login_user("testuser", VALID_PW)

        assert "access_token" in result
        assert result["token_type"] == "bearer"

    @pytest.mark.asyncio
    async def test_access_token_is_string(self):
        """반환된 access_token 이 문자열인지 확인."""
        from app.services.auth_service import login_user

        with patch("app.services.auth_service.get_database") as mock_get_db, \
             patch("app.services.auth_service.authenticate_user") as mock_auth:

            mock_db = AsyncMock()
            mock_get_db.return_value = mock_db
            mock_auth.return_value = MOCK_USER

            result = await login_user("testuser", VALID_PW)

        assert isinstance(result["access_token"], str)
        assert len(result["access_token"]) > 0

    @pytest.mark.asyncio
    async def test_propagates_401_on_bad_credentials(self):
        """authenticate_user 가 401을 raise 하면 login_user 도 전파."""
        from app.services.auth_service import login_user

        with patch("app.services.auth_service.get_database") as mock_get_db, \
             patch("app.services.auth_service.authenticate_user") as mock_auth:

            mock_db = AsyncMock()
            mock_get_db.return_value = mock_db
            mock_auth.side_effect = HTTPException(
                status_code=401, detail="Invalid login credentials"
            )

            with pytest.raises(HTTPException) as exc_info:
                await login_user("testuser", "wrong")

        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_get_database_is_called(self):
        """login_user 내에서 get_database 호출 여부 확인."""
        from app.services.auth_service import login_user

        with patch("app.services.auth_service.get_database") as mock_get_db, \
             patch("app.services.auth_service.authenticate_user") as mock_auth:

            mock_db = AsyncMock()
            mock_get_db.return_value = mock_db
            mock_auth.return_value = MOCK_USER

            await login_user("testuser", VALID_PW)

        mock_get_db.assert_called_once()
