from fastapi import APIRouter, HTTPException
from app.core.database.db_manager import get_database
from datetime import datetime

from app.schemas.response import BaseResponse, BaseErrorResponse, InvalidErrorResponse, MissingErrorResponse, NotFoundErrorResponse, ErrorDetail
from app.schemas.availability import MissingField, InvalidField, NotFoundField
from app.schemas.users import IdFindRequest
import re
from fastapi.responses import JSONResponse
from fastapi import status

router = APIRouter()


@router.post("/find/")
async def find_id(request: IdFindRequest): 
    """
    아이디 찾기 API.
    """
    try:
        name = request.name
        email = request.email

        # 이름이나 이메일이 누락되었을 때 처리
        if name is None or email is None:
            missing_fields = []
            if not name:
                missing_fields.append("name")
            if not email:
                missing_fields.append("email")

            if "name" in missing_fields and "email" in missing_fields:
                message = "필수 입력 값인 성함과 이메일이 제공되지 않았습니다."
            elif "name" in missing_fields:
                message = "필수 입력 값인 성함이 제공되지 않았습니다."
            elif "email" in missing_fields:
                message = "필수 입력 값인 이메일이 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # 이메일 형식 확인
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        db = await get_database()

        # name과 email로 사용자 검색
        user = await db.users.find_one({"name": name, "email": email})

        if user is None:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 회원입니다.", details=NotFoundField(notfound_fields=["name", "email"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        # 아이디를 정상적으로 찾았을 경우 정상 응답
        return BaseResponse(status=200, message="OK", data={
            "login_id": user["login_id"], 
            "create_time": datetime.fromisoformat(user["approved_time"]) if user["approved_time"] else None
        })
 
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )   