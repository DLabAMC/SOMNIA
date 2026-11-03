from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from fastapi.responses import JSONResponse
from redis import Redis
from typing import Optional
import logging

from app.utils.jwt_utils import verify_token
from app.schemas.response import ErrorDetail, BaseErrorResponse
from app.core.config import REDIS_HOST, REDIS_PORT, REDIS_PASSWORD

logger = logging.getLogger(__name__)

redis_conn = Redis(
    host=REDIS_HOST, port=REDIS_PORT, password=REDIS_PASSWORD, decode_responses=True
)

oauth2_scheme_user = OAuth2PasswordBearer(tokenUrl="/login/user", auto_error=False)
oauth2_scheme_admin = OAuth2PasswordBearer(tokenUrl="/login/admin", auto_error=False)


async def get_current_user(token: Optional[str] = Depends(oauth2_scheme_user)) -> dict:
    """
    사용자 전체 정보를 반환합니다.
    - 토큰 미제공: 401
    - 토큰 만료/무효: verify_token()이 던지는 401을 그대로 재전파
    - user_id 없음: 400
    - 그 외 예기치 못한 오류: 500
    """
    try:
        # 토큰 미제공
        if not token:
            error_detail = ErrorDetail(code="TOKEN_MISSING", message="로그인 후 접근해주세요.")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                # 401 에러 반환 - 251016 수정
                detail=BaseErrorResponse(
                    status=401, message="Unauthorized", error=error_detail
                ).dict(),
            )

        # 토큰 검증 (만료/무효 시 verify_token이 HTTPException 401을 던짐)
        payload = verify_token(token)
        user_id = payload.get("user_id")

        # 토큰 페이로드 불일치
        if user_id is None:
            error_detail = ErrorDetail(code="TOKEN_MISMATCH", message="잘못된 접근입니다.")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=BaseErrorResponse(
                    status=400, message="Bad Request", error=error_detail
                ).dict(),
            )

        # [선택] 세션 단일화 체크(현재는 비활성화)
        # stored_token = redis_conn.get(f"user_session:{user_id}")
        # if stored_token is None or stored_token != token:
        #     error_detail = ErrorDetail(code="SESSION_INVALID", message="세션이 만료되었거나 다른 기기에서 로그인되었습니다.")
        #     raise HTTPException(
        #         status_code=status.HTTP_401_UNAUTHORIZED,
        #         detail=BaseErrorResponse(status=401, message="Session Expired", error=error_detail).dict(),
        #     )

        return payload

    except HTTPException as he:
        raise he
    except Exception as e:
        logger.exception("Unexpected error in get_current_user")
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=BaseErrorResponse(
                status=500, message="An error occurred", error=error_detail
            ).dict(),
        )


async def get_current_admin(token: Optional[str] = Depends(oauth2_scheme_admin)) -> dict:
    """
    관리자 전체 정보를 반환합니다.
    - 토큰 미제공: 401
    - 토큰 만료/무효: verify_token()이 던지는 401을 그대로 재전파
    - admin_id 없음: 400
    - 그 외 예기치 못한 오류: 500
    """
    try:
        if not token:
            error_detail = ErrorDetail(code="TOKEN_MISSING", message="로그인 후 접근해주세요.")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=BaseErrorResponse(
                    status=401, message="Unauthorized", error=error_detail
                ).dict(),
            )

        payload = verify_token(token)

        if payload.get("admin_id") is None:
            error_detail = ErrorDetail(code="TOKEN_MISMATCH", message="잘못된 접근입니다.")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=BaseErrorResponse(
                    status=400, message="Bad Request", error=error_detail
                ).dict(),
            )

        return payload

    except HTTPException as he:
        raise he
    except Exception as e:
        logger.exception("Unexpected error in get_current_admin")
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=BaseErrorResponse(
                status=500, message="An error occurred", error=error_detail
            ).dict(),
        )


def store_user_session(user_id: str, token: str):
    """
    사용자 로그인 성공 시 세션 토큰을 Redis에 저장(24시간).
    """
    logger.debug("store_user_session(): user_id=%s", user_id)
    redis_conn.setex(f"user_session:{user_id}", 86400, token)  # 24h
    stored_token = redis_conn.get(f"user_session:{user_id}")
    if stored_token is None:
        logger.error("[Redis] setex 실패: user_session:%s", user_id)
    else:
        logger.info("[Redis] 저장됨: user_session:%s", user_id)


def logout_user(user_id: str):
    """
    사용자 로그아웃 시 Redis에서 해당 세션 제거
    """
    redis_conn.delete(f"user_session:{user_id}")
