"""Tests for ``max-lint mutate`` against real and mocked pytest-gremlins runs."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from max_lint.cli import main
from max_lint.config import Config, ConfigError
from max_lint.mutate import REPORT_PATH, mutate_command, run_mutate
from tests.helpers import run_max_lint, write_files

BASE_PYPROJECT = '[tool.max-lint]\npaths = ["src"]\ntest-paths = ["tests"]\n\n[tool.pytest.ini_options]\npythonpath = ["src"]\n'
AND_MODULE = '''"""Boolean helper."""


def both(first: bool, second: bool) -> bool:
    """
    Return whether both flags are True.

    :param first: First boolean flag.
    :param second: Second boolean flag.
    :return: True when both inputs are True.
    """
    return first and second
'''
FULL_AND_TEST = '''"""Tests covering all mutants."""

from pkg import both


def test_both() -> None:
    """Cover both inputs."""
    assert both(True, True) is True
    assert both(True, False) is False
    assert both(False, True) is False
'''
WEAK_AND_TEST = '''"""Tests leaving one branch uncovered."""

from pkg import both


def test_both_weak() -> None:
    """Check only the True/True input."""
    assert both(True, True) is True
'''
PARDONED_AND_MODULE = AND_MODULE.replace("return first and second", "return first and second  # gremlin: pardon[equivalent] demo")
BASE_FILES = {"pyproject.toml": BASE_PYPROJECT, "src/pkg/__init__.py": AND_MODULE, "tests/test_pkg.py": FULL_AND_TEST}


def _init_git_repo(root: Path, files: dict[str, str]) -> None:
    """
    Write ``files`` under ``root`` and commit them to a fresh git repository.

    :param root: Repository directory.
    :param files: Initial committed files by relative path.
    """
    write_files(root, files)

    for command in (
        ["git", "init"],
        ["git", "config", "user.name", "Tester"],
        ["git", "config", "user.email", "tester@example.com"],
        ["git", "add", "."],
        ["git", "commit", "--no-gpg-sign", "-m", "initial"],
    ):
        subprocess.run(command, cwd=root, check=True, capture_output=True, text=True)


def test_mutate_passes_and_writes_cache_and_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    A fully killed suite exits 0, caches verdicts, and writes ``gremlins.json``.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    assert run_max_lint(tmp_path, BASE_FILES, monkeypatch, capfd, "mutate")[0] == 0
    assert (tmp_path / ".gremlins_cache").is_dir()
    assert (tmp_path / REPORT_PATH).is_file()


def test_top_level_check_with_mutate_runs_mutate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    ``max-lint --check mutate`` accepts ``--check`` without effect like ``max-lint --check test``.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    assert run_max_lint(tmp_path, BASE_FILES, monkeypatch, capfd, "--check", "mutate")[0] == 0


def test_mutate_fails_at_default_floor_when_mutant_survives(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    A surviving mutant fails at the default 100% floor with a summary diagnostic.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    files = {**BASE_FILES, "tests/test_pkg.py": WEAK_AND_TEST}

    exit_code, output = run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate")

    assert exit_code == 1
    assert "50.00% is below 100.00%" in output


@pytest.mark.parametrize(
    ("toml_floor", "cli_args", "expected_code"),
    [
        ("50", [], 0),
        ("50.1", [], 1),
        ("100", ["--fail-under", "50"], 0),
        ("50", ["--fail-under", "50.1"], 1),
    ],
    ids=["config-pass", "config-fail", "cli-overrides-pass", "cli-overrides-fail"],
)
def test_mutate_fail_under_boundaries_and_cli_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    toml_floor: str,
    cli_args: list[str],
    expected_code: int,
) -> None:
    """
    Both ``mutate-fail-under`` and ``--fail-under`` enforce exact score boundaries, with CLI overriding config.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    :param toml_floor: Value of ``mutate-fail-under`` in ``pyproject.toml``.
    :param cli_args: Extra CLI arguments passed after ``mutate``.
    :param expected_code: Expected exit status.
    """
    pyproject = BASE_PYPROJECT.replace('test-paths = ["tests"]', f'test-paths = ["tests"]\nmutate-fail-under = {toml_floor}')
    files = {"pyproject.toml": pyproject, "src/pkg/__init__.py": AND_MODULE, "tests/test_pkg.py": WEAK_AND_TEST}

    assert run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate", *cli_args)[0] == expected_code


@pytest.mark.parametrize(
    ("module_text", "test_text"),
    [
        (PARDONED_AND_MODULE, WEAK_AND_TEST),
        (
            PARDONED_AND_MODULE.replace("both", "pardoned_fn")
            + '\n\ndef killed_fn(flag: bool) -> bool:\n    """Invert flag."""\n    return not flag\n',
            '"""Tests."""\n\nfrom pkg import killed_fn\n\n\ndef test_killed() -> None:\n    """Check both flags."""\n'
            "    assert killed_fn(True) is False\n    assert killed_fn(False) is True\n",
        ),
    ],
    ids=["all-pardoned", "mixed-pardoned-and-zapped"],
)
def test_mutate_pardoned_gremlins_pass_at_default_floor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    module_text: str,
    test_text: str,
) -> None:
    """
    Inline ``# gremlin: pardon[...]`` comments pass at floor 100 even when all mutants are pardoned.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    :param module_text: Source module containing pardoned mutants.
    :param test_text: Test module covering any non-pardoned mutants.
    """
    files = {**BASE_FILES, "src/pkg/__init__.py": module_text, "tests/test_pkg.py": test_text}

    assert run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate")[0] == 0


def test_mutate_no_cache_omits_cache_flag_and_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    ``--no-cache`` omits ``--gremlin-cache`` and creates no ``.gremlins_cache`` directory.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    assert run_max_lint(tmp_path, BASE_FILES, monkeypatch, capfd, "mutate", "--no-cache")[0] == 0
    assert not (tmp_path / ".gremlins_cache").exists()


def test_mutate_positional_paths_mutates_only_named_targets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Positional ``paths`` mutate only the named files or directories and ignore untouched siblings.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    files = {**BASE_FILES, "src/pkg/untested.py": AND_MODULE}

    assert run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate", "src/pkg/__init__.py")[0] == 0


def test_mutate_tests_flag_overrides_config_test_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Repeatable ``--tests`` overrides ``test-paths`` and works when ``test-paths`` is omitted.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    files = {
        "pyproject.toml": '[tool.max-lint]\npaths = ["src"]\n\n[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        "src/pkg/__init__.py": AND_MODULE,
        "extra/test_one.py": '"""First test."""\n\nfrom pkg import both\n\n\ndef test_one() -> None:\n    """Cover True/True."""\n    assert both(True, True) is True\n',
        "extra/test_two.py": '"""Second test."""\n\nfrom pkg import both\n\n\ndef test_two() -> None:\n    """Cover False branches."""\n    assert both(True, False) is False\n    assert both(False, True) is False\n',
    }

    assert (
        run_max_lint(
            tmp_path,
            files,
            monkeypatch,
            capfd,
            "mutate",
            "--tests",
            "extra/test_one.py",
            "--tests",
            "extra/test_two.py",
        )[0]
        == 0
    )


def test_mutate_respects_config_and_bundled_excludes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Untested files under ``exclude`` or ``BUNDLED_EXCLUDE`` are skipped during mutation.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    pyproject = (
        '[tool.max-lint]\npaths = ["src"]\ntest-paths = ["tests"]\n'
        'exclude = ["src/pkg/generated", "src/pkg/vendored/*"]\n'
        '\n[tool.pytest.ini_options]\npythonpath = ["src"]\n'
    )
    files = {
        "pyproject.toml": pyproject,
        "src/pkg/__init__.py": AND_MODULE,
        "src/pkg/generated/untested.py": AND_MODULE,
        "src/pkg/vendored/sub/untested.py": AND_MODULE,
        "src/pkg/.venv/untested.py": AND_MODULE,
        "tests/test_pkg.py": FULL_AND_TEST,
    }

    assert run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate")[0] == 0


def test_mutate_excludes_test_paths_without_hiding_matching_source_subdirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    With ``paths = ["."]`` and ``test-paths = ["tests"]``, ``tests/helpers.py`` is excluded while ``src/pkg/tests/factories.py`` is mutated.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    files = {
        "pyproject.toml": '[tool.max-lint]\npaths = ["."]\ntest-paths = ["tests"]\n\n[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        "src/pkg/__init__.py": '"""Package."""\n',
        "src/pkg/tests/__init__.py": '"""Factories package."""\n',
        "src/pkg/tests/factories.py": AND_MODULE,
        "tests/helpers.py": AND_MODULE,
        "tests/test_pkg.py": FULL_AND_TEST.replace("from pkg import both", "from pkg.tests.factories import both"),
    }

    exit_code, _ = run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate")
    report = json.loads((tmp_path / REPORT_PATH).read_text(encoding="utf-8"))

    assert exit_code == 0
    assert list(report["files"]) == [str((tmp_path / "src/pkg/tests/factories.py").resolve())]


def test_mutate_pins_rootdir_when_parent_directory_holds_pytest_ini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Passing ``--rootdir`` keeps ``gremlins.json`` in the project directory even when a parent directory holds ``pytest.ini``.

    :param tmp_path: Directory holding a parent ``pytest.ini`` and a child project directory.
    :param monkeypatch: Changes working directory to the child project.
    :param capfd: Captures tool output.
    """
    (tmp_path / "pytest.ini").write_text("[pytest]\npythonpath = project/src\n")
    project = tmp_path / "project"
    files = {
        "pyproject.toml": '[tool.max-lint]\npaths = ["src"]\ntest-paths = ["tests"]\n',
        "src/pkg/__init__.py": AND_MODULE,
        "tests/test_pkg.py": FULL_AND_TEST,
    }

    exit_code, _ = run_max_lint(project, files, monkeypatch, capfd, "mutate")

    assert exit_code == 0
    assert (project / REPORT_PATH).is_file()
    assert not (tmp_path / REPORT_PATH).exists()


