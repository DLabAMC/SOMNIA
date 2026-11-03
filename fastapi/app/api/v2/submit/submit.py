from fastapi import APIRouter, Form, File, UploadFile, HTTPException, BackgroundTasks, Query, Depends, Request
import os
from app.core.database.db_manager import get_database
from app.models.submit_model import Submit
from datetime import datetime
from app.api.v2.submit.tasks.data_processing import (
    compute_sample_size,
    PEDIATRIC_AGE_BANDS,
    ADULT_STRATUM_COUNT,
    PEDIATRIC_STRATUM_COUNT,
    VALUES_MAP,
    is_pediatric_bands_contiguous,
    normalize_pediatric_bands,
)
import pytz
import json
import logging
from .utils_submit import (
    save_uploaded_files,
    generate_submit_number,
    fetch_admin_tasks,
    extract_submission_archive_preview_from_bytes,
    list_zip_paths_from_bytes,
    reconcile_progress_status_with_logs,
    reconcile_progress_status_batch,
    reconcile_single_submit_progress_status,
)
from .tasks.tasks import run_userfile 
from typing import List
from app.api.v2.submit.tasks.utils_tasks import contains_code, parse_function
from app.api.v2.submit.tasks.data_processing import check_elements
from app.core.auth import get_current_user, get_current_admin

from app.schemas.response import BaseResponse, BaseErrorResponse, UnexpectedErrorResponse, InvalidErrorResponse, NotFoundErrorResponse, ErrorDetail
from app.schemas.availability import UnexpectedField, InvalidField, NotFoundField, InvalidMainParameterDetails

from app.utils.date_utils import validate_date_format

from pymongo import ASCENDING, DESCENDING
from typing import Optional

import re
from fastapi.responses import JSONResponse,FileResponse
from fastapi import status

from bson import ObjectId 

from redis import Redis
from rq import Queue
from rq.job import Job

from app.api.v2.submit.tasks.utils_worker import (
    enqueue_job,
    delete_job,
    fetch_job_status,
    is_job_canceled,
    stop_job_with_status_update,
)

from app.core.config import redis_url as build_redis_url

redis_url = build_redis_url()

# 채널 누락 에러는 진행 로그에서 에러로 노출하지 않기 위한 문구 (대소문자 무시)
_CHANNEL_SKIP_PHRASES = ("required channels are missing", "validation failed for file")


def _normalize_status_log_for_response(status_log: list) -> list:
    """status_log 중 채널 누락으로 저장된 failed 항목은 에러가 아니므로 메시지만 남기고 status/error_detail 제거."""
    if not status_log:
        return status_log
    out = []
    for log in status_log:
        if log.get("status") != "failed":
            out.append(log)
            continue
        msg = (log.get("message") or "").lower()
        detail = (log.get("error_detail") or "").lower()
        if any(p in msg or p in detail for p in _CHANNEL_SKIP_PHRASES):
            normalized = {k: v for k, v in log.items() if k not in ("status", "error_detail")}
            normalized["message"] = "일부 EDF 파일은 필수 채널이 없어 스킵되었습니다. (작업 계속 진행)"
            out.append(normalized)
        else:
            out.append(log)
    return out


async def _safe_reconcile_progress_status(db, user_id: str, submit_num: str, status_log: list):
    """status 보정 실패 시에도 상세 API 응답은 유지."""
    try:
        return await reconcile_single_submit_progress_status(
            db, user_id, submit_num, status_log
        )
    except Exception as e:
        logger.warning(
            "progress_status reconcile skipped for %s (%s): %s",
            submit_num,
            user_id,
            e,
        )
        return None


# Connect to Redis
redis_conn = Redis.from_url(redis_url, decode_responses=False)
task_queue = Queue("submissions", connection=redis_conn,serializer=None)

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

router = APIRouter()

UPLOAD_DIRECTORY = "/shared/user_submit"

# 업로드 디렉토리가 존재하지 않으면 생성
if not os.path.exists(UPLOAD_DIRECTORY):
    os.makedirs(UPLOAD_DIRECTORY)
os.chmod(UPLOAD_DIRECTORY, 0o755)

def get_unique_directory(base_dir):
    if not os.path.exists(base_dir):
        return base_dir

    counter = 1
    while True:
        new_dir = f"{base_dir}_{counter}"
        if not os.path.exists(new_dir):
            return new_dir
        counter += 1


