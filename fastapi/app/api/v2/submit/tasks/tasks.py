import ast
import os
import asyncio
import shutil
import time
from typing import Optional
from fastapi import HTTPException
from app.api.v2.submit.utils_submit import set_permissions_recursive
from app.api.v2.answer import get_sampling_data
from app.api.v2.submit.tasks.utils_tasks import notify_progress, status_log_has_failed
from app.api.v2.submit.tasks.virtualenv import setup_virtual_environment
from app.api.v2.submit.tasks.performance import (
    get_evaluation_function,
    calculate_performance,
    bland_altman,
    bland_altman_overall,
    bland_altman_strata_panels,
)
from app.api.v2.submit.tasks.data_processing import (
    merge_data,
    generate_subgroup_reports,
    generate_pediatric_band_reports,
    generate_overall_statistics,
    subgroup_age_label,
    subgroup_bmi_label,
    pediatric_age_band,
    pediatric_combined_range_key,
    normalize_pediatric_bands,
    is_real_number,
    map_race,
)
from app.api.v2.submit.tasks.utils_worker import is_job_canceled
from app.api.v2.submit.tasks.tmp_cleanup import cleanup_stale_worker_tmp, remove_job_venv

from pymongo.errors import PyMongoError
import logging
from app.core.database.db_manager import get_database
import json
import sys
from rq import get_current_job
from redis import Redis

# EDF 파일 루트: EXTERNAL_MOUNT_PATH → 컨테이너 /shared 마운트
#   /shared/data/edf_transform_v4/<cohort>/<file.edf>  ↔  호스트 …/data/edf_transform_v4/…
# 공개 스냅샷에는 ASAN/AMC 임상 데이터가 포함되지 않음. EDF_TRANSFORM_DIR 로 경로 덮어쓰기 가능.
_DEFAULT_EDF_TRANSFORM_DIR = "/shared/data/edf_transform_v4"

# Ensure the project root is in the Python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../..")))

"""Submission Worker – run_userfile()
================================================
이 파일은 RQ 워커가 수행하는 메인 비동기 작업을 정의합니다.
데이터 샘플링부터 사용자 모델 실행, 성능 평가, 통계 집계, DB 업데이트까지
end-to-end 파이프라인이 들어 있습니다.

샘플링·통계 흐름
----------------
1. answer.get_sampling_data()
   • MongoDB `answers` 에서 후보 레코드 조회
   • data_processing.balanced_stratified_sampling() 호출해 **target_sample_size** 만큼 추출
   → 결과 `edf_and_value` (EDF별 실제 vs 예측 값 딕트)

2. run_userfile() 내부
   a. 메타데이터(all_metadata) 수집 후 **unique_samples** 로 중복 제거
   b. generate_subgroup_reports(sampled_records) – 샘플 기준 통계(n==sampled_n)
   c. DB `submits.submit_list.$` 업데이트:
      - sampled_n, target_sample_size
      - flattened subgroup stats & count_info
      - performance_result_* per subgroup

3. evaluation.py
   • 보고서 API에서 selected_subgroups 에 맞춰 통계 및 퍼포먼스 반환.

중요 규칙
• 샘플링 수(`target_sample_size`)는 backend 단일 소스.
• 통계 함수에는 **중복 없는 sampled_records** 만 넘긴다.
"""

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def check_cancel(redis_conn, job_key, db, user_id, submit_num, process=None, retries=3, delay=1):
    try:
        job_id = job_key.split(":")[-1]
        is_canceled_redis = redis_conn.sismember("canceled_jobs", job_id)
        status_in_meta = redis_conn.hget(f"job_meta:{job_id}", "status")

        if isinstance(status_in_meta, bytes):
            status_in_meta = status_in_meta.decode()

        is_canceled_mongo = await is_job_canceled(job_id)

        if is_canceled_redis or status_in_meta == "canceled" or is_canceled_mongo:
            # 추가: 현재 프로세스가 있으면 즉시 종료
            if process and process.returncode is None:
                logger.info(f"Terminating process for job {submit_num}")
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=3)  # 종료 대기
                except asyncio.TimeoutError:
                    logger.info(f"Force killing process for job {submit_num}")
                    process.kill()
                    await asyncio.wait_for(process.wait(), timeout=3)

            # DB 상태 업데이트 시도
            for attempt in range(retries):
                try:
                    result = await db.submits.update_one(
                        {"user_id": user_id, "submit_list.submit_num": submit_num},
                        {"$set": {"submit_list.$.progress_status": 3}}
                    )

                    if result.modified_count == 1:
                        await notify_progress(
                            "관리자에 의해 작업이 정지되었습니다.",
                            user_id,
                            submit_num,
                            None,
                            total_elapsed_time=0,
                            status="canceled"
                        )
                        return True
                    else:
                        raise PyMongoError(f"No document updated for job {job_id}")

                except PyMongoError as e:
                    await asyncio.sleep(delay * (2 ** attempt))
            return True
        return False
    except Exception as e:
        logger.error(f"Error checking cancel status for job {submit_num}: {e}")
        return False