def test_mutate_zero_gremlins_exits_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    A target with no mutable AST nodes exits 0 when zero errors and timeouts occur.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    files = {
        "pyproject.toml": BASE_PYPROJECT,
        "src/pkg/__init__.py": '"""Docstring only."""\n',
        "tests/test_pkg.py": '"""Tests."""\n\nimport pkg\n\n\ndef test_import() -> None:\n    """Import module."""\n    assert pkg\n',
    }

    assert run_max_lint(tmp_path, files, monkeypatch, capfd, "mutate")[0] == 0


@pytest.mark.parametrize(
    ("subdir", "initial_files", "git_config", "updated_files", "expected_target"),
    [
        (
            ".",
            {**BASE_FILES, "src/pkg/untouched.py": AND_MODULE},
            {},
            {
                "src/pkg/__init__.py": AND_MODULE.replace("both", "both_updated"),
                "tests/test_pkg.py": FULL_AND_TEST.replace("both", "both_updated"),
            },
            "src/pkg/__init__.py",
        ),
        (
            "subpkg",
            {**{f"subpkg/{name}": content for name, content in BASE_FILES.items()}, "subpkg/src/pkg/untouched.py": AND_MODULE},
            {},
            {
                "src/pkg/__init__.py": AND_MODULE.replace("both", "both_updated"),
                "tests/test_pkg.py": FULL_AND_TEST.replace("both", "both_updated"),
            },
            "src/pkg/__init__.py",
        ),
        (
            "subpkg",
            {**{f"subpkg/{name}": content for name, content in BASE_FILES.items()}, "subpkg/src/pkg/untouched.py": AND_MODULE},
            {"diff.relative": "true"},
            {
                "src/pkg/__init__.py": AND_MODULE.replace("both", "both_updated"),
                "tests/test_pkg.py": FULL_AND_TEST.replace("both", "both_updated"),
            },
            "src/pkg/__init__.py",
        ),
        (
            ".",
            {
                "pyproject.toml": BASE_PYPROJECT,
                "src/pkg/__init__.py": '"""Package."""\n',
                "src/pkg/café.py": AND_MODULE,
                "tests/test_pkg.py": FULL_AND_TEST.replace("from pkg import both", "from pkg.café import both"),
            },
            {},
            {
                "src/pkg/café.py": AND_MODULE.replace("both", "both_updated"),
                "tests/test_pkg.py": FULL_AND_TEST.replace("from pkg import both", "from pkg.café import both_updated").replace(
                    "both(",
                    "both_updated(",
                ),
            },
            "src/pkg/café.py",
        ),
    ],
    ids=["repo-root", "monorepo-subdir", "monorepo-diff-relative", "non-ascii-filename"],
)
def test_mutate_diff_resolves_changed_mutable_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    subdir: str,
    initial_files: dict[str, str],
    git_config: dict[str, str],
    updated_files: dict[str, str],
    expected_target: str,
) -> None:
    """
    ``--diff HEAD`` resolves changed files under ``paths`` from git root across subdirectories, ``diff.relative``, and non-ASCII names.

    :param tmp_path: Git repository root directory.
    :param monkeypatch: Changes working directory to the project directory.
    :param capfd: Captures tool output.
    :param subdir: Subdirectory relative to ``tmp_path`` holding ``pyproject.toml``.
    :param initial_files: Initial committed repository files.
    :param git_config: Git configuration entries applied before running ``max-lint``.
    :param updated_files: Modified files written under the project directory before running ``--diff HEAD``.
    :param expected_target: Single file path relative to the project directory expected in ``gremlins.json``.
    """
    _init_git_repo(tmp_path, initial_files)

    for key, value in git_config.items():
        subprocess.run(["git", "config", key, value], cwd=tmp_path, check=True, capture_output=True, text=True)

    project = tmp_path / subdir
    exit_code, _ = run_max_lint(project, updated_files, monkeypatch, capfd, "mutate", "--diff", "HEAD")
    report = json.loads((project / REPORT_PATH).read_text(encoding="utf-8"))

    assert exit_code == 0
    assert list(report["files"]) == [str((project / expected_target).resolve())]


