"""
app/utils/date_utils.py — validate_date_format 테스트
외부 의존성 없음.
"""
import pytest
from app.utils.date_utils import validate_date_format


class TestValidateDateFormat:

    # ── 정상 케이스 ──────────────────────────────────────────────────────────

    def test_valid_date(self):
        assert validate_date_format("20231015") is True

    def test_valid_date_start_of_year(self):
        assert validate_date_format("20230101") is True

    def test_valid_date_end_of_year(self):
        assert validate_date_format("20231231") is True

    def test_valid_leap_day(self):
        assert validate_date_format("20240229") is True  # 2024 윤년

    # ── 형식 오류 ────────────────────────────────────────────────────────────

    def test_too_short(self):
        assert validate_date_format("2023101") is False

    def test_too_long(self):
        assert validate_date_format("202310150") is False

    def test_with_separator(self):
        assert validate_date_format("2023-10-15") is False

    def test_with_slash(self):
        assert validate_date_format("2023/10/15") is False

    def test_empty_string(self):
        assert validate_date_format("") is False

    def test_letters(self):
        assert validate_date_format("abcdefgh") is False

    # ── 날짜 논리 오류 ───────────────────────────────────────────────────────

    def test_invalid_month_00(self):
        assert validate_date_format("20230001") is False

    def test_invalid_month_13(self):
        assert validate_date_format("20231301") is False

    def test_invalid_day_00(self):
        assert validate_date_format("20231000") is False

    def test_invalid_day_32(self):
        assert validate_date_format("20231032") is False

    def test_nonexistent_leap_day(self):
        assert validate_date_format("20230229") is False  # 2023 평년

    def test_invalid_day_for_april(self):
        assert validate_date_format("20230431") is False  # 4월은 30일까지
