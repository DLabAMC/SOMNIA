from fastapi import APIRouter, HTTPException, Depends
from app.core.database.db_manager import get_database
from app.core.auth import get_current_admin
from app.schemas.response import BaseResponse, BaseErrorResponse, ErrorDetail

from fastapi.responses import JSONResponse
from fastapi import status

router = APIRouter()

@router.get("/profile")
async def get_admin_profile(
    admin: str = Depends(get_current_admin),
):
    """
    어드민 홈 화면 컨텐츠: 상태별 개수 반환 API
    """
    try:
        db = await get_database()

        pipeline = [
            {"$unwind": "$submit_list"},  # 배열 분리
            {
                "$group": {
                    "_id": "$submit_list.progress_status",  # 를 기준으로 그룹화
                    "count": {"$sum": 1}  # 각 그룹별 개수 합산
                }
            },
            {
                "$group": {
                    "_id": None,  # 전체 데이터로 다시 합치기
                    "total": {"$sum": "$count"},  # 총합 계산
                    "counts": {
                        "$push": {
                            "status": "$_id",
                            "count": "$count"
                        }
                    }
                }
            }
        ]

        # Aggregation 실행
        result = await db.submits.aggregate(pipeline).to_list(None)

        # 결과 파싱
        response_data = {"total": 0, "progress": 0, "done": 0, "error": 0}
        if result:
            data = result[0]
            response_data["total"] = data.get("total", 0)
            counts = {item["status"]: item["count"] for item in data.get("counts", [])}
            response_data["progress"] = counts.get(1, 0)  # progress_status가 1인 경우
            response_data["done"] = counts.get(2, 0)  # progress_status가 2인 경우
            response_data["error"] = counts.get(0, 0)  # progress_status가 0인 경우

        return BaseResponse(status=200, message="OK", data=response_data)

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  