def test_mutate_diff_with_no_changed_mutable_python_files_exits_zero_without_pytest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Non-Python, excluded, and test-path changes under ``--diff`` print one line and skip pytest.

    :param tmp_path: Project directory with a real git repository.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    pyproject = (
        '[tool.max-lint]\npaths = ["."]\ntest-paths = ["tests"]\nexclude = ["generated"]\n'
        '\n[tool.pytest.ini_options]\npythonpath = ["."]\n'
    )
    _init_git_repo(
        tmp_path,
        {
            "pyproject.toml": pyproject,
            "pkg.py": AND_MODULE,
            "generated/skip.py": AND_MODULE,
            "tests/test_pkg.py": FULL_AND_TEST,
            "README.md": "# Hi\n",
        },
    )
    (tmp_path / "README.md").write_text("# Updated\n")
    (tmp_path / "generated/skip.py").write_text(AND_MODULE + "\n")
    (tmp_path / "tests/test_pkg.py").write_text(FULL_AND_TEST + "\n")
    monkeypatch.chdir(tmp_path)

    exit_code = main(["mutate", "--diff", "HEAD"])
    captured = capfd.readouterr()

    assert exit_code == 0
    assert captured.out == "max-lint: no Python files under 'paths' changed against 'HEAD'.\n"
    assert not (tmp_path / REPORT_PATH).exists()


