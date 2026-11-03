from pydantic import BaseModel, EmailStr, Field
from typing import Optional, Dict
from datetime import datetime

class BusinessInfo(BaseModel):
    business_name: Optional[str]
    department: Optional[str]
    business_tel: Optional[str]

class User(BaseModel):
    _id: Optional[str] = Field(None, alias="id")
    create_time: datetime
    recent_modify_time: datetime
    login_id: str
    login_pw: str
    user_type: str  # "Business" or "Personal"
    name: str
    phone_number: str
    email: EmailStr
    business_info: Optional[BusinessInfo] = None  # Only for "Business" user type
