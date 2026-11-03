from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from bson import ObjectId

class BusinessInfo(BaseModel):
    business_name: str  # 기업명
    department: str    # 부서 및 소속
    business_tel: Optional[str]    # 기업 전화번호 (선택)
    business_registration_number: str
    buisness_file_path: Optional[str]  
    business_address: str


class User(BaseModel):
    # id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    create_time: Optional[datetime] = None                               # 가입한 시점의 timestamp
    recent_modify_time: Optional[datetime] = None                        # 가장 최근에 정보를 수정한 시점의 timestamp
    login_id: str                                       # 로그인용 아이디
    login_pw: str                                       # 로그인용 비밀번호
    user_type: str                                      # 회원 유형: "Business" or "Personal"
    name: str                                           # 성명 (담당자 성명)
    phone_number: str                                   # 필수 전화번호
    email: str                                          # 이메일 주소
    organizatoin: Optional[str] = None                  # 개인 회원 추가 필드
    business_info: Optional[BusinessInfo] = None        # 기업 회원 추가 필드 (기업명, 부서 및 소속, 전화번호, 주소지, 사업자 등록번호, 등록증 파일 저장 경로)

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
        
# 회원 정보 조회 응답 모델
class UserProfileResponse(BaseModel):
    user_type: str
    name: str
    phone_number: str
    email: str
    business_info: Optional[BusinessInfo] = None     
    
# 회원 정보 수정 모델
class UserProfileUpdate(BaseModel):
    new_tel: Optional[str] 
    new_email: Optional[str] 

# 아이디 찾기 요청 데이터 모델
class IdFindRequest(BaseModel):
    name: str  # 사용자 이름
    email: str  # 사용자 이메일

# 비밀번호 찾기 요청 데이터 모델
class PasswordFindRequest(BaseModel):
    login_id: str
    email: str
    is_email_verified: int

class PasswordFindChangeRequest(BaseModel):
    login_id: str
    new_password: str      # 새 비밀번호

# 비밀번호 변경 요청 데이터 모델
class PasswordChangeRequest(BaseModel):
    current_password: str  # 현재 비밀번호
    new_password: str      # 새 비밀번호

# 로그인 모델
class UserLogin(BaseModel):
    login_id: str # 로그인 아이디
    login_pw: str # 로그인 비밀번호

# 회원 탈퇴 요청 데이터 모델
class AccountQuitRequest(BaseModel):
    login_pw: str

# 아이디 중복 확인 데이터 모델
class IdCheckRequest(BaseModel):
    login_id: str

# 전화번호 중복 확인 데이터 모델
class PhoneCheckRequest(BaseModel):
    phone_number: str

# 가입 승인 여부 데이터 모델
class PendingStatusChangeRequest(BaseModel):
    login_id: str
    pending_status: int

# 비밀번호 찾기 데이터 모델
class FindPasswordRequest(BaseModel):
    login_id: str
    email: str

# 1:1 문의 메일 데이터 모델
class ConatactRequest(BaseModel):
    email: str
    message: str