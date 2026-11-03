import sys, os, logging

worker_num = int(sys.argv[1]) if len(sys.argv) > 1 else 2

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

from redis import Redis
from rq import Worker, Queue, Connection

redis_url = f"redis://:1234@redis:6379"
redis_conn = Redis.from_url(redis_url, decode_responses=False)

worker_name = f"submissions-worker-{worker_num}"
logger.info(f"Starting extra worker: {worker_name}")

with Connection(redis_conn):
    existing = [w.name for w in Worker.all(connection=redis_conn)]
    if worker_name in existing:
        logger.warning(f"Worker {worker_name} already running, exiting")
        sys.exit(0)
    worker = Worker([Queue('submissions', connection=redis_conn)], name=worker_name, default_worker_ttl=-1)
    worker.work()
