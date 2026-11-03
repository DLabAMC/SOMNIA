from fastapi import HTTPException, Depends
from app.utils.jwt_utils import create_access_token
from app.core.database.db_manager import get_database
from app.utils.password_utils import check_password
from app.core.config import ACCESS_TOKEN_EXPIRE_MINUTES
from datetime import timedelta

# 사용자 로그인 함수
async def authenticate_user(db, login_id: str, password: str):
    user = await db.users.find_one({"login_id": login_id})
    if not user or not check_password(password, user["login_pw"]):
        raise HTTPException(status_code=401, detail="Invalid login credentials")
    return user

# 액세스 토큰 발급 함수
async def login_user(login_id: str, password: str):
    db = await get_database()
    user = await authenticate_user(db, login_id, password)
    access_token = create_access_token(
        data={"sub": user["login_id"], "user_id": str(user["_id"])},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    return {"access_token": access_token, "token_type": "bearer"}