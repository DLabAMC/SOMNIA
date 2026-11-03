from fastapi import APIRouter, HTTPException
from app.core.database.db_manager import get_database
from app.core.auth import store_user_session

from app.schemas.availability import MissingField, NotFoundField, FailedField, InvalidField
from app.schemas.response import BaseResponse, BaseErrorResponse, MissingErrorResponse, NotFoundErrorResponse, FailedErrorResponse, InvalidErrorResponse, ErrorDetail
from app.schemas.users import UserLogin
import pytz
from datetime import datetime
from app.utils.password_utils import validate_password, hash_password, check_password
from app.utils.jwt_utils import create_access_token

from fastapi.responses import JSONResponse
from fastapi import status
import re

router = APIRouter()


@router.post("/user")
async def login_user(user: UserLogin):
    """
    사용자 로그인 API.
    """    
    login_id = user.login_id
    login_pw = user.login_pw

    # 아이디 생성 규칙을 위한 정규 표현식 (영어 대소문자, 숫자만, 5~20자)
    ID_REGEX = r'^[a-zA-Z0-9]{5,20}$'

    # 아이디나 비밀번호가 누락되었을 때 처리
    if not login_id or not login_pw:
        missing_fields = []
        if not login_id:
            missing_fields.append("login_id")
        if not login_pw:
            missing_fields.append("login_pw")

        if "login_id" in missing_fields and "login_pw" in missing_fields:
            message = "필수 입력 값인 아이디와 비밀번호가 제공되지 않았습니다."
        elif "login_id" in missing_fields:
            message = "필수 입력 값인 아이디가 제공되지 않았습니다."
        elif "login_pw" in missing_fields:
            message = "필수 입력 값인 비밀번호가 제공되지 않았습니다."

        error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
    
    # 아이디 유효성 검사
    if not re.match(ID_REGEX, login_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

    try:
        # db에서 사용자 검색
        db = await get_database()
        user_data = await db.users.find_one({"login_id": login_id})
        if user_data is None:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 아이디입니다.", details=NotFoundField(notfound_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # 비밀번호 유효성 검사
        if not validate_password(login_pw):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="비밀번호 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 비밀번호 검증
        if not check_password(login_pw, user_data["login_pw"]) :
            error_detail = ErrorDetail(code="AUTHENTICATION_FAILED", message="비밀번호가 틀렸습니다.", details = FailedField(failed_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content=FailedErrorResponse(status=401, message="Unauthorized", error=error_detail).dict())

        # JWT 토큰 생성
        token_data = {"user_id": login_id}
        access_token = create_access_token(data=token_data)
        
        # ✅ Redis에 세션 저장 (로그 추가)
        print(f"[DEBUG] store_user_session 호출: user_id={login_id}, token={access_token}")
        store_user_session(login_id, access_token)

        return BaseResponse(status=200, message="OK", data = {"token": access_token, "token_type": "bearer"})

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    
@router.post("/admin")
async def login_admin(admin: UserLogin):
    """
    관리자 로그인 API.
    """    
    login_id = admin.login_id
    login_pw = admin.login_pw
    
    # 아이디 생성 규칙을 위한 정규 표현식 (영어 대소문자, 숫자만, 5~20자)
    ID_REGEX = r'^[a-zA-Z0-9]{5,20}$'

    # 아이디나 비밀번호가 누락되었을 때 처리
    if not login_id or not login_pw:
        missing_fields = []
        if not login_id:
            missing_fields.append("login_id")
        if not login_pw:
            missing_fields.append("login_pw")

        if "login_id" in missing_fields and "login_pw" in missing_fields:
            message = "필수 입력 값인 아이디와 비밀번호가 제공되지 않았습니다."
        elif "login_id" in missing_fields:
            message = "필수 입력 값인 아이디가 제공되지 않았습니다."
        elif "login_pw" in missing_fields:
            message = "필수 입력 값인 비밀번호가 제공되지 않았습니다."

        error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
    
    # 아이디 유효성 검사
    if not re.match(ID_REGEX, login_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

    try:
        # db에서 사용자 검색
        db = await get_database()
        admin_data = await db.admins.find_one({"login_id": login_id})
        if admin_data is None:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 아이디입니다.", details=NotFoundField(notfound_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
          
        # 비밀번호 유효성 검사
        if not validate_password(login_pw):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="비밀번호 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 비밀번호 검증
        if not check_password(login_pw, admin_data["login_pw"]) :
            error_detail = ErrorDetail(code="AUTHENTICATION_FAILED", message="비밀번호가 틀렸습니다.", details = FailedField(failed_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content=FailedErrorResponse(status=401, message="Unauthorized", error=error_detail).dict())

        # JWT 토큰 생성
        token_data = {"admin_id": login_id}
        access_token = create_access_token(data=token_data)

        return BaseResponse(status=200, message="OK", data = {"token": access_token, "token_type": "bearer"})

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  