# 사용자 제출 정보를 DB에 저장하고, 업로드한 파일을 저장하는 함수
@router.post("")
async def upload_file(
    user: str = Depends(get_current_user),
    submit_title: str = Form(...),                    # 제출 제목
    submit_description: str = Form(...),              # 제출 설명

    uploadedFiles: List[UploadFile] = File(...),      # 파일들
    input_var_list: str = Form(...),                  # JSON 문자열로 받기
    output_var_list: str = Form(...),                 # JSON 문자열로 받기

    # 비열등성 파라미터는 문자열로 받은 뒤, mode에 따라 수동 파싱
    alpha: Optional[str] = Form(None),
    power: Optional[str] = Form(None),
    sigma: Optional[str] = Form(None),
    delta: Optional[str] = Form(None),
    primary_parameter: Optional[str] = Form(None),

    selected_subgroups: str = Form(...),
    target_sample_size: Optional[str] = Form(None),

    used_preset: Optional[str] = Form(None),
    preset_key: Optional[str] = Form(None),

    # 샘플링 모드: auto(비열등성 기반) / manual(사용자 지정)
    sampling_mode: str = Form("auto"),

    # 선택적 데이터셋 필터 (단일 데이터셋 평가용, JSON 배열 문자열, e.g. '["asan"]')
    filter_db_names: Optional[str] = Form(None),
    # 오프라인 홀드아웃 등 플랫폼 샘플링에서 제외할 EDF 경로 JSON 배열
    exclude_edf_paths: Optional[str] = Form(None),

    # 나이 코호트: adult(≥19) | pediatric(≤18). 성인 샘플링은 64층 층화 항상 적용.
    age_cohort: str = Form("adult"),
    # 소아 연령대 (JSON 배열, e.g. '["1_2","3_5"]') — pediatric 일 때만
    pediatric_age_bands: Optional[str] = Form(None),

    background_tasks: BackgroundTasks = None          # 백그라운드 작업
):
    try:
        
        logger.info(f"API 호출됨: submit_title={submit_title}, user={user}")
        user_id = user.get("user_id")  # 사용자 ID 추출

        logger.info(f"API 호출됨: primary_parameter={primary_parameter}, user={user}")
        logger.info(f"API 호출됨: power={power}, user={user}")
        logger.info(f"user_id 확인: {user_id}")
        db = await get_database()

        # JSON 문자열을 Python 리스트로 변환
        input_var_list = json.loads(input_var_list)
        output_var_list = json.loads(output_var_list)
        selected_subgroups = json.loads(selected_subgroups)
        filter_db_names_list = json.loads(filter_db_names) if filter_db_names else None
        exclude_edf_paths_list = json.loads(exclude_edf_paths) if exclude_edf_paths else None

        age_cohort_val = (age_cohort or "adult").strip().lower()
        if age_cohort_val not in ("adult", "pediatric"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="age_cohort must be 'adult' or 'pediatric'",
            )

        pediatric_bands_list: Optional[list] = None
        if age_cohort_val == "pediatric":
            if pediatric_age_bands and pediatric_age_bands.strip():
                pediatric_bands_list = json.loads(pediatric_age_bands)
            if not pediatric_bands_list:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="pediatric_age_bands required when age_cohort is pediatric",
                )
            invalid_bands = [b for b in pediatric_bands_list if b not in PEDIATRIC_AGE_BANDS]
            if invalid_bands:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid pediatric_age_bands: {invalid_bands}",
                )
            pediatric_bands_list = normalize_pediatric_bands(pediatric_bands_list)
            if not is_pediatric_bands_contiguous(pediatric_bands_list):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="pediatric_age_bands must be a contiguous age range",
                )
            # 소아: Severity는 리포트 서브그룹(선택). 샘플링 층화는 연령대별 Severity+Sex 항상 적용.
            selected_subgroups = [
                s for s in selected_subgroups
                if str(s).lower() in ("severity",)
            ]
        else:
            # 성인: Age 제외(연령군으로 구분). selected_subgroups는 리포트 분석 범위.
            selected_subgroups = [
                s for s in selected_subgroups
                if str(s).lower() not in ("age", "age_group", "none", "")
            ]
            invalid = [
                s for s in selected_subgroups
                if str(s).lower() not in ("bmi", "severity", "race")
            ]
            if invalid:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="adult cohort subgroups must be BMI, Severity, or Race (Age excluded)",
                )

        # ----------------------------------------------------
        # 1) 공통: Form 원시 값들을 정규화 / 파싱
        # ----------------------------------------------------
        # used_preset 문자열 → bool
        used_preset_bool = False
        if isinstance(used_preset, str) and used_preset.strip():
            used_preset_bool = used_preset.strip().lower() == "true"

        # target_sample_size 문자열 → int
        target_sample_size_int: Optional[int] = None
        if isinstance(target_sample_size, str) and target_sample_size.strip():
            try:
                target_sample_size_int = int(target_sample_size)
            except (ValueError, TypeError):
                target_sample_size_int = None

        # ----------------------------------------------------
        # 2) 샘플링 모드별 파라미터 처리
        # ----------------------------------------------------
        alpha_val: Optional[float] = None
        power_val: Optional[float] = None
        sigma_val: Optional[float] = None
        delta_val: Optional[float] = None
        primary_parameter_val: Optional[str] = None
        preset_key_val: Optional[str] = None

        # manual 모드: 비열등성 파라미터는 사용하지 않음
        if sampling_mode == "manual":
            if target_sample_size_int is None or target_sample_size_int < 1:
                # 수동 모드에서는 target_sample_size가 1 이상 필수
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="target_sample_size must be >= 1 in manual mode",
                )

            final_target_sample_size = target_sample_size_int

            # 수동 모드에서는 비열등성 파라미터를 무시
            used_preset_bool = False
            primary_parameter_val = None
            preset_key_val = None

        else:  # sampling_mode == "auto"
            primary_parameter_val = (
                primary_parameter.strip() if primary_parameter and primary_parameter.strip() else None
            )
            preset_key_val = (
                preset_key.strip() if preset_key and preset_key.strip() else None
            )

            def parse_float_safe(v: Optional[str]) -> Optional[float]:
                if v is None or not str(v).strip():
                    return None
                try:
                    return float(v)
                except (ValueError, TypeError):
                    return None

            alpha_val = parse_float_safe(alpha)
            power_val = parse_float_safe(power)
            sigma_val = parse_float_safe(sigma)
            delta_val = parse_float_safe(delta)

            # auto 모드에서는 비열등성 파라미터 필수
            if not all([
                primary_parameter_val,
                alpha_val is not None,
                power_val is not None,
                sigma_val is not None,
                delta_val is not None,
            ]):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Missing or invalid non-inferiority parameters in auto mode",
                )

            # target_sample_size가 없으면 비열등성 파라미터로 계산
            # (프론트가 total_sample_size를 넘기므로 보통은 여기로 안 옴)
            if target_sample_size_int is None:
                n_per = compute_sample_size(
                    alpha_val, power_val, sigma_val, delta_val
                )
                if age_cohort_val == "pediatric":
                    severity_mult = len(VALUES_MAP["severity"])
                    final_target_sample_size = max(
                        n_per * severity_mult, PEDIATRIC_STRATUM_COUNT
                    )
                else:
                    sg_mult = 1
                    for s in selected_subgroups or []:
                        low = str(s).lower()
                        if low == "bmi":
                            sg_mult = max(sg_mult, 2)
                        elif low == "severity":
                            sg_mult = max(sg_mult, 4)
                        elif low == "race":
                            sg_mult = max(sg_mult, 4)
                    final_target_sample_size = max(n_per * sg_mult, ADULT_STRATUM_COUNT)
            else:
                final_target_sample_size = target_sample_size_int

        # 워커에 넘길 파라미터 (manual 모드에서는 기본값 사용)
        job_alpha = alpha_val if sampling_mode == "auto" else 0.05
        job_power = power_val if sampling_mode == "auto" else 0.8
        job_sigma = sigma_val if sampling_mode == "auto" else 1.0
        job_delta = delta_val if sampling_mode == "auto" else 1.0
        job_primary_parameter = primary_parameter_val if sampling_mode == "auto" else ""

        # 리포트 상단에 적히는 제출 번호 생성
        submit_num = await generate_submit_number(db)

        # 데이터베이스에 제출 정보 저장
        logger.info("Connecting to the database")
        # user_id를 기준으로 문서 검색
        user_doc = await db.submits.find_one({"user_id": user_id})

        # 제출 정보 생성
        submit = Submit(
            submit_num = submit_num,
            submit_title=submit_title,
            submit_description=submit_description,
        )
        
        # Set the submit_time to KST
        kst = pytz.timezone('Asia/Seoul')
        submit.submit_time = datetime.now(kst).isoformat() # ISO 형식 문자열로 저장
        
        submit_data = submit.dict()
        submit_data["progress_status"] = 1  # 초기값 설정
        submit_data["job_id"] = None
        
        if user_doc is None:
            # user_id 문서가 없으면 새 문서 생성
            new_doc = {
                "user_id": user_id,
                "submit_list": [submit_data]
            }
            result = await db.submits.insert_one(new_doc)
            submit_id = result.inserted_id
            logger.info(f"New document created for user_id={user_id}: {new_doc}")
        else:
            # user_id 문서가 있으면 submit_list에 새 데이터 추가
            result = await db.submits.update_one(
                {"user_id": user_id},
                {"$push": {"submit_list": submit_data}}
            )
            submit_doc = await db.submits.find_one({"user_id": user_id})
            submit_id = submit_doc["_id"]
            logger.info(f"Updated submit_list for user_id={user_id} with: {submit_data}")

        log_data = {
            "submits_id": submit_id,  
            "user_id": user_id,     
            "log_list": [
                {
                    "submit_num": submit_num   # 제출 번호
                }
            ]
        }

        # 'logs' 컬렉션에서 해당하는 submit_id와 user_id를 가진 문서를 찾음
        existing_log = await db.logs.find_one({"submits_id": submit_id, "user_id": user_id})

        if existing_log:
            # 기존 문서의 log_list에서 각 submit_num의 status_log를 정리 (20개로 제한)
            log_list = existing_log.get("log_list", [])
            for log_item in log_list:
                if "status_log" in log_item and len(log_item["status_log"]) > 20:
                    log_item["status_log"] = log_item["status_log"][-20:]
            
            # 정리된 log_list로 업데이트 시도
            try:
                await db.logs.update_one(
                    {"submits_id": submit_id, "user_id": user_id},
                    {"$set": {"log_list": log_list}}
                )
            except Exception as e:
                # 문서 크기 제한 에러인 경우, status_log를 모두 비움
                if "larger than 16777216" in str(e) or "BSONObj size" in str(e):
                    for log_item in log_list:
                        if "status_log" in log_item:
                            log_item["status_log"] = []
                    try:
                        await db.logs.update_one(
                            {"submits_id": submit_id, "user_id": user_id},
                            {"$set": {"log_list": log_list}}
                        )
                    except:
                        # 이것도 실패하면 기존 문서를 삭제하고 새로 생성
                        await db.logs.delete_one({"submits_id": submit_id, "user_id": user_id})
                        await db.logs.insert_one(log_data)
                        logger.info(f"Recreated log entry due to size limit for submit_id={submit_id}")
                        return
                else:
                    raise
            
            # 이미 존재하는 경우, log_list에 submit_num과 기타 데이터를 추가
            try:
                await db.logs.update_one(
                    {"submits_id": submit_id, "user_id": user_id},
                    {"$push": {
                        "log_list": {
                            "submit_num": submit_num
                        }
                    }}
                )
                logger.info(f"Updated log_list for submit_id={submit_id} and user_id={user_id} with submit_num={submit_num}")
            except Exception as e:
                # 문서 크기 제한 에러인 경우, 기존 문서를 삭제하고 새로 생성
                if "larger than 16777216" in str(e) or "BSONObj size" in str(e):
                    await db.logs.delete_one({"submits_id": submit_id, "user_id": user_id})
                    await db.logs.insert_one(log_data)
                    logger.info(f"Recreated log entry due to size limit for submit_id={submit_id}")
                else:
                    raise
        else:
            # 존재하지 않으면 새로 log 데이터를 추가
            await db.logs.insert_one(log_data)
            logger.info(f"Created new log entry for submit_id={submit_id} and user_id={user_id} with submit_num={submit_num}")

        # 제출 정보 업데이트
        update_fields = {
            "submit_list.$.input_user_parameters": input_var_list,
            "submit_list.$.output_user_parameters": output_var_list,
            "submit_list.$.selected_subgroups": selected_subgroups,
            "submit_list.$.target_sample_size": final_target_sample_size,
            "submit_list.$.sampling_mode": sampling_mode,
            "submit_list.$.filter_db_names": filter_db_names_list,
            "submit_list.$.exclude_edf_paths": exclude_edf_paths_list,
            "submit_list.$.age_cohort": age_cohort_val,
            "submit_list.$.pediatric_age_bands": pediatric_bands_list,
        }

        # auto 모드일 때만 비열등성 파라미터 저장
        if sampling_mode == "auto":
            update_fields.update(
                {
                    "submit_list.$.alpha": alpha_val,
                    "submit_list.$.power": power_val,
                    "submit_list.$.sigma": sigma_val,
                    "submit_list.$.delta": delta_val,
                    "submit_list.$.primary_parameter": primary_parameter_val,
                    "submit_list.$.used_preset": used_preset_bool,
                    "submit_list.$.preset_key": preset_key_val,
                }
            )
        else:
            # manual 모드에서는 비열등성 관련 필드를 명시적으로 비움
            update_fields.update(
                {
                    "submit_list.$.alpha": None,
                    "submit_list.$.power": None,
                    "submit_list.$.sigma": None,
                    "submit_list.$.delta": None,
                    "submit_list.$.primary_parameter": None,
                    "submit_list.$.used_preset": False,
                    "submit_list.$.preset_key": None,
                }
            )

        await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": update_fields},
        )
        
        target_dir = get_unique_directory(os.path.join(UPLOAD_DIRECTORY, str(submit_id), str(submit_num)))
        # 업로드 경로
        await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": {
                "submit_list.$.submit_path": target_dir
            }}
        )

        # 타겟 디렉토리가 존재하지 않으면 생성
        if not os.path.exists(target_dir):
            try:
                os.makedirs(target_dir)
            except OSError as e:
                logger.error(f"Error creating directory: {str(e)}")
                raise HTTPException(status_code=500, detail=f"디렉토리 생성 중 오류 발생: {str(e)}")

        # 업로드된 파일들을 저장 (단일 .zip → 압축 해제 + 필수 파일 검증)
        logger.info("Saving uploaded files")
        try:
            txt_file_path, py_file_path = await save_uploaded_files(
                target_dir, uploadedFiles
            )
        except ValueError as ve:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve)
            ) from ve
        
        if await is_job_canceled(submit_num):
            return BaseResponse(
                status=400,
                message="Job was already canceled before execution",
                data={"submit_num": submit_num}
            )

        # Add job to the queue
        existing_jobs = [job.id for job in task_queue.jobs]
        
        if not any(submit_num in job_id for job_id in existing_jobs):
            job = await enqueue_job(
                func=run_userfile,
                args=(
                    target_dir,
                    txt_file_path,
                    py_file_path,
                    job_alpha,               # ex) 0.05 (manual 모드 기본값 포함)
                    job_power,               # ex) 0.8
                    job_sigma,               # ex) 1.0
                    job_delta,               # ex) 1.0
                    selected_subgroups,
                    final_target_sample_size,
                    job_primary_parameter,   # ex) "AHI" 또는 "" (manual)
                    submit_id,
                    input_var_list,
                    output_var_list,
                    user_id,
                    submit_num,
                    filter_db_names_list,
                    age_cohort_val,
                    pediatric_bands_list,
                    exclude_edf_paths_list,
                ),
                user_id=user_id,
                submit_num=submit_num,
            )
            # Add logging to verify job creation
            logger.info(f"Job created with ID: {job.id if job else 'No Job Created'}")
            
            # Confirm job creation
            if job and job.id:
                    logger.info(f"Job created and job_id {job.id} saved to MongoDB.")
            else:
                logger.error(f"Job not created successfully for submit_num: {submit_num}")
                raise HTTPException(status_code=500, detail="Job creation failed.")
                
        else:
            return BaseResponse(
                status=400,
                message="Job is already in the queue",
                data={"submit_num": submit_num}
            )

        # Job이 취소되었는지 확인
        if await is_job_canceled(job.id):
            job_status = 0
        else:
            job_status = 1

        # Update progress status in DB
        await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": {"submit_list.$.progress_status": job_status}}
        )
        
        # Set the SUBMIT_ID environment variable
        os.environ["SUBMIT_ID"] = str(submit_id)
        os.environ["SUBMIT_NUM"] = str(submit_num)

        # 백그라운드에서 사용자 파일 실행 작업 추가
        logger.info("Adding background task to run user file")
        logger.info(f"user_id!!!!: {user_id}")
        logger.info(f"submit_id!!!!: {submit_id}")
        logger.info(f"submit_num!!!!: {submit_num}")
        # background_tasks.add_task(run_userfile, target_dir, txt_file_path, py_file_path, selected_power, submit_id, input_var_list, output_var_list, user_id, submit_num)
        
        # return {
        #     "submit_id": str(submit_id),
        #     "submit_title": submit_title,
        #     "submit_description": submit_description,
        #     "selected_power" : selected_power,
        #     "txt_file_path": txt_file_path,
        #     "py_file_path": py_file_path
        # }
        
        return BaseResponse(
                status=200,
                message="OK",
                data={
                    "submit_id": str(submit_id),
                    "submit_num": str(submit_num),
                    "job_status": job_status,
                    "job_id": job.id
                }
            )
    except HTTPException as http_exc:
        raise http_exc
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 
    
