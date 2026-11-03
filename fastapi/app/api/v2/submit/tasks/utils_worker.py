import asyncio
import logging
from typing import Literal, Optional, List

from redis import Redis
from rq import Queue
from rq.job import Job
from pymongo.errors import PyMongoError

from app.core.database.client import create_mongo_client
from app.core.database.db_manager import get_database
from app.core.config import REDIS_HOST, REDIS_PORT, REDIS_PASSWORD

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

redis_conn = Redis(host=REDIS_HOST, port=REDIS_PORT, password=REDIS_PASSWORD, decode_responses=False)

task_queue = Queue("submissions", connection=redis_conn)

# Canceled job management
def mark_job_as_canceled(job_id: str):
    """
    Mark a specific job as canceled in Redis and update its metadata.
    """
    try:
        # Add job to the canceled_jobs set
        redis_conn.sadd("canceled_jobs", job_id)

        # Update job metadata
        job = Job.fetch(job_id, connection=redis_conn)
        job.meta["status"] = "canceled"
        job.save()

        # Explicitly update job status in Redis
        redis_conn.hset(f"job_meta:{job_id}", "status", "canceled")
        logger.info(f"Job {job_id} marked as canceled in Redis and metadata updated.")
    except Exception as e:
        logger.error(f"Failed to mark job {job_id} as canceled: {e}")


async def is_job_canceled(job_id: str) -> bool:
    """
    Check if a specific job is canceled in MongoDB.
    """
    try:
        db = await get_database()
        job = await db.submits.find_one({"submit_list.job_id": job_id})
        if not job:
            logger.warning(f"No job found with job_id: {job_id}")

        if not job:
            return False
        return job.get("status") == "canceled" or job.get("is_canceled", False)

    except Exception as e:
        logger.error(f"Error checking if job {job_id} is canceled: {e}")
        return False


def remove_canceled_job(job_id: str):
    """
    Remove a canceled job from Redis.
    """
    redis_conn.srem("canceled_jobs", job_id)


def get_all_canceled_jobs() -> List[str]:
    """
    Retrieve all canceled job IDs from Redis.
    """
    return list(redis_conn.smembers("canceled_jobs"))


def clear_all_canceled_jobs():
    """
    Clear all canceled jobs from Redis.
    """
    redis_conn.delete("canceled_jobs")


async def enqueue_job(func, args, user_id, submit_num) -> Job:
    
    logger.info(f"Enqueuing job with timeout: -1 (Unlimited) for submit_num: {submit_num}")
    
    job = task_queue.enqueue(func, args=args,timeout=-1,result_ttl=-1,job_timeout=-1)

    try:
        # Add metadata to Redis (include submit_num)
        redis_conn.hset(f"job_meta:{job.id}", mapping={"status": "queued", "submit_num": submit_num})
        logger.info(f"Job {job.id} enqueued and initial metadata set with submit_num: {submit_num}")

        # Update job_id in MongoDB
        db = await get_database()
        result = await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": {"submit_list.$.job_id": job.id}}
        )

        if result.modified_count == 0:
            logger.error(f"Failed to update job_id for submit_num: {submit_num}")
        else:
            logger.info(f"Job ID {job.id} successfully updated for submit_num: {submit_num}")

    except Exception as e:
        logger.error(f"Failed to set job metadata for job {job.id}: {e}")

    return job


def fetch_job_status(queue_name: str) -> List[dict]:
    """
    Fetch the status of all jobs in a Redis queue.
    """
    queue = Queue(name=queue_name, connection=redis_conn)
    try:
        return [{"job_id": job.id, "status": job.get_status()} for job in queue.jobs]
    except Exception as e:
        logger.error(f"Error accessing job queue: {e}")
        return []


def restart_job(
    queue_name: str,
    job_id: str,
    func: callable,
    args: tuple,
    kwargs: dict,
    timeout: int = -1
) -> Optional[Job]:
    """
    Cancel and restart a specific job with the provided parameters.
    """
    try:
        queue = Queue(name=queue_name, connection=redis_conn)
        job = Job.fetch(job_id, connection=redis_conn)

        if is_job_canceled(job_id):
            logger.error(f"Cannot restart job {job_id} as it is already canceled.")
            return None

        if job.get_status() in ["queued", "started"]:
            job.cancel()
            mark_job_as_canceled(job_id)
            logger.info(f"Job {job_id} canceled successfully.")

        new_job = queue.enqueue(func=func, args=args, kwargs=kwargs, timeout=timeout)
        logger.info(f"New job {new_job.id} enqueued successfully.")
        return new_job

    except Exception as e:
        logger.error(f"Error while restarting job {job_id}: {e}")
        return None


