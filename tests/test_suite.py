"""Tests for cross-file suite and lockfile checks (``MXL026``–``MXL029``)."""

import ast
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from max_lint.suite import find_violations, main
from tests.helpers import lint, write_files


def _run_suite_in(root: Path, files: dict[str, str], targets: list[str]) -> tuple[int, str]:
    """
    Write ``files`` under ``root`` and run ``max_lint.suite`` over ``targets`` from ``root``.

    :param root: temporary project directory.
    :param files: relative file contents to write.
    :param targets: test file paths relative to ``root``.
    :return: ``(exit_code, stdout)`` from the suite run.
    """
    write_files(root, files)
    previous = Path.cwd()
    os.chdir(root)

    try:
        violations = find_violations(targets, Path("pyproject.toml"))
    finally:
        os.chdir(previous)

    output = "".join(f"{item.path}:{item.line}:1: {item.code} {item.message}\n" for item in violations)

    return (1 if violations else 0), output


def test_mxl026_duplicate_test_names_across_and_within_files(tmp_path: Path) -> None:
    """Duplicate top-level sync/async ``test_*`` names fail across and within files while helpers and nested defs pass."""
    files = {
        "tests/test_b.py": (
            "async def test_shared() -> None:\n    assert True\n\n\n"
            "def _test_helper() -> None:\n    pass\n\n\n"
            "def test_unique() -> None:\n    def test_inner() -> None:\n        pass\n    assert test_inner\n"
        ),
        "tests/test_a.py": (
            "def test_shared() -> None:\n    assert True\n\n\n"
            "def test_shared() -> None:\n    assert False\n\n\n"
            "def _test_helper() -> None:\n    pass\n\n\n"
            "def outer() -> None:\n    def test_inner() -> None:\n        pass\n"
        ),
    }

    code, output = _run_suite_in(tmp_path, files, ["tests/test_b.py", "tests/test_a.py", "tests/test_a.py"])

    assert code == 1

    assert output == (
        "tests/test_a.py:5:1: MXL026 duplicate test name 'test_shared' (first defined at tests/test_a.py:1).\n"
        "tests/test_b.py:1:1: MXL026 duplicate test name 'test_shared' (first defined at tests/test_a.py:1).\n"
    )


def test_mxl027_duplicate_helpers_match_with_renamed_params_locals_and_literals(tmp_path: Path) -> None:
    """Qualifying 5-statement or 10-line helpers match across files despite renamed identifiers, annotations, and literals."""
    helper_a = (
        "def _build_alpha(root: Path, text: str, *extra: str, flag: bool = True, **opts: int) -> str:\n"
        '    """First docstring."""\n'
        '    target = root / "first.txt"\n'
        "    target.write_text(text)\n"
        "    count = len(extra) + (1 if flag else 2)\n"
        "    total = count + sum(opts.values())\n"
        '    return f"{target}:{total}"\n\n\n'
        "def _multiline_a(x: int) -> dict[str, int]:\n"
        "    data = {\n"
        '        "a": x + 1,\n'
        '        "b": x + 2,\n'
        '        "c": x + 3,\n'
        '        "d": x + 4,\n'
        '        "e": x + 5,\n'
        '        "f": x + 6,\n'
        '        "g": x + 7,\n'
        '        "h": x + 8,\n'
        "    }\n"
        "    return data\n"
    )

    helper_b = (
        "def _make_beta(base, body, *rest, enabled=False, **kw):\n"
        '    """Different docstring."""\n'
        '    dest = base / "second.txt"\n'
        "    dest.write_text(body)\n"
        "    n = len(rest) + (9 if enabled else 8)\n"
        "    res = n + sum(kw.values())\n"
        '    return f"{dest}:{res}"\n\n\n'
        "def _multiline_b(val):\n"
        "    mapping = {\n"
        '        "k1": val + 10,\n'
        '        "k2": val + 20,\n'
        '        "k3": val + 30,\n'
        '        "k4": val + 40,\n'
        '        "k5": val + 50,\n'
        '        "k6": val + 60,\n'
        '        "k7": val + 70,\n'
        '        "k8": val + 80,\n'
        "    }\n"
        "    return mapping\n"
    )

    code, output = _run_suite_in(
        tmp_path,
        {"tests/test_a.py": helper_a, "tests/test_b.py": helper_b},
        ["tests/test_a.py", "tests/test_b.py"],
    )

    assert code == 1

    assert output == (
        "tests/test_b.py:1:1: MXL027 duplicate test helper '_make_beta' matches '_build_alpha' in tests/test_a.py:1.\n"
        "tests/test_b.py:10:1: MXL027 duplicate test helper '_multiline_b' matches '_multiline_a' in tests/test_a.py:10.\n"
    )