@router.get("/submit_table/", response_model=List[dict])
async def get_submits():
    db = await get_database()
    try:
        pipeline = [
            {"$unwind": "$submit_list"},  # Flatten the submit_list array
            {"$project": {  # Select necessary fields
                "_id": "$_id",
                "user_id": 1,
                "submit_num": "$submit_list.submit_num",
                "submit_time": {
                    "$ifNull": ["$submit_list.submit_time", None]  # Handle missing `submit_time`
                },
                "submit_title": "$submit_list.submit_title",
                "submit_description": "$submit_list.submit_description",
                "submit_path":"$submit_list.submit_path",
            }}
        ]
        
        # Perform the aggregation
        submits = await db.submits.aggregate(pipeline).to_list(None)
        
        # Iterate over each submission to retrieve files in the `submit_path` directory
        for submit in submits:
            
            submit["_id"] = str(submit["_id"])  # Convert `_id` to string
            submit_path = submit.get("submit_path", "")
    
            # Retrieve files if path exists
            if submit_path and os.path.exists(submit_path):
                submit["files"] = [
                    {
                        "name": file,
                        "size": os.path.getsize(os.path.join(submit_path, file)),
                    }
                    for file in os.listdir(submit_path)
                ]
            else:
                submit["files"] = []
                
            # Convert `submit_time` to a readable format
            if submit["submit_time"]:
                try:
                    submit["submit_time"] = datetime.fromisoformat(submit["submit_time"]).isoformat()
                except ValueError:
                    submit["submit_time"] = None  # Handle invalid dates
        return submits
    except Exception as e:
        # Handle errors
        raise HTTPException(status_code=500, detail=str(e))
        
