"""Build the add-trailing-comma, black, isort, spacing, flake8 and mypy commands that apply the bundled style."""

import contextlib
import json
import os
import re
import stat
import sys
from fnmatch import fnmatchcase
from importlib.resources import files
from pathlib import Path

from flake8.discover_files import expand_paths  # type: ignore[import-untyped]
from flake8.utils import normalize_paths  # type: ignore[import-untyped]

from max_lint.config import Config, ConfigError

STYLE = files("max_lint") / "style"
BUNDLED_EXCLUDE = (".git", ".venv")
INIT_CODES = ("D104", "F401")
TEST_CODES = ("D103", "DOC101", "DOC103")
FLAKE8_SEPARATORS = re.compile(r"[\s:,]")
TOOL_ENVIRONMENT = {"DOCUTILSCONFIG": str(STYLE / "docutils.conf"), "PYTHONSAFEPATH": "1"}


def python_files(config: Config) -> list[str]:
    """
    List the Python files under ``paths`` and ``test-paths``, minus the excluded ones.

    :param config: project settings; exclude patterns follow flake8's ``exclude`` matching.
    :return: paths relative to the current directory, sorted, with each file once under the first spelling found and
        entries that do not resolve to a regular file left out.
    :raises ConfigError: when no Python file is left to lint or one of them is the file ``-``.
    """
    found = expand_paths(
        paths=[*config.paths, *config.test_paths],
        stdin_display_name="stdin",
        filename_patterns=["*.py"],
        exclude=normalize_paths([*BUNDLED_EXCLUDE, *config.exclude]),
    )

    spellings: dict[tuple[int, int], str] = {}

    for path in found:
        with contextlib.suppress(OSError):
            status = os.stat(path)

            if stat.S_ISREG(status.st_mode):
                spellings.setdefault((status.st_dev, status.st_ino), os.path.relpath(path))

    result = sorted(spellings.values())

    if not result:
        raise ConfigError(
            "no Python files found under 'paths' and 'test-paths' in [tool.max-lint]; point them at Python sources.",
        )

    if "-" in result:
        raise ConfigError(
            "'-' in [tool.max-lint] names a file that black and flake8 read as standard input; rename the file.",
        )

    return result


def _test_target_set(config: Config, targets: list[str]) -> set[str]:
    """
    Return the subset of ``targets`` that live under ``config.test_paths``.

    :param config: project settings.
    :param targets: paths from ``python_files``.
    :return: relative paths belonging to configured test roots.
    """
    test_roots = [Path(os.path.abspath(path)) for path in config.test_paths]

    return {target for target in targets if any(Path(os.path.abspath(target)).is_relative_to(root) for root in test_roots)}


def per_file_ignores(config: Config, targets: list[str]) -> str:
    """
    Build a flake8 config whose ``per-file-ignores`` name each target exactly, with all of its ignored codes.

    :param config: project settings.
    :param targets: paths from ``python_files``.
    :return: the config file text.
    :raises ConfigError: when a target that needs ignored codes has whitespace, ``:``, ``,`` or a non-UTF-8 name.
    """
    test_targets = _test_target_set(config, targets)
    lines = ["[flake8]", "per-file-ignores ="]

    for target in targets:
        codes = list(INIT_CODES) if os.path.basename(target) == "__init__.py" else []

        if target in test_targets:
            codes.extend(TEST_CODES)

        for glob, entry_codes in config.per_file_ignores.items():
            if fnmatchcase(target, os.path.normpath(glob)):
                codes.extend(entry_codes)

        if not codes:
            continue

        if FLAKE8_SEPARATORS.search(target) or target.encode("utf-8", "replace").decode("utf-8") != target:
            raise ConfigError(
                f"{target!r} needs ignored codes from [tool.max-lint] but flake8 cannot name a path with whitespace, ':', ',' "
                "or a name that is not UTF-8; rename it or add it to 'exclude'.",
            )

        pattern = re.sub(r"([*?[])", r"[\1]", target)
        lines.append(f"    ./{pattern}: {', '.join(dict.fromkeys(codes))}")

    return "\n".join(lines) + "\n"


def lint_commands(config: Config, check: bool, scratch: Path) -> list[list[str]]:
    """
    Return the lint commands in order: black, commas and quiet black in write mode, then isort, spacing, flake8, suite and mypy.

    :param config: project settings.
    :param check: run black, isort and spacing in check mode and leave out add-trailing-comma, so nothing is written.
    :param scratch: directory outside the project for the generated flake8 config, which carries the absolute test paths
        to the ``MXL`` rules; it must outlive the commands.
    :return: one argument list per tool, each run with the current interpreter.
    """
    targets = python_files(config)
    test_target_set = _test_target_set(config, targets)
    test_targets = [target for target in targets if target in test_target_set]
    generated = scratch / "flake8.ini"
    test_paths = json.dumps([os.path.abspath(path) for path in config.test_paths])
    generated.write_text(f"{per_file_ignores(config, targets)}max-lint-test-paths = {test_paths}\n", encoding="utf-8")
    formatters = str(STYLE / "formatters.toml")
    root = Path.cwd()
    black = [sys.executable, "-m", "black", "--config", formatters]
    black += [f"--target-version={version}" for version in config.black_target_versions]
    isort = [sys.executable, "-m", "isort", "--settings-file", formatters, "--src", str(root / "src"), "--src", str(root)]
    spacing = [sys.executable, "-m", "max_lint.spacing"]

    if check:
        black.append("--check")
        isort.append("--check-only")
        spacing.append("--check")

    flake8 = [sys.executable, "-m", "flake8", "--config", str(STYLE / "flake8.ini"), "--append-config", str(generated)]

    commands = [[*command, "--", *targets] for command in (black, isort, spacing, flake8)]

    if not check:
        commands[1:1] = [[sys.executable, "-m", "max_lint.commas", *targets], [*black, "--quiet", "--", *targets]]

    suite = [sys.executable, "-m", "max_lint.suite", "--pyproject", "pyproject.toml", "--", *test_targets]
    mypy = [sys.executable, "-m", "mypy", "--config-file", str(root / "pyproject.toml")]
    mypy += ["--python-executable", sys.executable, "--disallow-untyped-defs", "--warn-redundant-casts", "--no-implicit-optional"]
    mypy += ["--disallow-any-unimported", "--disallow-any-generics", "--disallow-any-explicit", "--warn-return-any"]

    return [*commands, suite, [*mypy, "--", *(f"./{path}" for path in targets)]]
