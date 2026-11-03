"""
app/utils/jwt_utils.py — create_access_token / verify_token 테스트
의존성: pyjwt, fastapi (HTTPException)
"""
import pytest
from datetime import timedelta
from unittest.mock import patch
from fastapi import HTTPException

from app.utils.jwt_utils import create_access_token, verify_token


class TestCreateAccessToken:

    def test_returns_string(self):
        token = create_access_token({"user_id": "u001"})
        assert isinstance(token, str)
        assert len(token) > 0

    def test_payload_user_id_preserved(self):
        token = create_access_token({"user_id": "u001"})
        payload = verify_token(token)
        assert payload["user_id"] == "u001"

    def test_payload_admin_id_preserved(self):
        token = create_access_token({"admin_id": "admin01"})
        payload = verify_token(token)
        assert payload["admin_id"] == "admin01"

    def test_exp_field_present(self):
        token = create_access_token({"user_id": "u001"})
        import jwt as pyjwt
        from app.core.config import SECRET_KEY, ALGORITHM
        payload = pyjwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        assert "exp" in payload

    def test_custom_expires_delta(self):
        """짧은 만료 시간이 정상 인코딩되는지 확인."""
        token = create_access_token({"user_id": "u001"}, expires_delta=timedelta(minutes=5))
        payload = verify_token(token)
        assert payload["user_id"] == "u001"

    def test_multiple_fields_in_payload(self):
        data = {"user_id": "u001", "role": "user", "name": "홍길동"}
        token = create_access_token(data)
        payload = verify_token(token)
        assert payload["role"] == "user"
        assert payload["name"] == "홍길동"


class TestVerifyToken:

    def test_valid_token_returns_payload(self):
        token = create_access_token({"user_id": "u001"})
        payload = verify_token(token)
        assert payload["user_id"] == "u001"

    def test_invalid_token_raises_401(self):
        with pytest.raises(HTTPException) as exc_info:
            verify_token("this.is.not.a.valid.token")
        assert exc_info.value.status_code == 401

    def test_tampered_token_raises_401(self):
        token = create_access_token({"user_id": "u001"})
        tampered = token[:-4] + "XXXX"
        with pytest.raises(HTTPException) as exc_info:
            verify_token(tampered)
        assert exc_info.value.status_code == 401

    def test_expired_token_raises_401(self):
        """이미 만료된 토큰은 401."""
        token = create_access_token(
            {"user_id": "u001"},
            expires_delta=timedelta(seconds=-1)
        )
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token)
        assert exc_info.value.status_code == 401

    def test_empty_string_raises_401(self):
        with pytest.raises(HTTPException) as exc_info:
            verify_token("")
        assert exc_info.value.status_code == 401
