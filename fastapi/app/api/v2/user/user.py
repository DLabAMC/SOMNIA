import random
import string
import base64

from fastapi import APIRouter, Depends, Query, Request, BackgroundTasks, File, Form, UploadFile
from app.core.database.db_manager import get_database

from app.api.v2.submit.utils_submit import save_uploaded_file
from app.services.email_service import send_email, send_contact_email
from app.schemas.response import BaseResponse, NotFoundErrorResponse, InvalidErrorResponse, MissingErrorResponse, DuplicateErrorResponse, UnexpectedErrorResponse, FailedErrorResponse, BaseErrorResponse, ErrorDetail
from app.schemas.availability import MissingField, InvalidField, NotFoundField, DuplicateField, UnexpectedField, FailedField, recommendationMessage
from app.schemas.users import UserProfileUpdate, PasswordChangeRequest, AccountQuitRequest, PendingStatusChangeRequest, FindPasswordRequest, IdCheckRequest, ConatactRequest
from app.schemas.verification import EmailVerificationRequest
import pytz
import re
import json
import os
from datetime import datetime, timedelta
from app.utils.password_utils import validate_password, hash_password, check_password
from app.core.auth import get_current_user
from typing import Optional
from app.core.auth import get_current_user, get_current_admin

from fastapi.responses import JSONResponse
from fastapi import status


router = APIRouter()

UPLOAD_DIRECTORY = "/shared/data/user_account"

# 업로드 디렉토리가 존재하지 않으면 생성
if not os.path.exists(UPLOAD_DIRECTORY):
    os.makedirs(UPLOAD_DIRECTORY)
os.chmod(UPLOAD_DIRECTORY, 0o755)

def generate_verification_code(length=6):
    return ''.join(random.choices(string.digits, k=length))