# 개별 제출 디테일 출력하기 위함 (관리자)
@router.get("/submit_detail/admin/{submit_num}") 
async def get_submit_detail(submit_num: str, admin: str = Depends(get_current_admin)):
    try:
        db = await get_database()

        # logs 컬렉션에서 user_id, submits_id, log_list.submit_num 필드 기반으로 데이터 조회
        log_data = await db.logs.find_one(
            {
                "log_list.submit_num": submit_num
            },
            {"log_list.$": 1, "user_id": 1}
        )
        if log_data is None:
            raise HTTPException(status_code=404, detail="Log data not found")
        
        # log_list 내에서 submit_num에 해당하는 항목을 찾음
        log_list = log_data.get("log_list", [])
        matching_log = next((log for log in log_list if log.get("submit_num") == submit_num), None)

        if not matching_log:
            raise HTTPException(status_code=404, detail="Matching log for submit_num not found")

        # status_log 내의 timestamp를 datetime 형식으로 변환
        for log in matching_log.get("status_log", []):
            if "timestamp" in log:
                log["timestamp"] = datetime.fromisoformat(log["timestamp"])
        
        raw_status_log = matching_log.get("status_log", [])
        user_id = log_data.get("user_id")
        progress_status = None
        if user_id:
            progress_status = await _safe_reconcile_progress_status(
                db, user_id, submit_num, raw_status_log
            )
        status_log = _normalize_status_log_for_response(raw_status_log)
        return {
            "progress_status": progress_status,
            "log_data": {
                "parameter_value": matching_log.get("parameter_value", "N/A"),
                "status_log": status_log
            }
        }

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 

@router.get("/submit_detail/{submit_num}") 
async def get_submit_detail(submit_num: str, user: str = Depends(get_current_user)):
    try:
        db = await get_database()
        user_id = user.get("user_id")  # 사용자 ID 추출

        # logs 컬렉션에서 user_id, submits_id, log_list.submit_num 필드 기반으로 데이터 조회
        log_data = await db.logs.find_one(
            {
                "user_id": user_id,
                "log_list.submit_num": submit_num
            },
            {"log_list.$": 1}  # 해당 submit_num에 맞는 log_list만 가져옵니다.
        )
        if log_data is None:
            raise HTTPException(status_code=404, detail="Log data not found")
        
        # log_list 내에서 submit_num에 해당하는 항목을 찾음
        log_list = log_data.get("log_list", [])
        matching_log = next((log for log in log_list if log.get("submit_num") == submit_num), None)

        if not matching_log:
            error_detail = ErrorDetail(code="NOT_FOUND", message="해당 제출에 대한 로그가 없습니다.", details=NotFoundField(notfound_fields=["submit_num"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())
        
        # status_log 내의 timestamp를 datetime 형식으로 변환
        for log in matching_log.get("status_log", []):
            if "timestamp" in log:
                log["timestamp"] = datetime.fromisoformat(log["timestamp"])
        
        raw_status_log = matching_log.get("status_log", [])
        progress_status = await _safe_reconcile_progress_status(
            db, user_id, submit_num, raw_status_log
        )
        status_log = _normalize_status_log_for_response(raw_status_log)
        return {
            "progress_status": progress_status,
            "log_data": {
                "parameter_value": matching_log.get("parameter_value", "N/A"),
                "status_log": status_log
            }
        }

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 

@router.post("/archive_preview")
async def archive_preview(
    user: str = Depends(get_current_user),
    archive: UploadFile = File(...),
):
    """ZIP 내 파일 경로 목록(트리 표시용). 압축은 풀지 않고 목록만 반환."""
    try:
        fn = (archive.filename or "").lower()
        if not fn.endswith(".zip"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="archive는 .zip 파일만 지원합니다.",
            )
        raw = await archive.read()
        paths = list_zip_paths_from_bytes(raw)
        return BaseResponse(
            status=200,
            message="OK",
            data={"paths": paths},
        )
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve)
        ) from ve
    except Exception as e:
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(
                status=500, message="An error occurred", error=error_detail
            ).dict(),
        )