def test_bare_and_test_commands_never_run_mutation_testing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """
    Bare ``max-lint``, ``max-lint lint``, and ``max-lint test`` never invoke mutation testing.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures tool output.
    """
    pyproject = BASE_PYPROJECT.replace('test-paths = ["tests"]', 'test-paths = ["tests"]\ncoverage-source = ["src/pkg"]')
    files = {**BASE_FILES, "pyproject.toml": pyproject}

    with patch("max_lint.cli.run_mutate") as mocked_mutate:
        for args in ([], ["lint"], ["test"]):
            assert run_max_lint(tmp_path, files, monkeypatch, capfd, *args)[0] == 0

    mocked_mutate.assert_not_called()


@pytest.mark.parametrize(
    ("summary", "fail_under", "expected_code", "err_fragment"),
    [
        (
            {"total": 2, "zapped": 2, "survived": 0, "timeout": 0, "error": 1, "pardoned": 0, "percentage": 100.0},
            0.0,
            1,
            "1 error(s) and 0 timeout(s)",
        ),
        (
            {"total": 2, "zapped": 1, "survived": 0, "timeout": 1, "error": 0, "pardoned": 0, "percentage": 100.0},
            0.0,
            1,
            "0 error(s) and 1 timeout(s)",
        ),
        (
            {"total": 2, "zapped": 1, "survived": 1, "timeout": 0, "error": 0, "pardoned": 0, "percentage": 100.0},
            100.0,
            1,
            "1 survived",
        ),
    ],
    ids=["error-ignores-floor", "timeout-ignores-floor", "survived-at-100"],
)
def test_run_mutate_enforces_errors_timeouts_and_survivors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    summary: dict[str, int | float],
    fail_under: float,
    expected_code: int,
    err_fragment: str,
) -> None:
    """
    Errors, timeouts, and any survivor at floor 100 fail regardless of ``percentage``.

    :param tmp_path: Project directory holding ``coverage/gremlins/gremlins.json``.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capsys: Captures stderr diagnostics.
    :param summary: Summary dictionary written to ``gremlins.json``.
    :param fail_under: Mutation score floor passed to ``run_mutate``.
    :param expected_code: Expected return code.
    :param err_fragment: Expected substring in stderr.
    """
    report = tmp_path / REPORT_PATH
    report.parent.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    def _write_report(*_args: object, **_kwargs: object) -> MagicMock:
        report.write_text(json.dumps({"summary": summary}), encoding="utf-8")
        return MagicMock(returncode=0)

    with patch("max_lint.mutate.subprocess.run", side_effect=_write_report):
        code = run_mutate(["pytest"], fail_under)

    assert code == expected_code
    assert err_fragment in capsys.readouterr().err