@router.post("/account")
async def create_user(
    login_id: str = Form(...),
    login_pw: str = Form(...),
    user_type: str = Form(...),
    name: str = Form(...),
    phone_number: str = Form(...),
    email: str = Form(...),
    organization: Optional[str] = Form(None),
    business_info: Optional[str] = Form(None),
    business_file: Optional[UploadFile] = File(None),  # 파일 받기
    background_tasks: BackgroundTasks = None
):
    """
    개인 회원 또는 기업 회원 정보 DB 삽입 (회원가입) API.
    """    
    try:
        logger.info(f"account API START")
        if not user_type : 
            message = f"회원 구분이 제공되지 않았습니다"
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=["user_type"]))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 비즈니스 정보 파싱
        business_info_data = None
        if business_info:
            business_info_data = json.loads(business_info)  # JSON 문자열 파싱

        user_dict = {
            "login_id": login_id,
            "login_pw": login_pw,
            "user_type": user_type,
            "name": name,
            "phone_number": phone_number,
            "email": email,
            "organization": organization,
            "business_info": business_info_data
        }

        ### 필수 필드 누락
        missing_fields = []
        
       # 공통 필드 확인
        required_common_fields = ["login_id", "login_pw", "user_type", "name", "phone_number", "email"]
        field_name = {"login_id": "아이디",
                      "login_pw": "비밀번호",
                      "user_type": "회원구분",
                      "name": "이름",
                      "phone_number":"전화번호",
                      "email": "이메일"}
        for field in required_common_fields:
            if not user_dict.get(field):
                missing_fields.append(field_name[field])

        # user_type에 따른 필드 확인
        required_business_fields = ["business_registration_number", "business_name", "business_address",  "department"] 
        buisness_field_name = {"business_registration_number": "사업자 등록번호",
                    "buisness_file": "사업자 등록증",
                    "business_address": "주소",
                    "department": "부서 및 소속"}
        if user_type == "personal":
            if not user_dict.get("organization"):
                missing_fields.append("소속")
            if user_dict.get("business_info") is not None:
                missing_fields.append("기업 정보 (개인회원에 있으면 안 되는 정보)")
        elif user_type == "business":
            if not user_dict.get("business_info"):
                missing_fields.append("기업 정보")
            else:
                # business_info 안에 필수 필드 확인
                business_info = user_dict.get("business_info", {})
                for field in required_business_fields:
                    if not business_info.get(field):
                        missing_fields.append(buisness_field_name[field])

            if not business_file:
                missing_fields.append("사업자 등록증 파일")
        
        if missing_fields : 
            message = f"필수 입력 값이 제공되지 않았습니다: [{', '.join(missing_fields)}]"
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        ### 유효성 검사
        # 아이디가 규칙을 만족하는지 검사
        ID_REGEX = r'^[a-zA-Z0-9]{5,20}$'
        if not re.match(ID_REGEX, login_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 비밀번호가 규칙을 만족하는지 검사
        if not validate_password(login_pw):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="비밀번호 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 유저명이 규칙을 만족하는지 검사
        USERNAME_REGEX = r'^[가-힣A-Za-z]{2,20}$'
        if not re.match(USERNAME_REGEX, name):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="유저명 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["name"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 전화번호가 11자리 숫자인지 검사
        PHONE_REGEX = r'^\d{11}$'  # 11자리 숫자 형식
        if not re.match(PHONE_REGEX, phone_number):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="전화번호 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["phone_number"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 이메일 형태 검사
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())


        ### 이미 가입 또는 가입 요청 상태인 회원인지
        db = await get_database()

        existing_user = await db.users.find_one({
            "$or": [
                {"login_id": login_id},
                {"phone_number": phone_number},
                {"email": email}
            ]
        })

        existing_unapproved_user = await db.unapprovedUsers.find_one({
            "$or": [
                {"login_id": login_id},
                {"phone_number": phone_number},
                {"email": email}
            ]
        })

        if existing_user:
            message = ""
            duplicate_fields = []
            if existing_user.get("login_id") == login_id:
                duplicate_fields.append("login_id")
                message = "입력하신 아이디가 이미 가입되어 있습니다."
            if existing_user.get("email") == email:
                duplicate_fields.append("email")
                message = "입력하신 이메일이 이미 가입되어 있습니다."
            if existing_user.get("phone_number") == phone_number:
                duplicate_fields.append("phone_number")
                message = "입력하신 전화번호가 이미 가입되어 있습니다."
            
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message=message, details = DuplicateField(duplicate_fields=duplicate_fields))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())
        
        if existing_unapproved_user:
            message = ""
            duplicate_fields = []
            if existing_unapproved_user.get("login_id") == login_id:
                duplicate_fields.append("login_id")
                message = "입력하신 아이디가 이미 가입 요청 중 입니다."
            if existing_unapproved_user.get("email") == email:
                duplicate_fields.append("email")
                message = "입력하신 이메일이 이미 가입 요청 중 입니다."
            if existing_unapproved_user.get("phone_number") == phone_number:
                duplicate_fields.append("phone_number")
                message = "입력하신 전화번호가 이미 가입 요청 중 입니다."
            
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message=message, details = DuplicateField(duplicate_fields=duplicate_fields))
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())

        ### 기업 회원인 경우, 서버에 파일 저장
        if user_type == "business":
            target_dir = os.path.join(UPLOAD_DIRECTORY, str(login_id))

            # 타겟 디렉토리가 존재하지 않으면 생성
            if not os.path.exists(target_dir):
                try:
                    os.makedirs(target_dir)
                except OSError as e:
                    return JSONResponse(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        content=BaseErrorResponse(status=500, message="디렉토리 생성 중 오류 발생", error=error_detail).dict()
                    )  
                
            business_file_path = await save_uploaded_file(target_dir, business_file)
            user_dict["business_info"]["business_file_path"] = business_file_path
        

        ### db.unapprovedUsers 컬렉션에 삽입
        kst = pytz.timezone('Asia/Seoul')
        user_dict["create_time"] = datetime.now(kst).isoformat() # ISO 형식 문자열로 저장
        user_dict["recent_modify_time"] = datetime.now(kst).isoformat() # ISO 형식 문자열로 저장
        user_dict["pending_status"] = 1 # 디폴트 (대기 상태)
        user_dict["login_pw"] = hash_password(user_dict["login_pw"])

        await db.unapprovedUsers.insert_one(user_dict)

        # 사용자에게 가입 대기 메일 발송 (백그라운드 작업으로 수행)
        background_tasks.add_task(send_email, email, "SOMNIA 가입 대기 메일", f"안녕하세요, {name}님.\n\nSOMNIA 플랫폼에 회원가입을 신청해주셔서 감사합니다.\n현재 회원님의 신청은 가입 대기 상태입니다.\n관리자가 정보를 확인한 후 승인 절차가 완료되면 가입이 최종 승인됩니다.")

        return BaseResponse(status=200, message="Created")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  

