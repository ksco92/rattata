"""Tests for the bundled ``MXL`` flake8 rules."""

import argparse
import ast
import io
import json
import os
import subprocess
import sys
import time
import tokenize
from collections.abc import Iterator
from importlib.metadata import version as package_version
from pathlib import Path
from unittest import mock

import pytest

from max_lint._rule_checks import check_single_use_helpers
from max_lint.rules import MaxLintPlugin
from tests.helpers import PLAIN_PYPROJECT, flake8_codes, lint, write_files

TESTS_PYPROJECT = '[tool.max-lint]\npaths = ["src"]\ntest-paths = ["tests"]\n'
CLASSIFIED = '"""Fixture module."""\n\nimport unittest\n\n# TODO: later\nVALUE = unittest\n'

SOURCE_MXL_CASES = [
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": (
                '"""Fixture module."""\n\n'
                "from typing import Dict, Optional, Self\n\n"
                "VALUE: Optional[Dict[str, int]] = None\n"
                "SELF_REF = Self\n"
            ),
        },
        [(3, 0, "MXL001"), (3, 0, "MXL001")],
        ["src/mod.py:3:1: MXL001", "src/mod.py:3:1: MXL001"],
        id="mxl001",
    ),
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": '"""\nSummary.\n\n' + "".join(f"Line {i}.\n" for i in range(1, 9)) + '"""\n\nVALUE = 1\n',
        },
        [(1, 0, "MXL002")],
        ["src/mod.py:1:1: MXL002"],
        id="mxl002",
    ),
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": (
                '"""Fixture module."""\n\n\n'
                "def run(value: str) -> int:\n"
                '    """\n    Parse value.\n\n    :param value: input text.\n    :return: parsed int or zero.\n    """\n'
                "    try:\n"
                "        return int(value)\n"
                "    except (ValueError, TypeError):\n"
                "        return 0\n\n\n"
                "def swallow() -> None:\n"
                '    """Swallow errors silently."""\n'
                "    try:\n"
                '        int("x")\n'
                "    except Exception:\n"
                "        pass\n"
                "    try:\n"
                '        int("y")\n'
                "    except BaseException:\n"
                "        ...\n"
                "    try:\n"
                '        int("z")\n'
                "    except Exception:\n"
                "        pass\n"
                '        int("1")\n'
            ),
        },
        [(13, 4, "MXL003"), (21, 4, "MXL004"), (25, 4, "MXL004")],
        ["src/mod.py:13:5: MXL003", "src/mod.py:21:5: MXL004", "src/mod.py:25:5: MXL004"],
        id="mxl003-mxl004",
    ),
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": (
                '"""Fixture module."""\n\n'
                + "".join(f"# Comment line {i}\n" for i in range(12))
                + "".join(f"V{i} = {i}\n" for i in range(10))
            ),
            "src/clean.py": (
                '"""Fixture module."""\n\n\n'
                "def compute(\n"
                "    a: int,\n"
                "    b: int,\n"
                "    c: int,\n"
                "    d: int,\n"
                "    e: int,\n"
                ") -> int:\n"
                '    """\n'
                "    Compute sum.\n\n"
                "    >>> compute(1, 2, 3, 4, 5)\n"
                "    15\n\n"
                "    :param a: first\n"
                "        wrapped detail.\n"
                "    :param b: second.\n"
                "    :param c: third.\n"
                "    :param d: fourth.\n"
                "    :param e: fifth.\n"
                "    :return: total\n"
                "        wrapped return.\n"
                '    """\n'
                "    total = a + b + c + d + e  # inline comment\n\n"
                "    return total\n"
            ),
        },
        [(1, 0, "MXL005")],
        ["src/mod.py:1:1: MXL005"],
        id="mxl005",
    ),
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": (
                '"""Fixture module."""\n\n\n'
                "def stub() -> None:\n"
                '    """\n    Raise bare call.\n\n    :raises NotImplementedError: always.\n    """\n'
                "    raise NotImplementedError()\n\n\n"
                "def stub_name() -> None:\n"
                '    """\n    Raise bare name.\n\n    :raises NotImplementedError: always.\n    """\n'
                "    raise NotImplementedError\n\n\n"
                "def explained() -> None:\n"
                '    """\n    Raise explained error.\n\n    :raises NotImplementedError: always.\n    """\n'
                '    raise NotImplementedError("override in subclass.")\n\n\n'
                "def _flat_elif(x: int) -> int:\n"
                '    """\n    Check flat elif chain.\n\n    :param x: selector.\n    :return: branch code.\n    """\n'
                "    if x == 1:\n"
                "        return 1\n"
                "    elif x == 2:\n"
                "        return 2\n"
                "    elif x == 3:\n"
                "        return 3\n"
                "    elif x == 4:\n"
                "        return 4\n"
                "    elif x == 5:\n"
                "        return 5\n"
                "    return 0\n\n\n"
                "def _deep(flag: bool) -> int:\n"
                '    """\n    Exercise nesting past limit.\n\n    :param flag: branch toggle.\n    :return: nested result.\n    """\n\n'
                "    def _nested() -> int:\n"
                '        """\n        Return two.\n\n        :return: constant two.\n        """\n'
                "        return 2\n\n"
                "    if flag:\n"
                "        for _ in range(1):\n"
                "            while flag:\n"
                "                try:\n"
                "                    if flag:\n"
                "                        return _nested()\n"
                "                except ValueError:\n"
                "                    break\n"
                "                break\n\n"
                "    return 0\n"
            ),
        },
        [(10, 4, "MXL006"), (19, 4, "MXL006"), (71, 20, "MXL007")],
        ["src/mod.py:10:5: MXL006", "src/mod.py:19:5: MXL006", "src/mod.py:71:21: MXL007"],
        id="mxl006-mxl007",
    ),
    pytest.param(
        {
            "pyproject.toml": PLAIN_PYPROJECT,
            "src/mod.py": (
                '"""Fixture module."""\n\n'
                "# TODO(alice): remove later\n"
                "# fixme: clean up\n"
                "# XXX check me\n"
                "# HACK: temporary\n"
                "# Panics: never\n"
                "VALUE = 1\n\n\n"
                "def helper() -> int:\n"
                '    """\n    Return one.\n\n    :return: one.\n    :raises: nothing\n    """\n'
                "    return VALUE\n"
            ),
        },
        [
            (3, 0, "MXL009"),
            (4, 0, "MXL009"),
            (5, 0, "MXL009"),
            (6, 0, "MXL009"),
            (7, 0, "MXL008"),
            (12, 4, "MXL008"),
        ],
        [
            "src/mod.py:3:1: MXL009",
            "src/mod.py:4:1: MXL009",
            "src/mod.py:5:1: MXL009",
            "src/mod.py:6:1: MXL009",
            "src/mod.py:7:1: MXL008",
            "src/mod.py:11:1: DOC502",
            "src/mod.py:12:5: MXL008",
        ],
        id="mxl008-mxl009",
    ),
]