@pytest.mark.parametrize(
    ("returncode", "report_content", "err_fragment"),
    [
        (
            1,
            '{"summary": {"total": 1, "zapped": 1, "survived": 0, "timeout": 0, "error": 0, "pardoned": 0, "percentage": 100.0}}',
            "",
        ),
        (0, None, "could not be read"),
        (0, "{bad json", "is not valid JSON"),
        (0, "[1, 2]", "missing a 'summary' object"),
        (0, '{"summary": {"total": true}}', "invalid summary field 'total'"),
        (
            0,
            '{"summary": {"total": 1, "zapped": 1, "survived": 0, "timeout": 0, "error": 0, "pardoned": 0, "percentage": NaN}}',
            "invalid summary field 'percentage'",
        ),
        (
            0,
            f'{{"summary": {{"total": 1, "zapped": 1, "survived": 0, "timeout": 0, "error": 0, "pardoned": 0, "percentage": {"1" + "0" * 399}}}}}',
            "invalid summary field 'percentage'",
        ),
    ],
    ids=[
        "pytest-nonzero",
        "missing-report-and-stale-unlinked",
        "invalid-json",
        "non-dict-payload",
        "bool-count",
        "nan-percentage",
        "oversized-int-percentage",
    ],
)
def test_run_mutate_handles_pytest_and_report_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    returncode: int,
    report_content: str | None,
    err_fragment: str,
) -> None:
    """
    Stale reports are unlinked before pytest runs, and missing or malformed JSON exits 1.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capsys: Captures stderr diagnostics.
    :param returncode: Return code from the mocked pytest process.
    :param report_content: Report text written during the run, or ``None`` to write nothing.
    :param err_fragment: Expected substring on stderr.
    """
    report = tmp_path / REPORT_PATH
    report.parent.mkdir(parents=True)
    report.write_text(
        '{"summary": {"total": 1, "zapped": 1, "survived": 0, "timeout": 0, "error": 0, "pardoned": 0, "percentage": 100.0}}',
    )
    monkeypatch.chdir(tmp_path)

    def _fake_run(*_args: object, **_kwargs: object) -> MagicMock:
        if report_content is not None:
            report.write_text(report_content, encoding="utf-8")

        return MagicMock(returncode=returncode)

    with patch("max_lint.mutate.subprocess.run", side_effect=_fake_run):
        code = run_mutate(["pytest"], 100.0)

    assert code == 1
    assert not (report_content is None and report.exists())
    assert err_fragment in capsys.readouterr().err


