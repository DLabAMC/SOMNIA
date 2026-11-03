"""
app/utils/password_utils.py — validate_password / hash_password / check_password 테스트
의존성: bcrypt (requirements.txt에 포함)
"""
import pytest
from app.utils.password_utils import validate_password, hash_password, check_password


class TestValidatePassword:

    # ── 정상 케이스 ──────────────────────────────────────────────────────────

    def test_valid_password(self):
        assert validate_password("Abcdef1!") is True

    def test_valid_all_requirements(self):
        assert validate_password("Test1234!") is True

    def test_valid_max_length(self):
        assert validate_password("Abcd1234!@#$%^&*") is True  # 16자

    def test_valid_min_length(self):
        assert validate_password("Abc1!def") is True  # 8자

    # ── 길이 오류 ────────────────────────────────────────────────────────────

    def test_too_short_7chars(self):
        assert validate_password("Abc1!de") is False  # 7자

    def test_too_long_17chars(self):
        assert validate_password("Abcd1234!@#$%^&*X") is False  # 17자

    def test_empty_string(self):
        assert validate_password("") is False

    # ── 문자 조건 오류 ───────────────────────────────────────────────────────

    def test_no_uppercase(self):
        assert validate_password("abcdef1!") is False

    def test_no_lowercase(self):
        assert validate_password("ABCDEF1!") is False

    def test_no_digit(self):
        assert validate_password("Abcdef!!") is False

    def test_no_special_char(self):
        assert validate_password("Abcdef12") is False

    def test_only_digits(self):
        assert validate_password("12345678") is False


class TestHashPassword:

    def test_hash_returns_string(self):
        hashed = hash_password("Test1234!")
        assert isinstance(hashed, str)

    def test_hash_not_equal_to_plaintext(self):
        pw = "Test1234!"
        assert hash_password(pw) != pw

    def test_different_hashes_same_input(self):
        """같은 입력도 salt가 달라 매번 다른 해시 생성."""
        pw = "Test1234!"
        assert hash_password(pw) != hash_password(pw)

    def test_hash_starts_with_bcrypt_prefix(self):
        hashed = hash_password("Test1234!")
        assert hashed.startswith("$2b$") or hashed.startswith("$2a$")


class TestCheckPassword:

    def test_correct_password(self):
        pw = "Test1234!"
        hashed = hash_password(pw)
        assert check_password(pw, hashed) is True

    def test_wrong_password(self):
        hashed = hash_password("Test1234!")
        assert check_password("Wrong123!", hashed) is False

    def test_case_sensitive(self):
        hashed = hash_password("Test1234!")
        assert check_password("test1234!", hashed) is False

    def test_roundtrip(self):
        """hash → check 완전 순환 검증."""
        passwords = ["Abc1!def", "Test1234!", "Zz9@abcdef"]
        for pw in passwords:
            assert check_password(pw, hash_password(pw)) is True
