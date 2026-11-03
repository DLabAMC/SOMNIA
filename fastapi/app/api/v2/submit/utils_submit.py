import io
import os
import aiofiles
import shutil
import tempfile
import zipfile
from fastapi import UploadFile
from typing import List, Tuple
from datetime import datetime
from pymongo import MongoClient
import pytz

from app.api.v2.submit.tasks.utils_tasks import status_log_has_failed

# 압축 해제 후 예상 최대 크기(바이트) — zip bomb 완화
MAX_ZIP_UNCOMPRESSED_BYTES = 500 * 1024 * 1024


def list_zip_paths_from_bytes(data: bytes) -> list:
    """ZIP 바이너리에서 안전한 상대 경로 파일 목록만 반환 (미리보기용)."""
    if not data:
        raise ValueError("빈 압축 파일입니다.")
    paths = []
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/").lstrip("/")
                if not _is_safe_zip_member(name):
                    raise ValueError("ZIP에 허용되지 않는 경로가 포함되어 있습니다.")
                paths.append(name)
    except zipfile.BadZipFile as e:
        raise ValueError("유효한 ZIP 파일이 아닙니다.") from e
    return sorted(paths)


def _is_safe_zip_member(name: str) -> bool:
    """Zip slip 방지: 상대 경로만 허용."""
    if not name or name.rstrip("/") == "":
        return False
    norm = name.replace("\\", "/").lstrip("/")
    if ".." in norm.split("/"):
        return False
    return True


