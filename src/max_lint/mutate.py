"""Build and run the pytest-gremlins mutation testing command."""

import contextlib
import json
import math
import os
import stat
import subprocess
import sys
from pathlib import Path

from flake8.discover_files import expand_paths  # type: ignore[import-untyped]
from flake8.utils import normalize_paths  # type: ignore[import-untyped]

from max_lint.config import Config, ConfigError
from max_lint.lint import BUNDLED_EXCLUDE

REPORT_PATH = Path("coverage/gremlins/gremlins.json")


def _gremlin_exclude_pattern(pattern: str) -> str:
    """
    Convert a flake8-style exclude pattern to a ``pytest-gremlins`` glob pattern.

    :param pattern: exclude pattern from ``BUNDLED_EXCLUDE`` or ``[tool.max-lint]``.
    :return: glob pattern suitable for ``--gremlin-exclude``.
    """
    cleaned = pattern.replace("\\", "/").rstrip("/")

    while cleaned.startswith("./"):
        cleaned = cleaned[2:]

    if not cleaned:
        return pattern

    if "/" not in cleaned:
        return f"**/{cleaned}/**"

    if cleaned.endswith("/*"):
        return f"{cleaned}*"

    return cleaned if cleaned.endswith("/**") else f"{cleaned}/**"


def _test_path_excludes(test_paths: list[str]) -> list[str]:
    """
    Build root-anchored gremlin exclude globs for configured test paths inside the project directory.

    :param test_paths: configured ``test-paths`` entries.
    :return: exclude globs anchored at the current working directory.
    """
    cwd = Path.cwd()
    excludes: list[str] = []

    for path in test_paths:
        candidate = Path(os.path.abspath(path))

        if candidate.is_relative_to(cwd):
            excludes.append(f"{candidate.relative_to(cwd).as_posix()}/**")

    return excludes


def _mutable_python_files(config: Config) -> dict[tuple[int, int], str]:
    """
    Collect mutable Python files under ``config.paths``, excluding configured and bundled excludes and test paths.

    :param config: project settings.
    :return: mapping of ``(st_dev, st_ino)`` to relative file path.
    """
    found = expand_paths(
        paths=config.paths,
        stdin_display_name="stdin",
        filename_patterns=["*.py"],
        exclude=normalize_paths([*BUNDLED_EXCLUDE, *config.exclude]),
    )
    test_roots = [Path(os.path.abspath(path)) for path in config.test_paths]
    files: dict[tuple[int, int], str] = {}

    for path in sorted(found):
        with contextlib.suppress(OSError):
            status = os.stat(path)
            resolved = Path(os.path.abspath(path))

            if (
                stat.S_ISREG(status.st_mode)
                and path.endswith(".py")
                and not any(resolved.is_relative_to(root) for root in test_roots)
            ):
                files.setdefault((status.st_dev, status.st_ino), os.path.relpath(path))

    return files


def _run_git(args: list[str], diff: str) -> str:
    """
    Run a git subcommand and return stdout, raising ``ConfigError`` on failure.

    :param args: git arguments after ``git``.
    :param diff: git ref named in error messages.
    :return: stdout text from git.
    :raises ConfigError: when git cannot run or exits non-zero.
    """
    try:
        result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    except OSError as error:
        raise ConfigError(f"git diff against {diff!r} could not run: {error}.") from None

    if result.returncode != 0:
        detail = " ".join(result.stderr.split()).rstrip(".") or f"git exited with status {result.returncode}"
        raise ConfigError(f"git diff against {diff!r} failed: {detail}.")

    return result.stdout


def _diff_targets(config: Config, diff: str) -> list[str]:
    """
    Resolve mutable Python files under ``config.paths`` changed against ``diff``.

    :param config: project settings.
    :param diff: git revision or diff target passed to ``--diff``.
    :return: sorted changed file paths, or an empty list when none match.
    :raises ConfigError: when ``diff`` is invalid or ``git diff`` fails.
    """
    if not diff or diff.startswith("-"):
        raise ConfigError(f"'--diff' value {diff!r} must be a non-empty git ref that does not start with '-'.")

    repo_root = Path(_run_git(["rev-parse", "--show-toplevel"], diff).rstrip("\r\n"))
    diff_output = _run_git(["diff", "--no-relative", "-z", "--name-only", "--diff-filter=ACMR", diff, "--"], diff)
    mutable = _mutable_python_files(config)
    matched: dict[tuple[int, int], str] = {}

    for line in diff_output.split("\0"):
        if not line:
            continue

        with contextlib.suppress(OSError):
            status = os.stat(repo_root / line)
            key = (status.st_dev, status.st_ino)

            if stat.S_ISREG(status.st_mode) and key in mutable:
                matched[key] = mutable[key]

    return sorted(matched.values())


