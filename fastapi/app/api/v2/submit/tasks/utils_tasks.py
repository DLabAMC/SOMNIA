import asyncio
import logging
import shlex
from datetime import datetime
import pytz
import ast
import gzip
from bson import ObjectId
from io import BytesIO
from app.services.notifications import notify_clients  # Ensure this module exists and works as expected
from app.core.database.db_manager import get_database

import json
import os

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 채널 누락은 스킵(에러 아님) — submit.py _normalize_status_log_for_response 와 동일 기준
_CHANNEL_SKIP_PHRASES = ("required channels are missing", "validation failed for file")


def status_log_has_failed(status_log: list | None) -> bool:
    """status_log에 사용자에게 보여줄 실패(failed)가 있는지 (채널 스킵 제외)."""
    if not status_log:
        return False
    for log in status_log:
        if log.get("status") != "failed":
            continue
        msg = (log.get("message") or "").lower()
        detail = (log.get("error_detail") or "").lower()
        if any(p in msg or p in detail for p in _CHANNEL_SKIP_PHRASES):
            continue
        return True
    return False

async def run_command_with_logging(command, shell: bool | None = None):
    if isinstance(command, str):
        use_shell = bool(shell)
        if use_shell:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
        else:
            process = await asyncio.create_subprocess_exec(
                *shlex.split(command),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
    else:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

    stdout_lines = []
    stderr_lines = []
    
    while True:
        stdout_line = await process.stdout.readline()
        if stdout_line:
            decoded = stdout_line.decode()
            stdout_lines.append(decoded)
            logger.info(decoded.strip())
        stderr_line = await process.stderr.readline()
        if stderr_line:
            decoded = stderr_line.decode()
            stderr_lines.append(decoded)
            logger.error(decoded.strip())
        if process.stdout.at_eof() and process.stderr.at_eof():
            break

    # 남은 데이터 읽기
    remaining_stdout, remaining_stderr = await process.communicate()
    if remaining_stdout:
        decoded = remaining_stdout.decode()
        stdout_lines.append(decoded)
        logger.info(decoded.strip())
    if remaining_stderr:
        decoded = remaining_stderr.decode()
        stderr_lines.append(decoded)
        logger.error(decoded.strip())
    
    stdout = ''.join(stdout_lines)
    stderr = ''.join(stderr_lines)
    
    return process.returncode, stdout, stderr

async def notify_progress(message, user_id, submit_num, submit_id, status=None, elapsed_time=None, total_elapsed_time=None, error_detail=None):
    # 채널 누락 관련: 메시지/에러상세에 해당 문구가 있으면 에러가 아니라 스킵으로 처리 (진행 로그에 에러로 남기지 않음, 대소문자 무시)
    # submit_id가 string으로 넘어올 경우 ObjectId로 변환
    if isinstance(submit_id, str):
        try:
            from bson import ObjectId as _ObjId
            submit_id = _ObjId(submit_id)
        except Exception:
            pass
    _msg_lower = (message.lower() if isinstance(message, str) else "") or ""
    _detail_lower = (error_detail.lower() if isinstance(error_detail, str) else "") or ""
    _is_channel_skip = any(p in _msg_lower for p in _CHANNEL_SKIP_PHRASES) or any(p in _detail_lower for p in _CHANNEL_SKIP_PHRASES)
    if _is_channel_skip:
        status = None
        error_detail = None
        message = "일부 EDF 파일은 필수 채널이 없어 스킵되었습니다. (작업 계속 진행)"

    progress_message = {"message": message}
    if elapsed_time is not None:
        progress_message["elapsed_time"] = elapsed_time
    if total_elapsed_time is not None:
        progress_message["total_elapsed_time"] = total_elapsed_time
    if status is not None:
        progress_message["status"] = status
    if error_detail is not None:
        progress_message["error_detail"] = error_detail

    # Notify clients
    await notify_clients(progress_message)

    # Set timezone and current time
    kst = pytz.timezone('Asia/Seoul')
    current_time = datetime.now(kst).isoformat()
    
    # Prepare log entry for the database
    log_db = {
        'timestamp': current_time,
        'message': message
    }
    if status is not None:
        log_db["status"] = status
    if total_elapsed_time is not None:
        log_db["total_elapsed_time"] = total_elapsed_time
    if error_detail is not None:
        log_db["error_detail"] = error_detail

    # Update the log in the database
    db = await get_database()
    # Ensure log_list entry exists for this submit_num (create if missing)
    await db.logs.update_one(
        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": {"$ne": submit_num}},
        {"$push": {"log_list": {"submit_num": submit_num, "status_log": []}}},
        upsert=True
    )
    # Now push the log entry using positional operator
    await db.logs.update_one(
        {"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num},
        {"$push": {"log_list.$.status_log": log_db}}
    )
    
    # Update progress_status based on status
    if status == "failed":
        await db.submits.update_one({"user_id": user_id, "submit_list.submit_num": submit_num}, {"$set": {"submit_list.$.progress_status": 0}})
    elif status == "completed" and message == "3) Performing performance analysis":
        await db.submits.update_one({"user_id": user_id, "submit_list.submit_num": submit_num}, {"$set": {"submit_list.$.progress_status": 2}})
        
        
    # Add system notification to the database
    await db.notifications.insert_one({
        "from_id": "SYS",
        "to_id": user_id,
        "message": submit_num + ": " + message,
        "sent_time": current_time,  # ISO 형식 문자열로 저장
        "status": 0,  # 0: unread
    })

    logger.info(message)

def normalize_code(code):
    return ''.join(code.split())

def contains_code(file_content: str, required_code: str) -> bool:
    return normalize_code(required_code) in normalize_code(file_content)

def get_return_variables(node):
    if isinstance(node, ast.Return):
        if isinstance(node.value, ast.Name):
            return [node.value.id]
        elif isinstance(node.value, ast.Tuple):
            return [elt.id for elt in node.value.elts if isinstance(elt, ast.Name)]
    return []

# def main 함수 정보를 파싱하고 반환하는 함수
def parse_function(source_code: str):
    tree = ast.parse(source_code)

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'main':
            args = [arg.arg for arg in node.args.args]
            return_vars = []
            for subnode in ast.walk(node):
                return_vars.extend(get_return_variables(subnode))
            logger.info(f"Parsed main function - Args: {args}, Return Vars: {return_vars}")
            return {
                'input_list': args if args else [],
                'return_list': return_vars if return_vars else []
            }
    
    return {} # main 이름을 가진 함수가 없을 때, 빈 딕셔너리 반환

def decompress_if_needed(data):
    try:
        # Check if the data is gzipped (first 2 bytes indicate gzip format)
        if data[:2] == b'\x1f\x8b':  # Gzip magic number
            with gzip.GzipFile(fileobj=BytesIO(data)) as f:
                decompressed_data = f.read()
            return decompressed_data
        else:
            logger.warning("Data is not gzipped, returning original data.")
            return data
    except Exception as e:
        logger.error(f"Error during decompression: {e}")
        return data
    
    
async def get_data_from_db(user_id, submit_num, submit_id):
    """
    Retrieve parameter values from the database logs collection.

    Args:
        submit_id (str): The ID of the submit entry in the logs collection.

    Returns:
        list: A list of parameter values retrieved from the logs entry, or an empty list if not found.
    """
    db = await get_database()
    try:
        submit_id = ObjectId(submit_id)
    except Exception as e:
        logger.error(f"Invalid submit_id format: {e}")
        return []

    try:
        log_entry = await db.logs.find_one({"user_id": user_id, "submits_id": submit_id, "log_list.submit_num": submit_num})        
        
        if not log_entry:
            logger.error(f"No log entry found for submit_id: {submit_id}")
            return []

        # Extract parameter values from the log entry
        parameter_values = log_entry.get("parameter_value", [])
        
        # Extract parameter values from the log entry
        if "parameter_value" in log_entry:
            parameter_values = log_entry.get("parameter_value", [])
            
            # 파일에서 데이터를 읽어야 하는 경우
            if isinstance(parameter_values, dict) and "file_path" in parameter_values:
                file_path = parameter_values['file_path']
                logger.info(f"Reading data from file: {file_path}")
                
                # 파일 존재 여부 확인
                if not os.path.exists(file_path):
                    logger.error(f"File not found: {file_path}")
                    return []
                
                # 파일 크기 확인 (100MB 제한)
                file_size = os.path.getsize(file_path)
                max_file_size = 100 * 1024 * 1024  # 100MB
                if file_size > max_file_size:
                    logger.error(f"File too large: {file_size / (1024*1024):.2f} MB")
                    return []
                
                try:
                    with open(file_path, 'r') as f:
                        parameter_values = json.load(f)
                    logger.info(f"Successfully loaded data from file: {len(parameter_values) if isinstance(parameter_values, list) else 'dict'} items")
                except Exception as e:
                    logger.error(f"Failed to read file: {e}")
                    return []
            
            # 압축된 데이터 처리
            elif isinstance(parameter_values, bytes):
                try:
                    parameter_values = decompress_if_needed(parameter_values).decode('utf-8')
                    parameter_values = json.loads(parameter_values) if isinstance(parameter_values, str) else parameter_values
                except Exception as e:
                    logger.error(f"Failed to decompress data: {e}")
                    return []
            
            # 문자열 JSON 처리
            elif isinstance(parameter_values, str):
                try:
                    parameter_values = json.loads(parameter_values)
                except json.JSONDecodeError as e:
                    logger.error(f"Failed to parse JSON string: {e}")
                    return []
            
            # 리스트나 딕셔너리는 그대로 사용
            elif isinstance(parameter_values, (list, dict)):
                pass
            else:
                logger.warning(f"Unexpected parameter_value type: {type(parameter_values)}")
                return []
            
            logger.info(f"Retrieved {len(parameter_values) if isinstance(parameter_values, list) else 'dict'} parameters from logs")
            return parameter_values

        # If parameter_value key is missing
        logger.warning(f"No 'parameter_value' found in the log entry for submit_id: {submit_id}")
        return []

    except Exception as e:
        logger.error(f"Error retrieving data from database: {e}")
        return []