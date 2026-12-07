# Changelog

What each release of max-lint changes in a project that uses it. The bundled style and the tool versions are part of the package, so a release can add findings or rewrite files; read every section between the version a project has and the one it moves to.

## 0.15.0 (2026-12-07)

- Added read-only cross-file suite and lockfile checks (`max_lint.suite`, codes `MXL026`–`MXL029`) to `max-lint lint` (and bare `max-lint`) after `flake8` and before `mypy` in both write and `--check` modes:
  - `MXL026`: duplicate top-level `def test_*` / `async def test_*` names across `test-paths` (or within the same file).
  - `MXL027`: duplicate top-level non-`test_` test helpers (`>= 5` AST statements or `>= 10` non-blank body lines, excluding docstrings and dunders) across two or more distinct files under `test-paths`, matched by identifier/literal-normalized AST.
  - `MXL028`: parametrize candidates under `test-paths` (3+ unparametrized `def test_*` / `async def test_*` functions in one file with identical constant-normalized body AST, or a `for`/`async for` over a literal list, tuple, or set of 2+ items containing `assert`).
  - `MXL029`: `pyproject.toml` `[project].version` mismatch against the matching PEP 503-normalized `[[package]]` entry in `uv.lock` when `uv.lock` exists beside `pyproject.toml`.
- Added blank-line spacing formatting and checking (`max_lint.spacing`, code `MXL025`) to `max-lint lint` (and bare `max-lint`) after `isort` and before `flake8`:
  - Inserts missing blank lines before `return`, around `if`/`for`/`async for`/`while`/`with`/`async with` blocks, and around other multi-line statements inside function and compound statement suites, keeping leading `#` comments attached to their statement and never deleting existing blank lines.
  - Exempts block headers, leading function docstrings, `try`/`except`/`else`/`finally` blocks, consecutive short `if ...: return` guard clauses (at most 2 lines), consecutive imports, and module/class bodies owned by `black` and `isort`.
  - Write mode rewrites eligible UTF-8 files in place only when only empty lines are added and the syntax tree is unchanged; `--check` mode writes nothing and prints `path:line:1: MXL025 <reason>`. Files with a non-UTF-8 encoding declaration, bare `\r`, or `# fmt: off`/`# fmt: skip`/`# yapf: disable` are skipped in both modes.
- Added `MXL013`–`MXL024` to the bundled `MXL` flake8 plugin:
  - `MXL013`: function or async function body exceeding 60 code lines outside `test-paths` (excluding blank lines, comment-only lines, docstrings, and nested `def`/`async def`/`class` definitions).
  - `MXL014`: `raise` whose first positional string or f-string trailing constant segment is non-empty and does not end with `.`.
  - `MXL015`: class methods not ordered dunder, public, then `_private`.
  - `MXL016`: function or method docstring prose exceeding 4 lines, or a private helper's docstring prose exceeding its code body lines.
  - `MXL017`: undecorated module-level one-statement private helper used at most once in the module.
  - `MXL018`: module-level `UPPER_SNAKE = OTHER_UPPER_SNAKE` alias outside `__all__` and `TypeAlias` annotations.
  - `MXL019`: direct `in` / `not in` test against `json.loads(...)` (or `loads(...)` imported from `json`) without checking `isinstance(..., dict)` first.
  - `MXL023`: stateless `*Manager`, `*Helper`, `*Handler`, or `*Service` class with no `__init__`, no class attributes, no decorators, no bases other than `object`, and 1–2 methods.
  - Under `test-paths` only: `MXL020` for importing `conftest`, `MXL021` for patching `<module>.time.sleep`, `MXL022` for `:param:` fields in `def test_*` docstrings, and `MXL024` for vacuous assertions (`assert True`, `assert X == X`, `assert X is X`).
- Files under `test-paths` now automatically ignore `D103`, `DOC101`, and `DOC103` so test functions may omit docstrings and never document fixtures with `:param:` lines.

## 0.14.0 (2026-12-05)

- Added the `max-lint mutate` command powered by `pytest-gremlins==1.15.1` (`max-lint mutate [paths...] [--diff <ref>] [--tests <path>...] [--fail-under <score>] [--no-cache]`). Bare `max-lint` and `max-lint test` are unchanged and do not run mutation testing.
- Added the optional `mutate-fail-under` key to `[tool.max-lint]` (defaults to `100.0`).
- `max-lint test` sample plugin output now includes `gremlins-<version>` because `pytest-gremlins` is installed as a dependency of `max-lint`.

## 0.13.0 (2026-11-27)

- For `MXL009` to `MXL012`, a test file is now a file listed in `test-paths` or under a directory listed there, whatever its name. A file named `test_*.py`, `*_test.py` or `conftest.py`, or under a directory named `tests` or `test`, that is outside `test-paths` now gets `MXL009` and loses `MXL010` to `MXL012`; a file under `test-paths` with any other name now gets `MXL010` to `MXL012` and no longer gets `MXL009`. flake8 run directly, without max-lint, treats no file as a test file.

## 0.12.0 (2026-11-27)

- `max-lint test` and a bare `max-lint` run pytest with pytest-socket's `--disable-socket --allow-unix-socket`, so a test that creates a network socket with `socket.socket` now fails with `SocketBlockedError`. `@pytest.mark.enable_socket` lifts the block for one test; `addopts = "--allow-hosts=127.0.0.1"` in `[tool.pytest.ini_options]` lifts it for every test and only makes `connect()` to another host fail.

