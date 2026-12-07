"""Tests for the blank-line spacing formatter and checker."""

import codecs
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from max_lint.spacing import _inserts_only_blank_lines, _tokenize_comments, find_violations, main
from tests.helpers import PLAIN_PYPROJECT, flake8_codes, lint, write_files

if sys.platform != "win32":
    import resource


@pytest.mark.parametrize(
    ("source", "expected", "messages"),
    [
        (
            "def f(x: int) -> int:\n    y = x + 1\n    return y\n",
            "def f(x: int) -> int:\n    y = x + 1\n\n    return y\n",
            [(3, "missing blank line before return")],
        ),
        (
            "def f(x: int) -> int:\n    if x:\n        y = 1\n    return x\n",
            "def f(x: int) -> int:\n    if x:\n        y = 1\n\n    return x\n",
            [(4, "missing blank line before return")],
        ),
        (
            "def f(x: int) -> int:\n    a = 1\n    if x:\n        a = 2\n    b = a\n\n    return b\n",
            "def f(x: int) -> int:\n    a = 1\n\n    if x:\n        a = 2\n\n    b = a\n\n    return b\n",
            [(3, "missing blank line before if"), (5, "missing blank line after if")],
        ),
        (
            "def f(xs: list[int]) -> int:\n    total = 0\n    for x in xs:\n        total += x\n    done = total\n\n    return done\n",
            "def f(xs: list[int]) -> int:\n    total = 0\n\n    for x in xs:\n        total += x\n\n    done = total\n\n    return done\n",
            [(3, "missing blank line before for"), (5, "missing blank line after for")],
        ),
        (
            "async def f(xs: object) -> int:\n    total = 0\n    async for x in xs:\n        total += x\n    done = total\n\n    return done\n",
            "async def f(xs: object) -> int:\n    total = 0\n\n    async for x in xs:\n        total += x\n\n    done = total\n\n    return done\n",
            [(3, "missing blank line before async for"), (5, "missing blank line after async for")],
        ),
        (
            "def f(n: int) -> int:\n    i = 0\n    while i < n:\n        i += 1\n    done = i\n\n    return done\n",
            "def f(n: int) -> int:\n    i = 0\n\n    while i < n:\n        i += 1\n\n    done = i\n\n    return done\n",
            [(3, "missing blank line before while"), (5, "missing blank line after while")],
        ),
        (
            "def f(ctx: object) -> int:\n    x = 1\n    with ctx:\n        x = 2\n    y = x\n\n    return y\n",
            "def f(ctx: object) -> int:\n    x = 1\n\n    with ctx:\n        x = 2\n\n    y = x\n\n    return y\n",
            [(3, "missing blank line before with"), (5, "missing blank line after with")],
        ),
        (
            "async def f(ctx: object) -> int:\n    x = 1\n    async with ctx:\n        x = 2\n    y = x\n\n    return y\n",
            "async def f(ctx: object) -> int:\n    x = 1\n\n    async with ctx:\n        x = 2\n\n    y = x\n\n    return y\n",
            [(3, "missing blank line before async with"), (5, "missing blank line after async with")],
        ),
        (
            "def f() -> int:\n    a = 1\n    b = (\n        a + 2\n    )\n    c = b\n\n    return c\n",
            "def f() -> int:\n    a = 1\n\n    b = (\n        a + 2\n    )\n\n    c = b\n\n    return c\n",
            [(3, "missing blank line before multi-line statement"), (6, "missing blank line after multi-line statement")],
        ),
        (
            "def f(x: int) -> int:\n    a = 1\n    match x:\n        case 1:\n            y = 1\n            return y\n    b = a\n\n    return b\n",
            "def f(x: int) -> int:\n    a = 1\n\n    match x:\n        case 1:\n            y = 1\n\n            return y\n\n    b = a\n\n    return b\n",
            [
                (3, "missing blank line before multi-line statement"),
                (6, "missing blank line before return"),
                (7, "missing blank line after multi-line statement"),
            ],
        ),
        (
            "def f(dec: object) -> object:\n    x = 1\n    @dec\n    def inner() -> int:\n        return x\n    y = inner\n\n    return y\n",
            "def f(dec: object) -> object:\n    x = 1\n\n    @dec\n    def inner() -> int:\n        return x\n\n    y = inner\n\n    return y\n",
            [(3, "missing blank line before multi-line statement"), (6, "missing blank line after multi-line statement")],
        ),
        (
            "def f(x: int) -> int:\n    if x == 1:\n        a = 1\n        return a\n    elif x == 2:\n        b = 2\n        return b\n    else:\n        c = 3\n        return c\n",
            "def f(x: int) -> int:\n    if x == 1:\n        a = 1\n\n        return a\n    elif x == 2:\n        b = 2\n\n        return b\n    else:\n        c = 3\n\n        return c\n",
            [
                (4, "missing blank line before return"),
                (7, "missing blank line before return"),
                (10, "missing blank line before return"),
            ],
        ),
        (
            "def f(xs: list[int]) -> int:\n    for x in xs:\n        y = x\n    else:\n        z = 0\n        return z\n\n    return 1\n",
            "def f(xs: list[int]) -> int:\n    for x in xs:\n        y = x\n    else:\n        z = 0\n\n        return z\n\n    return 1\n",
            [(6, "missing blank line before return")],
        ),
        (
            "class Box:\n    def get(self) -> int:\n        x = 1\n        return x\n",
            "class Box:\n    def get(self) -> int:\n        x = 1\n\n        return x\n",
            [(4, "missing blank line before return")],
        ),
        (
            "def f(ctx: object) -> int:\n    with ctx:\n        x = 1\n        return x\n",
            "def f(ctx: object) -> int:\n    with ctx:\n        x = 1\n\n        return x\n",
            [(4, "missing blank line before return")],
        ),
        (
            "def f() -> object:\n    import os\n    return os\n",
            "def f() -> object:\n    import os\n\n    return os\n",
            [(3, "missing blank line before return")],
        ),
        (
            "def f() -> object:\n    x = 1\n    from collections.abc import (\n        Callable,\n    )\n\n    return (x, Callable)\n",
            "def f() -> object:\n    x = 1\n\n    from collections.abc import (\n        Callable,\n    )\n\n    return (x, Callable)\n",
            [(3, "missing blank line before multi-line statement")],
        ),
    ],
    ids=[
        "return",
        "if-then-return",
        "if",
        "for",
        "async-for",
        "while",
        "with",
        "async-with",
        "multiline-assign",
        "match-case",
        "decorated-nested-def",
        "if-elif-else-bodies",
        "for-else-body",
        "class-method-body",
        "with-body",
        "import-then-return",
        "stmt-then-multiline-import",
    ],
)
def test_spacing_rules_report_and_fix(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    expected: str,
    messages: list[tuple[int, str]],
) -> None:
    """Check mode reports exact MXL025 lines without mutating, write mode fixes them, and reruns are clean."""
    target = tmp_path / "mod.py"
    target.write_text(source, encoding="utf-8")

    check_rc = main(["--check", "--", str(target)])
    check_out = capsys.readouterr().out

    assert check_rc == 1
    assert target.read_text(encoding="utf-8") == source
    assert check_out == "".join(f"{target}:{line}:1: MXL025 {reason}\n" for line, reason in messages)

    write_rc = main(["--", str(target)])
    settled = target.read_bytes()

    assert write_rc == 0
    assert target.read_text(encoding="utf-8") == expected
    assert main(["--", str(target)]) == 0
    assert target.read_bytes() == settled
    assert main(["--check", "--", str(target)]) == 0


