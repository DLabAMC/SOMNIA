from pydantic import BaseModel
from typing import List

class AvailabilityData(BaseModel):
    is_available: bool


# 필드가 누락되었을 때 사용할 모델 정의
class MissingField(BaseModel):
    missing_fields : List[str]

# 필드 값이 유효하지 않을 때 사용할 모델 정의
class InvalidField(BaseModel):
    invalid_fields : List[str]


# 필드 값이 중복일 때 사용할 모델 정의
class DuplicateField(BaseModel):
    duplicate_fields : List[str]

# 토큰 누락, 인증 실패 때 사용할 모델 정의
class FailedField(BaseModel):
    failed_fields : List[str]

# 서버에 리소스가 존재하지 않을 때 사용할 모델 정의
class NotFoundField(BaseModel):
    notfound_fields : List[str]

# 권고 메세지 모델 정의
class recommendationMessage(BaseModel):
    recommendation : str

# GET 방식에 정의하지 않은 파라미터가 들어왔을 때 사용할 모델 정의
class UnexpectedField(BaseModel):
    unexpected_fields : List[str]


# main.py 검증: 입력/출력 매개변수명이 DB 스키마와 불일치할 때
class InvalidMainParameterDetails(BaseModel):
    input_undefined: List[str] = []
    output_undefined: List[str] = []