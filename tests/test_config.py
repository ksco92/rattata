"""Tests for loading the [tool.max-lint] table."""

from pathlib import Path

import pytest

from max_lint.config import Config, ConfigError, load_config


def write_pyproject(root: Path, text: str) -> Path:
    """
    Write ``pyproject.toml`` under ``root`` with ``src`` and ``tests`` directories beside it.

    :param root: Directory the project is created in.
    :param text: Contents of the ``pyproject.toml``.
    :return: Path of the written ``pyproject.toml``.
    """
    (root / "src").mkdir()
    (root / "tests").mkdir()
    pyproject = root / "pyproject.toml"
    pyproject.write_text(text)

    return pyproject


def test_load_config_reads_every_key(tmp_path: Path) -> None:
    """
    A path may point outside the project directory.

    :param tmp_path: Directory holding the project and a shared directory beside it.
    """
    (tmp_path / "shared").mkdir()
    project = tmp_path / "project"
    project.mkdir()
    pyproject = write_pyproject(
        project,
        """
[project]
requires-python = ">=3.12"

[tool.max-lint]
paths = ["src", "../shared"]
test-paths = ["tests"]
exclude = ["generated", "src/vendored/*"]
coverage-source = ["src", "shared"]
coverage-omit = ["*/generated.py"]
per-file-ignores = { "src/legacy/*" = ["D100", "D103"] }
mutate-fail-under = 85.5
""",
    )

    assert load_config(pyproject) == Config(
        paths=["src", "../shared"],
        test_paths=["tests"],
        exclude=["generated", "src/vendored/*"],
        coverage_source=["src", "shared"],
        coverage_omit=["*/generated.py"],
        per_file_ignores={"src/legacy/*": ["D100", "D103"]},
        black_target_versions=["py312", "py313", "py314", "py315"],
        mutate_fail_under=85.5,
    )


def test_load_config_defaults_optional_keys(tmp_path: Path) -> None:
    """
    Without requires-python black gets no target version.

    :param tmp_path: Project directory the fixture files are written to.
    """
    pyproject = write_pyproject(tmp_path, '[tool.max-lint]\npaths = ["src"]\n')

    assert load_config(pyproject) == Config(
        paths=["src"],
        test_paths=[],
        exclude=[],
        coverage_source=[],
        coverage_omit=[],
        per_file_ignores={},
        black_target_versions=[],
        mutate_fail_under=100.0,
    )


def test_load_config_without_pyproject_names_the_file(tmp_path: Path) -> None:
    """
    Point at a directory with no pyproject.toml.

    :param tmp_path: Directory that holds no ``pyproject.toml``.
    """
    with pytest.raises(ConfigError, match="pyproject.toml not found"):
        load_config(tmp_path / "pyproject.toml")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[tool.max-lint\n", "is not valid TOML"),
        ("[tool.black]\nline-length = 100\n", r"no \[tool.max-lint\] table"),
        ('[tool.max-lint]\npaths = ["src"]\nfail-under = 90\n', "unknown key 'fail-under'"),
        ('[tool.max-lint]\npaths = ["src"]\n"a\\nb" = 1\n', r"unknown key 'a\\nb' in"),
        ('[tool.max-lint]\ntest-paths = ["tests"]\n', "missing 'paths'"),
        ('[tool.max-lint]\npaths = "src"\n', "'paths' in .* must be a list of non-empty strings"),
        ("[tool.max-lint]\npaths = []\n", "'paths' in .* is empty"),
        ('[tool.max-lint]\npaths = ["src"]\ntest-paths = "tests"\n', "'test-paths' in .* must be a list of non-empty strings"),
        ('[tool.max-lint]\npaths = ["src"]\nexclude = ["build", 1]\n', "'exclude' in .* must be a list of non-empty strings"),
        (
            '[tool.max-lint]\npaths = ["src"]\ncoverage-source = "src"\n',
            "'coverage-source' in .* must be a list of non-empty strings",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\ncoverage-omit = ["", "a"]\n',
            "'coverage-omit' in .* must be a list of non-empty strings",
        ),
        ('[tool.max-lint]\npaths = ["src"]\nper-file-ignores = ["D100"]\n', "'per-file-ignores' in .* must be a table"),
        (
            '[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "a.py" = "D100" }\n',
            "'per-file-ignores' in .* must be a table",
        ),
        ('[tool.max-lint]\npaths = ["src", "lib"]\n', "'paths' in .* lists 'lib', which does not exist"),
        ('[tool.max-lint]\npaths = ["src"]\ntest-paths = ["test"]\n', "'test-paths' in .* lists 'test', which does not exist"),
        ('[project]\nrequires-python = 3.13\n\n[tool.max-lint]\npaths = ["src"]\n', "'requires-python' in .* must be a string"),
        ('tool = "x"\n', "'tool' in pyproject.toml must be a table"),
        ('[tool]\nmax-lint = ["src"]\n', r"'max-lint' in \[tool\] must be a table"),
        ("[tool]\nmax-lint = 3\n", r"'max-lint' in \[tool\] must be a table"),
        (
            '[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "/src/top.py" = ["D100"] }\n',
            "glob '/src/top.py', which matches no file",
        ),
        ('[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "src/" = ["D100"] }\n', "glob 'src/', which matches no file"),
        (
            '[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "/a\\nb" = ["D100"] }\n',
            r"glob '/a\\nb', which matches no file",
        ),
        ('[tool.max-lint]\npaths = ["src", "no\\nsuch"]\n', r"'paths' in .* lists 'no\\nsuch', which does not exist"),
        ('project = "x"\n\n[tool.max-lint]\npaths = ["src"]\n', "'project' in pyproject.toml must be a table"),
        ('[tool.max-lint]\npaths = [""]\n', "'paths' in .* must be a list of non-empty strings"),
        ('[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "" = ["D100"] }\n', "'per-file-ignores' in .* must be a table"),
        (
            '[tool.max-lint]\npaths = ["src"]\nper-file-ignores = { "src/a.py" = ["D100: x"] }\n',
            "'per-file-ignores' in .* must be a table",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = true\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = "90"\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = -0.1\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = 100.1\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = nan\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = inf\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            '[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = -inf\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
        (
            f'[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = {"1" + "0" * 399}\n',
            "'mutate-fail-under' in .* must be a finite number between 0 and 100",
        ),
    ],
)
def test_load_config_rejects_invalid_settings(tmp_path: Path, text: str, message: str) -> None:
    """
    Each message names the offending key or table.

    :param tmp_path: Project directory the fixture files are written to.
    :param text: Contents of the ``pyproject.toml`` under test.
    :param message: Pattern the error message must match.
    """
    pyproject = write_pyproject(tmp_path, text)

    with pytest.raises(ConfigError, match=message):
        load_config(pyproject)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0", 0.0), ("100", 100.0), ("95.5", 95.5)],
    ids=["zero", "hundred", "fraction"],
)
def test_load_config_accepts_mutate_fail_under_boundaries(tmp_path: Path, raw: str, expected: float) -> None:
    """
    ``mutate-fail-under`` accepts 0, 100, and fractional values as floats.

    :param tmp_path: Project directory the fixture files are written to.
    :param raw: TOML literal value under test.
    :param expected: Expected float stored on ``Config``.
    """
    pyproject = write_pyproject(tmp_path, f'[tool.max-lint]\npaths = ["src"]\nmutate-fail-under = {raw}\n')

    assert load_config(pyproject).mutate_fail_under == expected