# 제출 전 main.py 룰 검증하기 위함 (main_py 단일 파일 또는 submission.zip)
@router.post("/validation")
async def validation_main_py(
    user: str = Depends(get_current_user),
    main_py: Optional[UploadFile] = File(None),
    archive: Optional[UploadFile] = File(None),
):
    try:
        if main_py is None and archive is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="main_py 또는 archive(submission.zip) 중 하나를 보내야 합니다.",
            )
        if main_py is not None and archive is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="main_py와 archive는 동시에 보낼 수 없습니다.",
            )

        archive_paths: Optional[list] = None
        if archive is not None:
            fn = (archive.filename or "").lower()
            if not fn.endswith(".zip"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="archive는 .zip 파일만 지원합니다.",
                )
            raw = await archive.read()
            try:
                archive_paths = list_zip_paths_from_bytes(raw)
            except ValueError as ve:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(ve),
                ) from ve
            try:
                file_content_str = extract_submission_archive_preview_from_bytes(raw)
            except ValueError as ve:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(ve),
                ) from ve
        else:
            file_content = await main_py.read()
            file_content_str = file_content.decode("utf-8")
        required_code = """
            if __name__ == "__main__":
                file_path = sys.argv[1]         
                data = np.load(file_path, allow_pickle=True)
                if isinstance(data, np.ndarray) and data.dtype != object :
                    result = main(data)
                else:
                    result = main(*data)

                result = [
                    "INVALID" if value is None or (isinstance(value, (float, int)) and (np.isnan(value) or np.isinf(value)))
                    else value
                    for value in result
                ]
                
                print(f"RESULT_START{json.dumps(result)}RESULT_END")
            """
        isRequiredCodePresent = contains_code(file_content_str, required_code)

        parameter_dict = parse_function(file_content_str)
        if not parameter_dict:
            return BaseErrorResponse(
                status=422,
                message="Unprocessable Entity",
                error=ErrorDetail(
                    code="NO_MAIN_FUNCTION",
                    message=(
                        "main.py에서 'main' 함수를 찾을 수 없거나 시그니처를 해석할 수 없습니다. "
                        "코드를 확인해 주세요."
                    ),
                ),
            )
        else:
            input_var_list = parameter_dict['input_list']
            output_var_list = parameter_dict['return_list']

            db = await get_database()

            # Fetch parameter names from the database
            name_document = await db.parameternames.find_one({})

            input_name_list = []
            output_name_list = []
            if name_document:
                input_name_list = name_document.get("input_name_list", [])
                output_name_list = name_document.get("output_name_list", [])

            input_undefined_elements = check_elements(input_var_list, input_name_list)
            output_undefined_elements = check_elements(output_var_list, output_name_list)
            if input_undefined_elements or output_undefined_elements:
                ko_parts = []
                if input_undefined_elements:
                    ko_parts.append(f"입력 파라미터에 허용되지 않은 이름: {input_undefined_elements}")
                if output_undefined_elements:
                    ko_parts.append(
                        f"출력 파라미터에 허용되지 않은 이름: {output_undefined_elements}"
                    )
                summary_ko = "main.py의 main() 함수의 입출력 정보가 플랫폼 스키마와 일치하지 않습니다.\n" + "\n".join(
                    ko_parts
                )
                return BaseErrorResponse(
                    status=422,
                    message="Unprocessable Entity",
                    error=ErrorDetail(
                        code="INVALID_PARAMETERS",
                        message=summary_ko,
                        details=InvalidMainParameterDetails(
                            input_undefined=input_undefined_elements,
                            output_undefined=output_undefined_elements,
                        ),
                    ),
                )
            elif not isRequiredCodePresent:
                return BaseErrorResponse(
                    status=422,
                    message="Unprocessable Entity",
                    error=ErrorDetail(
                        code="INVALID_REQUIRED_CODE",
                        message="main.py 파일에 필요한 코드 블록이 누락되었습니다. 코드를 확인해 주세요."
                    )
                )
            else:
                data = {
                    "input_var_list": input_var_list,
                    "output_var_list": output_var_list,
                }
                if archive_paths is not None:
                    data["paths"] = archive_paths
                return BaseResponse(
                    status=200,
                    message="OK",
                    data=data,
                )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 
    