def test_mxl027_matches_complex_local_bindings_and_ignores_globals(tmp_path: Path) -> None:
    """Local bindings in ``try``/``match``/``del``/nested defs normalize while ``global`` names stay distinct."""
    body_a = (
        "SHARED = 1\n\n\n"
        "def _complex_a(val: object) -> int:\n"
        "    global SHARED\n"
        "    def _inner(item: int) -> int:\n"
        "        return item + 1\n"
        "    try:\n"
        "        match val:\n"
        "            case [first, *tail]:\n"
        "                out = _inner(len(tail)) + first\n"
        '            case {"k": item, **extra}:\n'
        "                out = len(extra) + item\n"
        "            case _:\n"
        "                out = SHARED\n"
        "    except ValueError as err:\n"
        "        del err\n"
        "        out = 0\n"
        "    return out\n"
    )

    body_b = (
        body_a.replace("_complex_a", "_complex_b")
        .replace("_inner", "_nested")
        .replace("val", "arg")
        .replace("item", "elem")
        .replace("first", "head")
        .replace("tail", "rest")
        .replace("extra", "more")
        .replace("out", "result")
        .replace("err", "exc")
    )

    body_other_global = body_b.replace("SHARED", "OTHER_GLOBAL")

    code_match, out_match = _run_suite_in(
        tmp_path / "match",
        {"tests/test_a.py": body_a, "tests/test_b.py": body_b},
        ["tests/test_a.py", "tests/test_b.py"],
    )

    code_diff, _ = _run_suite_in(
        tmp_path / "diff",
        {"tests/test_a.py": body_a, "tests/test_b.py": body_other_global},
        ["tests/test_a.py", "tests/test_b.py"],
    )

    assert code_match == 1
    assert "duplicate test helper '_complex_b' matches '_complex_a' in tests/test_a.py:4." in out_match
    assert code_diff == 0


def test_mxl027_normalizes_nonlocal_closure_bindings(tmp_path: Path) -> None:
    """Closure helpers across files using ``nonlocal`` for local-bound or parameter-bound names trigger ``MXL027``."""
    helpers_a = (
        "def _local_a(step: int) -> int:\n"
        "    total = 0\n"
        "    def _inc() -> int:\n"
        "        nonlocal total\n"
        "        total += step\n"
        "        return total\n"
        "    _inc()\n"
        "    return total\n\n\n"
        "def _param_a(total: int) -> int:\n"
        "    def _inc() -> int:\n"
        "        nonlocal total\n"
        "        total += 1\n"
        "        return total\n"
        "    _inc()\n"
        "    return total\n"
    )

    helpers_b = (
        helpers_a.replace("_local_a", "_local_b")
        .replace("_param_a", "_param_b")
        .replace("_inc", "_add")
        .replace("step", "delta")
        .replace("total", "acc")
    )

    code, output = _run_suite_in(
        tmp_path,
        {"tests/test_a.py": helpers_a, "tests/test_b.py": helpers_b},
        ["tests/test_a.py", "tests/test_b.py"],
    )

    assert code == 1

    assert output == (
        "tests/test_b.py:1:1: MXL027 duplicate test helper '_local_b' matches '_local_a' in tests/test_a.py:1.\n"
        "tests/test_b.py:11:1: MXL027 duplicate test helper '_param_b' matches '_param_a' in tests/test_a.py:11.\n"
    )


