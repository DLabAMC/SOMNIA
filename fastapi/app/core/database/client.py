import os
from motor.motor_asyncio import AsyncIOMotorClient
from urllib.parse import quote_plus

async def create_mongo_client():
    """Create and return a MongoDB client connection asynchronously."""
    host = os.getenv('MONGODB_HOST')
    username = os.getenv('MONGODB_USER')
    password = os.getenv('MONGODB_PASSWORD')
    port = int(os.getenv('MONGODB_PORT', 27017))

    if not host or not username or not password:
        raise ValueError("Missing environment variables for MongoDB connection")

    # ROOT credentials live in the admin auth database.
    endpoint = (
        f'mongodb://{quote_plus(username)}:{quote_plus(password)}'
        f'@{host}:{port}/?authSource=admin'
    )
    return AsyncIOMotorClient(endpoint)