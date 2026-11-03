import re
import bcrypt

# 비밀번호 규칙 검증 함수
def validate_password(password: str) -> bool:
    if len(password) < 8 or len(password) > 16:
        return False
    if not re.search(r"[A-Z]", password):  # 영대문자 포함
        return False
    if not re.search(r"[a-z]", password):  # 영소문자 포함
        return False
    if not re.search(r"\d", password):      # 숫자 포함
        return False
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):  # 특수문자 포함
        return False
    return True

# 비밀번호 암호화 함수
def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
    return hashed.decode('utf-8')

# 비밀번호 확인 함수 (해시된 비밀번호와 일치 여부)
def check_password(password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed_password.encode('utf-8'))
