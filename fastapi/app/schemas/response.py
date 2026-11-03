from typing import Generic, TypeVar, Optional
from pydantic import BaseModel

from app.schemas.availability import MissingField, InvalidField, DuplicateField, NotFoundField, FailedField, UnexpectedField

# 제네릭 타입을 위한 TypeVar 정의
T = TypeVar('T')
E = TypeVar('E')

# 성공 케이스 응답 모델 (Basic)
class BaseResponse(BaseModel, Generic[T]):
    status: int
    message: str
    data: Optional[T] = None

# 실패 케이스 디테일 <- details엔 missing_field 등 추후 필드 추가 가능 
class ErrorDetail(BaseModel, Generic[E]):
    code: str
    message: str
    details: Optional[E] = None

# 실패 케이스 응답 모델 (Basic)
class BaseErrorResponse(BaseModel):
    status: int
    message: str
    error: ErrorDetail

# MissingFiled 실패 케이스 응답 모델
class MissingErrorResponse(BaseErrorResponse):
    error: ErrorDetail[MissingField] 

# InvalidFiled 실패 케이스 응답 모델
class InvalidErrorResponse(BaseErrorResponse):
    error: ErrorDetail[InvalidField] 

# DuplicateFiled 실패 케이스 응답 모델
class DuplicateErrorResponse(BaseErrorResponse):
    error: ErrorDetail[DuplicateField] 


# NotFoundFiled 실패 케이스 응답 모델
class NotFoundErrorResponse(BaseErrorResponse):
    error: ErrorDetail[NotFoundField] 

# FailedFiled 실패 케이스 응답 모델
class FailedErrorResponse(BaseErrorResponse):
    error: ErrorDetail[FailedField] 

# Unexpected 실패 케이스 응답 모델
class UnexpectedErrorResponse(BaseErrorResponse):
    error: ErrorDetail[UnexpectedField] 