"""Command line entry point for max-lint."""

import argparse
import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from max_lint.config import ConfigError, load_config, validate_fail_under
from max_lint.lint import TOOL_ENVIRONMENT, lint_commands
from max_lint.mutate import mutate_command, run_mutate
from max_lint.pytest_step import FAIL_UNDER, pytest_command, run_tests


def run_commands(commands: list[list[str]]) -> int:
    """
    Run each command in order, stopping at the first one that fails.

    :param commands: argument lists to run from the current directory.
    :return: 0 when every command succeeds, otherwise 1.
    """
    for command in commands:
        if subprocess.run(command, check=False, env={**os.environ, **TOOL_ENVIRONMENT}).returncode != 0:
            return 1

    return 0


def _build_parser() -> argparse.ArgumentParser:
    """
    Build the top-level CLI parser and its subcommands.

    :return: configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="max-lint",
        description="Run black, isort, flake8, mypy and pytest with a single shared configuration.",
    )

    parser.add_argument("--version", action="version", version=f"%(prog)s {version('max-lint')}")
    parser.add_argument("--check", action="store_true", help="check formatting and blank-line spacing without rewriting files")
    subcommands = parser.add_subparsers(dest="command")

    lint_parser = subcommands.add_parser(
        "lint",
        help="format, add trailing commas and blank-line spacing, then check with flake8, suite checks and mypy",
    )

    lint_parser.add_argument(
        "--check",
        action="store_true",
        default=argparse.SUPPRESS,
        help="check formatting and blank-line spacing without rewriting files",
    )

    subcommands.add_parser("test", help=f"run pytest with branch coverage and a {FAIL_UNDER}%% floor")
    mutate_parser = subcommands.add_parser("mutate", help="run mutation testing with pytest-gremlins")
    mutate_parser.add_argument("paths", nargs="*", help="source files or directories to mutate")
    mutate_parser.add_argument("--diff", default=None, help="mutate only Python files under 'paths' changed against REF")

    mutate_parser.add_argument(
        "--tests",
        action="append",
        default=None,
        dest="tests",
        help="test file or directory to run (repeatable; overrides 'test-paths')",
    )

    mutate_parser.add_argument(
        "--fail-under",
        type=float,
        default=None,
        help="minimum mutation score percentage required (overrides 'mutate-fail-under')",
    )

    mutate_parser.add_argument("--no-cache", action="store_true", help="disable incremental mutation caching")

    return parser


def main(argv: list[str] | None = None) -> int:
    """
    Run the ``max-lint`` command.

    :param argv: arguments to parse; defaults to ``sys.argv[1:]``.
    :return: the process exit code: 0 on success, 1 when a tool fails, 2 on a configuration error.
    """
    arguments = _build_parser().parse_args(argv)

    with tempfile.TemporaryDirectory() as scratch_directory:
        scratch = Path(scratch_directory)
        lint = arguments.command in (None, "lint")
        test = arguments.command in (None, "test")
        mutate = arguments.command == "mutate"
        mutate_cmd: list[str] = []
        fail_under = 0.0

        try:
            config = load_config(Path("pyproject.toml"))
            commands = lint_commands(config, check=arguments.check, scratch=scratch) if lint else []
            test_command = pytest_command(config, scratch) if test else []

            if mutate:
                fail_under = (
                    validate_fail_under(arguments.fail_under, "'--fail-under'")
                    if arguments.fail_under is not None
                    else config.mutate_fail_under
                )

                mutate_cmd = mutate_command(
                    config,
                    scratch,
                    paths=arguments.paths,
                    diff=arguments.diff,
                    tests=arguments.tests,
                    no_cache=arguments.no_cache,
                )
        except ConfigError as error:
            print(f"max-lint: {error}", file=sys.stderr)

            return 2

        if mutate:
            return run_mutate(mutate_cmd, fail_under)

        if run_commands(commands) != 0:
            return 1

        return run_tests(test_command, scratch) if test else 0
