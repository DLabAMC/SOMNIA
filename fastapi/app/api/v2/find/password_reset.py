from fastapi import APIRouter, HTTPException
from app.schemas.users import PasswordFindRequest, PasswordFindChangeRequest
from app.core.database.db_manager import get_database
from datetime import datetime
from app.utils.password_utils import validate_password, hash_password

from app.schemas.availability import MissingField, InvalidField, NotFoundField, FailedField
from app.schemas.response import BaseResponse, BaseErrorResponse, MissingErrorResponse, NotFoundErrorResponse, InvalidErrorResponse, FailedErrorResponse, ErrorDetail
import pytz
import re

from fastapi.responses import JSONResponse
from fastapi import status

router = APIRouter()

# 비밀번호 찾기
@router.post("/find")
async def find_password(request: PasswordFindRequest):
    """
    비밀번호 찾기 API.
    """
    login_id = request.login_id
    email = request.email
    is_email_verified = request.is_email_verified

    # 세 필드가 누락되었을 때 처리
    if login_id is None or email is None or is_email_verified is None: 
        missing_fields = []
        if not login_id:
            missing_fields.append("login_id")
        if not email:
            missing_fields.append("email")
        if not is_email_verified:
            missing_fields.append("is_email_verified")

        if "login_id" in missing_fields and "email" in missing_fields and "is_email_verified" in missing_fields:
            message = "필수 입력 값인 아이디, 이메일, 이메일 인증 여부가 제공되지 않았습니다."
        elif "login_id" in missing_fields and "email" in missing_fields:
            message = "필수 입력 값인 아이디와 이메일이 제공되지 않았습니다."
        elif "login_id" in missing_fields and "is_email_verified" in missing_fields:
            message = "필수 입력 값인 아이디와 이메일 인증 여부가 제공되지 않았습니다."
        elif "email" in missing_fields and "is_email_verified" in missing_fields:
            message = "필수 입력 값인 이메일과 이메일 인증 여부가 제공되지 않았습니다."
        elif "login_id" in missing_fields:
            message = "필수 입력 값인 아이디가 제공되지 않았습니다."
        elif "email" in missing_fields:
            message = "필수 입력 값인 이메일이 제공되지 않았습니다."
        elif "is_email_verified" in missing_fields:
            message = "필수 입력 값인 이메일 인증 여부가 제공되지 않았습니다."

        error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

    # 이메일 형식 확인
    if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
    
    try : 
        if is_email_verified == 1:
            db = await get_database()
            user = await db.users.find_one({"login_id": login_id, "email": email})

            if user is None:
                error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 회원입니다.", details=NotFoundField(notfound_fields=["login_id", "email"]))
                return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        else:
            error_detail = ErrorDetail(code="AUTHENTICATION_FAILED", message="이메일이 인증되지 않았습니다.", details = FailedField(failed_fields=["is_email_verified"]))
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content=FailedErrorResponse(status=401, message="Unauthorized", error=error_detail).dict()) # 인증되지 않은 이메일_
        
        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )   


# 비밀번호 변경
@router.patch("/find")
async def change_password(request: PasswordFindChangeRequest):
    """
    비밀번호 찾기 후 비밀번호 재설정 API.
    """
    login_id = request.login_id
    new_password = request.new_password

    # 아이디나 새 비밀번호가 누락되었을 때 처리
    if login_id is None or new_password is None:
        missing_fields = []
        if not login_id:
            missing_fields.append("login_id")
        if not new_password:
            missing_fields.append("new_password")

        if "login_id" in missing_fields and "new_password" in missing_fields:
            message = "필수 입력 값인 아이디와 새 비밀번호가 제공되지 않았습니다."
        elif "login_id" in missing_fields:
            message = "필수 입력 값인 아이디가 제공되지 않았습니다."
        elif "new_password" in missing_fields:
            message = "필수 입력 값인 새 비밀번호가 제공되지 않았습니다."

        error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())


    try :
        db = await get_database()
        user = await db.users.find_one({"login_id": login_id})

        if user is None:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 회원입니다.", details=NotFoundField(notfound_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        # 비밀번호 유효성 검사
        if not validate_password(new_password):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="새 비밀번호 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["new_password"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 새로운 비밀번호 암호화 및 업데이트
        hashed_new_password = hash_password(new_password)
        kst = pytz.timezone('Asia/Seoul')
        await db.users.update_one(
            {"_id": user["_id"]},
            {"$set": {"login_pw": hashed_new_password, "recent_modify_time": datetime.now(kst).isoformat()}}
        )

        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  