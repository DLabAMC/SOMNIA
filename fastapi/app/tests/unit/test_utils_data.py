"""
app/utils/data_utils.py — clean_data 테스트
외부 의존성 없음.
"""
import pytest
from app.utils.data_utils import clean_data


class TestCleanData:

    # ── 정상 JSON ────────────────────────────────────────────────────────────

    def test_valid_json_object(self):
        result = clean_data('{"key": "value"}')
        assert result == {"key": "value"}

    def test_valid_json_array(self):
        result = clean_data('[1, 2, 3]')
        assert result == [1, 2, 3]

    def test_valid_json_nested(self):
        result = clean_data('{"a": {"b": 1}}')
        assert result == {"a": {"b": 1}}

    def test_valid_json_number(self):
        result = clean_data('42')
        assert result == 42

    # ── 앞뒤 불필요한 브래킷 제거 후 파싱 ───────────────────────────────────

    def test_extra_leading_brace(self):
        """앞에 { 하나가 붙어서 망가진 경우."""
        result = clean_data('{{"key": "value"}')
        # lstrip("{[") 후 '{"key": "value"}' 가 되어 파싱 성공
        assert result == {"key": "value"}

    def test_extra_trailing_bracket(self):
        """뒤에 ] 하나가 붙어서 망가진 경우."""
        result = clean_data('[1, 2, 3]]')
        assert result == [1, 2, 3]

    def test_extra_wrapping_brackets(self):
        """양쪽에 여분 브래킷."""
        result = clean_data('{[1, 2, 3]}')
        assert result == [1, 2, 3]

    # ── 복구 불가능한 케이스 → None 반환 ───────────────────────────────────

    def test_completely_invalid_returns_none(self):
        result = clean_data("this is not json at all")
        assert result is None

    def test_partial_json_returns_none(self):
        result = clean_data('{"key": }')
        assert result is None

    def test_empty_string_returns_none(self):
        result = clean_data("")
        assert result is None
