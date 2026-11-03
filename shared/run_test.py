import sys
import importlib.util
import json
import tempfile
import numpy as np
import os
from bson import ObjectId
import logging
from datetime import datetime
import pytz
import asyncio
import pyedflib
import torch 
import resource

import time

# Configure logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

# Increase file handle limit to prevent "too many files opened" errors
try:
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(65536, hard), hard))
    logger.info(f"File handle limit increased: soft={min(65536, hard)}, hard={hard}")
except Exception as e:
    logger.warning(f"Failed to increase file handle limit: {e}")

# Function to dynamically import a module
def import_module_from_path(module_name, file_path):
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

# # Function to load EDF file using mne
# def load_edf(file_path):
#     try:
#         edf = pyedflib.EdfReader(file_path)
#         logger.info(f"EDF file loaded successfully: {file_path}")
#         return edf
#     except Exception as e:
#         logger.error(f"Error loading EDF file {file_path}: {e}")
#         return None
    
    
# Function to load EDF file using pyedflib with fallback
def load_edf(file_path, fallback_root=None):
    """Load an EDF; optional same-directory alternate file if the primary path fails."""
    if fallback_root is None:
        fallback_root = os.environ.get("EDF_TRANSFORM_DIR", "/shared/data/edf_transform_v4")
    edf = None
    try:
        edf = pyedflib.EdfReader(file_path)
        logger.info(f"EDF file loaded successfully: {file_path}")
        return edf, file_path  # return tuple
    except Exception as e:
        logger.warning(f"Failed to load EDF file {file_path}: {e}")
        # 이전 파일이 열려있으면 닫기
        if edf is not None:
            try:
                edf.close()
            except Exception:
                pass
        edf = None
        
        # Fallback 시도
        fallback_dir = os.path.dirname(file_path)
        try:
            candidates = [f for f in os.listdir(fallback_dir) if f.endswith(".edf") and f != os.path.basename(file_path)]
            for alt_name in candidates:
                alt_path = os.path.join(fallback_dir, alt_name)
                try:
                    edf = pyedflib.EdfReader(alt_path)
                    logger.warning(f"→ Replaced with alternative EDF: {alt_path}")
                    return edf, alt_path  # also return actual used path
                except Exception as alt_e:
                    # 대체 파일 로딩 실패 시 파일 닫기
                    if edf is not None:
                        try:
                            edf.close()
                        except Exception:
                            pass
                    edf = None
                    continue
        except Exception as list_e:
            logger.warning(f"Error listing fallback directory: {list_e}")
        
        return None, None


def strip_edf_mount_prefix(rel: str) -> str:
    """
    /shared 제거 뒤 경로에서 data/edf_transform_v4/ 접두사만 제거해 cohort/file.edf 형태로 맞춤.
    """
    rel = rel.replace("\\", "/").lstrip("/")
    prefix = "data/edf_transform_v4/"
    if rel.startswith(prefix):
        return rel[len(prefix) :]
    return rel


def cohort_db_name_from_edf_path(file_path: str):
    """
    EDF 절대경로에서 dbparameters.db_name(코호트 디렉터리명) 추출.
    기본 루트: /shared/data/edf_transform_v4/<cohort>/file.edf
    환경변수 EDF_TRANSFORM_DIR 로 루트 변경 가능.
    """
    p = os.path.normpath(file_path).replace("\\", "/")
    roots = []
    env_root = os.environ.get("EDF_TRANSFORM_DIR")
    if env_root:
        roots.append(env_root.rstrip("/"))
    default_root = "/shared/data/edf_transform_v4"
    if default_root not in roots:
        roots.append(default_root)
    for root in roots:
        prefix = root + "/"
        if p.startswith(prefix):
            rest = p[len(prefix) :]
            part = rest.split("/")[0] if rest else ""
            return part or None
    return None