@pytest.mark.parametrize(
    "source",
    [
        '"""Doc."""\n\nA = (\n    1\n    + 2\n)\nB = 3\nif A:\n    B = 4\nC = B\n',
        'class Box:\n    """Doc."""\n\n    value = (\n        1\n        + 2\n    )\n    other = 3\n    def get(self) -> int:\n        """Return value."""\n        return self.value\n',
        'def f() -> int:\n    """Doc."""\n    return 1\n',
        'def f() -> int:\n    """\n    Multi-line doc.\n    """\n    if True:\n        return 1\n\n    return 0\n',
        'def f() -> None:\n    """Only a docstring."""\n',
        "def f(a: bool, b: bool) -> int:\n    if a:\n        return 1\n    if b:\n        return 2\n\n    return 3\n",
        "def f(a: bool, b: bool) -> int:\n    if a: return 1\n    if b: return 2\n\n    return 3\n",
        "def f() -> int:\n    x = 1\n    try:\n        x = 2\n    except ValueError:\n        x = 3\n    else:\n        x = 4\n    finally:\n        x = 5\n    y = x\n\n    return y\n",
        "def f() -> int:\n    x = 1\n    try:\n        x = 2\n    except* ValueError:\n        x = 3\n    y = x\n\n    return y\n",
        "def f() -> int:\n    import os\n    from collections.abc import (\n        Callable,\n        Iterator,\n    )\n\n    return len((os, Callable, Iterator))\n",
        'def f() -> str:\n    x = """\nline 1\n# not a comment\nline 2\n"""\n\n    return x\n',
        "def f() -> int:\n    x = 1\n\n    y = 2\n\n    return x + y\n",
        "def f() -> int:\n    x = 1; return x\n",
        "def f() -> int:\n    x = (\n        1\n    ); return x\n",
    ],
    ids=[
        "module-top-level",
        "class-body",
        "docstring-then-return",
        "multiline-docstring-then-if",
        "docstring-only",
        "guard-ladder-two-line",
        "guard-ladder-one-line",
        "try-except-else-finally-dense",
        "trystar-dense",
        "adjacent-function-imports",
        "multiline-string-untouched",
        "user-blank-lines-preserved",
        "same-line-semicolon",
        "multiline-same-line-semicolon",
    ],
)
def test_exemptions_and_clean_code_produce_no_violations(tmp_path: Path, source: str) -> None:
    """Exempt constructs and already-spaced suites pass check mode and leave mtime unchanged in write mode."""
    target = tmp_path / "mod.py"
    target.write_text(source, encoding="utf-8")
    os.utime(target, ns=(10**9, 10**9))

    assert main(["--check", "--", str(target)]) == 0
    assert main(["--", str(target)]) == 0
    assert (target.read_text(encoding="utf-8"), target.stat().st_mtime_ns) == (source, 10**9)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "def f(a: bool, b: bool) -> int:\n    x = 1\n    if a:\n        return 1\n    if b:\n        return 2\n    y = x\n    return y\n",
            "def f(a: bool, b: bool) -> int:\n    x = 1\n\n    if a:\n        return 1\n    if b:\n        return 2\n\n    y = x\n\n    return y\n",
        ),
        (
            "def f(a: bool, b: bool) -> int:\n    if a:\n        return 1\n    if (\n        b):\n        return 2\n\n    return 3\n",
            "def f(a: bool, b: bool) -> int:\n    if a:\n        return 1\n\n    if (\n        b):\n        return 2\n\n    return 3\n",
        ),
        (
            "def f(a: bool, b: bool) -> int:\n    if a:\n        return 1\n    else:\n        x = 0\n    if b:\n        return 2\n\n    return 3\n",
            "def f(a: bool, b: bool) -> int:\n    if a:\n        return 1\n    else:\n        x = 0\n\n    if b:\n        return 2\n\n    return 3\n",
        ),
        (
            "def f(a: bool, b: bool) -> int:\n    if a:\n        x = 1\n        return x\n    if b:\n        return 2\n\n    return 3\n",
            "def f(a: bool, b: bool) -> int:\n    if a:\n        x = 1\n\n        return x\n\n    if b:\n        return 2\n\n    return 3\n",
        ),
        (
            "def f(a: bool, b: bool) -> int:\n    if a:\n        raise ValueError('bad.')\n    if b:\n        return 2\n\n    return 3\n",
            "def f(a: bool, b: bool) -> int:\n    if a:\n        raise ValueError('bad.')\n\n    if b:\n        return 2\n\n    return 3\n",
        ),
        (
            "def f() -> int:\n    try:\n        a = 1\n        return a\n    except ValueError:\n        b = 2\n        return b\n    else:\n        c = 3\n        return c\n    finally:\n        d = 4\n        if d:\n            d = 5\n    return 0\n",
            "def f() -> int:\n    try:\n        a = 1\n\n        return a\n    except ValueError:\n        b = 2\n\n        return b\n    else:\n        c = 3\n\n        return c\n    finally:\n        d = 4\n\n        if d:\n            d = 5\n\n    return 0\n",
        ),
    ],
    ids=[
        "guard-ladder-boundaries",
        "multiline-guard-not-exempt",
        "if-with-else-not-guard",
        "two-stmt-if-not-guard",
        "if-raise-not-guard",
        "try-inner-suites-and-trailing-return",
    ],
)
def test_guard_clause_and_try_boundaries(tmp_path: Path, source: str, expected: str) -> None:
    """Boundaries of guard-clause ladders and try/except inner suites follow spacing rules precisely."""
    target = tmp_path / "mod.py"
    target.write_text(source, encoding="utf-8")

    assert main(["--", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == expected
    assert main(["--check", "--", str(target)]) == 0


@pytest.mark.parametrize(
    ("source", "expected", "expected_lines"),
    [
        (
            "def f() -> int:\n    x = 1\n    # return answer\n    return x\n",
            "def f() -> int:\n    x = 1\n\n    # return answer\n    return x\n",
            [3],
        ),
        (
            "def f() -> int:\n    x = 1\n    # line one\n    # line two\n    return x\n",
            "def f() -> int:\n    x = 1\n\n    # line one\n    # line two\n    return x\n",
            [3],
        ),
        (
            "def f(a: bool) -> int:\n    if a:\n        x = 1\n        # inside if\n    # comment on y\n    y = 2\n\n    return y\n",
            "def f(a: bool) -> int:\n    if a:\n        x = 1\n        # inside if\n\n    # comment on y\n    y = 2\n\n    return y\n",
            [5],
        ),
        (
            "def f(a: bool) -> int:\n    if a:\n        x = 1\n\n        # inside if after blank\n    y = 2\n\n    return y\n",
            "def f(a: bool) -> int:\n    if a:\n        x = 1\n\n        # inside if after blank\n\n    y = 2\n\n    return y\n",
            [6],
        ),
        (
            'def f() -> str:\n    s = """a\nb"""  # inline\n    return s\n',
            'def f() -> str:\n    s = """a\nb"""  # inline\n\n    return s\n',
            [4],
        ),
    ],
    ids=[
        "single-leading-comment",
        "multi-line-leading-comment",
        "indented-comment-inside-if-plus-outer-comment",
        "indented-comment-after-blank-inside-if",
        "inline-comment-on-multiline-string",
    ],
)
def test_leading_comment_attachment(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    expected: str,
    expected_lines: list[int],
) -> None:
    """Leading comments stay attached to their statement while indented block comments remain inside the prior block."""
    target = tmp_path / "mod.py"
    target.write_text(source, encoding="utf-8")

    assert main(["--check", "--", str(target)]) == 1
    reported = [int(line.split(":")[1]) for line in capsys.readouterr().out.splitlines()]

    assert reported == expected_lines
    assert main(["--", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == expected
    assert main(["--check", "--", str(target)]) == 0


def test_leading_comment_already_preceded_by_blank_line_is_clean(tmp_path: Path) -> None:
    """A leading comment block that already has a blank line above it triggers no violation."""
    target = tmp_path / "mod.py"
    target.write_text("def f() -> int:\n    x = 1\n\n    # return answer\n    return x\n", encoding="utf-8")

    assert main(["--check", "--", str(target)]) == 0


def test_inline_comment_on_multiline_token_end_is_not_pure_comment() -> None:
    """A comment on the closing line of a multi-line string token is excluded from pure-comment lines."""
    assert _tokenize_comments('s = """a\nb"""  # inline\n') == {}


def test_unicode_line_separators_do_not_desync_line_numbers(tmp_path: Path) -> None:
    """U+2028 and U+2029 inside string literals do not shift AST line numbers during checking or rewriting."""
    source = 'def f() -> str:\n    s = "a\u2028b\u2029c"\n    # comment\n    return s\n'
    expected = 'def f() -> str:\n    s = "a\u2028b\u2029c"\n\n    # comment\n    return s\n'
    target = tmp_path / "mod.py"
    target.write_text(source, encoding="utf-8")

    assert main(["--check", "--", str(target)]) == 1
    assert main(["--", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == expected
    assert main(["--check", "--", str(target)]) == 0


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            b"# coding: utf8\ndef f() -> int:\n    x = 1\n    return x\n",
            b"# coding: utf8\ndef f() -> int:\n    x = 1\n\n    return x\n",
        ),
        (
            codecs.BOM_UTF8 + b"def f() -> int:\n    x = 1\n    return x\n",
            codecs.BOM_UTF8 + b"def f() -> int:\n    x = 1\n\n    return x\n",
        ),
        (
            b"def f() -> int:\r\n    x = 1\r\n    return x\r\n",
            b"def f() -> int:\r\n    x = 1\r\n\r\n    return x\r\n",
        ),
        (
            b'def f() -> str:\n    s = "# fmt: off"\n    return s\n',
            b'def f() -> str:\n    s = "# fmt: off"\n\n    return s\n',
        ),
    ],
    ids=["utf8-alias", "utf8-bom", "crlf", "directive-in-string"],
)
def test_eligible_encodings_and_line_endings_are_preserved(tmp_path: Path, raw: bytes, expected: bytes) -> None:
    """UTF-8 aliases, BOMs, CRLF endings and directive-like strings are rewritten cleanly."""
    target = tmp_path / "mod.py"
    target.write_bytes(raw)

    assert main(["--check", "--", str(target)]) == 1
    assert main(["--", str(target)]) == 0
    assert target.read_bytes() == expected
    assert main(["--check", "--", str(target)]) == 0


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff\n",
        b"def f() -> int:\r    x = 1\r    return x\r",
        b"# coding: latin-1\ndef f() -> int:\n    x = 1\n    return x\n",
        b"def f() -> int:\n    # fmt: off\n    x = 1\n    return x\n    # fmt: on\n",
        b"def f() -> int:\n    x = 1  # fmt: skip\n    return x\n",
        b"def f() -> int:\n    # yapf: disable\n    x = 1\n    return x\n",
        b"def f(:\n    x = 1\n    return x\n",
    ],
    ids=["invalid-utf8", "bare-cr", "latin-1", "fmt-off", "fmt-skip", "yapf-disable", "syntax-error"],
)
def test_ineligible_files_are_skipped_in_both_modes(tmp_path: Path, raw: bytes) -> None:
    """Files opted out or invalid are skipped in both check and write modes without mutation."""
    target = tmp_path / "mod.py"
    target.write_bytes(raw)

    assert main(["--check", "--", str(target)]) == 0
    assert main(["--", str(target)]) == 0
    assert target.read_bytes() == raw


def test_missing_file_is_skipped(tmp_path: Path) -> None:
    """A nonexistent path passed to spacing is skipped without crashing."""
    assert main(["--check", "--", str(tmp_path / "missing.py")]) == 0


@pytest.mark.parametrize(
    ("raw", "fixed", "accepted"),
    [
        (b"a\nb\n", b"a\n\nb\n", True),
        (b"a\r\nb\r\n", b"a\r\n\r\nb\r\n", True),
        (b"a\n\nb\n", b"a\n\n\nb\n", True),
        (b"a\nb", b"a\nb\n", True),
        (b"a\nb\n", b"a\nb\n", False),
        (b"a\n\nb\n", b"a\nb\n", False),
        (b"a\nb\n", b"a\n \nb\n", False),
        (b"a\nb\n", b"a\nc\n", False),
        (b"a\nb\n", b"a\n\n", False),
    ],
    ids=[
        "lf-insert",
        "crlf-insert",
        "beside-blank",
        "trailing-blank",
        "unchanged",
        "deleted-blank",
        "space-line",
        "modified-line",
        "truncated",
    ],
)
def test_inserts_only_blank_lines(raw: bytes, fixed: bytes, accepted: bool) -> None:
    """A rewrite is accepted only when every original line stays in order and every added line is empty."""
    assert _inserts_only_blank_lines(raw, fixed) is accepted


@pytest.mark.parametrize(
    "corrupted",
    [
        b'def f() -> str:\n    s = """a\nb"""\n    x = 1\n    return s\n',
        b'def f() -> str:\n    s = """a\n\nb"""\n    return s\n',
        b'def f() -> str:\n    s = """a\nb"""\n\n    return (\n',
    ],
    ids=["non-blank-added", "blank-inside-string-changes-ast", "syntax-error-in-fixed"],
)
def test_unsafe_rewrite_is_rejected_without_modifying_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    corrupted: bytes,
) -> None:
    """When the candidate rewrite fails the blank-line-only or AST equality check, the file is left untouched and exit is 1."""
    original = b'def f() -> str:\n    s = """a\nb"""\n    return s\n'
    target = tmp_path / "mod.py"
    target.write_bytes(original)

    with patch("max_lint.spacing._insert_blank_lines", return_value=corrupted):
        rc = main(["--", str(target)])

    assert rc == 1
    assert target.read_bytes() == original
    assert f"{target}:4:1: MXL025 missing blank line before return\n" == capsys.readouterr().out