@pytest.mark.parametrize(
    "key",
    [
        "disallow_untyped_defs",
        "allow_untyped_defs",
        "no_disallow_untyped_defs",
        "warn_redundant_casts",
        "no_warn_redundant_casts",
        "no_implicit_optional",
        "implicit_optional",
        "disallow_any_unimported",
        "allow_any_unimported",
        "no_disallow_any_unimported",
        "disallow_any_generics",
        "allow_any_generics",
        "no_disallow_any_generics",
        "disallow_any_explicit",
        "allow_any_explicit",
        "no_disallow_any_explicit",
        "warn_return_any",
        "no_warn_return_any",
    ],
)
@pytest.mark.parametrize(
    ("text", "place"),
    [
        ("[tool.mypy]\n{key} = false\n", r"\[tool.mypy\]"),
        (
            '[[tool.mypy.overrides]]\nmodule = ["a.*", "b"]\n{key} = false\n',
            r"\[\[tool.mypy.overrides\]\] for module \['a.\*', 'b'\]",
        ),
        (
            '[tool.mypy]\nplugins = []\n\n[[tool.mypy.overrides]]\nmodule = "c"\n{key} = true\n',
            r"\[\[tool.mypy.overrides\]\] for module 'c'",
        ),
    ],
    ids=["table", "override-list", "override-after-table"],
)
def test_load_config_rejects_locked_mypy_keys(tmp_path: Path, key: str, text: str, place: str) -> None:
    """
    A locked mypy key, in any spelling mypy accepts, is rejected with the key and where it was set.

    :param tmp_path: Project directory the fixture files are written to.
    :param key: Locked mypy key the project sets.
    :param text: Settings template the key is formatted into.
    :param place: Pattern for where the message says the key is set.
    """
    pyproject = write_pyproject(tmp_path, '[tool.max-lint]\npaths = ["src"]\n\n' + text.format(key=key))

    with pytest.raises(ConfigError, match=f"'{key}' is set in {place}, but max-lint fixes it"):
        load_config(pyproject)


@pytest.mark.parametrize(
    "text",
    [
        '[tool.max-lint]\npaths = ["src"]\n\n[tool]\nmypy = "strict"\n',
        '[tool.max-lint]\npaths = ["src"]\n\n[tool.mypy]\noverrides = "x"\n',
        '[tool.max-lint]\npaths = ["src"]\n\n[tool.mypy]\noverrides = ["x"]\n',
    ],
)
def test_load_config_rejects_malformed_mypy_tables(tmp_path: Path, text: str) -> None:
    """
    A mypy table or overrides list of the wrong type is a configuration error.

    :param tmp_path: Project directory the fixture files are written to.
    :param text: Contents of the ``pyproject.toml`` with the malformed table.
    """
    pyproject = write_pyproject(tmp_path, text)

    with pytest.raises(ConfigError, match=r"'mypy' in \[tool\] must be a table and its 'overrides' a list of tables"):
        load_config(pyproject)
