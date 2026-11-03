from redis import Redis
from rq import Worker, Queue, Connection
import os
import time
from multiprocessing import Process
import logging

from app.api.v2.submit.tasks.tmp_cleanup import cleanup_stale_worker_tmp

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)

from app.core.config import redis_url as build_redis_url

redis_conn = Redis.from_url(build_redis_url(), decode_responses=False)

# Redis 연결 확인
def wait_for_redis(redis_conn, retries=5, delay=3):
    for i in range(retries):
        try:
            if redis_conn.ping():
                logger.info("Redis 연결 성공")
                return True
        except Exception as e:
            logger.warning(f"Redis 연결 실패. 재시도 {i+1}/{retries}... {e}")
            time.sleep(delay)
    return False

# 기존 Worker 확인 및 삭제 함수
def cleanup_existing_workers(queue_name):
    with Connection(redis_conn):
        existing_workers = Worker.all(connection=redis_conn)
        for worker in existing_workers:
            if worker.name.startswith(queue_name):
                logger.info(f"기존 Worker {worker.name} 삭제 중...")
                redis_conn.delete(f"rq:worker:{worker.name}")

# Worker 실행 함수 (중복 방지 및 자동 삭제 포함)
def start_worker(queue_name="submissions", worker_id=1):
    with Connection(redis_conn):
        worker_name = f"{queue_name}-worker-{worker_id}"
        
        # 기존 Worker 확인 및 중복 방지
        existing_workers = [w.name for w in Worker.all(connection=redis_conn)]
        if worker_name in existing_workers:
            logger.warning(f"Worker {worker_name} 이미 실행 중. 실행을 건너뜁니다.")
            return

        logger.info(f"Worker 시작: {worker_name} 수신 중...")
        removed = cleanup_stale_worker_tmp()
        if any(removed.values()):
            logger.info("Startup /tmp cleanup: %s", removed)
        worker = Worker([Queue(queue_name, connection=redis_conn)], name=worker_name, default_worker_ttl=-1)

        try:
            worker.work()
        finally:
            # Worker 종료 시 Redis에서 삭제
            logger.info(f"Worker {worker_name} 종료. Redis에서 삭제 중...")
            redis_conn.delete(f"rq:worker:{worker_name}")

# 병렬 Worker 실행 함수
def start_parallel_workers(worker_count=2, queue_name="submissions"):
    cleanup_existing_workers(queue_name)  # 기존 Worker 삭제

    # 단일 워커 구성에서는 추가 fork 없이 바로 실행해
    # 커널 불안정 시점의 프로세스 생성 부담을 줄인다.
    if worker_count <= 1:
        start_worker(queue_name, 1)
        return

    processes = []
    for i in range(worker_count):
        process = Process(target=start_worker, args=(queue_name, i + 1))
        process.start()
        processes.append(process)

    for process in processes:
        process.join()

if __name__ == "__main__":
    if wait_for_redis(redis_conn):
        # 병렬 Worker 시작
        logger.info("병렬 Worker 시작...")
        start_parallel_workers(worker_count=2, queue_name="submissions")
    else:
        logger.error("Redis 연결 실패. Worker를 실행할 수 없습니다.")
