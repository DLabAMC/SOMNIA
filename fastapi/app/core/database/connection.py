import logging
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from .client import create_mongo_client

logger = logging.getLogger(__name__)

async def test_mongo_connection(retries=2, delay=5):
    for attempt in range(1, retries + 2):  # Initial attempt + retry attempts
        try:
            client = await create_mongo_client()  # 비동기적으로 클라이언트 생성
            await client.admin.command('ping')  # 비동기 ping 확인
            return client
        except Exception as err:
            if attempt <= retries:
                logger.warning(f"Attempt {attempt} failed: {err}. Retrying in {delay} seconds...")
                await asyncio.sleep(delay)  # 비동기 대기
            else:
                logger.error(f"Could not connect to MongoDB after {attempt} attempts: {err}")
                raise