from fastapi import APIRouter, HTTPException, Depends, Query, Request
from app.core.database.db_manager import get_database
from app.core.auth import get_current_user, get_current_admin
from app.schemas.availability import UnexpectedField, InvalidField, MissingField, NotFoundField
from app.schemas.response import BaseResponse, BaseErrorResponse, UnexpectedErrorResponse, InvalidErrorResponse, MissingErrorResponse, NotFoundErrorResponse, ErrorDetail
from app.schemas.notifications import NotificationRequest
from app.utils.date_utils import validate_date_format

from datetime import datetime
from pymongo import ASCENDING, DESCENDING
from typing import Optional
import pytz
import re

from fastapi.responses import JSONResponse
from fastapi import status

router = APIRouter()


@router.post("")
async def send_notification(
    notification_request: NotificationRequest,
    admin: str = Depends(get_current_admin)
):
    """
    어드민 > 알림 전송하기 API
    """
    try:
        from_id = notification_request.from_id
        to_id = notification_request.to_id
        message = notification_request.message

        # 아이디나 가입 승인 여부가 누락되었을 때 처리
        missing_fields = []

        if not from_id:
            missing_fields.append("from_id")
        if not to_id:
            missing_fields.append("to_id")
        if not message:
            missing_fields.append("message")


        if missing_fields:
            if len(missing_fields) == 3:
                message = "필수 입력 값인 발신자 아이디, 수신자 아이디, 메시지가 제공되지 않았습니다."
            elif len(missing_fields) == 2:
                if "from_id" in missing_fields and "to_id" in missing_fields:
                    message = "필수 입력 값인 발신자 아이디와 수신자 아이디가 제공되지 않았습니다."
                elif "from_id" in missing_fields and "message" in missing_fields:
                    message = "필수 입력 값인 발신자 아이디와 메시지가 제공되지 않았습니다."
                elif "to_id" in missing_fields and "message" in missing_fields:
                    message = "필수 입력 값인 수신자 아이디와 메시지가 제공되지 않았습니다."
            elif len(missing_fields) == 1:
                if "from_id" in missing_fields:
                    message = "필수 입력 값인 발신자 아이디가 제공되지 않았습니다."
                elif "to_id" in missing_fields:
                    message = "필수 입력 값인 수신자 아이디가 제공되지 않았습니다."
                elif "message" in missing_fields:
                    message = "필수 입력 값인 메시지가 제공되지 않았습니다."

            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = MissingField(missing_fields=missing_fields))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=MissingErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # 아이디 유효성 검사
        ID_REGEX = r'^[a-zA-Z0-9]{5,20}$'
        if not re.match(ID_REGEX, from_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="발신자 아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["from_id"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        if not re.match(ID_REGEX, to_id):
            error_detail = ErrorDetail(code="INVALID_INPUT", message="수신자 아이디 입력값이 유효하지 않습니다.", details = InvalidField(invalid_fields=["to_id"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # message 유효성 검사
        if not message or len(message.strip()) < 2 or len(message.strip()) > 100:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="메시지는 공백 제외 2자 이상, 100자 이하이어야 합니다.", details = InvalidField(invalid_fields=["message"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        db = await get_database()

        from_admin = await db.admins.find_one({"login_id": from_id})
        if not from_admin:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 발송자입니다.", details=NotFoundField(notfound_fields=["email", "login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        to_user = await db.users.find_one({"login_id": to_id})
        if not to_user:
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 수신자입니다.", details=NotFoundField(notfound_fields=["email", "login_id"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        # 알림 데이터 저장
        kst = pytz.timezone('Asia/Seoul')
        await db.notifications.insert_one({
            "from_id": from_id,
            "to_id": to_id,
            "message": message,
            "sent_time": datetime.now(kst).isoformat(), # ISO 형식 문자열로 저장
            "status": 0,  # 0: unread
        })

        return BaseResponse(status=200, message="OK")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 
    

@router.get("/count/user")
async def get_notification_count(user: str = Depends(get_current_user)):
    """
    사용자 - 알림 카운트 헤더 API
    """
    try:
        user_id = user.get("user_id")
        db = await get_database()
        new_notification_count = await db.notifications.count_documents({
            "to_id": user_id,
            "status": 0
        })

        return BaseResponse(status=200, message="OK", data={"new_notification_count": new_notification_count})

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )
    
@router.get("/count/admin")
async def get_notification_count(admin: str = Depends(get_current_admin)):
    """
    관리자 - 알림 카운트 헤더 API
    """
    try:
        admin_id = admin.get("admin_id")
        db = await get_database()
        new_notification_count = await db.notifications.count_documents({
            "to_id": admin_id,
            "status": 0
        })

        return BaseResponse(status=200, message="OK", data={"new_notification_count": new_notification_count})

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )
    

@router.get("/user")
async def get_user_notifications(
    request: Request,  # 실제 전달된 파라미터 확인용
    user: str = Depends(get_current_user),
    sort: str = Query("desc"), 
    startdate: Optional[str] = Query(None), 
    enddate: Optional[str] = Query(None),
    page: int = Query(1, ge=1) # 기본값 1, 최소값 1
):
    """
    사용자 알림 리스트 API
    """
    try:

        # 허용된 파라미터
        allowed_params = {"sort", "startdate", "enddate", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())

        # sort 유효성 검사 : asc, desc 중 하나만 허용 (미입력 시 desc)
        ALLOWED_SORT_VALUES = {"asc", "desc"}
        if not sort:
            sort = "desc"  # 기본값 설정
        elif sort not in ALLOWED_SORT_VALUES:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="sort는 asc, desc 중 하나여야 합니다.", details=InvalidField(invalid_fields=["sort"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        user_id = user.get("user_id") 
        db = await get_database()
        filter_conditions = {"to_id": user_id}
        
        # 날짜 유효성 검사
        if startdate and enddate:  # 둘 다 None이 아닌 경우에만
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                error_detail = ErrorDetail(code="INVALID_INPUT", message="날짜 형식은 YYYYMMDD 여야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            kst = pytz.timezone('Asia/Seoul')
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

            start_date_str = start_date.isoformat()
            end_date_str = end_date.isoformat()

            if start_date > end_date:
                error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate는 enddate보다 앞서야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            # 필터 조건에 날짜 범위 추가
            filter_conditions["sent_time"] = {"$gte": start_date_str, "$lte": end_date_str}

        elif startdate or enddate:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate와 enddate는 둘 다 입력되어야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        page_size = 10 # 한페이지에 출력되는 컨텐츠 수

        # 정렬 방식 설정
        sort_order = ASCENDING if sort == "asc" else DESCENDING

        # 전체 데이터 개수 계산
        total_count = await db.notifications.count_documents(filter_conditions)

        # 데이터 페이징 및 정렬
        notifications = await db.notifications.find(filter_conditions).sort("sent_time", sort_order).skip((page - 1) * page_size).limit(page_size).to_list(None)


        # 데이터 직렬화 및 응답 데이터 구성
        content = [
            {
                "from_id": notification["from_id"],
                "to_id": notification["to_id"],
                "sent_time": datetime.fromisoformat(notification["sent_time"]),
                "message": notification["message"],
                "status": notification["status"],
            }
            for notification in notifications
        ]

        total_pages = (total_count + page_size - 1) // page_size

        # 응답 데이터 구성
        response_data = {
            "total_count": total_count,
            "current_index": page,
            "total_index": total_pages,
            "content": content,
        }

        return BaseResponse(status=200, message="OK", data=response_data)


    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 


    
@router.get("/admin")
async def get_admin_notifications(
    request: Request,  # 실제 전달된 파라미터 확인용
    sort: str = Query("desc"), 
    startdate: Optional[str] = Query(None), 
    enddate: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    admin: dict = Depends(get_current_admin) 
):
    """
    어드민 > 특정 관리자가 받은 알림 리스트 API
    """
    try:
        # 허용된 파라미터
        allowed_params = {"sort", "startdate", "enddate", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # sort 유효성 검사 : asc, desc 중 하나만 허용 (미입력 시 desc)
        ALLOWED_SORT_VALUES = {"asc", "desc"}
        if not sort:
            sort = "desc"  # 기본값 설정
        elif sort not in ALLOWED_SORT_VALUES:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="sort는 asc, desc 중 하나여야 합니다.", details=InvalidField(invalid_fields=["sort"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())


        admin_id = admin.get("admin_id") 
        db = await get_database()

        # 필터 조건: 특정 관리자의 알림만 필터링
        filter_conditions = {"to_id": admin_id}

        # 날짜 유효성 검사
        if startdate and enddate:  # 둘 다 None이 아닌 경우에만
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                error_detail = ErrorDetail(code="INVALID_INPUT", message="날짜 형식은 YYYYMMDD 여야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            kst = pytz.timezone('Asia/Seoul')
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

            start_date_str = start_date.isoformat()
            end_date_str = end_date.isoformat()

            if start_date > end_date:
                error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate는 enddate보다 앞서야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            # 필터 조건에 날짜 범위 추가
            filter_conditions["sent_time"] = {"$gte": start_date_str, "$lte": end_date_str}

        elif startdate or enddate:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate와 enddate는 둘 다 입력되어야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        page_size = 10 # 한페이지에 출력되는 컨텐츠 수

        # 정렬 방식 설정
        sort_order = ASCENDING if sort == "asc" else DESCENDING

        # 전체 데이터 개수 계산
        total_count = await db.notifications.count_documents(filter_conditions)

        # 데이터 페이징
        notifications = await db.notifications.find(filter_conditions).sort("sent_time", sort_order).skip((page - 1) * page_size).limit(page_size).to_list(None)
        
        # 데이터 직렬화
        content = [
            {
                "from_id": notification["from_id"],
                "to_id": notification["to_id"],
                "sent_time": datetime.fromisoformat(notification["sent_time"]),
                "message": notification["message"],
                "status": notification["status"],
            }
            for notification in notifications
        ]

        total_pages = (total_count + page_size - 1) // page_size

        # 응답 데이터 구성
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "current_index": page,
                "total_index": total_pages,
                "content": content,
            },
        )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 
    

@router.get("/admin/all")
async def get_admin_all_notifications(
    request: Request,  # 실제 전달된 파라미터 확인용
    sort: str = Query("desc"),  
    startdate: Optional[str] = Query(None), 
    enddate: Optional[str] = Query(None),  
    page: int = Query(1, ge=1),
    admin: dict = Depends(get_current_admin) 
):
    """
    어드민 > 알림 전체 히스토리 API
    """
    try:
        # 허용된 파라미터
        allowed_params = {"sort", "startdate", "enddate", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # sort 유효성 검사 : asc, desc 중 하나만 허용 (미입력 시 desc)
        ALLOWED_SORT_VALUES = {"asc", "desc"}
        if not sort:
            sort = "desc"  # 기본값 설정
        elif sort not in ALLOWED_SORT_VALUES:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="sort는 asc, desc 중 하나여야 합니다.", details=InvalidField(invalid_fields=["sort"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        db = await get_database()

        # 필터 조건
        filter_conditions = {}

        # 날짜 유효성 검사
        if startdate and enddate:  # 둘 다 None이 아닌 경우에만
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                error_detail = ErrorDetail(code="INVALID_INPUT", message="날짜 형식은 YYYYMMDD 여야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            kst = pytz.timezone('Asia/Seoul')
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

            start_date_str = start_date.isoformat()
            end_date_str = end_date.isoformat()

            if start_date > end_date:
                error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate는 enddate보다 앞서야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            # 필터 조건에 날짜 범위 추가
            filter_conditions["sent_time"] = {"$gte": start_date_str, "$lte": end_date_str}
            
        elif startdate or enddate:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate와 enddate는 둘 다 입력되어야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        page_size = 10 # 한페이지에 출력되는 컨텐츠 수

        # 정렬 방식 설정
        sort_order = ASCENDING if sort == "asc" else DESCENDING

        # 전체 데이터 개수 계산
        total_count = await db.notifications.count_documents(filter_conditions)

        # 데이터 페이징
        notifications = await db.notifications.find(filter_conditions).sort("sent_time", sort_order).skip((page - 1) * page_size).limit(page_size).to_list(None)
        
        # 사용자와 관리자 login_id 목록 가져오기
        user_login_ids = set(user["login_id"] for user in await db.users.find({}, {"login_id": 1}).to_list(length=None))
        admin_login_ids = set(admin["login_id"] for admin in await db.admins.find({}, {"login_id": 1}).to_list(length=None))

        content = [
            {
                "id": idx + 1,  # 1부터 시작하는 순서대로 번호 할당
                "from_info": {
                    "from": "system" if notification["from_id"] == "SYS" else "admin",
                    "login_id": None if notification["from_id"] == "SYS" else notification["from_id"]
                },
                "to_info": {
                    "to": "user" if notification["to_id"] in user_login_ids else 
                        "admin" if notification["to_id"] in admin_login_ids else "unknown",
                    "login_id": notification["to_id"]
                },
                "sent_time": datetime.fromisoformat(notification["sent_time"]),
                "message": notification["message"]
            }
            for idx, notification in enumerate(notifications)  # enumerate 사용
        ]

        total_pages = (total_count + page_size - 1) // page_size

        # 응답 데이터 구성
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "current_index": page,
                "total_index": total_pages,
                "content": content,
            },
        )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 
    

@router.get("/user/read")
async def user_notification_read(user: str = Depends(get_current_user)):
    """
    사용자 - 알림 읽음 API
    """
    try:
        user_id = user.get("user_id")
        db = await get_database()
        
        await db.notifications.update_many(
            {"to_id": user_id, "status": 0},
            {"$set": {"status": 1}}
        )

        return BaseResponse(status=200, message="OK")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
    
@router.get("/admin/read")
async def admin_notification_read(admin: str = Depends(get_current_admin)):
    """
    사용자 - 알림 읽음 API
    """
    try:
        admin_id = admin.get("admin_id")
        db = await get_database()
        
        await db.notifications.update_many(
            {"to_id": admin_id, "status": 0},
            {"$set": {"status": 1}}
        )

        return BaseResponse(status=200, message="OK")

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  