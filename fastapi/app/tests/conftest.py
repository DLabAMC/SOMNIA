# pytest-asyncio: pytest.ini asyncio_mode=auto 와 함께 사용
# 앱 모듈 import 전에 필수 env를 설정한다 (config.py가 import 시 검증).
import os

os.environ.setdefault("SECRET_KEY", "pytest-secret-key")
os.environ.setdefault("REDIS_PASSWORD", "pytest-redis-password")
os.environ.setdefault("MAIL_USERNAME", "test@example.com")
os.environ.setdefault("MAIL_PASSWORD", "test-mail-password")
os.environ.setdefault("MAIL_FROM", "test@example.com")
os.environ.setdefault("MAIL_ADMIN", "admin@example.com")

pytest_plugins = ["pytest_asyncio"]
