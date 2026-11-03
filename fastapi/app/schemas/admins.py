from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import datetime
from bson import ObjectId

class Admin(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    create_time: datetime                               # 계정 생성한 시점의 timestamp
    login_id: str                                       # 로그인용 아이디
    login_pw: str                                       # 로그인용 비밀번호
    name: str                                           # 관리자 성명
    phone_number: str                                   # 관리자 필수 전화번호
    email: EmailStr                                     # 관리자 이메일 주소

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