def cancel_job(job_id: str) -> Job:
    """
    Cancel a job by its ID, ensuring it's not already canceled.
    """
    job = Job.fetch(job_id, connection=redis_conn)

    if is_job_canceled(job_id):
        logger.info(f"Job {job_id} is already canceled.")
        return job

    try:
        # Cancel the job and mark as canceled
        if job.get_status() in ["queued", "started"]:
            job.cancel()
        mark_job_as_canceled(job_id)

        # Log the cancellation status
        logger.info(f"Job {job_id} canceled successfully.")
    except Exception as e:
        logger.error(f"Failed to cancel job {job_id}: {e}")

    return job

def delete_job(job_id: str) -> Job:
    """
    Delete a job by its ID.
    """
    job = Job.fetch(job_id, connection=redis_conn)
    job.delete()
    return job


async def stop_job_with_status_update(job_id: str, retries: int = 3, delay: int = 2):
    try:
        # Fetch job from Redis
        job = Job.fetch(job_id, connection=redis_conn)
        if not job:
            raise ValueError(f"Job with ID {job_id} not found in Redis.")

        # Check if the job is already canceled in MongoDB
        db = await get_database()
        job_record = await db.submits.find_one({"submit_list.job_id": job_id}, {"submit_list.$": 1})
        if job_record and job_record["submit_list"][0].get("progress_status") == 3:
            print(f"Job {job_id} is already marked as canceled in MongoDB.")
            return

        # Mark the job as canceled in Redis
        redis_conn.sadd("canceled_jobs", job_id)
        redis_conn.hset(f"job_meta:{job_id}", "status", "canceled")
        print(f"Job {job_id} marked as canceled in Redis.")

        # Extract submit_num from Redis metadata
        submit_num = redis_conn.hget(f"job_meta:{job_id}", "submit_num")
        if not submit_num and job_record:
            submit_num = job_record["submit_list"][0].get("submit_num")

        if not submit_num:
            raise ValueError(f"submit_num not found for job {job_id}")

        # Retry mechanism for MongoDB update
        for attempt in range(retries):
            try:
                result = await db.submits.update_one(
                    {"submit_list.submit_num": submit_num},
                    {"$set": {"submit_list.$.progress_status": 3}}
                )
                if result.modified_count == 1:
                    print(f"Job {job_id} successfully stopped and marked as canceled.")
                    return
                else:
                    raise ValueError(f"No documents updated for job {job_id}")

            except PyMongoError as e:
                print(f"Attempt {attempt + 1} failed for job {job_id}: {e}")
                await asyncio.sleep(delay * (2 ** attempt))  # Exponential backoff

        # Rollback Redis status if MongoDB update fails after retries
        redis_conn.srem("canceled_jobs", job_id)
        redis_conn.hset(f"job_meta:{job_id}", "status", "running")
        raise Exception(f"Failed to update progress_status for job {job_id} after retries.")

    except Exception as e:
        print(f"Error stopping job {job_id}: {e}")
        raise


def manage_job(job_id: str, action: Literal["cancel", "stop", "delete"]) -> dict:
    """
    Manage jobs: cancel, stop, or delete.
    """
    try:
        job = Job.fetch(job_id, connection=redis_conn)

        if action == "cancel":
            if job.get_status() == "started":
                job.cancel()
            mark_job_as_canceled(job_id)

        elif action == "stop":
            if job.get_status() == "started":
                job.cancel()
            mark_job_as_canceled(job_id)

        elif action == "delete":
            # Ensure the job is marked as canceled before deletion
            if  is_job_canceled(job_id):
                remove_canceled_job(job_id)
            job.delete()

        return {
            "status": 200,
            "message": f"Job {action}ed successfully",
            "data": {"job_id": job_id},
        }

    except Exception as e:
        logger.error(f"Error managing job {job_id}: {e}")
        return {
            "status": 500,
            "message": "An error occurred",
            "error": str(e),
        }


def set_job_status(job_id: str, status: str):
    """
    Set the status of a job in Redis.
    """
    try:
        redis_conn.hset(f"job_meta:{job_id}", "status", status)
        logger.info(f"Job {job_id} status updated to {status}.")
    except Exception as e:
        logger.error(f"Failed to update job {job_id} status: {e}")


def get_job_status(job_id: str) -> Optional[str]:
    """
    Get the status of a job from Redis.
    """
    try:
        return redis_conn.hget(f"job_meta:{job_id}", "status").decode()
    except Exception as e:
        logger.error(f"Failed to fetch status for job {job_id}: {e}")
        return None