import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 회원 정보 조회 API
@router.get("/profile")
async def get_user_profile(user: str = Depends(get_current_user)):
    """
    사용자 마이페이지 - 회원 정보 조회 API.
    """
    try:
        user_id = user.get("user_id")  # 사용자 ID 추출
        db = await get_database()
        
        # 사용자 데이터 조회
        user_data = await db.users.find_one({"login_id": user_id})
        
        # `notifications` 컬렉션에서 `new_notification_count` 계산
        collection_names = await db.list_collection_names()
        if "notifications" in collection_names:
            new_notification_count = await db.notifications.count_documents({
                "to_id": user_id,
                "status": 0  # 읽지 않음 상태
            }) or 0  # 결과가 없으면 기본값 0
        else:
            new_notification_count = 0  # 컬렉션이 없으면 기본값 0

        # `submits` 컬렉션에서 `total_count` 계산
        if "submits" in collection_names:
            total_count_cursor = db.submits.aggregate([
                {"$match": {"user_id": user_id}},  # user_id가 일치하는 문서 필터링
                {"$project": {"submit_count": {"$size": {"$ifNull": ["$submit_list", []]}}}},  # submit_list 배열 크기 계산
                {"$group": {"_id": None, "total_count": {"$sum": "$submit_count"}}}  # 총합 계산
            ])
            total_count_result = await total_count_cursor.to_list(length=1)  # 결과를 리스트로 변환
            total_count = total_count_result[0].get("total_count", 0) if total_count_result else 0
        else:
            total_count = 0  # 컬렉션이 없으면 기본값 0

        # 데이터 구성
        return BaseResponse(status=200, message="OK", data={
            "user": {
                "user_type": user_data.get("user_type"),
                "name": user_data.get("name"),
                "phone_number": user_data.get("phone_number"),
                "email": user_data.get("email"),
                "organization": user_data.get("organization"),
                "business_info": user_data.get("business_info", {}) if user_data.get("user_type") == "business" else None
            },
            "submit": {
                "total_count": total_count,
                "new_notification_count": new_notification_count 
            }
        })
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  

# 회원 정보 수정 API - 251016 수정 ver
@router.patch("/profile")
async def update_user_profile(
    user_update: UserProfileUpdate,
    user: str = Depends(get_current_user),
):
    """
    사용자 마이페이지 - 회원 정보(이메일, 전화번호) 수정 API.
    - 이메일(new_email) 또는 전화번호(new_tel) 중 하나만 보내도 됨.
    - 보낸 값만 검증/중복체크/업데이트.
    """
    try:
        new_tel = user_update.new_tel
        new_email = user_update.new_email

        user_id = user.get("user_id")
        db = await get_database()

        # 1) 둘 다 없는 경우
        if new_tel is None and new_email is None:
            message = "필수 입력 값인 새 이메일 또는 새 전화번호가 제공되지 않았습니다."
            error_detail = ErrorDetail(
                code="MISSING_REQUIRED_FIELDS",
                message=message,
                details=MissingField(missing_fields=["new_tel", "new_email"]),
            )
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict(),
            )

        update_data = {}

        # 2) 전화번호: 값이 있을 때만 검증/중복체크
        if new_tel is not None:
            if not re.match(r"^\d{11}$", new_tel):
                error_detail = ErrorDetail(
                    code="INVALID_INPUT",
                    message="전화번호 입력값이 유효하지 않습니다.",
                    details=InvalidField(invalid_fields=["phone_number"]),
                )
                return JSONResponse(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict(),
                )

            # 자신을 제외한 중복 체크
            exists_tel = await db.users.find_one(
                {"phone_number": new_tel, "login_id": {"$ne": user_id}}
            )
            if exists_tel:
                error_detail = ErrorDetail(
                    code="ALREADY_EXISTS",
                    message="입력하신 전화번호가 이미 등록되어 있습니다.",
                    details=DuplicateField(duplicate_fields=["phone_number"]),
                )
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict(),
                )

            update_data["phone_number"] = new_tel

        # 3) 이메일: 값이 있을 때만 검증/중복체크
        if new_email is not None:
            exists_email = await db.users.find_one(
                {"email": new_email, "login_id": {"$ne": user_id}}
            )
            if exists_email:
                error_detail = ErrorDetail(
                    code="ALREADY_EXISTS",
                    message="입력하신 이메일이 이미 등록되어 있습니다.",
                    details=DuplicateField(duplicate_fields=["email"]),
                )
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict(),
                )

            update_data["email"] = new_email  # ✅ 오타 수정(전에 new_tel로 넣던 버그)

        # 4) 최근 수정 시간
        kst = pytz.timezone("Asia/Seoul")
        update_data["recent_modify_time"] = datetime.now(kst).isoformat()

        # 5) 실제 업데이트 (보낼 값이 있는 경우에만)
        if update_data:
            await db.users.update_one({"login_id": user_id}, {"$set": update_data})

        return BaseResponse(status=200, message="OK")

    except Exception as e:
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict(),
        )