def test_read_only_file_reports_violation_while_other_file_is_fixed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A read-only violating file stays untouched and exits 1 while writable siblings are still fixed."""
    source = "def f() -> int:\n    x = 1\n    return x\n"
    expected = "def f() -> int:\n    x = 1\n\n    return x\n"
    stuck = tmp_path / "stuck.py"
    writable = tmp_path / "writable.py"
    stuck.write_text(source, encoding="utf-8")
    writable.write_text(source, encoding="utf-8")
    stuck.chmod(0o444)

    try:
        rc = main(["--", str(stuck), str(writable)])
    finally:
        stuck.chmod(0o644)

    assert rc == 1
    assert stuck.read_text(encoding="utf-8") == source
    assert writable.read_text(encoding="utf-8") == expected
    assert f"{stuck}:3:1: MXL025 missing blank line before return\n" == capsys.readouterr().out


def test_deeply_nested_blocks_traverse_iteratively() -> None:
    """Deeply nested statement blocks are analyzed iteratively without recursion errors."""
    depth = 60
    lines = ["def deep(flag: bool) -> int:"]

    for level in range(1, depth + 1):
        lines.append(f"{'    ' * level}if flag:")

    indent = "    " * (depth + 1)
    lines.append(f"{indent}x = 1")
    lines.append(f"{indent}return x")
    source = "\n".join(lines) + "\n"

    assert find_violations(source, {}) == [(depth + 3, "missing blank line before return")]


def test_cli_handles_dash_prefixed_filename_and_warnings(tmp_path: Path) -> None:
    """Subprocess CLI handles ``--`` before leading-dash paths and silences SyntaxWarning under PYTHONWARNINGS=error."""
    target = tmp_path / "-dash.py"
    target.write_bytes(b'def f() -> str:\n    x = "\\d"\n    return x\n')
    env = {key: value for key, value in os.environ.items() if key != "PYTHONWARNINGS"} | {"PYTHONWARNINGS": "error"}

    check = subprocess.run(
        [sys.executable, "-m", "max_lint.spacing", "--check", "--", "-dash.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert (check.returncode, check.stderr) == (1, "")
    assert check.stdout == "-dash.py:3:1: MXL025 missing blank line before return\n"

    write = subprocess.run(
        [sys.executable, "-m", "max_lint.spacing", "--", "-dash.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert (write.returncode, write.stdout, write.stderr) == (0, "", "")
    assert target.read_bytes() == b'def f() -> str:\n    x = "\\d"\n\n    return x\n'


@pytest.mark.skipif(sys.platform == "win32", reason="file-size limits need the POSIX resource module")
def test_spacing_stops_with_error_when_write_fails(tmp_path: Path) -> None:
    """A write cut short by a file-size limit exits non-zero with the error on stderr."""
    target = tmp_path / "mod.py"
    target.write_bytes(b"def f() -> int:\n    x = 1\n    return x\n")

    result = subprocess.run(
        [sys.executable, "-m", "max_lint.spacing", "--", str(target)],
        capture_output=True,
        text=True,
        check=False,
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (8, 8)),
    )

    assert result.returncode != 0
    assert "OSError: [Errno 27] File too large" in result.stderr


def test_max_lint_integration_checks_fixes_and_agrees_with_black_and_isort(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """``max-lint lint --check`` reports MXL025 without writing; ``max-lint lint`` fixes it cleanly and passes ``--check``."""
    source = (
        '"""Fixture module."""\n\n\n'
        "def compute(flag: bool) -> int:\n"
        '    """\n'
        "    Compute a value.\n\n"
        "    :param flag: choose branch.\n"
        "    :return: computed integer.\n"
        '    """\n'
        "    import os\n"
        "    from collections.abc import (\n"
        "        Callable,\n"
        "        Iterator,\n"
        "    )\n\n"
        "    total = len((os, Callable, Iterator))\n"
        "    if flag:\n"
        "        total += 1\n"
        "    # Final answer.\n"
        "    return total\n"
    )

    write_files(tmp_path, {"pyproject.toml": PLAIN_PYPROJECT, "src/mod.py": source})

    check_rc, check_out = lint(tmp_path, monkeypatch, capfd, "--check")

    assert check_rc == 1
    assert (tmp_path / "src/mod.py").read_text(encoding="utf-8") == source

    assert flake8_codes(check_out) == [
        "src/mod.py:18:1: MXL025",
        "src/mod.py:20:1: MXL025",
    ]

    write_rc, _ = lint(tmp_path, monkeypatch, capfd)
    settled = (tmp_path / "src/mod.py").read_bytes()

    assert write_rc == 0

    recheck_rc, _ = lint(tmp_path, monkeypatch, capfd, "--check")
    rewrite_rc, _ = lint(tmp_path, monkeypatch, capfd)

    assert (recheck_rc, rewrite_rc) == (0, 0)
    assert (tmp_path / "src/mod.py").read_bytes() == settled