@pytest.mark.parametrize(
    ("args", "extra_files", "err_fragment"),
    [
        (["mutate", "src/pkg/__init__.py", "--diff", "HEAD"], {}, "cannot be used together"),
        (["mutate", "src/missing.py"], {}, "does not exist"),
        (["mutate", "src/a,b.py"], {"src/a,b.py": ""}, "contains ','"),
        (["mutate", "--tests", "tests/missing.py"], {}, "does not exist"),
        (["mutate", "--diff", ""], {}, "non-empty git ref"),
        (["mutate", "--diff=-bad"], {}, "non-empty git ref"),
        (["mutate", "--diff", "nonexistent-ref"], {}, "git diff against 'nonexistent-ref' failed"),
        (["mutate", "--fail-under", "-1"], {}, "must be a finite number"),
        (["mutate", "--fail-under", "101"], {}, "must be a finite number"),
        (["mutate", "--fail-under", "nan"], {}, "must be a finite number"),
        (["mutate", "--fail-under", "inf"], {}, "must be a finite number"),
        (["mutate", "--fail-under", "1" + "0" * 399], {}, "must be a finite number"),
        (["mutate"], {"pyproject.toml": '[tool.max-lint]\npaths = ["src"]\n'}, "'test-paths' in [tool.max-lint] is empty"),
        (
            ["mutate"],
            {"pyproject.toml": '[tool.max-lint]\npaths = ["src/a,b.py"]\ntest-paths = ["tests"]\n', "src/a,b.py": ""},
            "contains ','",
        ),
    ],
    ids=[
        "paths-and-diff",
        "missing-path",
        "comma-in-path",
        "missing-tests",
        "empty-diff",
        "dash-diff",
        "bad-git-ref",
        "negative-fail-under",
        "over-100-fail-under",
        "nan-fail-under",
        "inf-fail-under",
        "oversized-int-fail-under",
        "empty-test-paths",
        "comma-in-config-paths",
    ],
)
def test_mutate_configuration_errors_exit_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    args: list[str],
    extra_files: dict[str, str],
    err_fragment: str,
) -> None:
    """
    Invalid CLI flags, target paths, test paths, and git refs exit 2 with a one-line message.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    :param capfd: Captures output.
    :param args: CLI arguments passed to ``main``.
    :param extra_files: Files overriding ``BASE_FILES``.
    :param err_fragment: Substring expected in output.
    """
    exit_code, output = run_max_lint(tmp_path, {**BASE_FILES, **extra_files}, monkeypatch, capfd, *args)

    assert exit_code == 2
    assert err_fragment in output
    assert output.count("\n") == 1


def test_mutate_diff_edge_cases_and_exclude_patterns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Cover ``--diff`` stat deduplication, comma guard, git launch failure, and exclude pattern normalization.

    :param tmp_path: Project directory under test.
    :param monkeypatch: Changes working directory to ``tmp_path``.
    """
    write_files(tmp_path, {**BASE_FILES, "src/pkg/a,b.py": AND_MODULE})
    os.link(tmp_path / "src/pkg/__init__.py", tmp_path / "src/pkg/hardlink.py")
    monkeypatch.chdir(tmp_path)

    with patch("max_lint.mutate.subprocess.run", side_effect=FileNotFoundError("git")):
        with pytest.raises(ConfigError, match="could not run"):
            mutate_command(Config(["src"], ["tests"], [], [], [], {}, []), tmp_path, diff="HEAD")

    with patch(
        "max_lint.mutate.subprocess.run",
        side_effect=[
            MagicMock(returncode=0, stdout=f"{tmp_path}\n"),
            MagicMock(returncode=0, stdout="src/pkg/__init__.py\0src/pkg/hardlink.py\0\0"),
        ],
    ):
        command = mutate_command(
            Config(["src"], ["tests", "../outside_tests"], ["./gen/", "src/v/*", "src/keep/**", "/"], [], [], {}, []),
            tmp_path,
            diff="HEAD",
            tests=[str(tmp_path / "tests")],
            no_cache=True,
        )

    assert "--gremlin-cache" not in command
    assert f"--rootdir={tmp_path.resolve()}" in command
    assert "--gremlin-targets=src/pkg/__init__.py" in command
    assert "--gremlin-exclude=**/gen/**" in command
    assert "--gremlin-exclude=src/v/**" in command
    assert "--gremlin-exclude=src/keep/**" in command
    assert "--gremlin-exclude=/" in command
    assert "--gremlin-exclude=tests/**" in command
    assert str(tmp_path / "tests") in command

    with patch(
        "max_lint.mutate.subprocess.run",
        side_effect=[
            MagicMock(returncode=0, stdout=f"{tmp_path}\n"),
            MagicMock(returncode=0, stdout="src/pkg/a,b.py\0"),
        ],
    ):
        with pytest.raises(ConfigError, match="contains ','"):
            mutate_command(Config(["src"], ["tests"], [], [], [], {}, []), tmp_path, diff="HEAD")
