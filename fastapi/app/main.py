from fastapi import FastAPI, WebSocket
from app.api.v2 import answer, evaluation, metric
from app.api.v2.signup import check, mail_auth
from app.api.v2.find import id, password_reset 
from app.api.v2.submit import submit
from app.api.v2.user import user
from app.api.v2.login import login
from fastapi.middleware.cors import CORSMiddleware
from app.services.notifications import websocket_endpoint
from fastapi.staticfiles import StaticFiles
from app.api.v2.notification import notifications
from app.api.v2.admin import admin

from app.core.database.db_manager import get_database

app = FastAPI()
app.mount("/shared", StaticFiles(directory="/shared"), name="shared") # /shared 경로로 들어오는 모든 요청은 실제 directory="/shared"에서 정적 파일을 찾아 제공

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(submit.router, prefix="/submit", tags=["submits"])
app.include_router(answer.router, prefix="/answers", tags=["answers"])
app.include_router(metric.router, prefix="/metrics", tags=["metrics"])
app.include_router(evaluation.router, prefix="/report", tags=["report"])



# 새로운 v2 라우터 추가
app.include_router(check.router, prefix="/check", tags=["check"])
app.include_router(mail_auth.router, prefix="/auth", tags=["auth"])
app.include_router(password_reset.router, prefix="/password", tags=["password"])
app.include_router(id.router, prefix="/id", tags=["id"])
app.include_router(user.router, prefix="/user", tags=["user"])
app.include_router(login.router, prefix="/login", tags=["login"])
app.include_router(notifications.router, prefix="/notification", tags=["notifications"])
app.include_router(admin.router, prefix="/admin", tags=["admin"])


@app.on_event("startup")
async def startup_db():
    db = await get_database()
    await db.verificationCodes.create_index([("expires_at_time", 1)], expireAfterSeconds=0)

@app.get("/")
async def root():
    return {"message": "Hello World"}

@app.websocket("/ws")
async def websocket_endpoint_wrapper(websocket: WebSocket):
    await websocket_endpoint(websocket)