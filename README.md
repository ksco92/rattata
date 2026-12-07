# max-lint

[![ci](https://github.com/ksco92/rattata/actions/workflows/ci.yml/badge.svg)](https://github.com/ksco92/rattata/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/max-lint)](https://pypi.org/project/max-lint/)

One command that runs black, isort, flake8, mypy and pytest with a single shared configuration.

Status (December 2026): max-lint is published on PyPI. Every tool is pinned to an exact version. The `lint` command runs the formatters and linters with the bundled style, the `test` command runs pytest with branch coverage and a coverage floor, the `mutate` command runs mutation testing with pytest-gremlins, and a bare `max-lint` runs `lint` and `test`.

- Formatting: black and isort at line length 130, `add-trailing-comma`, and `MXL025` blank-line spacing.
- Linting and docstrings: flake8, Sphinx `pydoclint`, `self: Self` / `cls: type[Self]`, and bundled rules `MXL001`–`MXL029`.
- Types, tests and mutation: locked mypy flags including `disallow_untyped_defs` and `disallow_any_explicit`, pytest with network sockets disabled and a 95% branch coverage floor, and `max-lint mutate` with a default 100% floor.

In CI, `uv run max-lint --check` runs all lint, type and test checks without rewriting files.

## Contents

- [Install](#install)
- [Usage](#usage)
- [Adopting in an existing project](#adopting-in-an-existing-project)
- [Configuration](#configuration)
- [Bundled style](#bundled-style)
- [Project mypy and pytest settings](#project-mypy-and-pytest-settings)
- [Commands and exit codes](#commands-and-exit-codes)
- [Known limitations](#known-limitations)
- [Contributing](#contributing)
- [License](#license)

## Install

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/). Add max-lint to a project as a development dependency, from a directory whose `pyproject.toml` has a `[project]` table with `name` and `version`:

```sh
uv add --dev max-lint
```

Release notes are in [CHANGELOG.md](https://github.com/ksco92/rattata/blob/main/CHANGELOG.md).

## Usage

A project declares what it owns in a `[tool.max-lint]` table of its `pyproject.toml`. Run the commands with `uv run` from the directory that holds `pyproject.toml`. This project, with max-lint added as above; the second block holds three files, each starting at its `# path` comment:

```toml
# pyproject.toml
[project]
name = "inventory"
version = "0.1.0"
requires-python = ">=3.13"

[tool.max-lint]
paths = ["src"]
test-paths = ["tests"]
coverage-source = ["src/inventory"]

[tool.pytest.ini_options]
pythonpath = ["src"]
```

```python
# src/inventory/__init__.py
"""Inventory tracking."""


# src/inventory/stock.py
"""Stock levels per item."""


def restock(levels: dict[str, int], item: str, count: int) -> dict[str, int]:
    """
    Return a copy of ``levels`` with ``count`` more of ``item``.

    :param levels: current stock per item.
    :return: the updated stock.
    """
    return {**levels, item: levels.get(item, 0)+count}


# tests/test_stock.py
"""Tests for stock levels."""

from inventory.stock import restock


def test_restock_adds_to_existing_item() -> None:
    """Restocking an item adds to its count."""
    assert restock({'apple': 1}, 'apple', 2) == {'apple': 3}
```

`max-lint lint --check` on the example; black lists its files in no fixed order:

```console
$ uv run max-lint lint --check
would reformat src/inventory/stock.py
would reformat tests/test_stock.py

Oh no! 💥 💔 💥
2 files would be reformatted, 1 file would be left unchanged.
```

`max-lint lint` rewrites the files and then reports what is left:

```console
$ uv run max-lint lint
reformatted src/inventory/stock.py
reformatted tests/test_stock.py

All done! ✨ 🍰 ✨
2 files reformatted, 1 file left unchanged.
src/inventory/stock.py:4:1: DOC101 Function `restock`: Docstring contains fewer arguments than in function signature.
src/inventory/stock.py:4:1: DOC103 Function `restock`: Docstring arguments are different from function arguments. (Or could be other formatting issues: https://jsh9.github.io/pydoclint/violation_codes.html#notes-on-doc103 ). Arguments in the function signature but not in the docstring: [count: int, item: str].
```

Once flake8 and the suite checks pass, mypy runs last. `src/inventory/__init__.py` and `tests/test_stock.py` stay as the previous command left them, `src/inventory/stock.py` gets the completed `restock` docstring, and `src/inventory/report.py` is added and passes a string where `restock` expects an int:

```python
# src/inventory/stock.py
"""Stock levels per item."""


def restock(levels: dict[str, int], item: str, count: int) -> dict[str, int]:
    """
    Return a copy of ``levels`` with ``count`` more of ``item``.

    :param levels: current stock per item.
    :param item: the item to restock.
    :param count: how many to add.
    :return: the updated stock.
    """
    return {**levels, item: levels.get(item, 0) + count}


# src/inventory/report.py
"""Stock report."""

from inventory.stock import restock


def weekly_delivery() -> dict[str, int]:
    """
    Return the stock after the weekly delivery.

    :return: the updated stock.
    """
    return restock({"apple": 1}, "apple", "3")
```

the same command ends in mypy:

```console
$ uv run max-lint lint
All done! ✨ 🍰 ✨
4 files left unchanged.
src/inventory/report.py:12: error: Argument 3 to "restock" has incompatible type "str"; expected "int"  [arg-type]
Found 1 error in 1 file (checked 4 source files)
```

`max-lint test` runs pytest over `test-paths` and measures `coverage-source` with branch coverage. Delete `src/inventory/report.py` from the example above, which leaves `stock.py` as completed there, and the tests pass:

```console
$ uv run max-lint test
============================= test session starts ==============================
platform <platform> -- Python <python>, pytest-<version>, pluggy-<version>
rootdir: <project>
configfile: pyproject.toml
plugins: platformdirs-<version>, gremlins-<version>, cov-<version>, socket-<version>
collected 1 item

tests/test_stock.py .                                                    [100%]

================================ tests coverage ================================
_______________ coverage: platform <platform>, python <python-build> _______________

Name                        Stmts   Miss Branch BrPart    Cover   Missing
-------------------------------------------------------------------------
src/inventory/__init__.py       0      0      0      0  100.00%
src/inventory/stock.py          2      0      0      0  100.00%
-------------------------------------------------------------------------
TOTAL                           2      0      0      0  100.00%
Coverage JSON written to file <tmp>/coverage.json
Required test coverage of 95% reached. Total coverage: 100.00%
============================== 1 passed in <seconds>s ===============================
```

The output shows `<project>` for the project directory, `<tmp>` for a temporary directory, `<platform>` for the operating system, `<python>` for the Python version, `<python-build>` for the Python version with its release level, `<version>` for the version of the package named before it, and `<seconds>` for the run time. Coverage writes its data file, `.coverage`, to the project directory.

A bare `max-lint` on the example project as it was for the passing test run prints the lint tools' results first, followed by the pytest output shown above:

```console
$ uv run max-lint
All done! ✨ 🍰 ✨
3 files left unchanged.
Success: no issues found in 3 source files
```

`max-lint mutate` runs mutation testing over `paths` against `test-paths`. Commit the passing project above, append `is_low` to `src/inventory/stock.py`, update `tests/test_stock.py` to `from inventory.stock import is_low, restock`, and append `test_is_low_below_minimum`:

```python
# src/inventory/stock.py (append)
def is_low(count: int, minimum: int) -> bool:
    """
    Return whether ``count`` is below ``minimum``.

    :param count: current stock count.
    :param minimum: minimum required stock.
    :return: True when stock is below ``minimum``.
    """
    return count < minimum

# tests/test_stock.py (append)
def test_is_low_below_minimum() -> None:
    """Counts below the minimum trigger an alert."""
    assert is_low(2, 5) is True
```

```console
$ uv run max-lint mutate --diff HEAD
  <project>/src/inventory/stock.py:24 < to <=              (comparison)
max-lint: mutation score 80.00% is below 100.00% (4 zapped, 1 survived, 0 pardoned out of 5).
```

Adding `assert is_low(5, 5) is False` kills the survivor and `max-lint mutate --diff HEAD` exits 0 (`5/5` zapped).

## Adopting in an existing project

A first run on code written to another style usually meets three things:
- Trailing commas: `max-lint lint` adds the missing ones, so the first run rewrites many files. `max-lint lint --check` reports them through flake8 as `C81x` findings once black accepts every file, and stops at black with `would reformat <file>` before that. The shapes that write mode leaves for hand-fixing are under [Known limitations](#known-limitations).
- Libraries without type information: mypy reports `error: Skipping analyzing "boto3": module is installed, but missing library stubs or py.typed marker  [import-untyped]`. Add the library's stub package to the project's dev dependencies, with the extras for the services in use and at the version of the project's `boto3`, for example `uv add --dev "boto3-stubs[s3]==1.44.4"` for boto3 1.44.4. mypy then checks every call into the library, such as `Argument "Bucket" to "create_bucket" of "S3Client" has incompatible type "int"; expected "str"  [arg-type]`.
  - `ignore_missing_imports = true` in `[tool.mypy]` hides the message instead, but everything imported from the library becomes `Any`: its calls go unchecked and annotations that use its types are reported as `no-any-unimported`.
- Methods and tests: flake8 reports `ANN101` and `ANN102` on a `self` or `cls` without an annotation, so write `self: Self` and `cls: type[Self]` with `Self` from `typing`. Test functions need `-> None` (`ANN201`), while `D103`, `DOC101` and `DOC103` are ignored under `test-paths` so tests may omit docstrings and never document fixtures as `:param:` lines (`MXL022`); `MXL009` and `MXL013` skip files under `test-paths`, and `MXL010`–`MXL012`, `MXL020`–`MXL022`, `MXL024` and `MXL026`–`MXL028` apply only to `test-paths` (see [Bundled style](#bundled-style) for suite and lockfile checks).

## Configuration

The `[tool.max-lint]` table takes these keys and no others:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `paths` | list of strings | yes | Source paths to format, lint, type-check and mutate (default targets for `max-lint mutate`, and the scope intersected by `--diff`); a file named `-` in the project root, listed here or in `test-paths`, stops `max-lint lint` and a bare `max-lint` with exit status 2, because black and flake8 read `-` as standard input. |
| `test-paths` | list of strings | no | Test paths: formatted, linted and type-checked like `paths` (with `D103`, `DOC101` and `DOC103` ignored), and run by `max-lint test` and `max-lint mutate` (unless overridden by `--tests`), so both need at least one; the `MXL` rules treat exactly the files under them as test files. |
| `coverage-source` | list of strings | no | Packages or directories to measure, as pytest-cov's `--cov` takes them; the test step needs at least one. |
| `coverage-omit` | list of strings | no | Glob patterns of files to leave out of the measurement; one not starting with `*` is relative to `pyproject.toml`. |
| `exclude` | list of strings | no | Extra flake8-style exclude patterns such as `"src/inventory/generated"`, removed from every lint step and `max-lint mutate` alike. |
| `per-file-ignores` | table of glob to list of strings | no | Flake8 codes to ignore per file, such as `{ "src/inventory/legacy.py" = ["D103"] }`; applies (like `# noqa`) only to flake8 codes (`MXL001`–`MXL024` and third-party plugin codes), not `MXL025`–`MXL029` (see [Bundled style](#bundled-style)). A glob matches a file's path relative to `pyproject.toml`, and `*` also matches `/`, so `{ "*" = ["D103"] }` ignores `D103` in every file. |
| `mutate-fail-under` | number | no | Minimum mutation score percentage required by `max-lint mutate`, from `0` to `100`; defaults to `100`. |

Every path in `paths` and `test-paths` must exist; paths are relative to `pyproject.toml` and may point outside its directory. Ignored flake8 codes add up per file: `D104` and `F401` for every `__init__.py`, `D103`, `DOC101` and `DOC103` for every file under `test-paths`, and the codes of every `per-file-ignores` entry whose glob matches.

## Bundled style

The tools are add-trailing-comma, black, isort, flake8, mypy, pytest, pytest-cov, pytest-socket, pytest-gremlins and coverage, each pinned to an exact version in [pyproject.toml](https://github.com/ksco92/rattata/blob/main/pyproject.toml). The third-party flake8 plugins are flake8-annotations, flake8-docstrings, flake8-rst-docstrings, flake8-commas, flake8-multiline-containers and pydoclint, alongside the bundled `MXL` plugin.

- add-trailing-comma adds missing trailing commas in write mode; it has no settings, and no project file changes what it does.
- black and isort use line length 130, and isort uses `profile = "black"`. black targets the Python versions allowed by `requires-python`.
- `max_lint.spacing` (`MXL025`) runs after isort and before flake8. In write mode it inserts missing blank lines without deleting existing ones, keeps leading `#` comments attached to their statement, and keeps a rewrite only when it inserts empty lines and leaves the syntax tree unchanged; `--check` mode reports findings without modifying files.
- flake8 selects `ANN401` and the bundled `MXL` rules (`MXL001`–`MXL024`, listed in the table below) in addition to its defaults and ignores `E203` and `E501` (plus `D103`, `DOC101` and `DOC103` under `test-paths`, and `D104` and `F401` in `__init__.py`). pydoclint checks Sphinx-style docstrings (including private functions) without argument types in the docstring and skips checking return and yield types.
- Docstrings are parsed with the `raw` and `include` directives disabled, so flake8 reports each use as `RST299`.
- `max_lint.suite` (`MXL026`–`MXL029`) runs read-only after flake8 in both write and `--check` modes to check cross-file test-suite duplication under `test-paths` and `pyproject.toml` / `uv.lock` version alignment (listed in the table below).
- mypy always runs with `disallow_untyped_defs`, `warn_redundant_casts`, `no_implicit_optional`, `disallow_any_unimported`, `disallow_any_generics`, `disallow_any_explicit` and `warn_return_any`.
- Coverage is branch coverage with a floor of 95% compared to two decimals, the missing lines shown, and `pragma: no cover`, `if __name__ == .__main__.:` and `^\s*if (typing\.)?TYPE_CHECKING:` as the excluded lines.
- pytest runs with `--import-mode=importlib`, and the current directory is importable, so a project that is not an installed package can import its own modules in its tests.
- Tests run with pytest-socket's `--disable-socket --allow-unix-socket`: during a test, creating a socket of any family but `AF_UNIX` through the `socket.socket` attribute in the pytest process raises `SocketBlockedError`; a socket made any other way (a `socket` class imported by name, a child process, code that runs at import) is not blocked. `@pytest.mark.enable_socket` lifts the block for one test; `addopts = "--allow-hosts=127.0.0.1"` in `[tool.pytest.ini_options]` lifts it for every test and only makes `connect()` to another host fail.
- `max-lint mutate` runs pytest-gremlins in parallel with `--gremlin-cache` (writing `.gremlins_cache/`, omitted when `--no-cache` is passed) and console and JSON reports (writing `coverage/gremlins/gremlins.json`), passing `--rootdir`, `--basetemp`, `--import-mode=importlib`, and `--disable-socket --allow-unix-socket`. Inline `# gremlin: pardon[<reason>] <justification>` pragmas suppress intentional equivalents and are excluded from the score denominator.

Settings for these tools in the project (`[tool.black]`, `[tool.isort]`, `.flake8`, `setup.cfg`, `tox.ini`, `.isort.cfg`, `[tool.coverage.*]`, `.coveragerc` and `.coveragerc.toml`) have no effect. In `[tool.pytest-gremlins]`, `max-lint mutate` overrides `paths`, `exclude`, `report`, and parallel execution with its CLI flags, and enables `cache` via `--gremlin-cache` unless `--no-cache` omits that flag (so `[tool.pytest-gremlins]` `cache = true` still applies under `--no-cache`); other keys such as `workers`, `operators`, timeouts, and pardon limits still apply.

### Bundled MXL rules

`per-file-ignores` and `# noqa` apply only to flake8 codes (`MXL001`–`MXL024` and third-party flake8 codes). `MXL025` skips `exclude` patterns, `# fmt: off`, `# fmt: skip`, `# yapf: disable`, bare `\r`, and non-UTF-8 files. `MXL026`–`MXL028` honor `exclude` only, and `MXL029` runs whenever `uv.lock` exists beside `pyproject.toml`.

| Code | Runner | Scope | Rule |
| --- | --- | --- | --- |
| `MXL001` | `flake8` | All files | Deprecated `from typing import ...` imports (`List`, `Dict`, `Optional`, `Union`, `Callable`, etc.); use builtin generics, PEP 604 unions, or `collections.abc`. |
| `MXL002` | `flake8` | All files | Module docstring spanning more than 10 lines. |
| `MXL003` | `flake8` | All files | Multi-exception `except (...)` tuple clauses; use separate single-exception clauses. |
| `MXL004` | `flake8` | All files | Bare `except:` or `except Exception:` / `except BaseException:` whose body is only `pass` or `...`. |
| `MXL005` | `flake8` | All files | Comment and docstring prose over 40% of non-blank lines (in files with 20+ non-blank lines). |
| `MXL006` | `flake8` | All files | Bare `raise NotImplementedError` or `raise NotImplementedError()` without an explanatory message. |
| `MXL007` | `flake8` | All files | Block nesting inside a function past 4 levels (`elif` chains flattened). |
| `MXL008` | `flake8` | All files | Documented absences in docstrings or comments (`# Panics: never` or `:raises: none`/`nothing`/`never`). |
| `MXL009` | `flake8` | Outside `test-paths` | `TODO`, `FIXME`, `XXX`, or `HACK` crumb comments. |
| `MXL010` | `flake8` | `test-paths` only | Importing `unittest` (except `unittest.mock`) or defining `class Test*`; use pytest functions. |
| `MXL011` | `flake8` | `test-paths` only | `@patch` function decorators (including `.object`, `.dict`, `.multiple`); use `with patch(...)`. |
| `MXL012` | `flake8` | `test-paths` only | Importing sibling `test_*` modules. |
| `MXL013` | `flake8` | Outside `test-paths` | Function or `async def` over 60 code lines (excluding blank lines, pure comments, docstring, and nested definitions). |
| `MXL014` | `flake8` | All files | Raised exception string literal (or trailing f-string literal segment) without a trailing `.`. |
| `MXL015` | `flake8` | All files | Class methods out of order (expected dunder, public, then `_private`). |
| `MXL016` | `flake8` | All files | Function docstring prose over 4 lines, or `_private` helper docstring prose exceeding its code body lines. |
| `MXL017` | `flake8` | All files | Undecorated module-level one-statement `_private` helper used at most once in the module. |
| `MXL018` | `flake8` | All files | Module-level `UPPER_SNAKE = OTHER_UPPER_SNAKE` bare alias (outside `__all__` and `TypeAlias`). |
| `MXL019` | `flake8` | All files | Direct `in` / `not in` check on `json.loads(...)` without `isinstance(..., dict)` first. |
| `MXL020` | `flake8` | `test-paths` only | Importing `conftest`; use a fixture or support module. |
| `MXL021` | `flake8` | `test-paths` only | Patching `"<module>.time.sleep"` via `patch`, `mock.patch`, or `unittest.mock.patch`; patch the module's `time` attribute. |
| `MXL022` | `flake8` | `test-paths` only | `:param` field inside a `def test_*` or `async def test_*` docstring. |
| `MXL023` | `flake8` | All files | Stateless `*Manager`/`*Helper`/`*Handler`/`*Service` class (no `__init__`, attributes, decorators, or non-`object` bases) with 1–2 methods. |
| `MXL024` | `flake8` | `test-paths` only | Vacuous `assert True` or `assert X == X` / `assert X is X` assertion. |
| `MXL025` | `max_lint.spacing` | All files (inside function and compound suites; skips `# fmt: off`/`# fmt: skip`/`# yapf: disable`, bare `\r`, non-UTF-8) | Blank line required before `return`, before and after `if`/`for`/`async for`/`while`/`with`/`async with` blocks, and before and after multi-line statements (exempts block headers, leading function docstrings, `try`/`except`/`else`/`finally`, consecutive `<= 2`-line `if ...: return` guards, consecutive imports, and module/class bodies). |
| `MXL026` | `max_lint.suite` | `test-paths` only | Duplicate top-level `def test_*` or `async def test_*` names across `test-paths` (or within one file). |
| `MXL027` | `max_lint.suite` | `test-paths` only | Duplicate top-level non-`test_` (non-dunder) helper with 5+ AST statements or 10+ non-blank body lines (excluding docstring) across 2+ files, matched by identifier/literal-normalized AST. |
| `MXL028` | `max_lint.suite` | `test-paths` only | Parametrize candidates: 3+ unparametrized top-level `def test_*` / `async def test_*` functions in one file with identical constant-normalized body AST, or a `for`/`async for` over a literal list, tuple, or set of 2+ items containing `assert`. |
| `MXL029` | `max_lint.suite` | `pyproject.toml` + `uv.lock` (skipped when `uv.lock` is absent) | `pyproject.toml` `[project].version` mismatch against the matching PEP 503-normalized `[project].name` `[[package]]` entry in `uv.lock`. |

## Project mypy and pytest settings

mypy checks the files under `paths` and `test-paths`, the files the other lint steps check. Apart from the locked settings, it reads the `[tool.mypy]` table and the `[[tool.mypy.overrides]]` entries of the project's `pyproject.toml`, such as `python_version` and `plugins`; a project with no `[tool.mypy]` table works, and no other mypy configuration file (`mypy.ini`, `setup.cfg`) is read:

```toml
[tool.mypy]
python_version = "3.13"
```

A library without type information gets a stub package in the project's dev dependencies, as described under [Adopting in an existing project](#adopting-in-an-existing-project). A project that sets one of the locked settings in `[tool.mypy]` or in an override, under any name mypy accepts for it (`allow_untyped_defs`, for example), gets exit status 2 before any tool runs. mypy resolves third-party imports from the environment max-lint runs in, and writes its cache to `.mypy_cache` in the current directory. A plugin named by module must be importable from that environment because the working directory is not on the import path; a plugin given as a file path works. The project's `[tool.pytest.ini_options]` is read, so keys such as `pythonpath` work.

## Commands and exit codes

- `max-lint` runs the lint steps, then the test step; `max-lint --check` does the same with black, isort and blank-line spacing in their check modes.
- `max-lint lint` formats with black, adds missing trailing commas with add-trailing-comma, formats with black again and with isort, inserts missing blank-line spacing, then runs flake8, suite checks (`MXL026`–`MXL029`) and mypy; `max-lint lint --check` rewrites no files, skips add-trailing-comma, checks blank-line spacing (`MXL025`), reports missing commas through flake8, and then runs the suite checks and mypy.
- `max-lint test` runs pytest over configured `test-paths` with branch coverage and takes no positional paths or extra pytest flags.
- `max-lint mutate [paths...] [--diff <ref>] [--tests <path>...] [--fail-under <score>] [--no-cache]` runs mutation testing over `paths` (or changed mutable Python files under `paths` against `<ref>`, or positional `paths`), using `test-paths` (or repeatable `--tests`), enforcing `mutate-fail-under` (or `--fail-under`) and zero errors or timeouts.
- `max-lint --help` prints the available commands and `max-lint --version` the installed version.

Every command stops at the first step that fails. The exit status is 0 when every step passes and 1 when a tool reports a failure. The test step also exits 1 when coverage measures no file that contains a statement, even if every test passed. With `coverage-omit = ["src/inventory/stock.py"]` added to the example's `[tool.max-lint]`, the only file left in the measurement is the docstring-only `__init__.py`. The output is the same as in the passing run except that the `stock.py` row is gone, `TOTAL` counts no statements, and the last line is added:

```console
$ uv run max-lint test
src/inventory/__init__.py       0      0      0      0  100.00%
TOTAL                           0      0      0      0  100.00%
max-lint: coverage measured no files that contain statements; check 'coverage-source' and 'coverage-omit' in [tool.max-lint].
```

Exit status 2 and a one-line message on stderr mean a configuration error in `pyproject.toml` or its `[tool.max-lint]` table. The message says what to fix. A bare `max-lint` reports a configuration error of the test step before it rewrites any file. A usage error, such as an unknown command or option, also exits 2. For `max-lint mutate`, exit status 0 means the mutation score of non-pardoned mutants met the floor (or zero non-pardoned mutants were in scope) with zero errors or timeouts (or `--diff` matched no mutable Python files under `paths`), exit status 1 means pytest failed, `coverage/gremlins/gremlins.json` was missing or malformed, a mutant errored or timed out, or the score fell below the floor, and exit status 2 means invalid settings, conflicting or missing targets/tests, or a failed `git diff`.

## Known limitations

- `max-lint test` and a bare `max-lint` run the project's tests, so the project's code, its `conftest.py` files and its pytest configuration execute. Coverage can be changed from inside that code, for example through the coverage API in a `conftest.py`.
- A project's `[tool.mypy]` table is trusted configuration. Plugins named there are loaded and run, and other settings there can make mypy write and read files outside the project and expand environment variables, so `max-lint lint` is not a read-only operation on a repository that has that table.
- A `coverage-source` entry that matches nothing only prints a coverage warning and does not fail the run while another entry measures code.
- Two directories under `paths` or `test-paths` that each hold a module of the same name without an `__init__.py`, such as `conftest.py` in `tests/unit` and `tests/integration`, make mypy report a duplicate module and the lint run fail; an `__init__.py` in each directory clears it.
- A file named like a library module that mypy uses, such as `typing_extensions.py` in the project root or a test directory, makes the mypy step fail.
- In an f-string or t-string, a call split over lines inside a replacement field keeps the `C812` for its missing comma, and so does a field whose closing `}` starts a line, including a nested format spec written that way; when add-trailing-comma adds a comma elsewhere in the file, it also rewrites a field holding a split call into that second shape. Put the field on one line.
- When add-trailing-comma's rewrite would change what the file means (a format spec, a field ending in `=`, a t-string) or would do anything but insert commas, such as removing the comma from `with (open("a") as f,):`, write mode leaves the whole file as it was and adds none of its other missing commas, and flake8 reports them. Write that `with` as `with open("a") as f:`, put the field on one line, or write `f"{x = }"` as `f"x = {x!r}"`.
- Write mode adds no trailing commas to a file that declares an encoding other than UTF-8, that has a bare carriage return (a `\r` with no line feed after it, as in old Mac line endings or one stray inside a comment) after black has run, that has a `# fmt: off`, `# fmt: skip` or `# yapf: disable` comment, or that cannot be opened for writing, and flake8 reports the missing commas in those files. In a file with a bare carriage return, replace each one with a line feed and write mode adds the commas. An error while writing a file stops the run with that error and can leave the file cut short. black stops the run before the comma step on a file it cannot decode, on a file it cannot read, and on a read-only file it would reformat.
- Blank-line spacing (`MXL025`) skips a file that declares an encoding other than UTF-8, has a bare carriage return (a `\r` with no line feed after it), or has a `# fmt: off`, `# fmt: skip` or `# yapf: disable` comment, in both write and `--check` modes. In write mode, a rewrite is kept only when it inserts empty lines and leaves the file's syntax tree unchanged; an unsafe rewrite or a read-only file that needs blank lines is left unchanged, reports its `MXL025` findings and exits 1, while an error during writing stops the run with that error.
- A function declared with type parameters, such as `def first[T](items: list[T]) -> T:`, gets `D103` from flake8-docstrings even when it has a docstring; a method gets `D102`, and `async def` is affected alike. pydocstyle does not skip the type-parameter list, so the finding usually appears when a colon comes before the one that ends the signature, most often in a parameter annotation; `def make[T]() -> list[T]:` is not affected. Put `# noqa: D103` (`# noqa: D102` on a method) on the `def` line; with parameters and return documented and annotated, nothing else is reported on the function.
- A function that raises a stored exception gets `DOC503` from pydoclint even when its docstring names the real type in `:raises:`, as with `raise self.failing[key]` or `raise error` for a parameter or local bound to an exception; `raise ValueError("x")` is not reported. Put `# noqa: DOC503` on the `def` line flake8 reports and name the real type in the docstring; other pydoclint findings on the function stay reported.
- `max-lint --check test` and `max-lint --check mutate` accept `--check` without effect: the command runs and no formatting is checked.
- `max-lint mutate` propagates mutations to child Python subprocesses via a `PYTHONPATH` `sitecustomize.py` hook, so subprocesses invoked with `-E`, `-I`, or `-S`, stripped `PYTHONPATH`, `ACTIVE_GREMLIN`, or `PYTEST_GREMLINS_*` environment variables, or a different Python implementation or minor version run unmutated.
- `max-lint mutate` writes `coverage/gremlins/gremlins.json` (and `.gremlins_cache/` unless `--no-cache` omits `--gremlin-cache` without `[tool.pytest-gremlins]` `cache = true`), so on a project that imports `coverage` you should add both directories to `.gitignore` and remove `coverage/` before running `max-lint lint` so `isort` does not classify `coverage` as first-party.

## Contributing

Setup, the checks a change must pass and the rules for the bundled style are in [CONTRIBUTING.md](https://github.com/ksco92/rattata/blob/main/CONTRIBUTING.md). max-lint is maintained by Rodrigo Carvajal; bugs and proposals go in [GitHub issues](https://github.com/ksco92/rattata/issues).

## License

Apache-2.0. See [LICENSE](https://github.com/ksco92/rattata/blob/main/LICENSE) and [NOTICE](https://github.com/ksco92/rattata/blob/main/NOTICE).
