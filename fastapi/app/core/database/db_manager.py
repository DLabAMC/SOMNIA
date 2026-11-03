import logging
from .connection import test_mongo_connection

logger = logging.getLogger(__name__)

async def get_database():
    """Return the database object from the MongoDB client asynchronously."""
    try:
        client = await test_mongo_connection()  # 비동기 연결
        db = client.m3dtdemo  
        return db
    except Exception as e:
        logger.error(f"Failed to get database: {e}")
        raise