@router.post("/profile/auth")
async def send_verification_code(request: EmailVerificationRequest, background_tasks: BackgroundTasks = None,
                                 user: str = Depends(get_current_user)):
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
    

# 비밀번호 변경 API (마이페이지)
@router.patch("/password")
async def change_password(request: PasswordChangeRequest, user: str = Depends(get_current_user)):
    """
    사용자 마이페이지 - 비밀번호 변경 API.
    """
    try :
        current_password = request.current_password
        new_password = request.new_password

        # 현재 비밀번호 또는 새 비밀번호 누락되었을 때 처리
        if not current_password or not new_password:
            missing_fields = []
            if not current_password:
                missing_fields.append("current_password")
            if not new_password:
                missing_fields.append("new_password")

            if "current_password" in missing_fields and "new_password" in missing_fields:
                message = "필수 입력 값인 현재 비밀번호와 새 비밀번호가 제공되지 않았습니다."
            elif "current_password" in missing_fields:
                message = "필수 입력 값인 현재 비밀번호가 제공되지 않았습니다."
            elif "new_password" in missing_fields:
                message = "필수 입력 값인 새 비밀번호가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())


        user_id = user.get("user_id")  # 사용자 ID 추출 
        db = await get_database()

        # 신규 비밀번호 유효성 검사
        if not validate_password(new_password):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="새 비밀번호 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["new_password"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 비밀번호 업데이트
        hashed_new_password = hash_password(new_password)
        kst = pytz.timezone('Asia/Seoul')
        await db.users.update_one(
            {"login_id": user_id},
            {"$set": {"login_pw": hashed_new_password, "recent_modify_time": datetime.now(kst).isoformat()}} # ISO 형식 문자열로 저장 
        )

        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    

