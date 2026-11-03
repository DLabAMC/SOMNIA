from fastapi import APIRouter
from app.core.database.db_manager import get_database

router = APIRouter()

# 주어진 사용자 매개변수에 해당하는 매개변수 타입을 가져오는 비동기 함수
@router.get("/{user_parameter}")
async def get_types(user_parameter: str):
    db = await get_database()  # 데이터베이스 연결
    user_parameter_list = user_parameter.split('&')  # 사용자 매개변수를 리스트로 변환

    # 매칭 조건 설정
    match_criteria = {
        "parameter_name": { "$in": user_parameter_list }
    }

    # 매칭되는 매트릭 데이터를 찾습니다.
    result_cursor = await db.metrics.find(match_criteria)
    result_list = list(result_cursor)

    # 매개변수 이름과 타입을 딕셔너리로 변환하여 반환합니다.
    parameter_type = {doc["parameter_name"]: doc["parameter_type"] for doc in result_list}
    return parameter_type