@router.get("/list")
async def get_submission_list(
    request: Request,  # 실제 전달된 파라미터 확인용
    user: str = Depends(get_current_user),
    sort: str = Query("desc"),
    startdate: Optional[str] = Query(None),
    enddate: Optional[str] = Query(None),
    filter: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    page: int = Query(1, ge=1)
):
    """
    사용자 제출 리스트 API
    """
    try:
        # 허용된 파라미터
        allowed_params = {"sort", "startdate", "enddate", "filter", "keyword", "page"}

        # 실제 전달된 파라미터
        query_params = set(request.query_params.keys())

        # 예상치 못한 파라미터
        unexpected_params = query_params - allowed_params

        if unexpected_params : 
            unexpected_fields = ", ".join(unexpected_params)
            message = f"허용되지 않은 {unexpected_fields} 필드가 제공되었습니다."
            error_detail = ErrorDetail(code="MISSING_REQUIRED_FIELDS", message=message, details = UnexpectedField(unexpected_fields=list(map(str, unexpected_params))))
            return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=UnexpectedErrorResponse(status=400, message="Bad Request", error=error_detail).dict())
        
        # sort 유효성 검사 : asc, desc 중 하나만 허용 (미입력 시 desc)
        ALLOWED_SORT_VALUES = {"asc", "desc"}
        if not sort:
            sort = "desc"  # 기본값 설정
        elif sort not in ALLOWED_SORT_VALUES:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="sort는 asc, desc 중 하나여야 합니다.", details=InvalidField(invalid_fields=["sort"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # filter 유효성 검사
        ALLOWED_FILTER_VALUES = {"0", "1", "2"}  # 허용 가능한 값
        if not filter:
            filter = "012"  # 기본값: 전체
        elif not set(filter).issubset(ALLOWED_FILTER_VALUES) or len(set(filter)) > 3:
            # filter 값이 허용된 값 범위 내에 있지 않거나 중복을 제거한 길이가 3 초과일 경우
            error_detail = ErrorDetail(code="INVALID_INPUT", message="filter는 진행중, 완료, 에러 중 최대 3개까지 선택 가능합니다.", details=InvalidField(invalid_fields=["filter"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        # keyword 유효성 검사
        if keyword and len(keyword.strip()) < 2:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="keyword는 공백 제외 2자 이상이어야 합니다.", details=InvalidField(invalid_fields=["keyword"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

        user_id = user.get("user_id") 
        db = await get_database()

        # Aggregation 파이프라인 구성
        pipeline = []
        pipeline.append({"$match": {"user_id": user_id}})
        
        # submit_list 내부 필터링
        match_conditions = []

        # 날짜 유효성 검사
        if startdate and enddate:  # 둘 다 None이 아닌 경우에만
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                error_detail = ErrorDetail(code="INVALID_INPUT", message="날짜 형식은 YYYYMMDD 여야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())

            kst = pytz.timezone('Asia/Seoul')
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

            start_date_str = start_date.isoformat()
            end_date_str = end_date.isoformat()

            if start_date > end_date:
                error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate는 enddate보다 앞서야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
                return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
            
            # 필터 조건에 날짜 범위 추가
            match_conditions.append(
                {
                    "submit_list.submit_time": {
                        "$gte": start_date_str,
                        "$lte": end_date_str
                    }
                }
            )
        elif startdate or enddate:
            error_detail = ErrorDetail(code="INVALID_INPUT", message="startdate와 enddate는 둘 다 입력되어야 합니다.", details=InvalidField(invalid_fields=["startdate", "enddate"]))
            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content= InvalidErrorResponse(status=422, message="Unprocessable Entity", error=error_detail).dict())
        
        sort_order = ASCENDING if sort == "asc" else DESCENDING

        # 필터링 조건 추가
        if filter:
            if len(str(filter)) == 1:  # '1', '2' 등 단일 숫자
                match_conditions.append({"submit_list.progress_status": int(filter)})
            else:
                match_conditions.append({"submit_list.progress_status": {"$in": [int(c) for c in str(filter)]}})
        if keyword:
            match_conditions.append(
                {
                    "$or": [
                        {"submit_list.submit_title": {"$regex": keyword, "$options": "i"}},
                        {"submit_list.submit_description": {"$regex": keyword, "$options": "i"}},
                    ]
                }
            )

        # submit_list 내부 조건 필터링
        if match_conditions:
            pipeline.append({"$unwind": "$submit_list"})
            print(f"🔹 Query Pipeline: {pipeline}")
            pipeline.append({"$match": {"$and": match_conditions}})
        else:
            pipeline.append({"$unwind": "$submit_list"})  # 조건 없이 전체 데이터 처리

        # 필요한 필드만 선택
        pipeline.append({
            "$project": {
                "_id": 0,
                "submit_num": "$submit_list.submit_num",
                "submit_title": "$submit_list.submit_title",
                "submit_description": "$submit_list.submit_description",
                "submit_time": {
                    "$ifNull": ["$submit_list.submit_time", datetime.now().isoformat()]
                },
                "progress_status": "$submit_list.progress_status",
                "progress_stage": {
                    "$switch": {
                        "branches": [
                            {"case": {"$eq": ["$submit_list.progress_status", 0]}, "then": "데이터 전처리 진행 중"},
                            {"case": {"$eq": ["$submit_list.progress_status", 1]}, "then": "사용자 모델 실행 중"},
                            {"case": {"$eq": ["$submit_list.progress_status", 2]}, "then": "성능 분석 완료"},
                            {"case": {"$eq": ["$submit_list.progress_status", 3]}, "then": "작업이 중단되었습니다."},
                        ],
                        "default": "알 수 없음"
                    }
                },
            }
        })

        # 정렬 및 페이지네이션
        page_size = 15
        pipeline.append({"$sort": {"submit_time": sort_order}})
        pipeline.append({"$skip": (page - 1) * page_size})
        pipeline.append({"$limit": page_size})
        
        print(f" Query Pipeline: {pipeline}")

        # Aggregation 실행
        submits = await db.submits.aggregate(pipeline).to_list(None)
        
        # Total count 계산
        if match_conditions:
            total_count_cursor = db.submits.aggregate([
                {"$match": {"user_id": user_id}},
                {"$unwind": "$submit_list"},
                {"$match": {"$and": match_conditions}},
                {"$count": "total_count"}
            ])
        else:
            total_count_cursor = db.submits.aggregate([
                {"$match": {"user_id": user_id}},
                {"$unwind": "$submit_list"},
                {"$count": "total_count"}
            ])
        total_count_list = await total_count_cursor.to_list(None)
        total_count = total_count_list[0]["total_count"] if total_count_list else 0

        # 결과 변환
        content = [
            {
                "submit_num": submit.get("submit_num", "N/A"),
                "submit_title": submit.get("submit_title", "N/A"),
                "submit_description": submit.get("submit_description", "N/A"),
                "submit_time": datetime.fromisoformat(submit.get("submit_time")),
                "progress_status": submit.get("progress_status", "N/A"),
            }
            for submit in submits
        ]
        await reconcile_progress_status_with_logs(db, user_id, content)
        total_pages = (total_count + page_size - 1) // page_size
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "current_index": page,
                "total_index": total_pages,
                "content": content,
            },
        )
    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        ) 

@router.get("/list/admin")
async def get_admin_task_list(
    request: Request,
    admin: str = Depends(get_current_admin),
    sort: str = Query("desc"),
    startdate: Optional[str] = Query(None),
    enddate: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    filter: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    """
    관리자 제출 리스트 API
    """
    try:
        db = await get_database()
        sort_order = ASCENDING if sort == "asc" else DESCENDING
        match_conditions = []

        if startdate and enddate:
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                raise HTTPException(
                    status_code=422,
                    detail="startdate와 enddate는 YYYYMMDD 형식이어야 합니다.",
                )
            kst = pytz.timezone("Asia/Seoul")
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            match_conditions.append(
                {
                    "submit_list.submit_time": {
                        "$gte": start_date.isoformat(),
                        "$lte": end_date.isoformat(),
                    }
                }
            )
        if search and keyword:
            search_fields = {
                "submitTitle": "submit_list.submit_title",
                "submitNumber": "submit_list.submit_num",
                "userId": "user_id",
            }
            field = search_fields.get(search)
            if not field:
                raise HTTPException(
                    status_code=422, detail="잘못된 검색 필드입니다."
                )
            match_conditions.append({field: {"$regex": keyword, "$options": "i"}})

        if filter:
            match_conditions.append(
                {
                    "submit_list.progress_status": {
                        "$in": [int(status) for status in filter]
                    }
                }
            )

        tasks, total_count, total_progress_count, total_pages = await fetch_admin_tasks(
            db, match_conditions, sort_order, page
        )
        await reconcile_progress_status_batch(db, tasks)
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "total_progress_count": total_progress_count,
                "current_index": page,
                "total_index": total_pages,
                "content": tasks,
            },
        )
    except HTTPException as http_exc:
        raise http_exc
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=BaseErrorResponse(
                status=500, message="An error occurred", error=str(e)
            ).dict(),
        )
        
@router.get("/list/admin/progress")
async def get_admin_progress_list(
    request: Request,
    admin: str = Depends(get_current_admin),
    sort: str = Query("desc"),
    startdate: Optional[str] = Query(None),
    enddate: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
):
    """
    관리자 진행 중 작업 리스트 API
    """
    try:
        db = await get_database()
        sort_order = ASCENDING if sort == "asc" else DESCENDING
        match_conditions = []

        if startdate and enddate:
            if not (validate_date_format(startdate) and validate_date_format(enddate)):
                raise HTTPException(
                    status_code=422,
                    detail="startdate와 enddate는 YYYYMMDD 형식이어야 합니다.",
                )
            kst = pytz.timezone("Asia/Seoul")
            start_date = datetime.strptime(startdate, "%Y%m%d").replace(tzinfo=kst)
            end_date = datetime.strptime(enddate, "%Y%m%d").replace(tzinfo=kst)
            match_conditions.append(
                {
                    "submit_list.submit_time": {
                        "$gte": start_date.isoformat(),
                        "$lte": end_date.isoformat(),
                    }
                }
            )

        if search and keyword:
            search_fields = {
                "submitTitle": "submit_list.submit_title",
                "submitNumber": "submit_list.submit_num",
                "userId": "user_id",
            }
            field = search_fields.get(search)
            if not field:
                raise HTTPException(
                    status_code=422, detail="잘못된 검색 필드입니다."
                )
            match_conditions.append({field: {"$regex": keyword, "$options": "i"}})
            
            # progress_status: 1 (진행 중)과 progress_status: 3 (중단됨) 포함
            match_conditions.append(
                {
                    "submit_list.progress_status": {
                        "$in": [1, 3, 4]
                    }
                }
            )

        # 전체 작업 수 계산 (progress_only=False)
        _, total_count, _, _ = await fetch_admin_tasks(
            db, match_conditions, sort_order, page
        )

        # 진행 중 작업 수 및 작업 목록 계산 (progress_only=True)
        tasks, _, total_progress_count, total_pages = await fetch_admin_tasks(
            db, match_conditions, sort_order, page, progress_only=True
        )
        return BaseResponse(
            status=200,
            message="OK",
            data={
                "total_count": total_count,
                "total_progress_count": total_progress_count,
                "current_index": page,
                "total_index": total_pages,
                "content": tasks,
            },
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=BaseErrorResponse(
                status=500, message="An error occurred", error=str(e)
            ).dict(),
        )

@router.get("/download/{submit_id}/{submit_num}/{file_name}")
async def download_uploaded_file(
    submit_id: str,
    submit_num: str,
    file_name: str,
    user: str = Depends(get_current_user)
):
    """
    업로드된 파일 다운로드 API
    """
    try:
        # 사용자 검증 (Optional: 권한에 따라 변경 가능)
        user_id = user.get("user_id")
        db = await get_database()

        # 제출 정보 확인
        submission = await db.submits.find_one(
            {"_id": ObjectId(submit_id), "user_id": user_id, "submit_list.submit_num": submit_num}
        )

        if not submission:
            error_detail = ErrorDetail(code="NOT_FOUND", message="제출 정보를 찾을 수 없습니다.", details=NotFoundField(notfound_fields=["user_id", "submit_num"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        # 파일 경로 확인
        submit_path = next(
            (submit.get("submit_path") for submit in submission.get("submit_list", []) if submit.get("submit_num") == submit_num),
            None
        )

        if not submit_path:
            error_detail = ErrorDetail(code="NOT_FOUND", message="제출 경로를 찾을 수 없습니다.", details=NotFoundField(notfound_fields=["submit_path"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        # Verify file existence
        file_path = os.path.join(submit_path, file_name)
        if not os.path.exists(file_path):
            error_detail = ErrorDetail(code="NOT_FOUND", message="존재하지 않는 파일입니다.", details=NotFoundField(notfound_fields=["submit_path"]))
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content=NotFoundErrorResponse(status=404, message="Not Found", error=error_detail).dict())

        return FileResponse(
            file_path,
            filename=file_name,
            media_type="application/octet-stream"
        )

    except Exception as e:
        # 예외 발생 시 ErrorResponse로 반환
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict()
        )  
        
@router.post("/jobs/stop/{job_id}")
async def cancel_job_endpoint(job_id: str):
    try:
        # Fetch job from Redis
        job = Job.fetch(job_id, connection=redis_conn)
        if not job:
            logger.error(f"Job with ID {job_id} not found in Redis")
            raise HTTPException(status_code=404, detail=f"Job with ID {job_id} not found")

        # Check if the job is already stopped
        redis_status = redis_conn.hget(f"job_meta:{job_id}", "status")
        if redis_status == b"stopped" or job.meta.get("status") == "stopped":
            logger.info(f"Job {job_id} is already stopped")
            return JSONResponse(
                status_code=200,
                content={
                    "status": 200,
                    "message": "Job is already stopped",
                    "data": {"job_id": job_id, "progress_status": 3}
                }
            )

        logger.info(f"[STOP_JOB] Attempting to stop job: {job_id}")

        # Step 1: Fetch submit_num from MongoDB
        db = await get_database()
        submission = await db.submits.find_one(
            {"submit_list.job_id": job_id},
            {"user_id": 1, "submit_list.$": 1}
        )
        if not submission:
            logger.warning(f"[STOP_JOB] No submission found for job_id: {job_id}. Will try Redis only.")
            submit_num = None  # fall back
        else:
            submit = submission["submit_list"][0]
            submit_num = submit.get("submit_num")
            user_id = submission.get("user_id")

        # Step 2: Update progress_status to '중단 중 (4)' immediately
        await db.submits.update_one(
            {"submit_list.job_id": job_id},
            {"$set": {"submit_list.$.progress_status": 4}}  # 4 = 중단 중
        )
        logger.info(f"[STOP_JOB] Progress status for job {job_id} updated to 4 (Stopping in progress).")

        # Step 3: Stop job in Redis
        await stop_job_with_status_update(job_id)
        logger.info(f"[STOP_JOB] Job {job_id} stopped successfully in Redis.")

        # Step 4: Update progress_status to '중단 완료 (3)'
        result = await db.submits.update_one(
            {"submit_list.job_id": job_id},
            {"$set": {"submit_list.$.progress_status": 3}}  # 3 = 중단 완료
        )

        if result.modified_count == 0:
            logger.error(f"[STOP_JOB] Failed to update progress_status for job_id: {job_id}")
            redis_conn.hset(f"job_meta:{job_id}", "status", "running")  # Rollback Redis
            raise HTTPException(
                status_code=500,
                detail="Failed to update progress_status in the database."
            )

        logger.info(f"[STOP_JOB] Progress status for job {job_id} updated to 3 (Stopped).")

        return JSONResponse(
            status_code=200,
            content={
                "status": 200,
                "message": "Job stopped successfully",
                "data": {"job_id": job_id, "submit_num": submit_num, "progress_status": 3}
            }
        )

    except Exception as e:
        logger.error(f"Failed to stop job {job_id}: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "status": 500,
                "message": "An error occurred",
                "error": {
                    "code": "500",
                    "message": "Exception",
                    "details": str(e)
                }
            }
        )

@router.delete("/jobs/delete/{job_id}")
async def delete_job_endpoint(job_id: str, admin: str = Depends(get_current_admin)):
    """
    Delete a job and its associated data from the database and Redis.
    """
    try:
        db = await get_database()

        # Step 1: Fetch the submission details based on job_id
        submission = await db.submits.find_one(
            {"submit_list.job_id": job_id},
            {"submit_list.$": 1}  # Fetch only the matched `submit_list` entry
        )

        if not submission:
            raise HTTPException(
                status_code=404,
                detail=f"Job with job_id {job_id} not found in the database."
            )

        submit = submission["submit_list"][0]  # Extract the matched entry
        submit_num = submit.get("submit_num")
        submit_path = submit.get("submit_path")
        user_id = submission.get("user_id")

        if not submit_num or not submit_path:
            raise HTTPException(
                status_code=500,
                detail="Missing required fields `submit_num` or `submit_path`."
            )

        # Step 2: Remove the job from Redis
        try:
            delete_job(job_id)
        except Exception as e:
            logger.warning(f"Failed to delete job {job_id} from Redis: {e}")

        # Step 3: Remove the submission from the database
        result = await db.submits.update_one(
            {"submit_list.job_id": job_id},
            {"$pull": {"submit_list": {"job_id": job_id}}}  # Remove the matching entry from `submit_list`
        )

        if result.modified_count == 0:
            raise HTTPException(
                status_code=404,
                detail=f"Failed to delete job {job_id} from the database."
            )

        # Step 4: Optionally delete associated files
        if os.path.exists(submit_path):
            try:
                for file in os.listdir(submit_path):
                    file_path = os.path.join(submit_path, file)
                    os.remove(file_path)
                os.rmdir(submit_path)
            except Exception as e:
                logger.warning(f"Failed to delete files in {submit_path}: {e}")

        logger.info(f"Successfully deleted job {job_id} and its data.")

        return BaseResponse(
            status=200,
            message="Job deleted successfully",
            data={"job_id": job_id, "submit_num": submit_num},
        )

    except HTTPException as http_exc:
        logger.error(f"HTTP error while deleting job {job_id}: {http_exc.detail}")
        raise http_exc
    except Exception as e:
        logger.error(f"Failed to delete job {job_id}: {e}")
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(
                status=500, message="An error occurred", error=error_detail.dict()
            ),
        )

@router.post("/jobs/restart/{job_id}")
async def restart_job_endpoint(job_id: str, admin: str = Depends(get_current_admin)):
    try:
        # Fetch the specific submission data based on the job_id
        db = await get_database()
        logger.info(f"Restarting job with ID: {job_id}")

        submission = await db.submits.find_one(
            {"submit_list.job_id": job_id},
            {"user_id": 1, "submit_list.$": 1}  # Fetch only the matched job details
        )

        if not submission:
            logger.error(f"No submission found for job_id: {job_id}")
            raise HTTPException(
                status_code=404, 
                detail=f"Job with job_id {job_id} not found."
            )

        # Locate the specific submission entry in submit_list
        submit = submission["submit_list"][0]  # $ operator ensures this is the matched item
        logger.info(f"Matched submit entry: {submit}")

        # Extract required fields
        submit_num = submit.get("submit_num")
        submit_path = submit.get("submit_path")
        input_user_parameters = submit.get("input_user_parameters")
        output_user_parameters = submit.get("output_user_parameters")
        # selected_power = submit.get("selected_power")
        user_id = submission.get("user_id")  # Parent-level user_id

        selected_subgroups = submit.get("selected_subgroups")
        target_sample_size = submit.get("target_sample_size")
        age_cohort_restart = submit.get("age_cohort") or "adult"
        pediatric_bands_restart = submit.get("pediatric_age_bands")
        
        # JSON 파싱 필요할 수 있음
        selected_subgroups = json.loads(selected_subgroups) if isinstance(selected_subgroups, str) else selected_subgroups
        target_sample_size = int(target_sample_size) if target_sample_size is not None else None
        
        
        logger.info(f"Extracted data - submit_num: {submit_num}, submit_path: {submit_path}, user_id: {user_id}")

        # Verify required fields
        if not all([submit_path, user_id, submit_num]):
            logger.error("Missing required fields in submission data.")
            raise HTTPException(
                status_code=500, 
                detail="Missing required fields: `submit_path`, `user_id`, or `submit_num`."
            )

        # Prepare the file paths
        txt_file_path = os.path.join(submit_path, "requirements.txt")
        py_file_path = os.path.join(submit_path, "main.py")
        logger.info(f"File paths - txt_file_path: {txt_file_path}, py_file_path: {py_file_path}")

        # Enqueue job using `run_userfile` directly
        job = task_queue.enqueue_call(
            func=run_userfile,
            args=(
                submit_path,
                txt_file_path,
                py_file_path,
                submit.get("alpha"),
                submit.get("power"),
                submit.get("sigma"),
                submit.get("delta"),
                selected_subgroups, 
                target_sample_size,   
                submit.get("primary_parameter"),
                submission["_id"],
                input_user_parameters,
                output_user_parameters,
                user_id,
                submit_num,
                submit.get("filter_db_names"),
                age_cohort_restart,
                pediatric_bands_restart,
                submit.get("exclude_edf_paths"),
            ),
            timeout=-1,
            result_ttl=-1
        )
        # Job이 중단된 상태인지 확인
        if submit.get("progress_status") != 3:
            logger.warning(f"Job {job_id} is not in a stopped state. Cannot restart.")
            raise HTTPException(
                status_code=400,
                detail="Only jobs with progress_status = 3 (stopped) can be restarted."
            )

        # Update the database with the new job_id and reset progress_status
        update_result = await db.submits.update_one(
            {
                "submit_list.submit_num": submit_num,
                "submit_list.progress_status": {"$ne": 1}  # 이미 실행 중인 작업은 제외
            },
            {
                "$set": {
                    "submit_list.$.job_id": job.id,
                    "submit_list.$.progress_status": 1  # Running 상태로 업데이트
                }
            }
        )
        
        
        if update_result.modified_count == 0:
            logger.error(f"Failed to update job_id in the database for job {job_id}")
            raise HTTPException(
                status_code=500,
                detail=f"Failed to update job_id in the database for job {job_id}",
            )

        logger.info(f"Job {job.id} restarted successfully for submit_num: {submit_num}")

        return BaseResponse(
            status=200,
            message="Job restarted successfully",
            data={"old_job_id": job_id, "new_job_id": job.id},
        )
        
    except HTTPException as http_exc:
        logger.error(f"HTTP error while restarting job {job_id}: {http_exc.detail}")
        raise http_exc
    except Exception as e:
        logger.error(f"Failed to restart job {job_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to restart job: {e}"
        )

@router.get("/job-status")
async def get_job_status():
    try:
        job_status_list = fetch_job_status("submissions")
        return {"queued_jobs": job_status_list}
    except Exception as e:
        error_detail = ErrorDetail(code="500", message="Exception", details=str(e))
        return BaseErrorResponse(
            status=500, message="An error occurred", error=error_detail.dict()
        )