async def run_userfile(
    target_dir: str,
    txt_file_path: str,
    py_file_path: str,
    alpha: float,
    power: float,
    sigma: float,
    delta: float,
    selected_subgroups,
    target_sample_size,
    primary_parameter: Optional[str] = None,
    submit_id=None,
    input_var_list=None,
    output_var_list=None,
    user_id=None,
    submit_num=None,
    filter_db_names=None,
    age_cohort: str = "adult",
    pediatric_age_bands: Optional[list] = None,
    exclude_edf_paths=None,
):
    
    logger.info("Starting user file execution")
    logger.info(f"user_id!!!!: {user_id}")
    logger.info(f"submit_id!!!!: {submit_id}")
    logger.info(f"submit_num!!!!: {submit_num}")
    # Convert submit_id string to ObjectId if needed
    if isinstance(submit_id, str):
        try:
            from bson import ObjectId as _ObjId
            submit_id = _ObjId(submit_id)
        except Exception:
            pass
    
 
    job = get_current_job()
    
    from app.core.config import redis_url as build_redis_url

    redis_conn = Redis.from_url(build_redis_url(), decode_responses=False)
    job_key = f"rq:job:{job.id}"
    db = await get_database()
    process = None  # Subprocess reference
    temp_venv_dir = None

    async def cleanup_job_artifacts():
        if temp_venv_dir:
            remove_job_venv(str(submit_id), submit_num)
        await asyncio.to_thread(cleanup_stale_worker_tmp)

    async def exit_job(cancel_timer: bool = True):
        if cancel_timer:
            elapsed_time_updater_task.cancel()
        await cleanup_job_artifacts()
    
    # Set initial progress status to 1
    await db.submits.update_one(
        {"user_id": user_id, "submit_list.submit_num": submit_num},
        {"$set": {"submit_list.$.progress_status": 1}}
    )

    # Immediately check if the job is already canceled
    if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
        logger.info(f"Job {submit_num} was canceled by admin before virtual environment setup.")
        return
    
    total_start_time = time.time()
    total_elapsed_time = 0

    async def update_total_elapsed_time():
        nonlocal total_elapsed_time
        while True:
            await asyncio.sleep(1)
            total_elapsed_time = time.time() - total_start_time

    elapsed_time_updater_task = asyncio.create_task(update_total_elapsed_time())


    # Step 1: Setup Virtual Environment
    try:
        # Check for cancellation
        logger.info(f"Step 1: Setting up virtual environment for job {submit_num}")
        if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
            logger.info(f"Job {submit_num} was canceled by admin after virtual environment setup.")
            await exit_job()
            return
        
        temp_venv_dir = f"/tmp/venv_{submit_id}_{submit_num}"
        python_executable, specific_elapsed_time = await setup_virtual_environment(temp_venv_dir, txt_file_path, user_id, submit_num, submit_id, total_elapsed_time)
        total_elapsed_time += specific_elapsed_time
        
        # Check for cancellation
        if await check_cancel(redis_conn, job_key, db, user_id, submit_num):  
            logger.info(f"Job {submit_num} was canceled after virtual environment setup.")
            await exit_job()
            return

        logger.info(f"user_id - after: {user_id}")
        logger.info(f"submit_id- after: {submit_id}")
        logger.info(f"submit_num- after: {submit_num}")
        await notify_progress("가상 환경 설정 완료", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="completed")

        path_start_time = time.time()
        main_script_path = '/shared/run_test.py'
        if not os.path.isfile(main_script_path):
            raise FileNotFoundError(
                f"Evaluation runner missing: {main_script_path}. "
                "Mount shared/run_test.py or copy it to EXTERNAL_MOUNT_PATH."
            )
        try:
            os.chmod(main_script_path, 0o755)
        except OSError as chmod_err:
            # OSS compose mounts run_test.py read-only; execute bit is not required if already readable.
            logger.warning("chmod %s skipped: %s", main_script_path, chmod_err)
        other_path = '/shared/__pycache__'
        if os.path.exists(other_path):
            try:
                set_permissions_recursive(other_path, 0o755)
            except OSError as perm_err:
                logger.warning("chmod %s skipped: %s", other_path, perm_err)
        if os.path.exists(temp_venv_dir):
            set_permissions_recursive(temp_venv_dir, 0o755)
        total_elapsed_time += time.time() - path_start_time

    except Exception as e:
        await notify_progress(f"오류: 가상 환경 설정 실패 - {e}", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed", error_detail=str(e))
        await exit_job()
        return

    # Step 2: Data Sampling and Executing User Model
    try:
        while True:
            # 1-1) Data Sampling
            # await notify_progress(f"1-1) Data sampling", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="in-progress")
            fetch_start_time = time.time()

            try:
                # Check for cancellation
                if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
                    logger.info(f"Job {submit_num} was canceled before data sampling.")
                    await exit_job()
                    return
                
                edf_and_value = await get_sampling_data(
                    input_var_list,
                    output_var_list,
                    alpha,
                    power,
                    sigma,
                    delta,
                    selected_subgroups,
                    target_sample_size,
                    filter_db_names=filter_db_names,
                    age_cohort=age_cohort,
                    pediatric_age_bands=pediatric_age_bands,
                    exclude_edf_paths=exclude_edf_paths,
                )

                # 📌 샘플링 직후 DB에 샘플 개수 및 목표 샘플 크기 저장
                try:
                    sampled_n = len(edf_and_value)
                    await db.submits.update_one(
                        {"user_id": user_id, "submit_list.submit_num": submit_num},
                        {"$set": {
                            "submit_list.$.sampled_n": sampled_n,
                            "submit_list.$.target_sample_size": target_sample_size
                        }}
                    )
                except Exception as db_update_err:
                    logger.error(f"DB update after sampling failed: {db_update_err}")

                
            except Exception as e:
                await notify_progress(f"오류: 데이터 샘플링 실패 - {e}", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed", error_detail=str(e))
                await exit_job()
                return  # Stop further execution on error

            if not edf_and_value:
                await notify_progress("오류: 샘플링된 데이터가 비어 있음", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed")
                await exit_job()
                return  # Stop further execution on error
            
            # Check for cancellation
            if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
                logger.info(f"Job {submit_num} was canceled after data sampling.")
                await exit_job()
                return

            total_elapsed_time += time.time() - fetch_start_time
            await notify_progress("데이터 샘플링 완료", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="completed")

            edf_paths = []
            edf_base = os.environ.get("EDF_TRANSFORM_DIR", _DEFAULT_EDF_TRANSFORM_DIR).rstrip("/")
            for doc in edf_and_value:
                edf_name = list(doc.keys())[0]  # 예: shhs/shhs-visit1-900001.edf
                full_path = os.path.join(edf_base, edf_name)  # DB와 동일한 상대 경로(cohort/file.edf)
                exists = os.path.exists(full_path)
                # logger.info(f"[EDF FILE CHECK] {full_path} → Exists: {exists}")
                edf_paths.append(full_path)


            # import pyedflib

            # for idx, edf_path in enumerate(edf_paths):
            #     try:
            #         edf = pyedflib.EdfReader(edf_path)
            #         labels = edf.getSignalLabels()
            #         logger.info(f"[EDF SIGNAL CHECK] [{idx}] {edf_path} → labels: {labels}")
            #     except Exception as e:
            #         logger.error(f"[EDF SIGNAL ERROR] [{idx}] {edf_path} → Failed to read: {e}")
                    
                    
            # 2) Executing User Model
            execute_start_time = time.time()
            # delimiter = "--DELIM--"
            # analysis_command = [
            #     f"{temp_venv_dir}/bin/python", main_script_path
            # ] + edf_paths + [delimiter] + [target_dir] + [delimiter] + [temp_venv_dir] + [delimiter] + input_var_list + [delimiter] + output_var_list + [delimiter, str(submit_id)] + [delimiter] + [user_id] + [delimiter] + [submit_num]

            ### 보내는 방식 수정
            data_to_send = {
                "edf_paths": edf_paths,
                "target_dir": target_dir,
                "temp_venv_dir": temp_venv_dir,
                "input_var_list": input_var_list,
                "output_var_list": output_var_list,
                "submit_id": str(submit_id),
                "user_id": user_id,
                "submit_num": submit_num,
                "primary_parameter": primary_parameter if primary_parameter else "",  # manual 모드에서는 빈 문자열
                "alpha": alpha,
                "power": power,
                "sigma": sigma,
                "delta": delta,
            }
            stdin_data = json.dumps(data_to_send).encode()
            
            if await check_cancel(redis_conn, job_key, db, user_id, submit_num, process):
                await exit_job()
                return

            try:
                # Unbuffered 모드로 실행하여 실시간 출력 확인 가능하도록 함
                env_copy = os.environ.copy()
                env_copy["PYTHONUNBUFFERED"] = "1"
                
                process = await asyncio.create_subprocess_exec(
                    f"{temp_venv_dir}/bin/python", "-u", main_script_path,  # -u 옵션 추가 (unbuffered)
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env_copy
                )
                
                if await check_cancel(redis_conn, job_key, db, user_id, submit_num, process):
                    await exit_job()
                    return

                # Send JSON data to the subprocess and capture output
                logger.info(f"Sending JSON to subprocess: {stdin_data.decode()}")  # 직렬화된 데이터 로그 출력
                
                # stdin에 데이터 전송
                process.stdin.write(stdin_data)
                await process.stdin.drain()
                process.stdin.close()
                
                # 실시간으로 stdout과 stderr 읽기
                stdout_chunks = []
                stderr_chunks = []
                # NumPy/torch 호환 경고 블록은 한 번만 로그해 에러 로그가 나머지 진행 로그를 가리지 않게 함
                numpy_warning_logged = [False]  # list so inner function can assign

                async def read_stream(stream, chunks_list, stream_name):
                    try:
                        while True:
                            line = await stream.readline()
                            if not line:
                                break
                            decoded_line = line.decode('utf-8', errors='replace').rstrip()
                            if decoded_line:
                                chunks_list.append(decoded_line)
                                # 실시간 로그 출력 (진행 상황 확인용)
                                if stream_name == 'stdout':
                                    logger.info(f"[run_test stdout] {decoded_line}")
                                else:
                                    # 채널 누락 메시지는 에러 로그로 남기지 않고 스킵 (pass 처리, 대소문자 무시)
                                    _line_lower = decoded_line.lower()
                                    if "required channels are missing" in _line_lower or "validation failed for file" in _line_lower:
                                        pass  # 에러로 로깅하지 않음
                                    # stderr는 warning으로 해서 에러 로그가 이후 진행 로그를 가리지 않게 함
                                    elif "NumPy 1.x cannot be run" in decoded_line or "compiled using NumPy 1.x" in decoded_line:
                                        if not numpy_warning_logged[0]:
                                            numpy_warning_logged[0] = True
                                            logger.warning("[run_test stderr] NumPy/torch compatibility warning (further lines suppressed): %s", decoded_line[:120])
                                    elif numpy_warning_logged[0] and (
                                        "NumPy" in decoded_line or "numpy<2" in decoded_line
                                        or "pybind11" in decoded_line or "Traceback" in decoded_line
                                        or decoded_line.strip().startswith("File ") or decoded_line.strip().startswith('File "')
                                        or "UserWarning" in decoded_line or "torch/" in decoded_line
                                        or "device: torch.device" in decoded_line or "import torch" in decoded_line
                                        or not decoded_line.strip()  # 빈 줄
                                    ):
                                        pass  # 같은 블록 내 후속 줄은 스킵
                                    else:
                                        numpy_warning_logged[0] = False  # 다른 메시지면 리셋
                                        logger.warning(f"[run_test stderr] {decoded_line}")
                    except Exception as e:
                        logger.error(f"Error reading {stream_name}: {e}")
                
                # stdout과 stderr를 병렬로 읽기
                await asyncio.gather(
                    read_stream(process.stdout, stdout_chunks, 'stdout'),
                    read_stream(process.stderr, stderr_chunks, 'stderr')
                )
                
                # 프로세스 종료 대기
                await process.wait()

                stdout_text = '\n'.join(stdout_chunks)
                stderr_text = '\n'.join(stderr_chunks)

                # Apple USleep 진단: 사용자 main이 제출 디렉터리에 기록한 모드(bundle/fallback)를 로그에 남김
                _usleep_diag = os.path.join(target_dir, ".apple_usleep_mode.txt")
                if os.path.isfile(_usleep_diag):
                    try:
                        with open(_usleep_diag, "r") as _f:
                            _mode = _f.read().strip()
                        logger.info(f"[Apple USleep] mode (from .apple_usleep_mode.txt): {_mode}")
                    except Exception:
                        logger.info("[Apple USleep] diagnostic: .apple_usleep_mode.txt present but read failed")
                else:
                    logger.info(f"[Apple USleep] diagnostic: .apple_usleep_mode.txt not found at {_usleep_diag}")

                if await check_cancel(redis_conn, job_key, db, user_id, submit_num, process):
                    await exit_job()
                    return

                # 특정 EDF에서 채널이 없는 경우 발생하는 에러 메시지:
                # "Validation failed for file ... Required channels are missing."
                # → 전체 작업을 실패로 처리하지 않고, 스킵 안내만 로그에 남기고 계속 진행.
                _stderr = (stderr_text or "").lower()
                _stdout = (stdout_text or "").lower()
                _ch_phrases = ("required channels are missing", "validation failed for file")
                missing_channel_error = any(p in _stderr or p in _stdout for p in _ch_phrases)
                is_channel_msg = missing_channel_error  # stdout 포함해서 동일 조건 사용

                # 채널 누락이면 실패가 아니라 패스: effective_returncode=0 으로 계속 진행
                effective_returncode = process.returncode
                if process.returncode != 0 and (missing_channel_error or is_channel_msg):
                    logger.warning(
                        "Subprocess reported missing required channels for some EDFs. "
                        "Treating as non-fatal and continuing."
                    )
                    effective_returncode = 0
                    # 스킵 안내만 로그에 저장 (에러가 아니라 진행 로그로)
                    await notify_progress(
                        "일부 EDF 파일은 필수 채널이 없어 스킵되었습니다. (작업 계속 진행)",
                        user_id,
                        submit_num,
                        submit_id,
                        total_elapsed_time=total_elapsed_time,
                    )

                if stderr_text:
                    if (missing_channel_error or is_channel_msg) and effective_returncode == 0:
                        logger.warning(f"Subprocess warning (missing channels): {stderr_text}")
                    else:
                        logger.error(f"Subprocess error: {stderr_text}")
                else:
                    logger.info(f"Subprocess output: {stdout_text}")

                if effective_returncode != 0:
                    # 채널 누락 메시지면 절대 에러로 노출하지 않음 (에러 버튼/상세에 안 나오게)
                    if is_channel_msg:
                        await notify_progress(
                            "일부 EDF 파일은 필수 채널이 없어 스킵되었습니다. (작업 계속 진행)",
                            user_id,
                            submit_num,
                            submit_id,
                            total_elapsed_time=total_elapsed_time,
                        )
                        # return 하지 않음 → 정상 진행
                    else:
                        logger.error(f"!!!!Subprocess exited with return code: {process.returncode}")
                        # stderr가 비어 있고 -9(강제 종료)라면 보다 친절한 메시지 제공
                        if not stderr_text.strip() and process.returncode == -9:
                            user_msg = "ERROR: Analysis code execution error: 분석 코드 프로세스가 시스템에 의해 강제 종료되었습니다. (메모리 부족 또는 시간 초과 가능성)"
                            detail = "Subprocess killed with signal 9 (likely OOM or external kill)."
                        else:
                            user_msg = f"ERROR: Analysis code execution error: {stderr_text.strip()}"
                            detail = stderr_text
                        # 한 번 더: detail에 채널 누락 문구가 있으면 에러가 아니라 스킵으로 처리
                        _d = (detail or "").lower()
                        if any(p in _d for p in ("required channels are missing", "validation failed for file")):
                            await notify_progress(
                                "일부 EDF 파일은 필수 채널이 없어 스킵되었습니다. (작업 계속 진행)",
                                user_id,
                                submit_num,
                                submit_id,
                                total_elapsed_time=total_elapsed_time,
                            )
                            # return 하지 않음 → 정상 진행
                        else:
                            await notify_progress(
                                user_msg,
                                user_id,
                                submit_num,
                                submit_id,
                                total_elapsed_time=total_elapsed_time,
                                status="failed",
                                error_detail=detail,
                            )
                            await exit_job()
                            return  # Stop further execution on error

            except BrokenPipeError as e:
                logger.error(f"BrokenPipeError encountered: {e}")
                await notify_progress(f"ERROR: BrokenPipeError encountered during analysis execution.", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed", error_detail=str(e))
                await exit_job()
                return  # Stop further execution on error
            
            # Check for cancellation
            if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
                logger.info(f"Job {submit_num} was canceled after virtual environment setup.")
                await exit_job()
                return  # Exit early if canceled
            
            # ✅ 사용자 코드 실행 결과는 이미 MongoDB에 저장되어 있음
            # run_test.py에서 직접 MongoDB에 저장하므로 stdout에서 읽을 필요 없음
            logger.info("User code execution completed, checking if data was saved to MongoDB...")
            
            # ✅ DB에 parameter_value가 저장되었는지 확인 (최대 5초 대기, 0.5초 간격)
            max_wait_time = 5.0
            check_interval = 0.5
            waited_time = 0.0
            parameter_value_found = False
            
            while waited_time < max_wait_time:
                check_result = await db.logs.find_one(
                    {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                    {"log_list.$": 1}
                )
                if check_result and "log_list" in check_result and len(check_result["log_list"]) > 0:
                    log_entry = check_result["log_list"][0]
                    if log_entry.get("parameter_value") is not None:
                        parameter_value_found = True
                        logger.info(f"✅ parameter_value found in DB after {waited_time:.1f}s")
                        break
                
                await asyncio.sleep(check_interval)
                waited_time += check_interval
            
            if not parameter_value_found:
                logger.error(f"❌ parameter_value not found in DB after {max_wait_time}s wait")
                logger.error(f"   user_id={user_id}, submit_id={submit_id}, submit_num={submit_num}")
                # DB에서 실제로 저장된 데이터 확인
                debug_result = await db.logs.find_one(
                    {"user_id": user_id, "submits_id": submit_id},
                    {"log_list": 1}
                )
                if debug_result:
                    logger.error(f"   Found log document with {len(debug_result.get('log_list', []))} entries")
                    for idx, entry in enumerate(debug_result.get("log_list", [])):
                        logger.error(f"   Entry {idx}: submit_num={entry.get('submit_num')}, has parameter_value={entry.get('parameter_value') is not None}")
                else:
                    logger.error(f"   No log document found at all")
                
                await notify_progress(
                    f"ERROR: User model execution completed but results were not saved to database. Please check the logs.",
                    user_id,
                    submit_num,
                    submit_id,
                    total_elapsed_time=total_elapsed_time,
                    status="failed",
                    error_detail="parameter_value not saved to database"
                )
                await exit_job()
                return
            
            await notify_progress("사용자 코드 실행 완료", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="completed")
            
            total_elapsed_time += time.time() - execute_start_time
            logger.info(f"Model execution completed.")  # Log completion

            break  # Exit the loop once the process is successfully executed

    except Exception as e:
        await notify_progress(f"ERROR: Processing failed: {e}", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed", error_detail=str(e))
        await exit_job()
        return

    # Step 3: Performing Performance Analysis
    try:
        await notify_progress("사용자 코드 평가 중...", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="in-progress")

        if await check_cancel(redis_conn, job_key, db, user_id, submit_num):
            logger.info(f"Job {submit_num} was canceled before performance analysis.")
            await exit_job()
            return

        # ✅ 1) 필요없는 가상환경 삭제 (finally에서도 재실행)
        delete_start_time = time.time()
        remove_job_venv(str(submit_id), submit_num)
        total_elapsed_time += time.time() - delete_start_time

        # ✅ 2) DB에서 parameter_values 가져오기
        final_result = await db.logs.find_one(
            {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
            {"log_list.$": 1}
        )
        if not final_result or "log_list" not in final_result:
            logger.error(f"❌ No log entry found for user_id={user_id}, submit_id={submit_id}, submit_num={submit_num}")
            logger.error(f"   Query result: {final_result}")
            raise ValueError(f"No parameter values found in the database for submit_num={submit_num}. User model execution may have failed.")
        
        log_entry = final_result["log_list"][0]
        logger.info(f"✅ Found log entry: {list(log_entry.keys())}")

        parameter_values = log_entry.get("parameter_value")
        _pv_len = len(parameter_values) if isinstance(parameter_values, (list, dict)) else "N/A"
        logger.info(f"   parameter_value type: {type(parameter_values).__name__}, len: {_pv_len}")
        
        # parameter_value가 None이거나 빈 리스트인 경우 체크
        if parameter_values is None:
            logger.error(f"❌ parameter_value is None in log entry for submit_num={submit_num}")
            logger.error(f"   Log entry keys: {list(log_entry.keys())}")
            logger.error(f"   Full log entry: {log_entry}")
            raise ValueError(f"Parameter values missing for submit_num={submit_num}. User model execution may not have saved results correctly.")
        
        # 빈 리스트인 경우도 체크 (사용자 코드 실행 실패)
        if isinstance(parameter_values, list) and len(parameter_values) == 0:
            logger.error(f"❌ parameter_value is empty list (length=0) for submit_num={submit_num}")
            logger.error(f"   This usually means user code execution failed (e.g., import errors, runtime errors)")
            logger.error(f"   Check worker logs for 'Subprocess execution error' or 'ModuleNotFoundError' messages")
            raise ValueError(f"Parameter values are empty for submit_num={submit_num}. User code execution likely failed. Please check the worker logs for error details (e.g., missing dependencies, import errors).")
        
        # parameter_values 처리
        if isinstance(parameter_values, dict):
            if "error" in parameter_values:
                logger.error(f"Parameter values contains error: {parameter_values}")
                raise ValueError(f"Parameter values contains error: {parameter_values}")
            elif "file_path" in parameter_values:
                # 파일로 저장된 데이터 읽기
                file_path = parameter_values['file_path']
                logger.info(f"Reading data from file: {file_path}")
                
                # 파일 존재 여부 확인
                if not os.path.exists(file_path):
                    error_msg = f"File not found: {file_path}"
                    logger.error(error_msg)
                    raise ValueError(error_msg)
                
                # 파일 크기 확인 (100MB 제한)
                file_size = os.path.getsize(file_path)
                max_file_size = 100 * 1024 * 1024  # 100MB
                if file_size > max_file_size:
                    error_msg = f"File too large: {file_size / (1024*1024):.2f} MB (max: {max_file_size / (1024*1024)} MB)"
                    logger.error(error_msg)
                    raise ValueError(error_msg)
                
                try:
                    with open(file_path, 'r') as f:
                        parameter_values = json.load(f)
                    
                    # 데이터 유효성 확인
                    if not isinstance(parameter_values, (list, dict)):
                        error_msg = f"Invalid data format in file: expected list or dict, got {type(parameter_values)}"
                        logger.error(error_msg)
                        raise ValueError(error_msg)
                    
                    logger.info(f"Successfully loaded data from file: {len(parameter_values) if isinstance(parameter_values, list) else 'dict'} items")
                    
                except json.JSONDecodeError as e:
                    error_msg = f"Invalid JSON in file: {e}"
                    logger.error(error_msg)
                    raise ValueError(error_msg)
                except MemoryError as e:
                    error_msg = f"Memory error while reading file: {e}"
                    logger.error(error_msg)
                    raise ValueError(error_msg)
                except Exception as e:
                    error_msg = f"Failed to read file: {e}"
                    logger.error(error_msg)
                    raise ValueError(error_msg)
        elif isinstance(parameter_values, list):
            if parameter_values and isinstance(parameter_values[0], dict):
                if "error" in parameter_values[0]:
                    logger.error(f"Parameter values contains error: {parameter_values[0]}")
                    raise ValueError(f"Parameter values contains error: {parameter_values[0]}")

        # ✅ 3) 평가 함수 사전 가져오기
        parameter_evalfunc_dict = await get_evaluation_function(output_var_list)
        answers_data = await db.answers.find({"edf_path": {"$exists": True}}).to_list(None)
        

        # ✅ 4) 모든 샘플 메타데이터 준비
        # sleep_stage key 찾기 - 안전한 접근
        sleep_stage_key = None
        if edf_and_value and len(edf_and_value) > 0:
            first_item = edf_and_value[0]
            if first_item:
                first_key = list(first_item.keys())[0]
                first_data = first_item[first_key]
                sleep_stage_key = next(
                    (k for k in first_data.keys() if k.startswith("sleep_stage")),
                    None
                )
        
        def _safe_epoch_len(stage_values):
            """sleep_stage 값이 문자열/리스트/단일값이어도 epoch 길이를 안전하게 계산."""
            if isinstance(stage_values, list):
                return len(stage_values)
            if isinstance(stage_values, str):
                s = stage_values.strip()
                if not s:
                    return 1
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        return len(parsed)
                except Exception:
                    pass
                try:
                    parsed = ast.literal_eval(s)
                    if isinstance(parsed, list):
                        return len(parsed)
                except Exception:
                    pass
                # 쉼표 문자열("0,1,2,...") fallback
                if "," in s:
                    return len([x for x in s.split(",") if x.strip()])
                return 1
            return 1

        all_metadata = []
        for d in edf_and_value:
            edf_name = list(d.keys())[0]
            actual = d[edf_name]
            epoch_len = (
                _safe_epoch_len(actual.get(sleep_stage_key))
                if sleep_stage_key and sleep_stage_key in actual
                else 1
            )

            # MongoDB answers에서 메타정보 가져옴
            meta = next((a for a in answers_data if os.path.basename(a["edf_path"]) == os.path.basename(edf_name)), None)
            if not meta:
                logger.warning(f"⚠️ 메타데이터 없음: {edf_name}")
                continue

            for _ in range(epoch_len):
                all_metadata.append({
                    "filename": edf_name,
                    "age": meta.get("age"),
                    "bmi": meta.get("bmi"),
                    "race": meta.get("race"),
                    "osa_severity": meta.get("osa_severity", "").lower(),
                    "sex": meta.get("sex", "unknown") 
                })
        
        logger.info(f"[run_userfile] Flattened metadata: {len(all_metadata)} rows")

        # ✅ 메타데이터 개수 확인
        if len(all_metadata) == 0:
            logger.error("❌ 메타데이터가 없습니다!")
            raise ValueError("No metadata available for performance analysis")

        predicted_data = parameter_values
        
        # 데이터 형식 확인 (요약만)
        _n_edf = len(edf_and_value)
        _n_pred = len(predicted_data) if isinstance(predicted_data, list) else (len(predicted_data) if isinstance(predicted_data, dict) else 0)
        logger.info(f"edf_and_value: {_n_edf} items, predicted_data: {_n_pred} items")
        
        # predicted_data가 딕셔너리인 경우 리스트로 변환
        if isinstance(predicted_data, dict):
            predicted_data = [predicted_data]
        
        merged_data_all = merge_data(edf_and_value, predicted_data, all_metadata)
        data_keys = [k for k in merged_data_all if k != "metadata"]
        # merge_data 요약: 키별 길이 불일치만 경고
        for key in data_keys:
            actual_len = len(merged_data_all[key]["actual_values"])
            predicted_len = len(merged_data_all[key]["predicted_values"])
            if actual_len != predicted_len:
                logger.warning(f"⚠️ {key}: 길이 불일치 actual={actual_len}, predicted={predicted_len}")

        cohort = (age_cohort or "adult").lower()
        perf_map = {}
        pediatric_perf_map = {}

        for subgroup in selected_subgroups:
            indices_with_val = []
            
            # ✅ 실제 데이터 개수 확인
            actual_data_len = 0
            if data_keys and len(data_keys) > 0:
                first_key = data_keys[0]
                if first_key in merged_data_all:
                    actual_data_len = len(merged_data_all[first_key]["actual_values"])
            metadata_len = len(all_metadata)

            # ✅ 더 작은 개수로 제한
            max_idx = min(actual_data_len, metadata_len)
            
            for idx in range(max_idx):
                if idx >= len(all_metadata):
                    logger.warning(f"⚠️ 인덱스 {idx}가 all_metadata 범위를 벗어남 (최대: {len(all_metadata)-1})")
                    continue
                    
                meta = all_metadata[idx]
                # ✅ 메타데이터 키 제대로! (age/bmi null 이면 DB 필드 자체가 없거나 None → 레이블 unknown)
                if subgroup.lower() in ("bmi", "bmi_group"):
                    val = subgroup_bmi_label(meta)
                elif subgroup.lower() in ("age", "age_group"):
                    val = subgroup_age_label(meta)
                elif subgroup.lower() in ("severity", "ahi_group"):
                    sv = meta.get("osa_severity")
                    val = (
                        str(sv).lower()
                        if isinstance(sv, str) and sv.strip()
                        else "unknown"
                    )
                elif subgroup.lower() == "race":
                    raw = meta.get("race")
                    val = map_race(raw) if raw else None
                elif subgroup.lower() == "sex":
                    sex_val = meta.get("sex", "unknown")
                    val = sex_val.lower() if isinstance(sex_val, str) and sex_val.strip() else "unknown"
                else:
                    val = "unknown"
                indices_with_val.append((idx, val))

            unique_vals = sorted(set(v for _, v in indices_with_val))
            subgroup_result = {}

            for val in unique_vals:
                idxs = [i for i, v in indices_with_val if v == val]
                
                # ✅ 안전한 인덱싱: 범위 체크
                safe_idxs = []
                for i in idxs:
                    if i < len(all_metadata):
                        safe_idxs.append(i)
                    else:
                        logger.warning(f"⚠️ 인덱스 {i}가 범위를 벗어남 (최대: {len(all_metadata)-1})")
                
                if not safe_idxs:
                    logger.warning(f"⚠️ {val} 그룹에 유효한 인덱스가 없음")
                    continue
                
                sub_merged = {
                    key: {
                        "actual_values": [merged_data_all[key]["actual_values"][i] for i in safe_idxs if i < len(merged_data_all[key]["actual_values"])],
                        "predicted_values": [merged_data_all[key]["predicted_values"][i] for i in safe_idxs if i < len(merged_data_all[key]["predicted_values"])],
                    }
                    for key in data_keys
                }
                # 안전한 메타데이터 접근
                safe_metadata = []
                for i in idxs:
                    if i < len(all_metadata):
                        safe_metadata.append(all_metadata[i])
                    else:
                        logger.warning(f"⚠️ 메타데이터 인덱스 {i}가 범위를 벗어남 (최대: {len(all_metadata)-1})")
                sub_merged["metadata"] = safe_metadata

                # sub_merged는 이미 해당 서브그룹 값으로 필터됨 → overall로 평가
                perf = await calculate_performance(
                    db=db,
                    user_id=user_id,
                    submit_num=submit_num,
                    parameter_evalfunc_dict=parameter_evalfunc_dict,
                    merged_data=sub_merged,
                    selected_subgroups=["overall"],
                    all_metadata=safe_metadata,
                )

                subgroup_result[val] = perf.get("overall", {}).get("all", {})
                
            perf_map[subgroup.lower()] = subgroup_result    
            # ✅ 저장
            await db.submits.update_one(
                {"user_id": user_id, "submit_list.submit_num": submit_num},
                {"$set": {f"submit_list.$.performance_result_{subgroup.lower()}": subgroup_result}}
            )

            logger.info(f"[Single {subgroup}] Performance: keys={list(subgroup_result.keys())}")

        # ▶️ EDF 당 한 번만 통계에 포함하도록 정규화
        unique_samples = {}
        for meta in all_metadata:
            fname = meta.get("filename")
            if fname not in unique_samples:
                unique_samples[fname] = {
                    "age": meta["age"],
                    "bmi": meta["bmi"],
                    "race": meta["race"],
                    "osa_severity": meta["osa_severity"],
                    "sex": meta.get("sex", "unknown")
                }
        sampled_records = list(unique_samples.values())

        flattened_stats = {}
        count_info = {}
        pediatric_band_stats = {}
        pediatric_subgroup_stats = {}
        if cohort == "pediatric":
            pediatric_reports = generate_pediatric_band_reports(
                sampled_records, pediatric_age_bands
            )
            pediatric_band_stats = {
                f"pediatric_{band}": stat for band, stat in pediatric_reports.items()
            }
            if selected_subgroups:
                pediatric_subgroup_stats, count_info = generate_subgroup_reports(
                    sampled_records, selected_subgroups
                )
        else:
            flattened_stats, count_info = generate_subgroup_reports(
                sampled_records, selected_subgroups
            )
        logger.debug(f"[Step 6] Flattened stats done: pediatric_bands={list(pediatric_band_stats.keys())}")

        overall_raw = generate_overall_statistics(sampled_records)
        overall_stats = {
            "n": overall_raw["total_sample_size"],
            "age_mean": overall_raw["age_mean"],
            "age_std": overall_raw["age_std"],
            "bmi_mean": overall_raw["bmi_mean"],
            "bmi_std": overall_raw["bmi_std"],
            "sex_counts": {
                "Male": overall_raw["male_count"],
                "Female": overall_raw["female_count"],
            },
        }

        # ✅ 전체(Overall) 성능 계산: 서브그룹과 무관하게 모든 샘플을 한 번에 평가
        try:
            overall_merged = dict(merged_data_all)
            overall_merged["metadata"] = all_metadata
            overall_perf = await calculate_performance(
                db=db,
                user_id=user_id,
                submit_num=submit_num,
                parameter_evalfunc_dict=parameter_evalfunc_dict,
                merged_data=overall_merged,
                selected_subgroups=["overall"],
                all_metadata=all_metadata,
            )
            overall_metrics = {}
            if "overall" in overall_perf:
                # calculate_performance는 {"overall": {"all": metrics_dict}} 형태 반환
                overall_metrics = overall_perf["overall"].get("all", {})
            logger.debug(f"[Overall] Performance: keys={list(overall_metrics.keys())}")
        except Exception as e:
            logger.error(f"Error while calculating overall performance: {e}")
            overall_metrics = {}

        # 소아: 선택 연령 구간(연속) 통합 성능
        if cohort == "pediatric" and pediatric_age_bands:
            allowed = set(normalize_pediatric_bands(pediatric_age_bands))
            idxs = [
                i
                for i, m in enumerate(all_metadata)
                if pediatric_age_band(m.get("age")) in allowed
            ]
            safe_idxs = [i for i in idxs if i < len(all_metadata)]
            range_key = pediatric_combined_range_key(pediatric_age_bands)
            if safe_idxs:
                sub_merged = {
                    key: {
                        "actual_values": [
                            merged_data_all[key]["actual_values"][i]
                            for i in safe_idxs
                            if i < len(merged_data_all[key]["actual_values"])
                        ],
                        "predicted_values": [
                            merged_data_all[key]["predicted_values"][i]
                            for i in safe_idxs
                            if i < len(merged_data_all[key]["predicted_values"])
                        ],
                    }
                    for key in data_keys
                }
                sub_merged["metadata"] = [all_metadata[i] for i in safe_idxs]
                try:
                    perf = await calculate_performance(
                        db=db,
                        user_id=user_id,
                        submit_num=submit_num,
                        parameter_evalfunc_dict=parameter_evalfunc_dict,
                        merged_data=sub_merged,
                        selected_subgroups=["overall"],
                        all_metadata=sub_merged["metadata"],
                    )
                    pediatric_perf_map[range_key] = perf.get("overall", {}).get("all", {})
                except Exception as e:
                    logger.error(f"[Pediatric {range_key}] performance error: {e}")
                    pediatric_perf_map[range_key] = {}

        # Step 7: perf + flatten + count 한 번에 update
        update_fields = {}
    
        
        # 1) perf - 안전한 키 접근
        for subgroup in selected_subgroups:
            subgroup_key = subgroup.lower()
            if subgroup_key in perf_map:
                update_fields[f"submit_list.$.performance_result_{subgroup_key}"] = perf_map[subgroup_key]
            else:
                logger.warning(f"Subgroup '{subgroup_key}' not found in perf_map. Available keys: {list(perf_map.keys())}")
                update_fields[f"submit_list.$.performance_result_{subgroup_key}"] = {}

        # 1-추가) 전체(Overall) 성능 저장
        update_fields["submit_list.$.performance_result_overall"] = overall_metrics

        # 2) flatten
        update_fields["submit_list.$.overall"] = overall_stats
        if cohort == "pediatric":
            for band_key, stat in pediatric_band_stats.items():
                update_fields[f"submit_list.$.{band_key}"] = stat
            for subgroup, stat in pediatric_subgroup_stats.items():
                for key, val in stat.items():
                    update_fields[f"submit_list.$.{subgroup.lower()}_{key}"] = val
            if pediatric_perf_map:
                update_fields["submit_list.$.performance_result_pediatric"] = pediatric_perf_map
        else:
            for subgroup, stat in flattened_stats.items():
                for key, val in stat.items():
                    update_fields[f"submit_list.$.{subgroup.lower()}_{key}"] = val

        # 3) count info
        update_fields["submit_list.$.race_count"] = count_info.get("race_count", {})
        update_fields["submit_list.$.osa_severity_count"] = count_info.get("osa_severity_count", {})

        await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": update_fields}
        )
        logger.debug(f"[Step 7] Final Mongo update done: {list(update_fields.keys())}")


        # ✅ 7) Bland-Altman (성인 코호트만)
        if cohort != "pediatric":
            group1_idxs = [
                i
                for i, m in enumerate(all_metadata)
                if is_real_number(m.get("bmi")) and m["bmi"] >= 25
            ]
            group2_idxs = [
                i
                for i, m in enumerate(all_metadata)
                if is_real_number(m.get("bmi")) and m["bmi"] < 25
            ]
            group3_idxs = [
                i
                for i, m in enumerate(all_metadata)
                if is_real_number(m.get("age")) and m["age"] >= 18
            ]
            group4_idxs = [
                i
                for i, m in enumerate(all_metadata)
                if is_real_number(m.get("age")) and m["age"] < 18
            ]

            def get_sub_merged(idxs):
                safe_idxs = []
                for i in idxs:
                    if i < len(all_metadata):
                        safe_idxs.append(i)
                    else:
                        logger.warning(
                            f"⚠️ Bland-Altman 인덱스 {i}가 범위를 벗어남 (최대: {len(all_metadata)-1})"
                        )
                if not safe_idxs:
                    logger.warning("⚠️ Bland-Altman 분석에 유효한 인덱스가 없음")
                    return {}
                return {
                    key: {
                        "actual_values": [
                            merged_data_all[key]["actual_values"][i]
                            for i in safe_idxs
                            if i < len(merged_data_all[key]["actual_values"])
                        ],
                        "predicted_values": [
                            merged_data_all[key]["predicted_values"][i]
                            for i in safe_idxs
                            if i < len(merged_data_all[key]["predicted_values"])
                        ],
                    }
                    for key in data_keys
                }

            if group1_idxs and group2_idxs:
                try:
                    plot_path = bland_altman(
                        get_sub_merged(group1_idxs),
                        get_sub_merged(group2_idxs),
                        "bmi",
                        submit_id,
                        submit_num,
                    )
                    if plot_path:
                        await db.submits.update_one(
                            {"user_id": user_id, "submit_list.submit_num": submit_num},
                            {"$set": {"submit_list.$.performance_result_bmi_plot": plot_path}},
                        )
                except Exception as e:
                    logger.error(f"BMI Bland-Altman 분석 실패: {e}")

            # Overall Bland-Altman (full cohort — regression / continuous outputs)
            try:
                overall_merged = {
                    key: {
                        "actual_values": merged_data_all[key]["actual_values"],
                        "predicted_values": merged_data_all[key]["predicted_values"],
                    }
                    for key in data_keys
                }
                overall_plot_path = bland_altman_overall(
                    overall_merged, submit_id, submit_num
                )
                if overall_plot_path:
                    await db.submits.update_one(
                        {"user_id": user_id, "submit_list.submit_num": submit_num},
                        {
                            "$set": {
                                "submit_list.$.performance_result_overall_plot": overall_plot_path
                            }
                        },
                    )
            except Exception as e:
                logger.error(f"Overall Bland-Altman 분석 실패: {e}")

            overall_merged_for_ba = {
                key: {
                    "actual_values": merged_data_all[key]["actual_values"],
                    "predicted_values": merged_data_all[key]["predicted_values"],
                }
                for key in data_keys
            }
            selected_lower = {str(s).lower() for s in selected_subgroups}

            if "severity" in selected_lower:
                try:
                    severity_levels = ["normal", "mild", "moderate", "severe"]
                    severity_labels = {
                        "normal": "Normal",
                        "mild": "Mild",
                        "moderate": "Moderate",
                        "severe": "Severe",
                    }
                    severity_idxs = {
                        lev: [
                            i
                            for i, m in enumerate(all_metadata)
                            if str(m.get("osa_severity", "")).lower() == lev
                        ]
                        for lev in severity_levels
                    }
                    severity_plot_path = bland_altman_strata_panels(
                        overall_merged_for_ba,
                        severity_idxs,
                        severity_labels,
                        "severity",
                        submit_id,
                        submit_num,
                    )
                    if severity_plot_path:
                        await db.submits.update_one(
                            {"user_id": user_id, "submit_list.submit_num": submit_num},
                            {
                                "$set": {
                                    "submit_list.$.performance_result_severity_plot": severity_plot_path
                                }
                            },
                        )
                except Exception as e:
                    logger.error(f"Severity Bland-Altman 분석 실패: {e}")

            if "race" in selected_lower:
                try:
                    race_levels = ["white", "black", "asian", "other"]
                    race_labels = {
                        "white": "White",
                        "black": "Black",
                        "asian": "Asian",
                        "other": "Other",
                    }
                    race_idxs = {
                        lev: [
                            i
                            for i, m in enumerate(all_metadata)
                            if m.get("race") and map_race(m.get("race")) == lev
                        ]
                        for lev in race_levels
                    }
                    race_plot_path = bland_altman_strata_panels(
                        overall_merged_for_ba,
                        race_idxs,
                        race_labels,
                        "race",
                        submit_id,
                        submit_num,
                    )
                    if race_plot_path:
                        await db.submits.update_one(
                            {"user_id": user_id, "submit_list.submit_num": submit_num},
                            {
                                "$set": {
                                    "submit_list.$.performance_result_race_plot": race_plot_path
                                }
                            },
                        )
                except Exception as e:
                    logger.error(f"Race Bland-Altman 분석 실패: {e}")

            if group3_idxs and group4_idxs:
                try:
                    plot_path = bland_altman(
                        get_sub_merged(group3_idxs),
                        get_sub_merged(group4_idxs),
                        "age",
                        submit_id,
                        submit_num,
                    )
                    if plot_path:
                        await db.submits.update_one(
                            {"user_id": user_id, "submit_list.submit_num": submit_num},
                            {"$set": {"submit_list.$.performance_result_age_plot": plot_path}},
                        )
                except Exception as e:
                    logger.error(f"Age Bland-Altman 분석 실패: {e}")

        # ✅ 8) 완료 상태 — status_log에 실패가 있으면 목록/상세 모두 에러(0)로 통일
        log_result = await db.logs.find_one(
            {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
            {"log_list.$": 1},
        )
        status_log = []
        if log_result and log_result.get("log_list"):
            status_log = log_result["log_list"][0].get("status_log") or []
        final_progress_status = 0 if status_log_has_failed(status_log) else 2
        await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": {"submit_list.$.progress_status": final_progress_status}}
        )
        await notify_progress("사용자 코드 평가 완료", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="completed")

    except Exception as e:
        await notify_progress(f"ERROR: Performance analysis failed: {e}", user_id, submit_num, submit_id, total_elapsed_time=total_elapsed_time, status="failed", error_detail=str(e))
        await exit_job()
        return

    finally:
        await exit_job(cancel_timer=False)
    return {"status": "OK"}