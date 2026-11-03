"""
System-Level Verification Tests
================================
Target  : Live Docker stack  (fastapi container, localhost:8000)
Requires: docker-compose up  (fastapi + mongo + redis all running)
Execution:
    docker-compose exec fastapi python -m pytest app/tests/test_system.py -v

Requirements Covered:
    RQ-SYS-03  Invalid file upload rejection
    RQ-SYS-04  Token expiry and re-login flow (token validation layer)

Requirements Requiring Manual Test:
    RQ-SYS-01  Full submission workflow (needs actual sleep algorithm .py files)
    RQ-SYS-02  Concurrent submission handling (needs load tooling)

Note: Redis session check is currently DISABLED in auth.py (commented out).
      Therefore a valid non-expired JWT with correct secret passes auth
      without needing a live Redis session — this is by design for testing.
"""

import io
import os
import jwt
import httpx
import pytest
from datetime import datetime, timedelta

BASE_URL = "http://localhost:8000"
SECRET_KEY = os.environ["SECRET_KEY"]  # must match the running API .env
ALGORITHM = "HS256"


# ── Helper ────────────────────────────────────────────────────────────────────

def make_valid_user_token(user_id: str = "sys_test_user") -> str:
    """유효한(만료되지 않은) 사용자 JWT 생성."""
    return jwt.encode(
        {
            "user_id": user_id,
            "exp": datetime.utcnow() + timedelta(hours=1),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def make_expired_user_token(user_id: str = "sys_test_user") -> str:
    """만료된 사용자 JWT 생성."""
    return jwt.encode(
        {
            "user_id": user_id,
            "exp": datetime.utcnow() - timedelta(hours=1),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


# ── RQ-SYS-04: Token Validation ───────────────────────────────────────────────

class TestTokenValidation:
    """RQ-SYS-04 — Token expiry and re-login flow."""

    def test_no_token_returns_401_token_missing(self):
        """토큰 미제공 → 401 + TOKEN_MISSING.

        RQ-SYS-04: 미인증 상태에서 보호된 엔드포인트 접근 차단 검증.
        """
        with httpx.Client() as client:
            response = client.get(
                f"{BASE_URL}/submit/list", params={"sort": "desc"}
            )
        assert response.status_code == 401
        data = response.json()
        assert data["detail"]["status"] == 401
        assert data["detail"]["error"]["code"] == "TOKEN_MISSING"

    def test_expired_token_returns_401(self):
        """만료된 JWT → 401.

        RQ-SYS-04: 토큰 만료 후 접근 차단 검증.
        재로그인 없이는 API 접근 불가함을 확인.
        """
        expired_token = make_expired_user_token()
        with httpx.Client() as client:
            response = client.get(
                f"{BASE_URL}/submit/list",
                headers={"Authorization": f"Bearer {expired_token}"},
                params={"sort": "desc"},
            )
        assert response.status_code == 401
        assert response.json()["detail"] == "Token expired"

    def test_malformed_token_returns_401(self):
        """형식이 잘못된 토큰 → 401.

        RQ-SYS-04: 위변조 토큰 차단 검증.
        """
        with httpx.Client() as client:
            response = client.get(
                f"{BASE_URL}/submit/list",
                headers={"Authorization": "Bearer invalid.token.here"},
                params={"sort": "desc"},
            )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid token"

    def test_valid_token_passes_auth_layer(self):
        """유효한 JWT → 인증 통과 (401 아님).

        RQ-SYS-04: 유효 토큰으로 정상 접근 가능 검증.
        (Redis 세션 체크 비활성화 상태이므로 DB 없이 통과 가능)
        """
        valid_token = make_valid_user_token()
        with httpx.Client() as client:
            response = client.get(
                f"{BASE_URL}/submit/list",
                headers={"Authorization": f"Bearer {valid_token}"},
                params={"sort": "desc"},
            )
        # 401이 아니면 인증 레이어는 통과한 것 (DB 없어서 500 가능하지만 401은 아님)
        assert response.status_code != 401

    def test_admin_no_token_returns_401_token_missing(self):
        """관리자 토큰 미제공 → 401 + TOKEN_MISSING."""
        with httpx.Client() as client:
            response = client.get(f"{BASE_URL}/admin/profile")
        assert response.status_code == 401
        assert response.json()["detail"]["error"]["code"] == "TOKEN_MISSING"


# ── RQ-SYS-03: Invalid File Rejection ────────────────────────────────────────

class TestInvalidFileRejection:
    """RQ-SYS-03 — Invalid file upload rejection."""

    def test_python_file_without_main_function_rejected(self):
        """main() 함수 없는 .py 파일 → 검증 거부 메시지.

        RQ-SYS-03: 필수 코드 구조가 없는 파일 제출 차단 검증.
        """
        valid_token = make_valid_user_token()
        bad_code = b"def helper():\n    return 42\n\nx = 1 + 1\n"

        with httpx.Client() as client:
            response = client.post(
                f"{BASE_URL}/submit/validation",
                headers={"Authorization": f"Bearer {valid_token}"},
                files={"main_py": ("main.py", io.BytesIO(bad_code), "text/plain")},
            )

        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == 422
        err_msg = (data.get("error") or {}).get("message", "")
        assert "main" in err_msg.lower()

    def test_empty_python_file_rejected(self):
        """빈 .py 파일 → main() 없음으로 거부.

        RQ-SYS-03: 빈 파일 제출 시 적절한 오류 반환 검증.
        """
        valid_token = make_valid_user_token()

        with httpx.Client() as client:
            response = client.post(
                f"{BASE_URL}/submit/validation",
                headers={"Authorization": f"Bearer {valid_token}"},
                files={"main_py": ("main.py", io.BytesIO(b""), "text/plain")},
            )

        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == 422
        assert "error" in data
        assert (data.get("error") or {}).get("message")


# ── RQ-SYS-01 / RQ-SYS-02: Manual Tests ─────────────────────────────────────

@pytest.mark.skip(
    reason=(
        "Manual test required.\n"
        "Procedure (RQ-SYS-01 — Full Submission Workflow):\n"
        "  1. POST /login/user  {login_id, login_pw}  → access_token\n"
        "  2. POST /submit  (multipart/form-data)  with valid main.py + .npy data\n"
        "     Form fields: submit_title, submit_description, input_var_list,\n"
        "                  output_var_list, selected_subgroups, sampling_mode\n"
        "  3. GET /submit/list  → verify progress_status == 1 (in progress)\n"
        "  4. Wait for RQ worker to complete job\n"
        "  5. GET /submit/list  → verify progress_status == 2 (done)\n"
        "  6. GET /submit_detail/{submit_num}  → verify metrics populated\n"
        "Expected: status=200, metrics (accuracy, kappa, etc.) present in response.\n"
        "Evidence: Attach screenshot/log to verification package."
    )
)
def test_full_submission_workflow_rq_sys_01():
    """RQ-SYS-01: 전체 제출 워크플로우 (수동 테스트)."""
    pass


@pytest.mark.skip(
    reason=(
        "Manual test required.\n"
        "Procedure (RQ-SYS-02 — Concurrent Submissions):\n"
        "  1. Login as user_A and user_B separately → token_A, token_B\n"
        "  2. Submit simultaneously from both sessions\n"
        "  3. Verify each gets unique submit_num\n"
        "  4. Verify user_A cannot see user_B's submissions via GET /submit/list\n"
        "Expected: no data corruption, no cross-user data leakage.\n"
        "Evidence: Attach API response logs to verification package."
    )
)
def test_concurrent_submissions_rq_sys_02():
    """RQ-SYS-02: 동시 제출 처리 (수동 테스트)."""
    pass
