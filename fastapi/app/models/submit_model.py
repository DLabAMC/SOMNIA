from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class Submit(BaseModel):
    submit_num: str  # 리포트 상단에 적히는 제출 번호
    submit_title: str  # 제출 제목
    submit_description: str  # 제출 설명
    # selected_power: int  # 사용자가 선택한 검정력
    submit_time: Optional[datetime] = None  # 제출 시간
    submit_path: Optional[str] = None  # 제출 파일 저장 경로