def safe_extract_zip(zip_path: str, dest_dir: str, max_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES) -> None:
    """ZIP을 dest_dir 아래에 트리 구조 유지하며 안전하게 압축 해제."""
    dest_abs = os.path.abspath(dest_dir)
    os.makedirs(dest_abs, exist_ok=True)
    total_written = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if not _is_safe_zip_member(name):
                raise ValueError("ZIP에 허용되지 않는 경로가 포함되어 있습니다.")
            norm = name.replace("\\", "/").lstrip("/")
            target_abs = os.path.abspath(os.path.join(dest_abs, norm))
            if not target_abs.startswith(dest_abs + os.sep) and target_abs != dest_abs:
                raise ValueError("ZIP 경로가 대상 디렉터리 밖으로 나갑니다.")
            total_written += int(info.file_size or 0)
            if total_written > max_uncompressed_bytes:
                raise ValueError("압축 해제 크기가 허용 한도를 초과했습니다.")
            parent = os.path.dirname(target_abs)
            if parent and parent != dest_abs:
                os.makedirs(parent, exist_ok=True)
            with zf.open(info, "r") as src, open(target_abs, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            os.chmod(target_abs, 0o644)


def normalize_submission_root(root_dir: str) -> None:
    """
    압축 루트에 main.py가 없고, 단일 하위 폴더 안에만 main.py가 있는 경우
    (예: `project/main.py`) 그 한 단계를 제거해 target_dir 구조를 기존과 동일하게 맞춘다.
    """
    if os.path.isfile(os.path.join(root_dir, "main.py")):
        return
    try:
        entries = [e for e in os.listdir(root_dir) if e not in (".", "..")]
    except OSError:
        return
    if len(entries) != 1:
        return
    sub = os.path.join(root_dir, entries[0])
    if not os.path.isdir(sub):
        return
    if not os.path.isfile(os.path.join(sub, "main.py")):
        return
    for name in os.listdir(sub):
        src = os.path.join(sub, name)
        dst = os.path.join(root_dir, name)
        if os.path.exists(dst):
            raise ValueError(
                f"압축 내부 구조를 정리할 수 없습니다. 루트에 이미 '{name}'이(가) 있습니다."
            )
        shutil.move(src, dst)
    try:
        os.rmdir(sub)
    except OSError:
        pass


def assert_required_submission_files(target_dir: str) -> None:
    """기존 파이프라인과 동일: 제출 루트에 main.py, requirements.txt 필요."""
    mp = os.path.join(target_dir, "main.py")
    req = os.path.join(target_dir, "requirements.txt")
    if not os.path.isfile(mp):
        raise ValueError("압축 해제 후 main.py를 찾을 수 없습니다. 루트에 main.py가 있어야 합니다.")
    if not os.path.isfile(req):
        raise ValueError("압축 해제 후 requirements.txt를 찾을 수 없습니다. 루트에 requirements.txt가 있어야 합니다.")


def extract_submission_archive_preview_from_bytes(raw: bytes) -> str:
    """검증 API용: ZIP 바이트를 임시 폴더에 풀고 normalize 후 main.py 소스 문자열을 반환."""
    if not raw:
        raise ValueError("빈 압축 파일입니다.")
    with tempfile.TemporaryDirectory() as tmp:
        zp = os.path.join(tmp, "validate.zip")
        with open(zp, "wb") as f:
            f.write(raw)
        out = os.path.join(tmp, "out")
        os.makedirs(out, exist_ok=True)
        safe_extract_zip(zp, out)
        normalize_submission_root(out)
        assert_required_submission_files(out)
        main_path = os.path.join(out, "main.py")
        with open(main_path, "r", encoding="utf-8") as f:
            return f.read()


async def extract_submission_archive_preview(upload: UploadFile) -> str:
    """검증 API용: ZIP을 임시 폴더에 풀고 normalize 후 main.py 소스 문자열을 반환."""
    raw = await upload.read()
    return extract_submission_archive_preview_from_bytes(raw)


# Set permissions for the given path and its subdirectories and files
def set_permissions_recursive(path, mode):
    for root, dirs, files in os.walk(path):
        for dir in dirs:
            os.chmod(os.path.join(root, dir), mode)  # Set permissions for directories
        for file in files:
            os.chmod(os.path.join(root, file), mode)  # Set permissions for files
    os.chmod(path, mode)  # Set permissions for the top-level path

# Save uploaded files asynchronously
async def save_uploaded_files(target_dir, acceptedFiles: List[UploadFile]) -> Tuple[str, str]:
    """
    1) 단일 .zip: 안전하게 압축 해제 후 루트 정규화 → main.py / requirements.txt 검증
    2) 그 외: 파일명 그대로 target_dir에 저장 (기존 방식)
    """
    txt_file_path = os.path.join(target_dir, "requirements.txt")
    py_file_path = os.path.join(target_dir, "main.py")

    if not acceptedFiles:
        raise ValueError("업로드된 파일이 없습니다.")

    # --- ZIP 단일 제출 ---
    if len(acceptedFiles) == 1:
        fn = acceptedFiles[0].filename or ""
        if fn.lower().endswith(".zip"):
            zip_path = os.path.join(target_dir, "_submission.zip")
            async with aiofiles.open(zip_path, "wb") as f:
                await f.write(await acceptedFiles[0].read())
            os.chmod(zip_path, 0o644)
            try:
                safe_extract_zip(zip_path, target_dir)
            finally:
                try:
                    os.remove(zip_path)
                except OSError:
                    pass
            normalize_submission_root(target_dir)
            assert_required_submission_files(target_dir)
            set_permissions_recursive(target_dir, 0o755)
            return txt_file_path, py_file_path

    # --- 개별 파일 (기존) ---
    for acceptedFile in acceptedFiles:
        file_path = os.path.join(target_dir, acceptedFile.filename)
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(await acceptedFile.read())
        os.chmod(file_path, 0o644)

    assert_required_submission_files(target_dir)
    return txt_file_path, py_file_path

# Save uploaded file asynchronously
async def save_uploaded_file(target_dir, business_file: UploadFile) -> str:
    file_path = os.path.join(target_dir, business_file.filename)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(await business_file.read())
    os.chmod(file_path, 0o644)  # Set permissions for files
    
    return file_path

async def generate_submit_number(db: MongoClient) -> str:
    """
    제출 번호를 생성하는 함수.

    :param db: MongoDB 데이터베이스 객체
    :return: 생성된 제출 번호
    """
    # 한국 표준시 설정
    kst = pytz.timezone('Asia/Seoul')
    now = datetime.now(kst)
    date_suffix = now.strftime("%y%m%d")

    # MongoDB에서 현재 날짜의 최대 submit_num 조회
    pipeline = [
        {"$match": {"submit_list": {"$elemMatch": {"submit_num": {"$regex": f"^S{date_suffix}"}}}}},
        {"$unwind": "$submit_list"},
        {"$sort": {"submit_list.submit_num": -1}},
        {"$limit": 1},
        {"$project": {"max_submit_num": "$submit_list.submit_num"}}
    ]

    result = await db.submits.aggregate(pipeline).to_list(length=1)
    max_submit_num = result[0].get("max_submit_num", None) if result else None

    # 새로운 submit_num 생성
    if max_submit_num is None:
        new_order = 1
    else:
        new_order = int(max_submit_num[-3:]) + 1
    submit_num = f"S{date_suffix}{new_order:03d}"
    return submit_num


async def fetch_admin_tasks(
    db,
    match_conditions: list,
    sort_order: int,
    page: int,
    page_size: int = 15,
    progress_only: bool = False,
):
    """
    공통 작업 리스트 조회 함수
    :param db: MongoDB 데이터베이스 객체
    :param match_conditions: 필터링 조건
    :param sort_order: 정렬 순서 (ASCENDING 또는 DESCENDING)
    :param page: 현재 페이지
    :param page_size: 페이지당 아이템 수
    :param progress_only: 진행 중 작업만 조회 여부
    """
    pipeline = [{"$unwind": "$submit_list"}]

    # 진행 중 상태 필터 추가
    if progress_only:
        match_conditions.append({"submit_list.progress_status": {"$in": [1, 3, 4]}})

    if match_conditions:
        pipeline.append({"$match": {"$and": match_conditions}})

    pipeline.extend(
        [
            {
                "$project": {
                    "_id": 0,
                    "user_id": 1,
                    "submit_num": "$submit_list.submit_num",
                    "submit_title": "$submit_list.submit_title",
                    "submit_description": "$submit_list.submit_description",
                    "submit_time": "$submit_list.submit_time",
                    "progress_status": "$submit_list.progress_status",
                    "progress_stage": "$submit_list.progress_stage",
                    "status": "$submit_list.status", 
                    "job_id": "$submit_list.job_id",
                }
            },
            {"$sort": {"submit_time": sort_order}},
            {"$skip": (page - 1) * page_size},
            {"$limit": page_size},
        ]
    )

    tasks = await db.submits.aggregate(pipeline).to_list(None)

    # 총 작업 개수 계산
    count_pipeline = [{"$unwind": "$submit_list"}]
    if match_conditions:
        count_pipeline.append({"$match": {"$and": match_conditions}})
    count_pipeline.append({"$count": "total_count"})

    count_result = await db.submits.aggregate(count_pipeline).to_list(None)
    total_count = count_result[0]["total_count"] if count_result else 0

    # 진행 중 작업 개수 계산
    progress_count_pipeline = [{"$unwind": "$submit_list"}]
    progress_count_pipeline.append({"$match": {"submit_list.progress_status": {"$in": [1, 3, 4]}}})
    progress_count_pipeline.append({"$count": "total_progress_count"})

    progress_count_result = await db.submits.aggregate(progress_count_pipeline).to_list(None)
    total_progress_count = (
        progress_count_result[0]["total_progress_count"] if progress_count_result else 0
    )

    total_pages = (total_count + page_size - 1) // page_size

    return tasks, total_count, total_progress_count, total_pages


async def reconcile_progress_status_with_logs(
    db,
    user_id: str,
    items: list[dict],
    *,
    persist: bool = True,
) -> list[dict]:
    """
    progress_status==2 이지만 status_log에 failed가 있으면 0(에러)로 맞춤.
    기존 DB에 잘못 저장된 완료 상태도 목록 조회 시 수정한다.
    """
    check_nums = {
        item["submit_num"]
        for item in items
        if item.get("progress_status") == 2 and item.get("submit_num")
    }
    if not check_nums:
        return items

    failed_nums: set[str] = set()
    async for log_doc in db.logs.find(
        {"user_id": user_id},
        {"log_list.submit_num": 1, "log_list.status_log": 1},
    ):
        for entry in log_doc.get("log_list", []):
            sn = entry.get("submit_num")
            if sn in check_nums and status_log_has_failed(entry.get("status_log")):
                failed_nums.add(sn)

    for item in items:
        if item.get("submit_num") not in failed_nums:
            continue
        item["progress_status"] = 0
        if persist:
            await db.submits.update_one(
                {"user_id": user_id, "submit_list.submit_num": item["submit_num"]},
                {"$set": {"submit_list.$.progress_status": 0}},
            )
    return items


async def reconcile_progress_status_batch(
    db,
    items: list[dict],
    *,
    persist: bool = True,
) -> list[dict]:
    """관리자 목록 등 user_id가 항목마다 다른 경우 일괄 reconcile."""
    by_user: dict[str, list[dict]] = {}
    for item in items:
        if item.get("progress_status") != 2:
            continue
        uid = item.get("user_id")
        if uid:
            by_user.setdefault(uid, []).append(item)
    for uid, user_items in by_user.items():
        await reconcile_progress_status_with_logs(db, uid, user_items, persist=persist)
    return items


async def reconcile_single_submit_progress_status(
    db,
    user_id: str,
    submit_num: str,
    status_log: list | None = None,
    *,
    persist: bool = True,
) -> int | None:
    """완료(2)로 저장됐지만 status_log에 failed가 있으면 에러(0)로 수정."""
    if status_log is None:
        log_doc = await db.logs.find_one(
            {"user_id": user_id, "log_list.submit_num": submit_num},
            {"log_list.$": 1},
        )
        if not log_doc or not log_doc.get("log_list"):
            return None
        status_log = log_doc["log_list"][0].get("status_log") or []

    sub = await db.submits.find_one(
        {"user_id": user_id, "submit_list.submit_num": submit_num},
        {"submit_list.$": 1},
    )
    if not sub or not sub.get("submit_list"):
        return None

    current = sub["submit_list"][0].get("progress_status")
    if current == 2 and status_log_has_failed(status_log):
        if persist:
            await db.submits.update_one(
                {"user_id": user_id, "submit_list.submit_num": submit_num},
                {"$set": {"submit_list.$.progress_status": 0}},
            )
        return 0
    return current