# Derived channel definitions: channel_name -> (component_a, component_b)
# Result = component_a - component_b
DERIVED_CHANNELS = {
    'eeg_c4_m1': ('eeg_c4', 'eeg_m1'),
    'eeg_c3_m2': ('eeg_c3', 'eeg_m2'),
    'eeg_o1_m2': ('eeg_o1', 'eeg_m2'),
    'eeg_o2_m1': ('eeg_o2', 'eeg_m1'),
    'eeg_f3_m2': ('eeg_f3', 'eeg_m2'),
    'eeg_f4_m1': ('eeg_f4', 'eeg_m1'),
}

# Function to validate and filter channel names
def validate_channel_names(raw_data, channel_names):
    valid_channels = raw_data.getSignalLabels()
    filtered_channels = []
    for ch in channel_names:
        if ch in valid_channels:
            filtered_channels.append(ch)
        elif ch in DERIVED_CHANNELS:
            a, b = DERIVED_CHANNELS[ch]
            if a in valid_channels and b in valid_channels:
                filtered_channels.append(ch)
    return len(filtered_channels) == len(channel_names), filtered_channels


async def safe_execute_process(command, cwd, env, max_retry=3, wait_time_seconds=60, min_free_memory_bytes=5 * 1024 * 1024 * 1024):
    retry_count = 0

    while retry_count <= max_retry:
        try:
            # 1. GPU 메모리 체크 (CPU-only / OSS builds skip this)
            if torch.cuda.is_available():
                try:
                    torch.cuda.empty_cache()
                    free_memory = torch.cuda.mem_get_info()[0]  # free memory
                    if free_memory < min_free_memory_bytes:
                        logger.warning(f"Not enough free GPU memory ({free_memory/1024/1024:.2f} MB). Waiting {wait_time_seconds} seconds...")
                        await asyncio.sleep(wait_time_seconds)
                        retry_count += 1
                        continue
                except Exception as gpu_err:
                    logger.warning(f"GPU memory check skipped: {gpu_err}")

            # 2. 프로세스 실행
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
            stdout, stderr = await process.communicate()

            if process.returncode == 0:
                return stdout, stderr  # 성공

            error_message = stderr.decode()
            if "CUDA out of memory" in error_message or "torch.cuda.OutOfMemoryError" in error_message:
                logger.warning(f"CUDA OOM detected. Retrying after wait...")
                await asyncio.sleep(wait_time_seconds)
                retry_count += 1
                continue
            else:
                raise RuntimeError(f"Subprocess failed: {error_message}")

        except Exception as e:
            logger.error(f"Subprocess execution error: {e}")
            await asyncio.sleep(wait_time_seconds)
            retry_count += 1

    raise RuntimeError(f"Exceeded maximum retry attempts ({max_retry}). Process failed.")