@pytest.mark.parametrize(
    ("file_a", "file_b"),
    [
        (
            "def _four(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    return c\n",
            "def _four_b(y: int) -> int:\n    p = y + 1\n    q = p + 2\n    r = q + 3\n    return r\n",
        ),
        (
            "def _nine(x: int) -> list[int]:\n    return [\n        x,\n        1,\n        2,\n        3,\n        4,\n        5,\n        6,\n    ]\n",
            "def _nine_b(y: int) -> list[int]:\n    return [\n        y,\n        1,\n        2,\n        3,\n        4,\n        5,\n        6,\n    ]\n",
        ),
        (
            'def _stub(a: int,\n          b: int) -> None:\n    """\n' + "    Doc.\n" * 10 + '    """\n    pass\n',
            'def _stub_b(c: int,\n            d: int) -> None:\n    """\n' + "    Doc.\n" * 10 + '    """\n    pass\n',
        ),
        (
            'def _doc_only() -> None:\n    """Only doc."""\n',
            'def _doc_only_b() -> None:\n    """Only doc."""\n',
        ),
        (
            "def __helper__(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c + 4\n    return d\n",
            "def __helper__(y: int) -> int:\n    p = y + 1\n    q = p + 2\n    r = q + 3\n    s = r + 4\n    return s\n",
        ),
        (
            "def _h1(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c + 4\n    return d\n",
            "def _h2(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c * 4\n    return d\n",
        ),
        (
            "def _h1(x: int) -> int:\n    a = foo(x)\n    b = foo(a)\n    c = foo(b)\n    d = foo(c)\n    return d\n",
            "def _h2(x: int) -> int:\n    a = bar(x)\n    b = bar(a)\n    c = bar(b)\n    d = bar(c)\n    return d\n",
        ),
        (
            "def _h1(x: int, y: int) -> int:\n    a = x - y\n    b = a + 1\n    c = b + 2\n    d = c + 3\n    return d\n",
            "def _h2(p: int, q: int) -> int:\n    a = q - p\n    b = a + 1\n    c = b + 2\n    d = c + 3\n    return d\n",
        ),
        (
            "def _h1(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c + 4\n    return d\n",
            "async def _h2(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c + 4\n    return d\n",
        ),
        (
            "def _first(x: int) -> int:\n    a = x + 1\n    b = a + 2\n    c = b + 3\n    d = c + 4\n    return d\n\n\n"
            "def _second(y: int) -> int:\n    p = y + 1\n    q = p + 2\n    r = q + 3\n    s = r + 4\n    return s\n",
            "VALUE = 1\n",
        ),
    ],
    ids=[
        "4-stmt-below-5",
        "9-lines-below-10",
        "stub-with-long-doc",
        "docstring-only",
        "dunder-ignored",
        "operator-differs",
        "external-call-differs",
        "param-order-swapped",
        "sync-vs-async",
        "same-file-only",
    ],
)
def test_mxl027_boundaries_and_non_matching_helpers_pass(tmp_path: Path, file_a: str, file_b: str) -> None:
    """Helpers under 5 statements and 10 lines, dunders, distinct logic, and same-file copies pass."""
    code, output = _run_suite_in(
        tmp_path,
        {"tests/test_a.py": file_a, "tests/test_b.py": file_b},
        ["tests/test_a.py", "tests/test_b.py"],
    )

    assert (code, output) == (0, "")


def test_mxl028_clone_clusters_report_third_plus_and_ignore_parametrized(tmp_path: Path) -> None:
    """Three or more unparametrized tests with identical constant-normalized bodies fail at the 3rd+ test."""
    source = (
        "import pytest\n"
        "from pytest import mark\n"
        "from pytest.mark import parametrize\n\n\n"
        "def test_one() -> None:\n    assert check(1) == 'a'\n\n\n"
        'def test_two() -> None:\n    """Second."""\n    assert check(None) == "b"\n\n\n'
        "async def test_three() -> None:\n    assert check('x') == 'c'\n\n\n"
        "def test_four() -> None:\n    assert check(True) == 'd'\n\n\n"
        "@pytest.mark.parametrize('v', [1, 2])\n"
        "def test_p1(v: int) -> None:\n    assert other(v) == 1\n\n\n"
        "@mark.parametrize('v', [3, 4])\n"
        "def test_p2(v: int) -> None:\n    assert other(v) == 2\n\n\n"
        "@parametrize('v', [5, 6])\n"
        "def test_p3(v: int) -> None:\n    assert other(v) == 3\n\n\n"
        'def test_doc_a() -> None:\n    """A."""\n\n\n'
        'def test_doc_b() -> None:\n    """B."""\n\n\n'
        'def test_doc_c() -> None:\n    """C."""\n\n\n'
        "def test_pair_a() -> None:\n    assert pair(1)\n\n\n"
        "def test_pair_b() -> None:\n    assert pair(2)\n"
    )

    code, output = _run_suite_in(tmp_path, {"tests/test_clones.py": source}, ["tests/test_clones.py"])

    assert code == 1

    assert output == (
        "tests/test_clones.py:15:1: MXL028 4 tests share identical structure with 'test_one'; combine with pytest.mark.parametrize.\n"
        "tests/test_clones.py:19:1: MXL028 4 tests share identical structure with 'test_one'; combine with pytest.mark.parametrize.\n"
    )