def mutate_command(
    config: Config,
    scratch: Path,
    *,
    paths: list[str] | None = None,
    diff: str | None = None,
    tests: list[str] | None = None,
    no_cache: bool = False,
) -> list[str]:
    """
    Return the pytest-gremlins command for the resolved targets and tests, or empty when ``--diff`` matches no files.

    :param config: project settings.
    :param scratch: directory outside the project for pytest's ``--basetemp``; it must outlive the command.
    :param paths: explicit target files or directories, mutually exclusive with ``diff``.
    :param diff: git ref whose changed mutable files under ``config.paths`` are mutated.
    :param tests: explicit test files or directories overriding ``config.test_paths``.
    :param no_cache: omit ``--gremlin-cache`` when True.
    :return: argument list that runs pytest with gremlins enabled, or empty when ``--diff`` matched nothing.
    :raises ConfigError: when targets, ``diff``, or test paths are invalid or mutually exclusive.
    """
    if paths and diff is not None:
        raise ConfigError("positional paths and '--diff' cannot be used together; pass one or the other.")

    if tests is not None:
        for path in tests:
            if not path or not Path(path).exists():
                raise ConfigError(f"test path {path!r} does not exist; pass an existing file or directory.")

        test_paths = tests
    else:
        test_paths = config.test_paths

    if not test_paths:
        raise ConfigError("'test-paths' in [tool.max-lint] is empty; list the test paths or pass '--tests'.")

    if paths:
        for path in paths:
            if not path or not Path(path).exists():
                raise ConfigError(f"target path {path!r} does not exist; pass an existing file or directory.")

        targets = paths
    elif diff is not None:
        targets = _diff_targets(config, diff)

        if not targets:
            print(f"max-lint: no Python files under 'paths' changed against {diff!r}.")

            return []
    else:
        targets = config.paths

    for target in targets:
        if "," in target:
            raise ConfigError(f"target path {target!r} contains ',', which pytest-gremlins splits on; rename it.")

    excludes = [_gremlin_exclude_pattern(pattern) for pattern in (*BUNDLED_EXCLUDE, *config.exclude)]

    if not paths:
        excludes.extend(_test_path_excludes(config.test_paths))

    return [
        sys.executable,
        "-m",
        "pytest",
        f"--rootdir={Path.cwd()}",
        "--import-mode=importlib",
        "--disable-socket",
        "--allow-unix-socket",
        f"--basetemp={scratch / 'pytest-tmp'}",
        "--gremlins",
        "--gremlin-parallel",
        *(["--gremlin-cache"] if not no_cache else []),
        f"--gremlin-targets={','.join(targets)}",
        *(f"--gremlin-exclude={pattern}" for pattern in excludes),
        "--gremlin-report=console,json",
        *(path if os.path.isabs(path) else f"./{path}" for path in test_paths),
    ]


def _read_mutate_summary() -> tuple[dict[str, int], float] | None:
    """
    Read and validate the summary counts and score from ``gremlins.json``.

    :return: ``(counts, percentage)`` when valid, or ``None`` after printing an error.
    """
    try:
        payload = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"max-lint: mutation report {REPORT_PATH} could not be read ({exc}).", file=sys.stderr)
        return None
    except ValueError as exc:
        print(f"max-lint: mutation report {REPORT_PATH} is not valid JSON ({exc}).", file=sys.stderr)
        return None

    summary = payload.get("summary") if isinstance(payload, dict) else None

    if not isinstance(summary, dict):
        print(f"max-lint: mutation report {REPORT_PATH} is missing a 'summary' object.", file=sys.stderr)
        return None

    counts: dict[str, int] = {}

    for key in ("total", "zapped", "survived", "timeout", "error", "pardoned"):
        value = summary.get(key)

        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            print(f"max-lint: mutation report {REPORT_PATH} has invalid summary field {key!r}.", file=sys.stderr)
            return None

        counts[key] = value

    percentage = summary.get("percentage")

    if (
        isinstance(percentage, bool)
        or not isinstance(percentage, (int, float))
        or (isinstance(percentage, float) and not math.isfinite(percentage))
        or not (0 <= percentage <= 100)
    ):
        print(f"max-lint: mutation report {REPORT_PATH} has invalid summary field 'percentage'.", file=sys.stderr)
        return None

    return counts, float(percentage)


def run_mutate(command: list[str], fail_under: float) -> int:
    """
    Run the mutation command and enforce ``fail_under`` and zero errors or timeouts from ``gremlins.json``.

    :param command: argument list from ``mutate_command``, or empty when nothing is selected to mutate.
    :param fail_under: minimum mutation score percentage in ``[0, 100]``.
    :return: 0 when mutation testing passes, otherwise 1.
    """
    if not command:
        return 0

    REPORT_PATH.unlink(missing_ok=True)

    if subprocess.run(command, check=False).returncode != 0:
        return 1

    parsed = _read_mutate_summary()

    if parsed is None:
        return 1

    counts, score = parsed
    total = counts["total"]
    zapped = counts["zapped"]
    survived = counts["survived"]
    timeout = counts["timeout"]
    error = counts["error"]
    pardoned = counts["pardoned"]

    if error > 0 or timeout > 0:
        print(
            f"max-lint: mutation testing failed with {error} error(s) and {timeout} timeout(s) "
            f"({zapped} zapped, {survived} survived, {pardoned} pardoned out of {total}).",
            file=sys.stderr,
        )
        return 1

    effective_total = total - pardoned

    if total > 0 and effective_total > 0 and ((fail_under == 100.0 and survived > 0) or score < fail_under):
        print(
            f"max-lint: mutation score {score:.2f}% is below {fail_under:.2f}% "
            f"({zapped} zapped, {survived} survived, {pardoned} pardoned out of {total}).",
            file=sys.stderr,
        )
        return 1

    return 0