# Function to log progress to the database
# 주의: 이 함수는 tasks.py의 notify_progress와 함께 사용됨
# notify_progress가 $push로 로그를 추가하므로, 여기서도 $push 사용
async def log_progress(submit_id, message, status, user_id, submit_num, error_detail=None):
    from app.core.database.db_manager import get_database  # Import here to avoid pre-fork initialization
    from pymongo.errors import WriteError

    db = await get_database()
    kst = pytz.timezone('Asia/Seoul')
    current_time = datetime.now(kst).isoformat()

    # Limit message and error_detail size to prevent MongoDB document size issues
    max_message_length = 100
    max_error_length = 200
    
    if message and len(message) > max_message_length:
        message = message[:max_message_length] + "..."
    
    if error_detail and len(str(error_detail)) > max_error_length:
        error_detail = str(error_detail)[:max_error_length] + "..."

    log_entry = {
        "timestamp": current_time,
        "message": message,
        "status": status,
        "error_detail": error_detail
    }
    
    try:
        # $push로 로그 추가 (notify_progress와 동일한 방식)
        await db.logs.update_one(
            {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
            {"$push": {"log_list.$.status_log": log_entry}}
        )

    except WriteError as e:
        # Handle MongoDB document size limit (16MB)
        if "BSONObj size" in str(e) or "16793600" in str(e) or "16MB" in str(e):
            try:
                # 문서가 이미 너무 크면 status_log를 최신 5개만 유지하고 새 로그 추가
                doc = await db.logs.find_one(
                    {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num}
                )
                if doc:
                    for log_item in doc.get("log_list", []):
                        if log_item.get("submit_num") == submit_num:
                            current_logs = log_item.get("status_log", [])
                            # 최신 4개만 유지하고 새 로그 추가
                            trimmed_logs = current_logs[-4:] + [log_entry]
                            await db.logs.update_one(
                                {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                                {"$set": {"log_list.$.status_log": trimmed_logs}}
                            )
                            break
            except Exception as cleanup_e:
                # 이것도 실패하면 로그만 남기고 계속 진행
                logger.error(f"Error during log cleanup: {cleanup_e}")
        else:
            logger.error(f"MongoDB WriteError: {e}")
    except Exception as e:
        # 모든 예외에서 BSONObj size 오류 처리
        if "BSONObj size" in str(e) or "16MB" in str(e):
            logger.warning(f"MongoDB document size limit reached, skipping log: {message}")
        else:
            logger.error(f"Error in log_progress: {e}")

# Function to process a single EDF file
async def process_single_file(file_path, channel_names, submit_id, user_id, submit_num):
    from app.core.database.db_manager import get_database

    db = await get_database()
    result = {}

    try:
        if not os.path.exists(file_path):
            logger.warning(f"EDF file does not exist (skipped): {file_path}")
            await log_progress(submit_id, f"EDF file does not exist: {file_path}", "skipped", user_id, submit_num)
            return result

        # raw_data = load_edf(file_path)
        # if raw_data is None:
        #     await log_progress(submit_id, f"Failed to load EDF file {file_path}", "failed", user_id, submit_num, error_detail=f"Failed to load EDF file {file_path}")
        #     return result

        raw_data, actual_path = load_edf(file_path)
        if raw_data is None:
            logger.warning(f"Failed to load EDF file or alternative (skipped): {file_path}")
            await log_progress(submit_id, f"Failed to load EDF file or alternative: {file_path}", "skipped", user_id, submit_num)
            return result

        # await log_progress(submit_id, f"Loaded EDF file {file_path} successfully", "completed", user_id, submit_num)

        path_for_db = os.path.normpath(actual_path or file_path).replace("\\", "/")
        db_name_part = cohort_db_name_from_edf_path(path_for_db)
        if not db_name_part:
            logger.error(f"Unexpected file path format (cannot resolve cohort): {path_for_db}")
            await log_progress(
                submit_id,
                f"Unexpected file path format: {path_for_db}",
                "failed",
                user_id,
                submit_num,
                error_detail=f"Unexpected file path format: {path_for_db}",
            )
            return result

        db_name_doc = await db.dbparameters.find_one({"db_name": db_name_part})
        if not db_name_doc:
            logger.warning(f"Could not find db_name for EDF file (skipped): {db_name_part}")
            await log_progress(submit_id, f"Could not find db_name for EDF file: {db_name_part}", "skipped", user_id, submit_num)
            return result
        db_name = db_name_doc["db_name"]
        
        # await log_progress(submit_id, f"Retrieved db_name for {db_name_part}", user_id, submit_num, "completed")

        # Validate and filter channel names before proceeding
        valid_edf, filtered_channel_names = validate_channel_names(raw_data, channel_names)
        if not valid_edf:
            logger.warning(f"Validation failed for file (channels missing, skipped): {file_path}")
            await log_progress(submit_id, f"Validation failed for file {file_path}. Required channels are missing.", "skipped", user_id, submit_num)
            return result

        # await log_progress(submit_id, f"Validated channel names for {file_path}", "completed", user_id, submit_num)

        # Now, extract only the valid channels' data
        # selected_data = raw_data.get_data(picks=filtered_channel_names)

        # try:
        #     channels_data = [selected_data[i] for i in range(len(filtered_channel_names))]
        #     result[file_path] = channels_data

        #     # await log_progress(submit_id, f"EDF file processing completed for {file_path}", "completed", user_id, submit_num)

        # except Exception as e:
        #     await log_progress(submit_id, f"Error processing file {file_path}: {e}", "failed", user_id, submit_num, error_detail=str(e))
        try:
            channels_data = []
            signal_labels = raw_data.getSignalLabels() 

            for ch_name in filtered_channel_names:
                if ch_name in DERIVED_CHANNELS and ch_name not in signal_labels:
                    # Compute derived channel (e.g., eeg_c4_m1 = eeg_c4 - eeg_m1)
                    comp_a, comp_b = DERIVED_CHANNELS[ch_name]
                    idx_a = signal_labels.index(comp_a)
                    idx_b = signal_labels.index(comp_b)
                    data_a = raw_data.readSignal(idx_a)
                    data_b = raw_data.readSignal(idx_b)
                    # Normalize mV -> uV for each component before subtraction
                    if raw_data.getPhysicalDimension(idx_a).strip().lower() == 'mv':
                        data_a = data_a * 1000.0
                    if raw_data.getPhysicalDimension(idx_b).strip().lower() == 'mv':
                        data_b = data_b * 1000.0
                    data = data_a - data_b
                else:
                    ch_idx = signal_labels.index(ch_name)
                    data = raw_data.readSignal(ch_idx)
                    # Normalize mV -> uV for EEG/EOG/EMG channels.
                    # Some cohorts (MESA, CFS, SOF) store biosignals in mV while
                    # others (APPLES, SHHS, MROS) use uV. Submitted models expect uV.
                    phys_dim = raw_data.getPhysicalDimension(ch_idx).strip().lower()
                    if phys_dim == 'mv' and any(k in ch_name.lower() for k in ('eeg', 'eog', 'emg')):
                        data = data * 1000.0
                channels_data.append(data)

            # result[file_path] = channels_data
            # actual_path를 정규화하여 저장 (merge_data에서 basename으로 비교하므로 일관성 유지)
            normalized_path = os.path.normpath(actual_path).replace("\\", "/")
            if normalized_path.startswith("/shared/"):
                normalized_path = normalized_path[len("/shared/"):]
            elif normalized_path.startswith("shared/"):
                normalized_path = normalized_path[len("shared/"):]
            normalized_path = strip_edf_mount_prefix(normalized_path)
            result[normalized_path] = channels_data

            # await log_progress(submit_id, f"EDF file processing completed for {file_path}", "completed", user_id, submit_num)

        except Exception as e:
            await log_progress(submit_id, f"Error processing file {file_path}: {e}", "failed", user_id, submit_num, error_detail=str(e))

    except Exception as main_e:
        await log_progress(submit_id, f"Critical error while processing file {file_path}: {main_e}", "failed", user_id, submit_num, error_detail=str(main_e))
        logger.error(f"Critical error while processing file {file_path}: {main_e}")
        
    finally:
        # raw_data가 None이 아니고 실제로 열려있는 경우에만 닫기
        if 'raw_data' in locals() and raw_data is not None:
            try:
                raw_data.close()
            except Exception as close_e:
                logger.warning(f"Error closing EDF file: {close_e}")

    return result

async def process_file(edf_file, data, output_var_list, target_dir, venv_dir, user_main_path, submit_id, user_id, submit_num):
    temp_file_path = None
    with tempfile.NamedTemporaryFile(delete=False, suffix='.npy') as temp_file:
        if isinstance(data, list):
            if len(data) == 1 and isinstance(data[0], np.ndarray):
                # 리스트지만 요소가 1개이고, numpy.ndarray라면 -> 단일 numpy 배열 그대로 저장
                np.save(temp_file, data[0], allow_pickle=True)
            else:
                # 리스트의 경우 dtype=object 유지하여 여러 개의 배열을 개별 요소로 저장
                np.save(temp_file, np.array(data, dtype=object), allow_pickle=True)
        temp_file_path = temp_file.name

    try:
        
        env_copy = os.environ.copy()
        env_copy["PYTORCH_CUDA_ALLOC_CONF"] = "max_split_size_mb:128"
        
        # process = await asyncio.create_subprocess_exec(
        #     f"{venv_dir}/bin/python", user_main_path, temp_file_path,
        #     stdout=asyncio.subprocess.PIPE,
        #     stderr=asyncio.subprocess.PIPE,
        #     cwd=target_dir,
        #     env=env_copy,
        # )

        # stdout, stderr = await process.communicate()

        # if process.returncode != 0:
        #     stderr_output = stderr.decode().strip()
        #     await log_progress(
        #         submit_id,
        #         f"Error executing user script for file {edf_file}: {stderr_output}",
        #         "failed",
        #         user_id,
        #         submit_num,
        #         error_detail=stderr_output
        #     )
        #     return None
        
        command = [f"{venv_dir}/bin/python", user_main_path, temp_file_path]
        stdout, stderr = await safe_execute_process(
            command=command,
            cwd=target_dir,
            env=env_copy,
        )
        

        stdout_output = stdout.decode().strip()
        start_tag = "RESULT_START"
        end_tag = "RESULT_END"
        start_index = stdout_output.find(start_tag) + len(start_tag)
        end_index = stdout_output.find(end_tag)
        if start_index != -1 and end_index != -1:
            result_json = stdout_output[start_index:end_index].strip()
            result_list = json.loads(result_json)

            edf_path = os.path.normpath(edf_file).replace("\\", "/")  # 윈도우 경로 대응
            if edf_path.startswith("shared/"):
                edf_path = edf_path[len("shared/"):]
            elif edf_path.startswith("/shared/"):
                edf_path = edf_path[len("/shared/"):]
            edf_path = strip_edf_mount_prefix(edf_path)
            contains_sleep_stages = any(stage in output_var_list for stage in ["sleep_stage_5", "sleep_stage_3"])
            if contains_sleep_stages :
                result_dict = {
                    key: result_list if isinstance(result_list, list) else [result_list]
                    for key in output_var_list
                }
            else :
                result_dict = {key: value for key, value in zip(output_var_list, result_list)}

            return edf_path, result_dict
        else:
            raise ValueError("Failed to find JSON result in output")

    except Exception as e:
        await log_progress(
            submit_id,
            f"Critical error while processing file {edf_file}: {e}",
            "failed",
            user_id,
            submit_num,
            error_detail=str(e)
        )
        raise
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.unlink(temp_file_path)
            except OSError as unlink_err:
                logger.warning("Failed to remove temp npy %s: %s", temp_file_path, unlink_err)

async def process_edf_files_parallel(edf_paths, channel_names, submit_id, user_id, submit_num):
    results = {}
    
    # 배치 크기를 줄여서 파일 핸들 제한 문제 방지
    batch_size = 20  # 동시에 처리할 파일 수를 20개로 제한
    
    # 파일을 배치로 나누어 처리
    for i in range(0, len(edf_paths), batch_size):
        batch = edf_paths[i:i + batch_size]
        tasks = [process_single_file(file_path, channel_names, submit_id, user_id, submit_num) for file_path in batch]
        
        # 배치 내에서 비동기로 처리
        for task in asyncio.as_completed(tasks):
            try:
                result = await task
                results.update(result)
            except Exception as e:
                await log_progress(submit_id, f"Error in parallel processing: {e}", "failed", user_id, submit_num, error_detail=str(e))
                # 개별 파일 실패는 전체를 중단하지 않음
        
        # 배치 간 짧은 대기 시간으로 파일 핸들 해제 시간 확보
        if i + batch_size < len(edf_paths):
            await asyncio.sleep(0.1)
    
    return results


async def execute_user_script_parallel(edf_results, output_var_list, target_dir, venv_dir, user_main_path, submit_id, user_id, submit_num):
    sem = asyncio.Semaphore(8)  # 동시 subprocess 최대 8개 제한 (CPU 과부하 방지)

    async def _process_with_sem(edf_file, data):
        async with sem:
            return await process_file(edf_file, data, output_var_list, target_dir, venv_dir, user_main_path, submit_id, user_id, submit_num)

    tasks = [
        _process_with_sem(edf_file, data)
        for edf_file, data in edf_results.items()
    ]

    results_list = []
    results = {}
    failed_files = []  # 실패한 파일 저장용

    contains_sleep_stages = any(stage in output_var_list for stage in ["sleep_stage_5", "sleep_stage_3"])

    # 1차 실행
    for task in asyncio.as_completed(tasks):
        try:
            task_result = await task
            if task_result is None:
                continue  # 1차 실패 → 일단 패스
            edf_path, result_dict = task_result
            if edf_path and result_dict:
                if contains_sleep_stages:
                    results_list.append({edf_path: result_dict})
                else:
                    results.update({edf_path: result_dict})
        except Exception as e:
            await log_progress(submit_id, f"Error in script execution: {e}", "failed", user_id=user_id, submit_num=submit_num, error_detail=str(e))

    # 실패한 파일만 다시 시도
    for edf_file, data in edf_results.items():
        if edf_file not in results and edf_file not in [list(d.keys())[0] for d in results_list]:
            failed_files.append((edf_file, data))

    if failed_files:
        retry_tasks = [
            _process_with_sem(edf_file, data)
            for edf_file, data in failed_files
        ]

        for retry_task in asyncio.as_completed(retry_tasks):
            try:
                retry_result = await retry_task
                if retry_result is None:
                    continue  # 2차 실패
                edf_path, result_dict = retry_result
                if edf_path and result_dict:
                    if contains_sleep_stages:
                        results_list.append({edf_path: result_dict})
                    else:
                        results.update({edf_path: result_dict})
            except Exception as e:
                await log_progress(submit_id, f"Retry Error in script execution: {e}", "failed", user_id=user_id, submit_num=submit_num, error_detail=str(e))

    # 결과 반환
    if contains_sleep_stages:
        return results_list
    else:
        return results


async def run_test(edf_paths, channel_names, output_var_list, target_dir, venv_dir, user_main_path, submit_id, user_id, submit_num):

    total_logs = 9  # Adjusted according to the expectedLogs in the frontend

    # await log_progress(submit_id, "1-2) Data preprocessing (EDF)", "in-progress", user_id, submit_num)
    try:
        edf_results = await process_edf_files_parallel(edf_paths, channel_names, submit_id, user_id, submit_num)
    except Exception as e:
        logger.error(f"Error processing EDF files: {e}")
        await log_progress(submit_id, f"Error processing EDF files: {e}", "failed", user_id, submit_num, error_detail=str(e))
        raise

    # await log_progress(submit_id, "1-2) Data preprocessing (EDF)", "completed", user_id, submit_num)
    # await log_progress(submit_id, f"{len(edf_results)} data items are ready.", "completed", user_id, submit_num)
    await log_progress(submit_id, "사용자 코드 실행 중...", "in-progress", user_id, submit_num)

    try:
        raw_results = await execute_user_script_parallel(
            edf_results, output_var_list, target_dir, venv_dir, user_main_path, submit_id, user_id, submit_num
        )

        contains_sleep_stages = any(stage in output_var_list for stage in ["sleep_stage_5", "sleep_stage_3"])

        from app.core.database.db_manager import get_database  # Import here to avoid pre-fork initialization
        db = await get_database()
        
        if contains_sleep_stages:
            results_list = []
            for file_results in raw_results:
                for file, res in file_results.items():
                    formatted_entry = {file: {}}
                    for var_name in output_var_list:
                        # Keep the list as-is
                        formatted_entry[file][var_name] = res.get(var_name, [])
                    results_list.append(formatted_entry)

            # MongoDB 문서 크기 제한을 우회하기 위해 파일로 저장
            import json
            import bson
            
            try:
                results_bson_size = len(bson.BSON.encode({"data": results_list}))
                logger.info(f"Results size: {results_bson_size / (1024*1024):.2f} MB, {len(results_list)} files")
                
                # 5MB 이상이면 파일로 저장 (안전 마진 확보)
                if True:  # Always save to file (was: results_bson_size > 5MB)
                    # 파일로 저장
                    results_file_path = f"/shared/results/{submit_num}_parameter_value.json"
                    os.makedirs(os.path.dirname(results_file_path), exist_ok=True)
                    
                    with open(results_file_path, 'w') as f:
                        json.dump(results_list, f)
                    
                    logger.info(f"Results saved to file: {results_file_path}")
                    
                    # MongoDB에는 파일 경로만 저장
                    await db.logs.update_one(
                        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                        {
                            "$set": {
                                "log_list.$.parameter_value": {"file_path": results_file_path},  
                                "log_list.$.total_logs": total_logs
                            }
                        }
                    )
                else:
                    # 크기가 작으면 직접 저장
                    await db.logs.update_one(
                        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                        {
                            "$set": {
                                "log_list.$.parameter_value": results_list,  
                                "log_list.$.total_logs": total_logs
                            }
                        }
                    )
            except Exception as db_e:
                if "BSONObj size" in str(db_e) or "16MB" in str(db_e):
                    logger.error(f"MongoDB document size limit exceeded, saving to file")
                    # 파일로 저장
                    results_file_path = f"/shared/results/{submit_num}_parameter_value.json"
                    os.makedirs(os.path.dirname(results_file_path), exist_ok=True)
                    
                    with open(results_file_path, 'w') as f:
                        json.dump(results_list, f)
                    
                    await db.logs.update_one(
                        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                        {
                            "$set": {
                                "log_list.$.parameter_value": {"file_path": results_file_path},  
                                "log_list.$.total_logs": total_logs
                            }
                        }
                    )
                else:
                    raise

            return results_list
        else :
            try:
                await db.logs.update_one(
                    {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                    {
                        "$set": {
                            "log_list.$.parameter_value": raw_results,  
                            "log_list.$.total_logs": total_logs
                        }
                    }
                )
            except Exception as db_e:
                if "BSONObj size" in str(db_e) or "16MB" in str(db_e):
                    logger.error(f"MongoDB document size limit exceeded for raw_results")
                    # 결과를 축소하여 저장
                    truncated_results = dict(list(raw_results.items())[:10])
                    await db.logs.update_one(
                        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
                        {
                            "$set": {
                                "log_list.$.parameter_value": truncated_results,  
                                "log_list.$.total_logs": total_logs
                            }
                        }
                    )
                else:
                    raise

            return raw_results

    except Exception as e:
        logger.error(f"Error executing user script: {e}")
        await log_progress(submit_id, f"Error executing user script: {e}", "failed", user_id, submit_num, error_detail=str(e))
        raise

    # return results_list


async def main():
    try:
        raw_data = sys.stdin.read()
        data = json.loads(raw_data)

        # Extract variables
        edf_paths = data["edf_paths"]
        target_dir = data["target_dir"]
        venv_dir = data["temp_venv_dir"]
        channel_names = data["input_var_list"]
        output_var_list = data["output_var_list"]
        submit_id = ObjectId(data["submit_id"])
        user_id = data["user_id"]
        submit_num = data["submit_num"]

    except ValueError as e:
        logger.error(f"Error: {e}")
        sys.exit(1)


    try:
        # Here, await the async run_test function
        edf_results = await run_test(edf_paths, channel_names, output_var_list, target_dir, venv_dir, os.path.join(target_dir, "main.py"), submit_id, user_id, submit_num) 
        logger.info(f"Final result: {edf_results}")
    except Exception as e:
        logger.error(f"Error in run_test: {e}")
        sys.exit(1)

# Entry point for the script
if __name__ == "__main__":
    asyncio.run(main())  # Run the main async function using asyncio.run()