def test_mxl028_loop_with_assert_detection_and_boundaries(tmp_path: Path) -> None:
    """Literal 2+ item loops containing ``assert`` fail inside tests while 1-item, non-literal, no-assert, and nested defs pass."""
    source = (
        "async def test_bad() -> None:\n"
        "    for item in [1, 2]:\n"
        "        assert item > 0\n"
        "    async for pair in {('a', 1), ('b', 2)}:\n"
        "        if pair:\n"
        "            assert pair[1]\n"
        "    for case in (1, 2):\n"
        "        def _nested() -> None:\n"
        "            assert False\n"
        "        _nested()\n"
        "    for single in [1]:\n"
        "        assert single\n"
        "    for item in cases:\n"
        "        assert item\n"
        "    for item in [1, 2]:\n"
        "        total += item\n\n\n"
        "def helper() -> None:\n"
        "    for item in (1, 2):\n"
        "        assert item\n"
    )

    code, output = _run_suite_in(tmp_path, {"tests/test_loops.py": source}, ["tests/test_loops.py"])

    assert code == 1

    assert output == (
        "tests/test_loops.py:2:1: MXL028 loop over literal cases with assert in 'test_bad'; use pytest.mark.parametrize.\n"
        "tests/test_loops.py:4:1: MXL028 loop over literal cases with assert in 'test_bad'; use pytest.mark.parametrize.\n"
    )


def test_mxl028_nested_loops_and_large_literals_avoid_expression_descent(tmp_path: Path) -> None:
    """Single-pass suite walk propagates nested asserts without walking expression subtrees."""
    big_list = ", ".join(str(i) for i in range(1000))

    source = (
        "def test_nested(ctx: object, flag: bool) -> None:\n"
        f"    for outer in [{big_list}]:\n"
        "        for clean in (1, 2):\n"
        "            val = clean\n"
        "        with ctx:\n"
        "            try:\n"
        "                match flag:\n"
        "                    case True:\n"
        "                        for inner in (3, 4):\n"
        "                            assert inner > 0\n"
        "            except ValueError:\n"
        "                pass\n"
        "    for orelse_only in (1, 2):\n"
        "        x = orelse_only\n"
        "    else:\n"
        "        assert flag\n"
        "    while False:\n"
        "        break\n"
    )

    with patch.object(ast, "iter_child_nodes", wraps=ast.iter_child_nodes) as iter_spy:
        code, output = _run_suite_in(tmp_path, {"tests/test_nested.py": source}, ["tests/test_nested.py"])

    assert code == 1
    assert iter_spy.call_count == 0

    assert output == (
        "tests/test_nested.py:2:1: MXL028 loop over literal cases with assert in 'test_nested'; use pytest.mark.parametrize.\n"
        "tests/test_nested.py:9:1: MXL028 loop over literal cases with assert in 'test_nested'; use pytest.mark.parametrize.\n"
    )


