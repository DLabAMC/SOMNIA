from pydantic import BaseModel
from typing import Optional

class VerifyCodeRequest(BaseModel):
    email: Optional[str] = None  # None 허용
    auth_number: Optional[str] = None  # None 허용

class EmailVerificationRequest(BaseModel):
    email: Optional[str] = None  # None 허용