def _run_plugin(source: str, filename: str = "src/mod.py", test_paths: tuple[str, ...] = ()) -> list[tuple[int, int, str]]:
    """
    Run ``MaxLintPlugin`` in-process on ``source`` and return ``(line, col, code)`` tuples.

    :param source: Python source text to check.
    :param filename: virtual path of the file, relative to the working directory.
    :param test_paths: test paths relative to the working directory, given to the plugin as max-lint gives them.
    :return: ``(line, col, code)`` tuples for each reported violation.
    """
    test_paths_json = json.dumps([os.path.abspath(path) for path in test_paths])
    MaxLintPlugin.parse_options(argparse.Namespace(max_lint_test_paths=test_paths_json))
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    plugin = MaxLintPlugin(tree=tree, filename=filename, lines=lines, file_tokens=tokens)

    return [(line, col, message.split()[0]) for line, col, message, _ in plugin.run()]


def _run_flake8(directory: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    r"""
    Run flake8 directly, without max-lint, in ``directory``.

    :param directory: working directory of the run.
    :param \*arguments: arguments given to flake8.
    :return: the finished process with its text output.
    """
    return subprocess.run(
        [sys.executable, "-m", "flake8", *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("files", "expected_in_proc", "expected_flake8"),
    SOURCE_MXL_CASES,
)
def test_source_mxl_rules_end_to_end(
    files: dict[str, str],
    expected_in_proc: list[tuple[int, int, str]],
    expected_flake8: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Source-level ``MXL001``–``MXL009`` rules match both in-process and under ``max-lint lint --check``."""
    write_files(tmp_path, files)

    assert _run_plugin(files["src/mod.py"]) == expected_in_proc

    if "src/clean.py" in files:
        assert _run_plugin(files["src/clean.py"]) == []

    exit_code, output = lint(tmp_path, monkeypatch, capfd, "--check")

    assert exit_code == 1
    assert flake8_codes(output) == expected_flake8


def test_comment_ratio_boundaries_and_exclusions() -> None:
    """Pin 19-vs-20 line floor, exact 40% vs >40% ratio, and doctest/delimiter/Sphinx/inline exclusions."""
    short_19 = "".join(f"# c{i}\n" for i in range(15)) + "".join(f"X{i} = {i}\n" for i in range(4))

    assert _run_plugin(short_19) == []

    exact_40 = "".join(f"# c{i}\n" for i in range(8)) + "".join(f"X{i} = {i}\n" for i in range(12))

    assert _run_plugin(exact_40) == []

    over_40 = "".join(f"# c{i}\n" for i in range(9)) + "".join(f"X{i} = {i}\n" for i in range(11))
    over_40_plugin = MaxLintPlugin(
        ast.parse(over_40),
        lines=over_40.splitlines(keepends=True),
        file_tokens=list(tokenize.generate_tokens(io.StringIO(over_40).readline)),
    )
    over_40_errors = over_40_plugin.run()

    assert [(line, col, message.split()[0]) for line, col, message, _ in over_40_errors] == [(1, 0, "MXL005")]
    assert "45% of non-blank lines (max 40%)" in over_40_errors[0][2]

    exact_40_with_exclusions = (
        '"""\n'
        "Summary.\n\n"
        ">>> 1 + 1\n"
        "2\n"
        "3\n\n"
        ":param a: wrapped\n"
        "    continuation.\n"
        '"""\n' + "".join(f"# c{i}\n" for i in range(9)) + "".join(f"V{i} = {i}  # inline\n" for i in range(8))
    )

    assert _run_plugin(exact_40_with_exclusions) == []


def test_relative_imports_else_nesting_and_absence_variants() -> None:
    """Check relative imports, indented ``else: if`` nesting, non-test ``test_*`` imports and absence spellings."""
    allowed_imports = (
        "from .typing import Dict\n"
        "from .unittest import HELPER\n"
        "from myapp.network import test_connection\n"
        "from tests import helpers\n"
        "from tests.helpers import test_factory\n"
    )

    assert _run_plugin(allowed_imports, filename="tests/test_rel.py", test_paths=("tests",)) == []

    indented_else_if = (
        "def f(x: int) -> int:\n"
        "    if x == 1:\n"
        "        return 1\n"
        "    else:\n"
        "        if x == 2:\n"
        "            return 2\n"
        "        else:\n"
        "            if x == 3:\n"
        "                return 3\n"
        "            else:\n"
        "                if x == 4:\n"
        "                    return 4\n"
        "                else:\n"
        "                    if x == 5:\n"
        "                        return 5\n"
        "    return 0\n"
    )

    assert _run_plugin(indented_else_if) == [(14, 20, "MXL007")]

    absence_src = (
        'def f() -> None:\n    """\n    Do nothing.\n\n    :raises ValueError: none.\n    """\n\n'
        'def g() -> None:\n    """\n    Do nothing.\n\n    :raises: never\n    """\n'
    )

    assert _run_plugin(absence_src) == [(2, 4, "MXL008"), (9, 4, "MXL008")]
    assert _run_plugin("# panics: NEVER\n") == [(1, 0, "MXL008")]


def test_test_file_rules_report_mxl010_mxl011_mxl012(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Test files disallow unittest (except mock), test classes, ``@patch`` decorators and sibling test imports."""
    test_source = (
        '"""Fixture tests."""\n\n'
        "import unittest\n"
        "import unittest.case\n"
        "import unittest.mock\n"
        "from unittest import TestCase, mock\n"
        "from unittest.case import TestCase as Case\n"
        "from unittest.mock import patch\n\n"
        "import pytest\n"
        "import test_other\n\n"
        "from tests import test_other as sibling\n"
        "from tests.test_other import helper\n\n\n"
        "class TestSuite(TestCase):\n"
        '    """Grouped tests."""\n\n\n'
        '@patch("os.getcwd")\n'
        '@patch.object(unittest, "TestCase")\n'
        '@patch.dict("os.environ", {})\n'
        '@mock.patch("os.getpid")\n'
        '@unittest.mock.patch.multiple("os", getcwd=None)\n'
        "@pytest.mark.slow\n"
        "@pytest.fixture\n"
        "def test_decorated(a: object, b: object, c: object, d: object, e: object) -> None:\n"
        '    """\n'
        "    Use decorated patches.\n\n"
        "    :param a: first.\n"
        "    :param b: second.\n"
        "    :param c: third.\n"
        "    :param d: fourth.\n"
        "    :param e: fifth.\n"
        '    """\n'
        "    assert (a, b, c, d, e, Case, unittest.mock, test_other, sibling, helper)\n"
    )

    other_test = (
        '"""Other test."""\n\n\n'
        "def helper() -> int:\n"
        '    """\n    Return one.\n\n    :return: one.\n    """\n'
        "    return 1\n"
    )

    write_files(
        tmp_path,
        {
            "pyproject.toml": TESTS_PYPROJECT,
            "src/ok.py": '"""Ok."""\n\nVALUE = 1\n',
            "tests/test_other.py": other_test,
            "tests/test_bad.py": test_source,
        },
    )

    in_proc = _run_plugin(test_source, filename="tests/test_bad.py", test_paths=("tests",))

    assert (3, 0, "MXL010") in in_proc
    assert (4, 0, "MXL010") in in_proc
    assert (5, 0, "MXL010") not in in_proc
    assert (6, 0, "MXL010") in in_proc
    assert (7, 0, "MXL010") in in_proc
    assert (8, 0, "MXL010") not in in_proc
    assert (11, 0, "MXL012") in in_proc
    assert (13, 0, "MXL012") in in_proc
    assert (14, 0, "MXL012") in in_proc
    assert (17, 0, "MXL010") in in_proc
    assert (21, 1, "MXL011") in in_proc
    assert (22, 1, "MXL011") in in_proc
    assert (23, 1, "MXL011") in in_proc
    assert (24, 1, "MXL011") in in_proc
    assert (25, 1, "MXL011") in in_proc
    assert (26, 1, "MXL011") not in in_proc
    assert (27, 1, "MXL011") not in in_proc

    exit_code, output = lint(tmp_path, monkeypatch, capfd, "--check")
    codes = flake8_codes(output)

    assert exit_code == 1
    assert any(code.endswith("MXL010") for code in codes)
    assert any(code.endswith("MXL011") for code in codes)
    assert any(code.endswith("MXL012") for code in codes)


def test_plugin_edge_cases_and_security_bounds() -> None:
    """Cover test-path detection, non-mock ``.patch`` decorators, version metadata, ReDoS and deep expressions."""
    assert MaxLintPlugin.version == package_version("max-lint")
    assert _run_plugin("") == []
    assert MaxLintPlugin(ast.parse("def f():\n    pass\n")).run() == []
    assert _run_plugin("class Empty:\n    pass\n") == []
    assert _run_plugin("try:\n    pass\nexcept:\n    pass\n") == [(3, 0, "MXL004")]
    assert _run_plugin('try:\n    pass\nexcept Exception:\n    "x"\n') == []
    assert _run_plugin("from unittest import mock\n", filename="tests/test_a.py", test_paths=("tests",)) == []
    assert _run_plugin("class TestNonTest:\n    pass\n") == []
    assert _run_plugin("import unittest\n", filename="checks/helpers.py", test_paths=("checks",)) == [(1, 0, "MXL010")]
    assert _run_plugin("import unittest\n", filename="my checks/helpers.py", test_paths=("my checks",)) == [(1, 0, "MXL010")]
    assert _run_plugin("import unittest\n", filename="a,b/helpers.py", test_paths=("a,b",)) == [(1, 0, "MXL010")]
    assert _run_plugin("import unittest\n", filename="checks_extra/helpers.py", test_paths=("checks",)) == []
    assert _run_plugin("from . import test_other\n", filename="tests/test_a.py", test_paths=("tests",)) == [(1, 0, "MXL012")]
    assert _run_plugin("# TODO: test note\n", filename="tests/test_a.py", test_paths=("tests",)) == []

    non_patch_decorators = '@app.patch("/items")\n@decs[0]\ndef test_ok() -> None:\n    pass\n'

    assert _run_plugin(non_patch_decorators, filename="tests/test_a.py", test_paths=("tests",)) == []

    deep_expr = "def f() -> int:\n    return " + " + ".join(["1"] * 1200) + "\n"

    assert _run_plugin(deep_expr) == []

    many_newlines_doc = 'def f() -> None:\n    """' + ("\\n" * 30000) + '"""\n'
    start = time.monotonic()

    assert _run_plugin(many_newlines_doc) == []
    assert time.monotonic() - start < 1.0


@pytest.mark.parametrize(
    ("source_path", "test_path", "tests", "sources"),
    [
        pytest.param(
            "src",
            "checks",
            ["checks/helpers.py"],
            ["src/pkg/test_utils.py", "src/pkg/tests/factories.py"],
            id="test-names-under-paths",
        ),
        pytest.param("src", "./checks", ["checks/helpers.py"], ["src/mod.py"], id="leading-dot-slash"),
        pytest.param("src", "checks/", ["checks/helpers.py"], ["src/mod.py"], id="trailing-slash"),
        pytest.param("src", "src/one.py", ["src/one.py"], ["src/two.py"], id="single-file"),
        pytest.param("src", "../shared/checks", ["../shared/checks/helpers.py"], ["src/mod.py"], id="outside-project"),
        pytest.param("app", "app/checks", ["app/checks/helpers.py"], ["app/main.py"], id="nested-in-source-path"),
    ],
)
def test_test_paths_decide_which_files_are_tests(
    source_path: str,
    test_path: str,
    tests: list[str],
    sources: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Under ``max-lint lint --check`` the files under ``test-paths`` get ``MXL010`` and the others ``MXL009``, whatever their names."""
    project = tmp_path / "project"
    pyproject = f"[tool.max-lint]\npaths = [{json.dumps(source_path)}]\ntest-paths = [{json.dumps(test_path)}]\n"
    write_files(project, {"pyproject.toml": pyproject, **dict.fromkeys([*tests, *sources], CLASSIFIED)})

    exit_code, output = lint(project, monkeypatch, capfd, "--check")
    expected = [f"{path}:3:1: MXL010" for path in tests] + [f"{path}:5:1: MXL009" for path in sources]

    assert exit_code == 1
    assert flake8_codes(output) == sorted(expected)


def test_flake8_without_max_lint_treats_no_file_as_a_test(tmp_path: Path) -> None:
    """flake8 run directly reports ``MXL009`` and no ``MXL010`` for a file named and placed like a test."""
    write_files(tmp_path, {"tests/test_mod.py": CLASSIFIED})

    result = _run_flake8(tmp_path, "--select=MXL", "tests")

    assert result.returncode == 1
    assert flake8_codes(result.stdout) == ["tests/test_mod.py:5:1: MXL009"]

    option_manager = mock.Mock()
    MaxLintPlugin.add_options(option_manager)
    assert option_manager.add_option.call_args.kwargs["parse_from_config"] is True
    MaxLintPlugin.parse_options(argparse.Namespace(max_lint_test_paths=option_manager.add_option.call_args.kwargs["default"]))

    assert MaxLintPlugin.test_paths == ()


@pytest.mark.parametrize(
    "value",
    ["not json", '"/"', "[1]", "1" * 4301, "[" * 100000 + "]" * 100000],
    ids=["not-json", "not-a-list", "non-string-entry", "over-int-digit-limit", "over-recursion-limit"],
)
def test_flake8_rejects_a_test_paths_value_that_is_not_a_list_of_strings(value: str, tmp_path: Path) -> None:
    """A ``max-lint-test-paths`` value other than a JSON list of strings ends flake8 with one line and no findings."""
    write_files(tmp_path, {".flake8": f"[flake8]\nmax-lint-test-paths = {value}\n", "a.py": CLASSIFIED})

    result = _run_flake8(tmp_path, "--select=MXL", ".")
    output = result.stdout + result.stderr

    assert result.returncode != 0
    assert output == "flake8: the max-lint-test-paths option must be a JSON list of strings.\n"

    with pytest.raises(SystemExit, match="max-lint-test-paths"):
        MaxLintPlugin.parse_options(argparse.Namespace(max_lint_test_paths=value))


def test_mxl013_function_length_boundaries_and_test_exemption() -> None:
    """Function body limit is 60 code lines excluding comments, blank lines, docstrings, nested defs and test files."""
    body_60 = "".join(f"    x{i} = {i}\n" for i in range(60))
    body_61 = "".join(f"    x{i} = {i}\n" for i in range(61))
    passing = (
        "def f(\n    arg: int,\n) -> int:\n"
        '    """\n    Summary.\n\n    :param arg: value.\n    :return: sum.\n    """\n'
        "    # comment\n\n"
        "    def _nested() -> int:\n" + "".join(f"        y{i} = {i}\n" for i in range(40)) + "        return arg\n\n"
        "    class Inner:\n        a = 1\n\n" + body_60[: -len("    x59 = 59\n")] + "    return x58 + _nested()\n"
    )

    assert _run_plugin(passing) == []

    decorated_nested = (
        "def f() -> int:\n"
        "    x0 = 0\n"
        "    @dec1\n"
        "    @dec2\n"
        "    def _nested() -> int:\n"
        "        return 1\n" + "".join(f"    x{i} = {i}\n" for i in range(1, 59)) + "    return x0 + _nested()\n"
    )

    assert _run_plugin(decorated_nested) == []
    assert _run_plugin("def f() -> None:\n" + body_61) == [(1, 0, "MXL013")]
    assert _run_plugin("async def af() -> None:\n" + body_61) == [(1, 0, "MXL013")]
    assert _run_plugin("def test_long() -> None:\n" + body_61, filename="tests/test_a.py", test_paths=("tests",)) == []
    nested_src = "def outer() -> None:\n    x = 1\n\n    def inner() -> None:\n" + body_61.replace("    ", "        ")

    assert _run_plugin(nested_src) == [(4, 4, "MXL013")]


@pytest.mark.parametrize(
    ("source", "filename", "test_paths", "expected"),
    [
        ('raise ValueError("missing key")\n', "src/mod.py", (), [(1, 0, "MXL014")]),
        ('raise ValueError(f"missing {key} here")\n', "src/mod.py", (), [(1, 0, "MXL014")]),
        ('raise ValueError(f"static")\n', "src/mod.py", (), [(1, 0, "MXL014")]),
        ('raise NotImplementedError("TODO")\n', "src/mod.py", (), [(1, 0, "MXL014")]),
        ('raise RuntimeError("boom")\n', "tests/test_a.py", ("tests",), [(1, 0, "MXL014")]),
        ('raise ValueError("missing key.")\n', "src/mod.py", (), []),
        ('raise ValueError(f"missing {key}.")\n', "src/mod.py", (), []),
        ('raise ValueError(f"missing {key}")\n', "src/mod.py", (), []),
        ('raise ValueError("")\n', "src/mod.py", (), []),
        ('raise ValueError(f"")\n', "src/mod.py", (), []),
        ("raise ValueError(msg)\n", "src/mod.py", (), []),
        ('raise ValueError(msg="no period")\n', "src/mod.py", (), []),
        ("raise ValueError(123)\n", "src/mod.py", (), []),
        ("raise\n", "src/mod.py", (), []),
    ],
    ids=[
        "str-no-period",
        "fstr-tail-no-period",
        "fstr-static-no-period",
        "notimpl-no-period",
        "test-file-no-period",
        "str-period",
        "fstr-tail-period",
        "fstr-dynamic-tail",
        "empty-str",
        "empty-fstr",
        "dynamic-var",
        "keyword-arg",
        "non-str-const",
        "bare-reraise",
    ],
)
def test_mxl014_raise_message_punctuation(
    source: str,
    filename: str,
    test_paths: tuple[str, ...],
    expected: list[tuple[int, int, str]],
) -> None:
    """Literal first positional exception messages require a trailing period across source and test files."""
    assert _run_plugin(source, filename=filename, test_paths=test_paths) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "class C:\n"
            '    """Doc."""\n'
            "    attr = 1\n"
            "    def __init__(self) -> None: pass\n"
            "    def __a__(self) -> None: pass\n"
            "    class Nested: pass\n"
            "    def pub(self) -> None: pass\n"
            "    def _priv(self) -> None: pass\n"
            "    def ____(self) -> None: pass\n"
            "    def __mangled(self) -> None: pass\n",
            [],
        ),
        (
            "class C:\n    def pub(self) -> None: pass\n    def __init__(self) -> None: pass\n",
            [(3, 4, "MXL015")],
        ),
        (
            "class C:\n    def _priv(self) -> None: pass\n    def pub(self) -> None: pass\n",
            [(3, 4, "MXL015")],
        ),
        (
            "class C:\n    async def _priv(self) -> None: pass\n    async def __a__(self) -> None: pass\n",
            [(3, 4, "MXL015")],
        ),
        (
            "class C:\n    def __mangled(self) -> None: pass\n    def pub(self) -> None: pass\n",
            [(3, 4, "MXL015")],
        ),
    ],
    ids=["ordered-with-non-methods", "pub-before-dunder", "priv-before-pub", "async-priv-before-dunder", "mangled-before-pub"],
)
def test_mxl015_class_method_ordering(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Methods inside a class must appear in dunder, public, then private order."""
    assert _run_plugin(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "def pub(x: int) -> int:\n"
            '    """\n'
            "    Line 1.\n    Line 2.\n    Line 3.\n    Line 4.\n\n"
            "    >>> pub(1)\n    1\n\n"
            "    :param x: input.\n    :return: output.\n"
            '    """\n    return x\n',
            [],
        ),
        (
            "def pub(a: int, b: int) -> None:\n"
            '    """\n'
            "    Line 1.\n\n"
            "    >>> 1 + 1\n    2\n\n"
            "    Line 2 after doctest.\n\n"
            "    :param a: first.\n\n"
            "        Line 3 indented after blank.\n"
            "    :param b: second.\n"
            "    Line 4 same indent.\n"
            "    Line 5 over limit.\n"
            '    """\n    pass\n',
            [(2, 4, "MXL016")],
        ),
        (
            "def pub() -> None:\n"
            '    """\n    Line 1.\n    Line 2.\n    Line 3.\n    Line 4.\n    Line 5.\n    """\n'
            "    pass\n",
            [(2, 4, "MXL016")],
        ),
        (
            'def _ok() -> int:\n    """Return one."""\n    return 1\n\n\nX = (_ok(), _ok())\n',
            [],
        ),
        (
            'def _equal() -> int:\n    """\n    Line 1.\n    Line 2.\n    """\n    x = 1\n    return x\n',
            [],
        ),
        (
            'def _heavy() -> int:\n    """\n    Line 1.\n    Line 2.\n    """\n    return 1\n\n\nX = (_heavy(), _heavy())\n',
            [(2, 4, "MXL016")],
        ),
        (
            'async def _aheavy() -> int:\n    """\n    Line 1.\n    Line 2.\n    """\n    return 1\n\n\nX = (_aheavy(), _aheavy())\n',
            [(2, 4, "MXL016")],
        ),
        (
            'def _stub_only() -> None:\n    """Only doc."""\n\n\nX = (_stub_only(), _stub_only())\n',
            [(2, 4, "MXL016")],
        ),
        (
            'class C:\n    def __init__(self) -> None:\n        """\n        Line 1.\n        Line 2.\n        """\n        pass\n',
            [],
        ),
        (
            'def pub_short() -> int:\n    """\n    Line 1.\n    Line 2.\n    """\n    return 1\n',
            [],
        ),
    ],
    ids=[
        "four-prose-with-sphinx-and-doctest",
        "five-prose-after-doctest-and-sphinx-transitions",
        "five-prose-lines",
        "private-one-vs-one",
        "private-two-vs-two",
        "private-two-vs-one",
        "async-private-two-vs-one",
        "private-zero-code-lines",
        "dunder-exempt-from-ratio",
        "public-exempt-from-ratio",
    ],
)
def test_mxl016_docstring_prose_budget(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Docstring prose is capped at 4 lines and cannot exceed a private helper's code line count."""
    assert _run_plugin(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def _unused() -> int:\n    return 1\n", [(1, 0, "MXL017")]),
        ("def _once(x: int) -> int:\n    return x\n\nA = _once(1)\n", [(1, 0, "MXL017")]),
        ('async def _aonce() -> int:\n    """Doc."""\n    return 1\n\nA = _aonce()\n', [(1, 0, "MXL017")]),
        ("def _rec(n: int) -> int:\n    return _rec(n - 1)\n\nA = _rec(2)\n", [(1, 0, "MXL017")]),
        ("def _twice(x: int) -> int:\n    return x\n\nA = (_twice(1), _twice(2))\n", []),
        ("def _two_stmts(x: int) -> int:\n    y = x + 1\n    return y\n\nA = _two_stmts(1)\n", []),
        ("from functools import cache\n\n@cache\ndef _cached() -> int:\n    return 1\n\nA = _cached()\n", []),
        ("def __getattr__(name: str) -> str:\n    return name\n", []),
        ("def public() -> int:\n    return 1\n", []),
        ("def outer() -> int:\n    def _inner() -> int:\n        return 1\n    return _inner()\n", []),
        ("class C:\n    def _method(self) -> int:\n        return 1\n", []),
    ],
    ids=[
        "unused",
        "single-use",
        "async-with-docstring",
        "recursive-single-outside-ref",
        "two-uses",
        "two-statements",
        "decorated",
        "dunder",
        "public",
        "nested",
        "method",
    ],
)
def test_mxl017_single_use_one_statement_helpers(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Undecorated module-level one-statement private helpers used at most once are flagged."""
    assert _run_plugin(source) == expected


def test_mxl017_many_helpers_runs_in_linear_time(monkeypatch: pytest.MonkeyPatch) -> None:
    many_helpers = "".join(f"def _h{i}() -> int:\n    return {i}\n\n" for i in range(500))
    tree = ast.parse(many_helpers)
    orig_iter = ast.iter_child_nodes
    calls = 0

    def _counting_iter(node: ast.AST) -> Iterator[ast.AST]:
        nonlocal calls
        calls += 1

        return orig_iter(node)

    monkeypatch.setattr(ast, "iter_child_nodes", _counting_iter)
    violations = list(check_single_use_helpers(tree))

    assert len(violations) == 500
    assert calls < 15_000


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("LOCAL_MAX = SHARED_MAX\n", [(1, 0, "MXL018")]),
        ("_PRIVATE_MAX = SHARED_MAX\n", [(1, 0, "MXL018")]),
        ("TYPED_MAX: int = SHARED_MAX\n", [(1, 0, "MXL018")]),
        ("import types\nBAD: types.NoneType = SHARED_MAX\n", [(2, 0, "MXL018")]),
        ('__all__ = ["EXPORTED", OTHER]\nEXPORTED = _INTERNAL\n', []),
        ('__all__: tuple[str, ...] = ("EXPORTED",)\nEXPORTED = _INTERNAL\n', []),
        ('__all__ = []\n__all__ += ["EXPORTED"]\nEXPORTED = _INTERNAL\n', []),
        ("from typing import TypeAlias\nALIAS_A: TypeAlias = OTHER_TYPE\n", []),
        ("import typing\nALIAS_B: typing.TypeAlias = OTHER_TYPE\n", []),
        ("type ALIAS_C = OTHER_TYPE\n", []),
        ("import unittest\nVALUE = unittest\nALIAS = MyClass\nCALC = BASE + 1\n", []),
        ("def f() -> None:\n    LOCAL = SHARED\n", []),
    ],
    ids=[
        "assign",
        "private-assign",
        "annotated-assign",
        "typing-non-typealias",
        "all-list",
        "all-ann-tuple",
        "all-augassign",
        "typealias-name",
        "typealias-attr",
        "type-statement",
        "non-upper-rhs-or-binop",
        "inside-function",
    ],
)
def test_mxl018_constant_aliases(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Module-level ``UPPER_SNAKE = OTHER_UPPER_SNAKE`` aliases fail unless exported via ``__all__`` or ``TypeAlias``."""
    assert _run_plugin(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('X = "k" in json.loads(raw)\n', [(1, 4, "MXL019")]),
        ('X = "k" not in json.loads(raw)\n', [(1, 4, "MXL019")]),
        ('import json as j\nX = "k" in j.loads(raw)\n', [(2, 4, "MXL019")]),
        ('from json import loads\nX = "k" in loads(raw)\n', [(2, 4, "MXL019")]),
        ('from json import loads as parse\nX = "k" not in parse(raw)\n', [(2, 4, "MXL019")]),
        ('import json\ndata = json.loads(raw)\nX = isinstance(data, dict) and "k" in data\n', []),
        ('from yaml import loads\nX = "k" in loads(raw)\n', []),
        ('from json import dumps\nX = "k" in dumps(raw)\n', []),
        ('X = "k" == json.loads(raw)\n', []),
        ('X = "k" in other.loads(raw)\n', []),
    ],
    ids=[
        "in-json-loads",
        "not-in-json-loads",
        "aliased-json-module",
        "from-json-import-loads",
        "aliased-loads",
        "checked-dict-first",
        "yaml-loads",
        "json-dumps",
        "non-membership-compare",
        "other-module-loads",
    ],
)
def test_mxl019_json_loads_membership(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Direct ``in`` or ``not in`` tests on ``json.loads(...)`` require an ``isinstance(..., dict)`` check first."""
    assert _run_plugin(source) == expected


@pytest.mark.parametrize(
    ("source", "filename", "test_paths", "expected"),
    [
        ("import conftest\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("import tests.conftest\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("from conftest import helper\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("from . import conftest\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("from .conftest import helper\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("from tests import conftest\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL020")]),
        ("from .conftest_helpers import helper\n", "tests/test_a.py", ("tests",), []),
        ("import conftest\nfrom conftest import helper\n", "src/mod.py", ("tests",), []),
    ],
    ids=["import", "dotted-import", "from-conftest", "rel-dot", "rel-dot-conftest", "from-tests", "helper-mod", "non-test"],
)
def test_mxl020_conftest_imports(
    source: str,
    filename: str,
    test_paths: tuple[str, ...],
    expected: list[tuple[int, int, str]],
) -> None:
    """Test files must not import ``conftest`` directly."""
    assert _run_plugin(source, filename=filename, test_paths=test_paths) == expected


@pytest.mark.parametrize(
    ("source", "filename", "test_paths", "expected"),
    [
        ('with patch("pkg.mod.time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), [(1, 5, "MXL021")]),
        ('with mock.patch("pkg.time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), [(1, 5, "MXL021")]),
        ('with unittest.mock.patch("pkg.time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), [(1, 5, "MXL021")]),
        ('with patch("pkg.mod.time"):\n    pass\n', "tests/test_a.py", ("tests",), []),
        ('with patch("time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), []),
        ('with patch(target="pkg.mod.time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), []),
        ('with other("pkg.mod.time.sleep"):\n    pass\n', "tests/test_a.py", ("tests",), []),
        ('with patch("pkg.mod.time.sleep"):\n    pass\n', "src/mod.py", ("tests",), []),
    ],
    ids=["patch", "mock-patch", "unittest-mock-patch", "patch-time", "bare-time-sleep", "kwarg", "other-fn", "non-test"],
)
def test_mxl021_sleep_patch_calls(
    source: str,
    filename: str,
    test_paths: tuple[str, ...],
    expected: list[tuple[int, int, str]],
) -> None:
    """Patching ``<module>.time.sleep`` in tests is rejected in favour of patching ``<module>.time``."""
    assert _run_plugin(source, filename=filename, test_paths=test_paths) == expected


@pytest.mark.parametrize(
    ("source", "filename", "test_paths", "expected"),
    [
        (
            'def test_a(x: int) -> None:\n    """\n    Do x.\n\n    :param x: input.\n    """\n    assert x\n',
            "tests/test_a.py",
            ("tests",),
            [(2, 4, "MXL022")],
        ),
        (
            'async def test_b(x: int) -> None:\n    """\n    Do x.\n\n    :param x: input.\n    """\n    assert x\n',
            "tests/test_a.py",
            ("tests",),
            [(2, 4, "MXL022")],
        ),
        (
            'def test_a(x: int) -> None:\n    """Check boundary."""\n    assert x\n',
            "tests/test_a.py",
            ("tests",),
            [],
        ),
        (
            'def helper(x: int) -> None:\n    """\n    Do x.\n\n    :param x: input.\n    """\n    assert x\n',
            "tests/test_a.py",
            ("tests",),
            [],
        ),
        (
            'def test_a(x: int) -> None:\n    """\n    Do x.\n\n    :param x: input.\n    """\n    assert x\n',
            "src/mod.py",
            ("tests",),
            [],
        ),
    ],
    ids=["sync-test", "async-test", "summary-only", "helper-in-test", "non-test"],
)
def test_mxl022_test_docstring_param_fields(
    source: str,
    filename: str,
    test_paths: tuple[str, ...],
    expected: list[tuple[int, int, str]],
) -> None:
    """Test function docstrings under ``test-paths`` cannot contain ``:param:`` lines."""
    assert _run_plugin(source, filename=filename, test_paths=test_paths) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("class AuthManager:\n    def login(self) -> None: pass\n", [(1, 0, "MXL023")]),
        (
            'class BuildHelper(object):\n    """Doc."""\n    pass\n    def a(self) -> None: pass\n    def b(self) -> None: pass\n',
            [(1, 0, "MXL023")],
        ),
        ("class ApiHandler:\n    @staticmethod\n    def handle() -> None: pass\n", [(1, 0, "MXL023")]),
        ("class MailService:\n    async def send(self) -> None: pass\n", [(1, 0, "MXL023")]),
        ("class AuthManager:\n    def __init__(self) -> None: pass\n    def login(self) -> None: pass\n", []),
        ("class AuthHelper:\n    count = 0\n    def a(self) -> None: pass\n", []),
        ("class AuthService:\n    @decorator\n    def b(self) -> None: pass\n", [(1, 0, "MXL023")]),
        ("@dataclass\nclass AuthService:\n    def a(self) -> None: pass\n", []),
        ("class CustomHandler(BaseHandler):\n    def handle(self) -> None: pass\n", []),
        ("class MetaManager(metaclass=type):\n    def run(self) -> None: pass\n", []),
        ("class BigService:\n    def a(self) -> None: pass\n    def b(self) -> None: pass\n    def c(self) -> None: pass\n", []),
        ("class EmptyHandler:\n    pass\n", []),
        ("class PlainUtil:\n    def run(self) -> None: pass\n", []),
    ],
    ids=[
        "one-method-manager",
        "two-method-helper-object",
        "handler-staticmethod",
        "async-service",
        "with-init",
        "with-class-attr",
        "decorated-method",
        "decorated-class",
        "subclassed",
        "metaclass-kwarg",
        "three-methods",
        "zero-methods",
        "other-suffix",
    ],
)
def test_mxl023_stateless_wrapper_classes(source: str, expected: list[tuple[int, int, str]]) -> None:
    """Stateless 1-2 method noun-suffix wrapper classes without ``__init__`` or attributes are flagged."""
    assert _run_plugin(source) == expected


@pytest.mark.parametrize(
    ("source", "filename", "test_paths", "expected"),
    [
        ("assert True\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL024")]),
        ("assert x == x\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL024")]),
        ("assert x is x\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL024")]),
        ("assert obj.attr == obj.attr\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL024")]),
        ("assert 1 == 1\n", "tests/test_a.py", ("tests",), [(1, 0, "MXL024")]),
        ("assert False\n", "tests/test_a.py", ("tests",), []),
        ("assert 1\n", "tests/test_a.py", ("tests",), []),
        ("assert 1 == True\n", "tests/test_a.py", ("tests",), []),
        ("assert x == 1\n", "tests/test_a.py", ("tests",), []),
        ("assert obj.x == y\n", "tests/test_a.py", ("tests",), []),
        ("assert obj.x == obj.y\n", "tests/test_a.py", ("tests",), []),
        ("assert a.x == b.x\n", "tests/test_a.py", ("tests",), []),
        ("assert f() == f()\n", "tests/test_a.py", ("tests",), []),
        ("assert x != x\n", "tests/test_a.py", ("tests",), []),
        ("assert x == x == x\n", "tests/test_a.py", ("tests",), []),
        ("assert True\nassert x == x\n", "src/mod.py", ("tests",), []),
    ],
    ids=[
        "assert-true",
        "eq-name",
        "is-name",
        "eq-attr",
        "eq-const",
        "assert-false",
        "assert-one",
        "int-eq-bool",
        "name-eq-const",
        "attr-eq-name",
        "diff-attr",
        "diff-attr-base",
        "call-eq-call",
        "ne-name",
        "chained-compare",
        "non-test",
    ],
)
def test_mxl024_vacuous_assertions(
    source: str,
    filename: str,
    test_paths: tuple[str, ...],
    expected: list[tuple[int, int, str]],
) -> None:
    """Vacuous assertions like ``assert True`` and ``assert X == X`` are rejected in test files."""
    assert _run_plugin(source, filename=filename, test_paths=test_paths) == expected


def test_mxl024_deep_attribute_chains_without_recursion_error() -> None:
    chain = "a" + ".b" * 1000
    other = "a" + ".b" * 999 + ".c"

    assert _run_plugin(f"assert {chain} == {chain}\n", filename="tests/test_a.py", test_paths=("tests",)) == [(1, 0, "MXL024")]
    assert _run_plugin(f"assert {chain} == {other}\n", filename="tests/test_a.py", test_paths=("tests",)) == []


def test_new_mxl_rules_end_to_end_under_max_lint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """``max-lint lint --check`` reports ``MXL013``–``MXL024`` across source and test files."""
    long_body = "    total = 0\n" + "    total += 1\n" * 59 + "    return total\n"
    src_mod = (
        '"""Fixture module."""\n\n'
        "import json\n"
        "from typing import Self\n\n"
        "SHARED = 1\n"
        "LOCAL = SHARED\n\n\n"
        "def too_long() -> int:\n"
        '    """\n    Run long body.\n\n    :return: final sum.\n    """\n' + long_body + "\n\n"
        "def bad_raise(raw: str) -> bool:\n"
        '    """\n'
        "    Summary.\n\n    Line 2.\n    Line 3.\n    Line 4.\n    Line 5.\n\n"
        "    :param raw: input.\n    :return: flag.\n    :raises ValueError: always.\n"
        '    """\n'
        '    if "k" in json.loads(raw):\n'
        '        raise ValueError("missing period")\n'
        "    return False\n\n\n"
        "def _tiny_helper(x: int) -> int:\n"
        '    """\n    Return value.\n\n    :param x: input.\n    :return: same value.\n    """\n'
        "    return x\n\n\n"
        "class OrderManager:\n"
        '    """Unordered wrapper."""\n\n'
        "    def _hidden(self: Self) -> None:\n"
        '        """Hide."""\n\n'
        "    def show(self: Self) -> int:\n"
        '        """\n        Show.\n\n        :return: helper output.\n        """\n'
        "        return _tiny_helper(1)\n"
    )
    test_mod = (
        '"""Fixture tests."""\n\n'
        "from unittest.mock import patch\n\n"
        "import conftest\n\n\n"
        "def test_bad(fixture_arg: int) -> None:\n"
        '    """\n    Exercise test rules.\n\n    :param fixture_arg: fixture.\n    """\n'
        '    with patch("pkg.mod.time.sleep"):\n'
        "        assert conftest\n"
        "        assert fixture_arg == fixture_arg\n\n\n"
        "def test_raise() -> None:\n"
        '    raise RuntimeError("no dot")\n'
    )
    write_files(
        tmp_path,
        {
            "pyproject.toml": TESTS_PYPROJECT,
            "src/mod.py": src_mod,
            "tests/conftest.py": '"""Fixtures."""\n',
            "tests/test_mod.py": test_mod,
        },
    )

    exit_code, output = lint(tmp_path, monkeypatch, capfd, "--check")
    reported = {line.rsplit(": ", 1)[-1] for line in flake8_codes(output)}

    assert exit_code == 1
    assert reported == {f"MXL{code:03d}" for code in range(13, 25)}
