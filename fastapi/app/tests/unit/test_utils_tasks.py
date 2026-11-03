"""
app/api/v2/submit/tasks/utils_tasks.py — 순수 함수 테스트
(normalize_code, contains_code, get_return_variables, parse_function, decompress_if_needed)
외부 의존성 없음 (stdlib: ast, gzip, io).
"""
import ast
import gzip
import io
import pytest

from app.api.v2.submit.tasks.utils_tasks import (
    normalize_code,
    contains_code,
    get_return_variables,
    parse_function,
    decompress_if_needed,
)


# ── normalize_code ───────────────────────────────────────────────────────────

class TestNormalizeCode:

    def test_removes_spaces(self):
        assert normalize_code("a b c") == "abc"

    def test_removes_newlines(self):
        assert normalize_code("a\nb\nc") == "abc"

    def test_removes_tabs(self):
        assert normalize_code("a\tb") == "ab"

    def test_already_compact(self):
        assert normalize_code("abc") == "abc"

    def test_empty_string(self):
        assert normalize_code("") == ""

    def test_multiline_code(self):
        code = "def main(\n    x,\n    y\n):\n    return x + y"
        result = normalize_code(code)
        assert "\n" not in result
        assert " " not in result


# ── contains_code ────────────────────────────────────────────────────────────

class TestContainsCode:

    def test_required_code_present(self):
        file_content = "def main(x, y):\n    return x + y"
        required = "def main(x, y):"
        assert contains_code(file_content, required) is True

    def test_required_code_absent(self):
        file_content = "def foo():\n    pass"
        required = "def main():"
        assert contains_code(file_content, required) is False

    def test_whitespace_ignored_in_comparison(self):
        """공백 차이 무시하고 동일 코드로 인식."""
        file_content = "def  main  (  x  )  :    return  x"
        required = "def main(x): return x"
        assert contains_code(file_content, required) is True

    def test_empty_required_is_always_present(self):
        assert contains_code("anything", "") is True

    def test_empty_file_required_nonempty(self):
        assert contains_code("", "something") is False


# ── get_return_variables ─────────────────────────────────────────────────────

class TestGetReturnVariables:

    def _make_return_node(self, code):
        """소스 코드 한 줄에서 Return AST 노드 추출."""
        tree = ast.parse(code, mode='exec')
        # 첫 번째 Return 노드 찾기
        for node in ast.walk(tree):
            if isinstance(node, ast.Return):
                return node
        return None

    def test_single_name_return(self):
        node = self._make_return_node("def f(): return x")
        assert get_return_variables(node) == ["x"]

    def test_tuple_return(self):
        node = self._make_return_node("def f(): return x, y")
        result = get_return_variables(node)
        assert "x" in result
        assert "y" in result

    def test_non_return_node(self):
        tree = ast.parse("x = 1")
        assign = tree.body[0]
        assert get_return_variables(assign) == []

    def test_return_none_literal(self):
        """return None 은 Name 노드가 아니므로 빈 리스트."""
        node = self._make_return_node("def f(): return None")
        # None 은 Constant 노드 → 빈 리스트 반환
        result = get_return_variables(node)
        assert result == []


# ── parse_function ───────────────────────────────────────────────────────────

class TestParseFunction:

    def test_main_with_args_and_return(self):
        code = """
def main(input_data, config):
    result = process(input_data)
    return result
"""
        parsed = parse_function(code)
        assert parsed["input_list"] == ["input_data", "config"]
        assert "result" in parsed["return_list"]

    def test_main_no_args(self):
        code = """
def main():
    return output
"""
        parsed = parse_function(code)
        assert parsed["input_list"] == []
        assert "output" in parsed["return_list"]

    def test_main_tuple_return(self):
        code = """
def main(x):
    return pred, score
"""
        parsed = parse_function(code)
        assert "pred" in parsed["return_list"]
        assert "score" in parsed["return_list"]

    def test_no_main_function_returns_empty_dict(self):
        code = """
def predict(x):
    return x
"""
        parsed = parse_function(code)
        assert parsed == {}

    def test_empty_code_returns_empty_dict(self):
        parsed = parse_function("")
        assert parsed == {}

    def test_other_function_ignored(self):
        code = """
def helper(x):
    return x

def main(data):
    return result
"""
        parsed = parse_function(code)
        assert parsed["input_list"] == ["data"]


# ── decompress_if_needed ─────────────────────────────────────────────────────

class TestDecompressIfNeeded:

    def _make_gzip(self, data: bytes) -> bytes:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode='wb') as f:
            f.write(data)
        return buf.getvalue()

    def test_gzip_data_decompressed(self):
        original = b"hello compressed world"
        compressed = self._make_gzip(original)
        result = decompress_if_needed(compressed)
        assert result == original

    def test_non_gzip_data_returned_as_is(self):
        data = b"plain bytes data"
        result = decompress_if_needed(data)
        assert result == data

    def test_gzip_magic_number_detected(self):
        """gzip 매직 넘버 0x1f 0x8b 로 시작하는지 확인."""
        compressed = self._make_gzip(b"test")
        assert compressed[:2] == b'\x1f\x8b'
        result = decompress_if_needed(compressed)
        assert result == b"test"

    def test_empty_bytes_returned_as_is(self):
        result = decompress_if_needed(b"")
        assert result == b""

    def test_json_bytes_returned_as_is(self):
        data = b'{"key": "value"}'
        result = decompress_if_needed(data)
        assert result == data