@pytest.mark.parametrize(
    ("files", "expected_code", "expected_fragment"),
    [
        (
            {
                "pyproject.toml": '[project]\nname = "my_pkg"\nversion = "0.2.0"\n',
                "uv.lock": 'version = 1\n\n[[package]]\nname = "My.Pkg"\nversion = "0.1.0"\n',
            },
            1,
            "uv.lock:1:1: MXL029 uv.lock version '0.1.0' does not match pyproject.toml version '0.2.0'; run 'uv lock'.\n",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = "my_pkg"\nversion = "0.2.0"\n',
                "uv.lock": 'version = 1\n\n[[package]]\nname = "My.Pkg"\nversion = "\\u001b[31m0.1.0\\n::error::bad"\n',
            },
            1,
            "uv.lock:1:1: MXL029 uv.lock version '\\x1b[31m0.1.0\\n::error::bad' does not match pyproject.toml version '0.2.0'; run 'uv lock'.\n",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = "my_pkg"\nversion = "0.2.0"\n',
                "uv.lock": 'version = 1\n\n[[package]]\nname = "My-Pkg"\nversion = "0.2.0"\n',
            },
            0,
            "",
        ),
        (
            {"pyproject.toml": '[project]\nname = "my_pkg"\nversion = "0.2.0"\n'},
            0,
            "",
        ),
        (
            {"uv.lock": 'version = 1\n\n[[package]]\nname = "my-pkg"\nversion = "0.1.0"\n'},
            0,
            "",
        ),
        (
            {
                "pyproject.toml": "project = []\n",
                "uv.lock": '[[package]]\nname = "x"\nversion = "1"\n',
            },
            0,
            "",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = ""\nversion = "0.1.0"\n',
                "uv.lock": '[[package]]\nname = ""\nversion = "0.2.0"\n',
            },
            0,
            "",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = "my-pkg"\nversion = "0.2.0"\n',
                "uv.lock": 'package = ["not-a-table"]\n',
            },
            0,
            "",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = "my-pkg"\nversion = "0.2.0"\n',
                "uv.lock": 'package = "bad"\n',
            },
            0,
            "",
        ),
        (
            {
                "pyproject.toml": '[project]\nname = "my-pkg"\nversion = "0.2.0"\n',
                "uv.lock": '[[package]]\nname = "other-pkg"\nversion = "0.1.0"\n\n[[package]]\nname = "my-pkg"\n',
            },
            0,
            "",
        ),
    ],
    ids=[
        "pep503-mismatch",
        "escaped-control-chars",
        "pep503-match",
        "missing-uv-lock",
        "missing-pyproject",
        "non-table-project",
        "empty-project-name",
        "non-table-package-entry",
        "non-list-package",
        "other-or-versionless-package",
    ],
)
def test_mxl029_pyproject_and_uv_lock_version_sync(
    tmp_path: Path,
    files: dict[str, str],
    expected_code: int,
    expected_fragment: str,
) -> None:
    """``MXL029`` verifies PEP 503-normalized package version sync and skips missing or non-matching lockfiles."""
    code, output = _run_suite_in(tmp_path, files, [])

    assert (code, output) == (expected_code, expected_fragment)