@router.post("/password/auth")
async def send_verification_code(request: FindPasswordRequest, background_tasks: BackgroundTasks = None):
    """
    비밀번호 찾기 > 이메일 인증번호 발송 API
    """
    try:
        email = request.email
        login_id = request.login_id

        # 이메일이나 아이디가 누락되었을 때 처리
        if not email or not login_id:
            missing_fields = []
            if not email:
                missing_fields.append("email")
            if not login_id:
                missing_fields.append("login_id")

            if "email" in missing_fields and "login_id" in missing_fields:
                message = "필수 입력 값인 이메일과 아이디가 제공되지 않았습니다."
            elif "email" in missing_fields:
                message = "필수 입력 값인 이메일이 제공되지 않았습니다."
            elif "login_id" in missing_fields:
                message = "필수 입력 값인 아이디가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 이메일 형식 확인
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # DB에 있는 유저-이메일인지 확인
        db = await get_database()
        existing_user = await db.users.find_one({"email": email, "login_id": login_id})
        if not existing_user:
            error_detail = ErrorDetail(code="NOT_FOUND", message="해당 사용자가 없습니다.", details=NotFoundField(notfound_fields=["email", "login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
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
    

# 회원탈퇴 API (마이페이지)
@router.post("/account/quit")
async def account_quit(request: AccountQuitRequest, user: str = Depends(get_current_user)):
    """
    사용자 마이페이지 - 회원 탈퇴 API.
    """
    try:
        user_id = user.get("user_id")  # 사용자 ID 추출  
        db = await get_database()
        user = await db.users.find_one({"login_id": user_id})

        # 존재하지 않는 회원
        if not user:
            error_detail = ErrorDetail(code="ALREADY_EXISTS", message="존재하지 않는 회원입니다.")
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content= DuplicateErrorResponse(status=409, message="Conflict", error=error_detail).dict())

        # 비밀번호 검증
        if not check_password(request.login_pw, user["login_pw"]):
            error_detail = ErrorDetail(code="AUTHENTICATION_FAILED", message="비밀번호가 틀렸습니다.", details = FailedField(failed_fields=["login_pw"]))
            return JSONResponse(status_code=status.HTTP_401_UNAUTHORIZED, content=FailedErrorResponse(status=401, message="Unauthorized", error=error_detail).dict())

        # 회원 정보, 제출 정보, 로그, 알림 정보를 저장할 변수
        withdrawals_info = {}

        # 1. users 컬렉션에서 해당 사용자 정보 가져오기 및 withdrawals 컬렉션에 저장
        withdrawals_info["users_info"] = user  # users 정보 저장
        await db.users.delete_one({"login_id": user_id})  # users에서 삭제

        # 2. submits 컬렉션에서 해당 user_id와 일치하는 정보 가져오기 및 withdrawals 컬렉션에 저장
        submit_info = await db.submits.find({"user_id": user_id}).to_list(None)
        if submit_info:
            withdrawals_info["submits_info"] = submit_info  # submits 정보 저장
            await db.submits.delete_many({"user_id": user_id})  # submits에서 삭제
        
        # 3. logs 컬렉션에서 해당 user_id와 일치하는 정보 가져오기 및 withdrawals 컬렉션에 저장
        log_info = await db.logs.find({"user_id": user_id}).to_list(None)
        if log_info:
            withdrawals_info["logs_info"] = log_info  # logs 정보 저장
            await db.logs.delete_many({"user_id": user_id})  # logs에서 삭제
        
        # 4. notifications 컬렉션에서 해당 user_id와 일치하는 정보 가져오기 및 withdrawals 컬렉션에 저장
        notification_info = await db.notifications.find({"to_id": user_id}).to_list(None)
        if notification_info:
            withdrawals_info["notifications_info"] = notification_info  # notifications 정보 저장
            await db.notifications.delete_many({"to_id": user_id})  # notifications에서 삭제
        
        # 5. withdrawals 컬렉션에 전체 정보 저장
        if withdrawals_info:
            kst = pytz.timezone('Asia/Seoul')
            info_to_save = {
                "user_id": user_id,
                "withdrawal_time": datetime.now(kst).isoformat(),  # 탈퇴 시간 기록
                **withdrawals_info  # 나머지 정보 병합
            }
            await db.withdrawals.insert_one(info_to_save)  # withdrawals에 저장

        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    

@router.get("/list")
async def get_user_list(
    request: Request,  # 실제 전달된 파라미터 확인용
    search: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    admin: dict = Depends(get_current_admin),  # 관리자 인증
):
    """
    어드민 > 회원 리스트 API
    """
    try:
        db = await get_database()

        # 허용된 파라미터
        allowed_params = {"search", "keyword", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            logger.info(f"unexpected_fields: {unexpected_fields}")
            logger.info(f"list() : {list(map(str, unexpected_params))}")
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 파라미터 유효성 확인
        if (search and not keyword) or (not search and keyword):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="search와 keyword는 둘 다 입력되어야 합니다.", details = InvalidField(invalid_fields=["search", "keyword"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # search 값 유효성 검사
        ALLOWED_SEARCH_REACT_FIELDS = {"userId", "userName", "userTel", "userEmail"}
        if search and search not in ALLOWED_SEARCH_REACT_FIELDS:
            error_detail = ErrorDetail(code="INVALID_INPUT", message=f"search 필드는 {', '.join(ALLOWED_SEARCH_REACT_FIELDS)} 중 하나여야 합니다.", details=InvalidField(invalid_fields=["search"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # keyword 값 유효성 검사
        if keyword and len(keyword.strip()) < 2:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="keyword는 공백 제외 2자 이상이어야 합니다.", details=InvalidField(invalid_fields=["keyword"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 기본 필터 조건
        SEARCH_FIELD_MAPPING = {
            "userId": "login_id",
            "userName": "name",
            "userTel": "phone_number",
            "userEmail": "email",
        }
        filter_conditions = {}
        if search and keyword:
            if search in ALLOWED_SEARCH_REACT_FIELDS:
                mapped_field = SEARCH_FIELD_MAPPING.get(search)
                filter_conditions[mapped_field] = {"$regex": keyword, "$options": "i"}

        # 전체 데이터 개수 계산
        total_count = await db.users.count_documents(filter_conditions)
        total_pending_count = await db.unapprovedUsers.count_documents({"pending_status" : 1})

        # 데이터 페이징
        page_size = 15
        content = await db.users.find(filter_conditions).skip((page - 1) * page_size).limit(page_size).to_list(None)

        # 데이터 직렬화 및 제출 데이터 추가
        submit_content = []
        for user in content:
            # 제출 정보 통계
            user_data = await db.submits.find_one({"user_id": user["login_id"]})
            submit_status = {"progress": 0, "done": 0, "error": 0}
            total_submits = 0

            if user_data and "submit_list" in user_data:
                submit_list = user_data["submit_list"]
                total_submits = len(submit_list)  # submit_list의 총 개수 계산

                for submit in submit_list:
                    progress_status = submit.get("progress_status", -1)  # 기본값을 -1로 설정해 없는 경우엔 처리되지 않도록 함
                    if progress_status == 0:  # error
                        submit_status["error"] += 1
                    elif progress_status == 1:  # progress
                        submit_status["progress"] += 1
                    elif progress_status == 2:  # done
                        submit_status["done"] += 1

            final_user_data = {
                "user_id": user["login_id"],
                "name": user["name"],
                "user_type": user["user_type"],
                "phone_number": user["phone_number"],
                "user_submit": total_submits,
                "user_submit_detail": submit_status,
                "create_time": datetime.fromisoformat(user["approved_time"]),
                "email": user["email"],
                "membership_level": user["membership_level"]
            }

            if final_user_data["user_type"] == 'personal' :
                final_user_data["organization"] = user["organization"]
            elif final_user_data["user_type"] == 'business' :
                # 사업자 등록증 파일명 반환
                business_info = user.get("business_info", {})
                business_file_path = business_info.get("business_file_path")
                business_file_name = None
                if business_file_path:
                    business_file_name = os.path.basename(business_file_path)  # 경로의 마지막 부분 추출
                    business_info["business_file_name"] = business_file_name
                    business_info.pop("business_file_path", None)  # business_file_path 제거
                final_user_data["business_info"] = business_info

            submit_content.append(final_user_data)

        total_pages = (total_count + page_size - 1) // page_size

        # 응답 데이터 구성
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "total_pending_count": total_pending_count,
                "current_index": page,
                "total_index": total_pages,
                "content": submit_content
            }
        )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    

@router.get("/list/pending")
async def get_user_list(
    request: Request,  # 실제 전달된 파라미터 확인용
    search: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    admin: dict = Depends(get_current_admin),  # 관리자 인증
):
    """
    어드민 > 가입 대기 회원 리스트 API
    """
    try:
        db = await get_database()

        # 허용된 파라미터
        allowed_params = {"search", "keyword", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            logger.info(f"unexpected_fields: {unexpected_fields}")
            logger.info(f"list() : {list(map(str, unexpected_params))}")
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 파라미터 유효성 확인
        if (search and not keyword) or (not search and keyword):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="search와 keyword는 둘 다 입력되어야 합니다.", details = InvalidField(invalid_fields=["search", "keyword"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # search 값 유효성 검사
        ALLOWED_SEARCH_REACT_FIELDS = {"userId", "userName", "userTel", "userEmail"}
        if search and search not in ALLOWED_SEARCH_REACT_FIELDS:
            error_detail = ErrorDetail(code="INVALID_INPUT", message=f"search 필드는 {', '.join(ALLOWED_SEARCH_REACT_FIELDS)} 중 하나여야 합니다.", details=InvalidField(invalid_fields=["search"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # keyword 값 유효성 검사
        if keyword and len(keyword.strip()) < 2:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="keyword는 공백 제외 2자 이상이어야 합니다.", details=InvalidField(invalid_fields=["keyword"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # 기본 필터 조건
        SEARCH_FIELD_MAPPING = {
            "userId": "login_id",
            "userName": "name",
            "userTel": "phone_number",
            "userEmail": "email",
        }
        filter_conditions = {}
        filter_conditions["pending_status"] = 1 # 거절한 사용자 제외 (대기상태만)
        if search and keyword:
            if search in ALLOWED_SEARCH_REACT_FIELDS:
                mapped_field = SEARCH_FIELD_MAPPING.get(search)
                filter_conditions[mapped_field] = {"$regex": keyword, "$options": "i"}

        # 전체 데이터 개수 계산
        total_count = await db.users.count_documents({})
        total_pending_count = await db.unapprovedUsers.count_documents(filter_conditions)

        # 데이터 페이징
        page_size = 15
        content = await db.unapprovedUsers.find(filter_conditions).skip((page - 1) * page_size).limit(page_size).to_list(None)

        # 데이터 직렬화 및 제출 데이터 추가
        submit_content = []
        for user in content:

            final_user_data = {
                "user_id": user["login_id"],
                "name": user["name"],
                "user_type": user["user_type"],
                "phone_number": user["phone_number"],
                "create_time": datetime.fromisoformat(user["create_time"]),
                "email": user["email"]
            }

            if final_user_data["user_type"] == 'personal' :
                final_user_data["organization"] = user["organization"]
            elif final_user_data["user_type"] == 'business' :
                # 사업자 등록증 파일명 반환
                business_info = user.get("business_info", {})
                business_file_path = business_info.get("business_file_path")
                business_file_name = None
                if business_file_path:
                    business_file_name = os.path.basename(business_file_path)  # 경로의 마지막 부분 추출
                    business_info["business_file_name"] = business_file_name
                    business_info.pop("business_file_path", None)  # business_file_path 제거
                final_user_data["business_info"] = business_info

            submit_content.append(final_user_data)

        total_pages = (total_count + page_size - 1) // page_size

        # 응답 데이터 구성
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "total_pending_count": total_pending_count,
                "current_index": page,
                "total_index": total_pages,
                "content": submit_content
            }
        )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    

# 가입 승인 또는 거절 API
@router.patch("/pending")
async def update_pending_user(pending_update: PendingStatusChangeRequest, background_tasks: BackgroundTasks = None, admin: str = Depends(get_current_admin)):
    """
    관리자 가입 대기 리스트 페이지 - 가입 승인 또는 거절 API
    """
    try :
        db = await get_database()

        login_id = pending_update.login_id
        pending_status = pending_update.pending_status

        # 아이디나 가입 승인 여부가 누락되었을 때 처리
        if login_id is None or pending_status is None:
            missing_fields = []
            if not login_id:
                missing_fields.append("login_id")
            if not pending_status:
                missing_fields.append("pending_status")

            if "login_id" in missing_fields and "pending_status" in missing_fields:
                message = "필수 입력 값인 아이디와 가입 승인 여부가 제공되지 않았습니다."
            elif "login_id" in missing_fields:
                message = "필수 입력 값인 아이디가 제공되지 않았습니다."
            elif "pending_status" in missing_fields:
                message = "필수 입력 값인 가입 승인 여부가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # 유효성검사
        if pending_status not in [0, 2]:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="가입 승인 여부 입력값이 유효하지 않습니다.", details= InvalidField(invalid_fields=["pending_status"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        user_data = await db.unapprovedUsers.find_one({"login_id": login_id})
        if not user_data:
            error_detail = ErrorDetail(code="NOT_FOUND", message="해당하는 가입 대기자가 없습니다.", details=NotFoundField(notfound_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # 거절 처리
        if pending_status == 0:
            # 사용자에게 거절 메일 발송 (백그라운드 작업으로 수행)
            background_tasks.add_task(send_email, user_data['email'], "SOMNIA 가입 거절 메일", f"안녕하세요, {user_data['name']}님.\n\n귀하의 가입 요청이 거절되었습니다. 자세한 내용은 관리자에게 문의해주세요.")

            # 현재 시간 설정 (KST 기준)
            kst = pytz.timezone('Asia/Seoul')
            current_time = datetime.now(kst).isoformat() # ISO 형식 문자열로 저장 

            # 상태 업데이트
            await db.unapprovedUsers.update_one(
                {"login_id": login_id},
                {"$set": {"pending_status": 0, "recent_modify_time": current_time}}
            )

        # 승인 처리
        elif pending_status == 2:
            # 사용자에게 승인 메일 발송 (백그라운드 작업으로 수행)
            background_tasks.add_task(send_email, user_data['email'], "SOMNIA 가입 승인 메일", f"안녕하세요, {user_data['name']}님.\n\n귀하의 가입 요청이 승인되었습니다. 시스템에 로그인하여 서비스를 이용해주세요.") 

            await db.unapprovedUsers.delete_one({"login_id": login_id})

            user_data.pop("_id", None) # users 컬렉션에서 필요 X
            user_data.pop("pending_status", None) # users 컬렉션에서 필요 X
            
            # 현재 시간 설정 (KST 기준)
            kst = pytz.timezone('Asia/Seoul')
            current_time = datetime.now(kst).isoformat()

            # 추가 필드 설정
            user_data["approved_time"] = current_time
            user_data["recent_modify_time"] = current_time
            user_data["membership_level"] = "Free"  # 기본값 Free 설정 

            await db.users.insert_one(user_data)
        
        # 업데이트 성공
        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    
@router.post("/business/registration")
async def download_business_file(request: IdCheckRequest):
    """
    관리자 사용자 리스트 페이지 > 사업자 등록증 다운로드 API
    """
    try:
        login_id = request.login_id

        # 아이디가 누락되었을 때 처리
        if not login_id:
            message = "필수 입력 값인 아이디가 제공되지 않았습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # DB에 있는 유저인지 확인
        db = await get_database()
        user_data = await db.users.find_one({"login_id": login_id})
        if not user_data:
            user_data = await db.unapprovedUsers.find_one({"login_id": login_id})

        if not user_data:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 회원입니다.", details=NotFoundField(notfound_fields=["login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # business_file_path 가져오기
        business_info = user_data.get("business_info", {})
        file_path = business_info.get("business_file_path")

        if not file_path:
            error_detail = ErrorDetail(code="NOT_FOUND", message="사업자 등록증 파일 경로가 존재하지 않습니다.", details=NotFoundField(notfound_fields=["business_file_path"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # 파일 존재 여부 확인
        if not os.path.exists(file_path):
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 파일입니다.", details=NotFoundField(notfound_fields=["business_file"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # 파일을 Base64로 인코딩
        with open(file_path, "rb") as file:
            encoded_file = base64.b64encode(file.read()).decode("utf-8")

        return BaseResponse(status=200, message="OK", data={"filename": os.path.basename(file_path), "file_content": encoded_file})
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    
@router.post("/contact")
async def user_admin_contact(request: ConatactRequest, background_tasks: BackgroundTasks = None):
    """
    1:1 문의 메일 전송 API
    """
    try:
        email = request.email
        message = request.message

        # 이메일이나 메시지가 누락되었을 때 처리
        if not email or not message:
            missing_fields = []
            if not email:
                missing_fields.append("email")
            if not message:
                missing_fields.append("message")

            if "email" in missing_fields and "message" in missing_fields:
                message = "필수 입력 값인 이메일과 메시지가 제공되지 않았습니다."
            elif "email" in missing_fields:
                message = "필수 입력 값인 이메일이 제공되지 않았습니다."
            elif "message" in missing_fields:
                message = "필수 입력 값인 메시지가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # 이메일 유효성 검사
        if not re.match(r"^[^@]+@[^@]+\.[^@]+$", email):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="이메일 입력값이 유효하지 않습니다.", details=InvalidField(invalid_fields=["email"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        # 사용자 -> 관리자 메일 보내기
        background_tasks.add_task(send_contact_email, email, "SOMNIA 사용자 문의 메일", f"{message}") 
        
        return BaseResponse(status=200, message="OK")
    
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    