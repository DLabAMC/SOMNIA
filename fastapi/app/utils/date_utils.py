import re
from datetime import datetime

# 날짜 형식 검증 함수
def validate_date_format(date_string):
    date_pattern = r"^\d{8}$"  # YYYYMMDD 형식
    if not re.match(date_pattern, date_string):
        return False
    try:
        datetime.strptime(date_string, "%Y%m%d")  # 유효한 날짜인지 확인
        return True
    except ValueError:
        return False