def test_hostile_unparseable_and_deeply_nested_inputs_are_skipped_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed, non-regular, encoding-error, deep AST, and memory-error inputs never crash ``max_lint.suite``."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "dir.py").mkdir()
    (tmp_path / "dangling.py").symlink_to("nowhere.py")
    os.mkfifo(tmp_path / "fifo.py")
    (tmp_path / "zero.py").symlink_to("/dev/zero")
    (tmp_path / "bad_syntax.py").write_text("def broken(:\n", encoding="utf-8")
    (tmp_path / "bad_utf8.py").write_bytes(b'x = "\xff"\n')
    (tmp_path / "latin1.py").write_bytes(b"# coding: latin-1\n# \xe9\ndef test_l() -> None:\n    assert 1\n")
    deep_blocks = "def test_deep() -> None:\n" + "".join(f"{'    ' * i}if True:\n" for i in range(1, 50))
    deep_blocks += f"{'    ' * 50}x = " + " + ".join(["1"] * 1200) + "\n"
    (tmp_path / "deep.py").write_text(deep_blocks, encoding="utf-8")

    (tmp_path / "pyproject.toml").write_bytes(b"\xff")
    (tmp_path / "uv.lock").write_bytes(b"\xff")

    assert (
        find_violations(
            ["missing.py", "dir.py", "dangling.py", "fifo.py", "zero.py", "bad_syntax.py", "bad_utf8.py", "latin1.py", "deep.py"],
            tmp_path / "pyproject.toml",
        )
        == []
    )

    (tmp_path / "pyproject.toml").write_text("[broken", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("[[package]]\nname = 'a'\nversion = '1'\n", encoding="utf-8")
    assert find_violations([], tmp_path / "pyproject.toml") == []

    (tmp_path / "pyproject.toml").write_text(f"a = {'1' * 5000}\n", encoding="utf-8")
    assert find_violations([], tmp_path / "pyproject.toml") == []

    (tmp_path / "pyproject.toml").write_text(f"a = {'[' * 2000}{']' * 2000}\n", encoding="utf-8")
    assert find_violations([], tmp_path / "pyproject.toml") == []


@pytest.mark.parametrize(
    "exc",
    [RecursionError("deep"), ValueError("bad")],
    ids=["recursion", "value"],
)
def test_ast_parse_error_variants_are_skipped_safely(tmp_path: Path, exc: BaseException) -> None:
    """Any ``ast.parse`` failure mode skips the offending file cleanly."""
    target = tmp_path / "sample.py"
    target.write_text("def test_x() -> None:\n    assert 1\n", encoding="utf-8")

    with patch("max_lint.suite.ast.parse", side_effect=exc):
        assert find_violations([str(target)], tmp_path / "pyproject.toml") == []


def test_cli_handles_dash_at_filenames_and_pythonwarnings_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Subprocess CLI handles ``-`` and ``@`` filenames after ``--``, silences ``SyntaxWarning``, and exits cleanly."""
    write_files(
        tmp_path,
        {"-dash.py": 'def test_d() -> None:\n    assert "\\d"\n', "@at.py": "def test_d() -> None:\n    assert 1\n"},
    )

    env = {key: value for key, value in os.environ.items() if key != "PYTHONWARNINGS"} | {"PYTHONWARNINGS": "error"}

    result = subprocess.run(
        [sys.executable, "-m", "max_lint.suite", "--pyproject", str(tmp_path / "pyproject.toml"), "--", "@at.py", "-dash.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout == "@at.py:1:1: MXL026 duplicate test name 'test_d' (first defined at -dash.py:1).\n"

    assert main(["--pyproject", str(tmp_path / "pyproject.toml"), "--", str(tmp_path / "-dash.py")]) == 0
    assert capsys.readouterr().out == ""

    assert (
        main(["--pyproject", str(tmp_path / "pyproject.toml"), "--", str(tmp_path / "@at.py"), str(tmp_path / "-dash.py")]) == 1
    )

    assert f"{tmp_path / '@at.py'}:1:1: MXL026 duplicate test name 'test_d'" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [("--check",), ()], ids=["check", "write"])
def test_max_lint_runs_suite_after_flake8_and_stops_before_mypy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    arguments: tuple[str, ...],
) -> None:
    """Both write and check modes run suite checks after flake8, skip excludes, and stop before mypy on failure."""
    bad_tests = {
        "pyproject.toml": (
            '[project]\nname = "app"\nversion = "0.2.0"\n\n'
            '[tool.max-lint]\npaths = ["src"]\ntest-paths = ["tests"]\nexclude = ["tests/ignored.py"]\n'
        ),
        "uv.lock": 'version = 1\n\n[[package]]\nname = "app"\nversion = "0.1.0"\n',
        "src/mod.py": '"""Mod."""\n\nVALUE: int = "wrong"\n',
        "tests/ignored.py": "def test_same() -> None:\n    assert True\n",
        "tests/test_a.py": '"""Tests."""\n\n\ndef test_same() -> None:\n    assert 1 == 2\n',
        "tests/test_b.py": '"""Tests."""\n\n\ndef test_same() -> None:\n    assert 1 == 2\n',
    }

    write_files(tmp_path, bad_tests)
    exit_code, output = lint(tmp_path, monkeypatch, capfd, *arguments)

    assert exit_code == 1
    assert "tests/test_b.py:4:1: MXL026 duplicate test name 'test_same' (first defined at tests/test_a.py:4)." in output
    assert "uv.lock:1:1: MXL029 uv.lock version '0.1.0' does not match pyproject.toml version '0.2.0'; run 'uv lock'." in output
    assert "tests/ignored.py" not in output
    assert "Incompatible types in assignment" not in output


def test_max_lint_runs_mxl029_even_when_test_paths_is_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """When ``test-paths`` is omitted, ``max-lint lint --check`` still runs ``MXL029``."""
    write_files(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "app"\nversion = "0.2.0"\n\n[tool.max-lint]\npaths = ["src"]\n',
            "uv.lock": 'version = 1\n\n[[package]]\nname = "app"\nversion = "0.1.0"\n',
            "src/mod.py": '"""Clean module."""\n\nVALUE = 1\n',
        },
    )

    exit_code, output = lint(tmp_path, monkeypatch, capfd, "--check")

    assert exit_code == 1
    assert "uv.lock:1:1: MXL029 uv.lock version '0.1.0' does not match pyproject.toml version '0.2.0'; run 'uv lock'." in output
