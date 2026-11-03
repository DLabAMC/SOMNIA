from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import asyncio
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from app.core.database.db_manager import get_database
from app.schemas.response import (
    BaseResponse,
    BaseErrorResponse,
    MissingErrorResponse,
    DuplicateErrorResponse,
    InvalidErrorResponse,
    NotFoundErrorResponse,
    FailedErrorResponse,
    ErrorDetail,
)
from app.schemas.availability import (
    MissingField,
    InvalidField,
    DuplicateField,
    FailedField,
    NotFoundField,
)
from app.schemas.verification import VerifyCodeRequest
from app.schemas.users import IdCheckRequest, PhoneCheckRequest

router = APIRouter()
logger = logging.getLogger(__name__)

NTS_BUSINESS_STATUS_URL = "https://api.odcloud.kr/api/nts-businessman/v1/status"


class BusinessCheckRequest(BaseModel):
    business_number: str = Field(..., description="사업자등록번호 (숫자)")


@router.post("/id")
async def check_id_availability(request: IdCheckRequest):
    """
    아이디 중복 검사 API
    """
    # 아이디 생성 규칙을 위한 정규 표현식 (영어 대소문자, 숫자만, 5~20자)
    ID_REGEX = r'^[a-zA-Z0-9]{5,20}$'

    try:
        db = await get_database()

        login_id = request.login_id

        # 아이디가 빈 값인지 검사 : GET의 경우 
        if not login_id.strip():
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message="필수 입력 값인 아이디가 제공되지 않았습니다.", details = MissingField(missing_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # 아이디가 규칙을 만족하는지 검사
        if not re.match(ID_REGEX, login_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        existing_user = await db.users.find_one({"login_id": login_id})
        
        # 아이디 중복 시 ErrorResponse로 반환
        if existing_user:
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message="입력하신 아이디가 이미 등록되어 있습니다.", details = DuplicateField(duplicate_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())

        # 아이디가 사용 가능할 경우 정상 응답
        return BaseResponse(status=200, message="OK")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )   


@router.post("/tel")
async def check_tel_availability(request: PhoneCheckRequest):
    """
    전화번호 중복 검사 API
    """
    PHONE_REGEX = r'^\d{11}$'  # 11자리 숫자 형식
    
    try:
        db = await get_database()

        phone_number = request.phone_number

        # 전화번호가 빈 값인지 검사 : GET의 경우 
        if not phone_number.strip():
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message="필수 입력 값인 전화번호가 제공되지 않았습니다.", details = MissingField(missing_fields=["phone_number"]))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())


        # 전화번호가 11자리 숫자인지 검사
        if not re.match(PHONE_REGEX, phone_number):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="전화번호 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["phone_number"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 전화번호 중복 검사
        existing_user = await db.users.find_one({"phone_number": phone_number})
        
        if existing_user:
            # 중복된 전화번호일 경우
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message="입력하신 전화번호가 이미 등록되어 있습니다.", details = DuplicateField(duplicate_fields=["phone_number"]))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())
        
        # 사용 가능한 전화번호일 경우
        return BaseResponse(status=200, message="OK")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )   


@router.post("/auth")
async def verify_code(request: VerifyCodeRequest):
    """
    이메일 인증번호 확인 API
    """
    try : 
        email = request.email
        auth_number = request.auth_number

        # 이메일이나 인증번호가 누락되었을 때 처리
        if not email or not auth_number:
            missing_fields = []
            if not email:
                missing_fields.append("email")
            if not auth_number:
                missing_fields.append("auth_number")

            if "email" in missing_fields and "auth_number" in missing_fields:
                message = "필수 입력 값인 이메일과 인증번호가 제공되지 않았습니다."
            elif "email" in missing_fields:
                message = "필수 입력 값인 이메일이 제공되지 않았습니다."
            elif "auth_number" in missing_fields:
                message = "필수 입력 값인 인증번호가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 이메일이나 인증번호 형식 확인
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        if not re.match(r"^\d{6}$", auth_number):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="인증번호 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["auth_number"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        db = await get_database()
        stored_code_info = await db.verificationCodes.find_one({"email": email})

        # 이메일에 대한 인증번호 정보가 없을 때
        if not stored_code_info:
            error_detail = ErrorDetail(code="NOT_FOUND", message="해당 이메일에 대한 인증번호 정보가 없습니다.", details=NotFoundField(notfound_fields=["auth_number"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # 인증번호가 일치하는지 확인
        if stored_code_info["code"] != auth_number:
            error_detail = ErrorDetail(code="AUTHENTICATION_FAILED", message="인증번호가 틀렸습니다.", details = FailedField(failed_fields=["auth_number"]))
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content=FailedErrorResponse(status=401, message="Unauthorized", error=error_detail).dict())

        else : 
            # 인증번호가 일치하면 해당 데이터를 삭제
            db.verificationCodes.delete_one({"email": email, "code": auth_number})
            return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )


@router.post("/business")
async def check_business_number(request: BusinessCheckRequest):
    """
    사업자등록번호 상태 조회 (국세청 API 서버 프록시).
    BUSINESS_API_KEY 미설정 시 OSS/로컬 데모용으로 검증을 스킵한다.
    """
    business_number = (request.business_number or "").strip()
    digits = re.sub(r"\D", "", business_number)

    if not digits:
        error_detail = ErrorDetail(
            code="MISSING_REQUIRED_FIELDS",
            message="필수 입력 값인 사업자등록번호가 제공되지 않았습니다.",
            details=MissingField(missing_fields=["business_number"]),
        )
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=MissingErrorResponse(
                status=400, message="Bad Request", error=error_detail
            ).dict(),
        )

    if not re.match(r"^\d{10}$", digits):
        error_detail = ErrorDetail(
            code="INVALID_INPUT",
            message="사업자등록번호 입력값이 유효하지 않습니다.",
            details=InvalidField(invalid_fields=["business_number"]),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=InvalidErrorResponse(
                status=422, message="Unprocessable Entity", error=error_detail
            ).dict(),
        )

    api_key = os.getenv("BUSINESS_API_KEY", "").strip()
    if not api_key:
        return {
            "status": 200,
            "message": "OK",
            "data": {
                "is_valid": True,
                "status_message": "skipped",
                "skipped": True,
            },
        }

    def _call_nts() -> dict:
        query = urllib.parse.urlencode({"serviceKey": api_key})
        url = f"{NTS_BUSINESS_STATUS_URL}?{query}"
        body = json.dumps({"b_no": [digits]}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        payload = await asyncio.to_thread(_call_nts)
        row = (payload.get("data") or [None])[0]
        if not row:
            return {
                "status": 200,
                "message": "OK",
                "data": {
                    "is_valid": False,
                    "status_message": "Invalid response format",
                    "skipped": False,
                },
            }
        return {
            "status": 200,
            "message": "OK",
            "data": {
                "is_valid": row.get("b_stt_cd") == "01",
                "status_message": row.get("b_stt") or "",
                "skipped": False,
            },
        }
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as e:
        logger.exception("Business number check failed: %s", e)
        error_detail = ErrorDetail(
            code="EXTERNAL_API_FAILED",
            message="사업자등록번호 확인에 실패했습니다.",
            details=str(e),
        )
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=BaseErrorResponse(
                status=502, message="Bad Gateway", error=error_detail
            ).dict(),
        )
