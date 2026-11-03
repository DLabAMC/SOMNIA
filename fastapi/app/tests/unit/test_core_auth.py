"""
app/core/auth.py — get_current_user / get_current_admin / store_user_session / logout_user 테스트
Redis 연결은 모킹. verify_token 은 실제 함수 사용 (jwt_utils 테스트와 연계).
"""
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from fastapi import HTTPException

from app.utils.jwt_utils import create_access_token


# ── 헬퍼 ─────────────────────────────────────────────────────────────────────

def _make_user_token(user_id="u001"):
    return create_access_token({"user_id": user_id})

def _make_admin_token(admin_id="admin01"):
    return create_access_token({"admin_id": admin_id})


# ── get_current_user ─────────────────────────────────────────────────────────

class TestGetCurrentUser:

    @pytest.mark.asyncio
    async def test_valid_token_returns_payload(self):
        """유효한 user 토큰 → payload 반환."""
        from app.core.auth import get_current_user
        token = _make_user_token("u001")
        payload = await get_current_user(token)
        assert payload["user_id"] == "u001"

    @pytest.mark.asyncio
    async def test_no_token_raises_401(self):
        """토큰 없음 → 401."""
        from app.core.auth import get_current_user
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user(None)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_empty_token_raises_401(self):
        from app.core.auth import get_current_user
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user("")
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_invalid_token_raises_401(self):
        """잘못된 토큰 → 401."""
        from app.core.auth import get_current_user
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user("bad.token.here")
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_token_without_user_id_raises_400(self):
        """admin 토큰(user_id 없음) → 400."""
        from app.core.auth import get_current_user
        admin_token = _make_admin_token("admin01")
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user(admin_token)
        assert exc_info.value.status_code == 400


# ── get_current_admin ────────────────────────────────────────────────────────

class TestGetCurrentAdmin:

    @pytest.mark.asyncio
    async def test_valid_admin_token_returns_payload(self):
        """유효한 admin 토큰 → payload 반환."""
        from app.core.auth import get_current_admin
        token = _make_admin_token("admin01")
        payload = await get_current_admin(token)
        assert payload["admin_id"] == "admin01"

    @pytest.mark.asyncio
    async def test_no_token_raises_401(self):
        from app.core.auth import get_current_admin
        with pytest.raises(HTTPException) as exc_info:
            await get_current_admin(None)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_user_token_no_admin_id_raises_400(self):
        """user 토큰(admin_id 없음) → 400."""
        from app.core.auth import get_current_admin
        user_token = _make_user_token("u001")
        with pytest.raises(HTTPException) as exc_info:
            await get_current_admin(user_token)
        assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_invalid_token_raises_401(self):
        from app.core.auth import get_current_admin
        with pytest.raises(HTTPException) as exc_info:
            await get_current_admin("totally.invalid.token")
        assert exc_info.value.status_code == 401


# ── store_user_session / logout_user ─────────────────────────────────────────

class TestUserSession:

    def test_store_session_calls_setex(self):
        """store_user_session 이 redis.setex 를 호출하는지 확인."""
        mock_redis = MagicMock()
        mock_redis.get.return_value = "token_value"

        with patch("app.core.auth.redis_conn", mock_redis):
            from app.core.auth import store_user_session
            store_user_session("u001", "token_value")

        mock_redis.setex.assert_called_once_with("user_session:u001", 86400, "token_value")

    def test_logout_calls_delete(self):
        """logout_user 가 redis.delete 를 호출하는지 확인."""
        mock_redis = MagicMock()

        with patch("app.core.auth.redis_conn", mock_redis):
            from app.core.auth import logout_user
            logout_user("u001")

        mock_redis.delete.assert_called_once_with("user_session:u001")

    def test_store_session_key_format(self):
        """세션 키가 'user_session:{user_id}' 형식인지 확인."""
        mock_redis = MagicMock()
        mock_redis.get.return_value = "tok"

        with patch("app.core.auth.redis_conn", mock_redis):
            from app.core.auth import store_user_session
            store_user_session("test_user_99", "tok")

        call_args = mock_redis.setex.call_args[0]
        assert call_args[0] == "user_session:test_user_99"