## 0.11.2 (2026-11-27)

- Nothing changes in what max-lint checks, rewrites or reports.

## 0.11.1 (2026-11-27)

- Nothing changes in what max-lint checks, rewrites or reports.
- The PyPI project page links this changelog.

## 0.11.0 (2026-11-25)

- flake8 runs a bundled `MXL` plugin on every linted file, with these new findings:
  - `MXL001`: an import of a deprecated `typing` alias, such as `List`, `Dict`, `Optional`, `Union` or `Callable`; use the builtin generic, `X | Y` or `collections.abc`.
  - `MXL002`: a module docstring longer than 10 lines.
  - `MXL003`: an `except` clause that names a tuple of exceptions; write one clause per exception.
  - `MXL004`: a bare `except:`, `except Exception:` or `except BaseException:` whose body is only `pass` or `...`.
  - `MXL005`: a file of 20 or more non-blank lines in which comment and docstring prose is more than 40% of them; Sphinx fields, docstring delimiters and doctests are not counted as prose.
  - `MXL006`: `raise NotImplementedError` or `raise NotImplementedError()` without a message.
  - `MXL007`: a block nested more than 4 levels deep inside a function; an `elif` does not add a level.
  - `MXL008`: a comment or docstring that documents an absence, such as `:raises: none` or `# Panics: never`.
  - `MXL009`: a `TODO`, `FIXME`, `XXX` or `HACK` comment outside test files.
  - In test files only: `MXL010` for importing `unittest` or one of its modules other than `unittest.mock`, and for a class whose name starts with `Test`; `MXL011` for a `@patch` decorator, to be replaced with `with patch(...)`; `MXL012` for importing a sibling `test_` module.
- A file counts as a test file for `MXL009` to `MXL012` when its name is `test_*`, `*_test.py` or `conftest.py`, or when a directory in its path relative to the project directory is named `tests` or `test`. `test-paths` does not decide this.
- pydoclint checks private functions, those whose name starts with `_`, like public ones, so their docstrings now need the `:param:`, `:return:` and `:raises:` fields public functions need.
- pydoclint no longer checks yield types.

## 0.10.0 (2026-11-17)

- Coverage leaves `if TYPE_CHECKING:` and `if typing.TYPE_CHECKING:` blocks out of the measurement, so imports made only for the type checker no longer count as missed lines or branches, and the reported coverage can rise.

## 0.9.2 (2026-11-17)

- Nothing changes in what max-lint checks, rewrites or reports.

## 0.9.1 (2026-11-17)

- A file named `-` in the project root, listed in `paths` or `test-paths`, now stops `max-lint lint` and a bare `max-lint` with exit status 2 and a message to rename it, because black and flake8 read `-` as standard input.

## 0.9.0 (2026-11-17)

- New dependency: add-trailing-comma 4.0.0, which brings tokenize-rt.
- `max-lint lint` and a bare `max-lint` add missing trailing commas: they run black, add-trailing-comma, black again and isort. The first run after the upgrade can rewrite files that black alone left as they were.
- A rewrite is kept only when it inserts commas and leaves the file's syntax tree unchanged. A file that declares an encoding other than UTF-8, has a bare carriage return, has a `# fmt: off`, `# fmt: skip` or `# yapf: disable` comment, or cannot be opened for writing is left as it was, and flake8 still reports its missing commas.
- The `--check` modes do not run add-trailing-comma and write nothing; missing commas are reported by flake8 as before.

## 0.8.0 (2026-11-16)

- Files under `test-paths` are type-checked by mypy with the same locked settings as `paths`, so tests can get new mypy errors.
- Files under `test-paths` are no longer exempt from the pydoclint `DOC` codes, so a test function's docstring needs the `:param:`, `:return:` and `:raises:` fields that apply to it, such as one `:param:` per fixture.
- Two directories under `paths` or `test-paths` that each hold a module of the same name without an `__init__.py`, such as `conftest.py` in `tests/unit` and `tests/integration`, make mypy report a duplicate module and the lint run fail; an `__init__.py` in each directory clears it.

## 0.7.0 (2026-11-16)

- mypy always runs with four more settings: `disallow_any_unimported`, `disallow_any_generics`, `disallow_any_explicit` and `warn_return_any`. Expect new errors for an explicit `Any`, a generic such as `list` or `dict` without type arguments, a function that returns `Any` where its annotation promises a type, and an annotation that uses a type from a module mypy cannot analyse.
- A project that sets one of these four, or its opposite such as `allow_any_generics` or `no_warn_return_any`, in `[tool.mypy]` or in an override gets exit status 2 before any tool runs.
- For a library without type information, the README recommends adding its stub package to the project's dev dependencies, such as `boto3-stubs` for boto3, instead of an `ignore_missing_imports` override.

## 0.6.1 (2026-11-16)

- Nothing changes for a project that uses max-lint.

## 0.6.0 (2026-11-16)

- First version on PyPI. Add it to a project with `uv add --dev max-lint`, from a directory whose `pyproject.toml` has a `[project]` table with `name` and `version`, and run it with `uv run max-lint`. Earlier versions were run from a clone of the repository.
