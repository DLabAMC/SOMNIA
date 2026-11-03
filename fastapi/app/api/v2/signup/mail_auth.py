import random
import string
from fastapi import APIRouter, HTTPException, BackgroundTasks, Form
from pydantic import EmailStr
from app.services.email_service import send_email  # 이메일 발송 서비스 임포트
from datetime import datetime, timedelta
from app.schemas.verification import EmailVerificationRequest
from app.core.database.db_manager import get_database
from app.schemas.response import BaseResponse, BaseErrorResponse, MissingErrorResponse, InvalidErrorResponse, DuplicateErrorResponse, ErrorDetail
from app.schemas.availability import MissingField, InvalidField, DuplicateField, recommendationMessage
import pytz
import re
from fastapi.responses import JSONResponse
from fastapi import status

router = APIRouter()

def generate_verification_code(length=6):
    return ''.join(random.choices(string.digits, k=length))


@router.post("")
async def send_verification_code(request: EmailVerificationRequest, background_tasks: BackgroundTasks):
    """
    이메일 인증번호 발송 API
    """
    try:
        email = request.email

        # 이메일 누락
        if not email:
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message="필수 입력 값인 이메일이 제공되지 않았습니다.", details = MissingField(missing_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # 이메일 형식 확인
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 이메일 중복 (이미 가입된 이메일)
        db = await get_database()
        existing_user = await db.users.find_one({"email": email})
        if existing_user:
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message="입력하신 이메일이 이미 등록되어 있습니다.", details = DuplicateField(duplicate_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())
        
        # 이미 DB에 있으면 인증번호 미발송 (= 아직 유효한 인증번호가 있음 = 이미 유효기간 내 인증번호 1회 발송함)
        existing_entry = await db.verificationCodes.find_one({"email": email})
        if existing_entry:
            error_detail = ErrorDetail(code="TOO_MANY_REQUESTS", message="인증번호가 이미 발송되었습니다.", details=recommendationMessage(recommendation="인증번호 발송 텀을 확인하세요."))
            return JSONResponse(status_code=status.HTTP_429_TOO_MANY_REQUESTS, content=BaseErrorResponse(status=429, message="Too Many Requests", error=error_detail).dict())

        # 코드 생성
        code = generate_verification_code()
        
        # 만료 시간 10분
        kst = pytz.timezone('Asia/Seoul')
        expiration_time_kst = datetime.now(kst) + timedelta(minutes=10)
        expiration_time = expiration_time_kst.astimezone(pytz.utc)

        # 데이터 삽입
        await db.verificationCodes.insert_one({"email": email, "code": code, "expires_at_time": expiration_time})

        # 이메일 발송 (백그라운드 작업으로 수행)
        background_tasks.add_task(send_email, email, "인증번호", f"인증번호: {code}")

        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  


@router.get("/test-email")
async def test_email(background_tasks: BackgroundTasks, email: EmailStr):
    try:
        background_tasks.add_task(send_email, email, "Test Email", "This is a test email from FastAPI.")
        return {"status": 200, "message": "Email sent successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))