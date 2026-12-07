"""Check cross-file test duplication, parametrize candidates and lockfile version sync."""

import argparse
import ast
import re
import stat
import sys
import tomllib
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from max_lint._rule_checks import docstring_node, dotted_name, is_dunder_name

PARAMETRIZE_DECORATORS = frozenset({"pytest.mark.parametrize", "mark.parametrize", "parametrize"})
PEP503_SEPARATORS = re.compile(r"[-_.]+")
MIN_HELPER_STATEMENTS = 5
MIN_HELPER_LINES = 10
MIN_CLONE_TESTS = 3
MIN_LITERAL_CASES = 2
_AST_CLOSE = object()
_LIST_CLOSE = object()
_BOUND_NAME_FIELDS: dict[type[ast.AST], str] = {
    ast.Name: "id",
    ast.arg: "arg",
    ast.FunctionDef: "name",
    ast.AsyncFunctionDef: "name",
    ast.ClassDef: "name",
    ast.ExceptHandler: "name",
    ast.MatchAs: "name",
    ast.MatchStar: "name",
    ast.MatchMapping: "rest",
}


@dataclass(frozen=True, order=True)
class Violation:
    """Single suite or lockfile check finding."""

    path: str
    line: int
    code: str
    message: str


@dataclass(frozen=True)
class _HelperDef:
    """Top-level helper function location."""

    path: str
    line: int
    name: str


def _read_regular_bytes(path: Path) -> bytes | None:
    """
    Read bytes from ``path`` when it is a regular file, returning ``None`` on error.

    :param path: file path to stat and read.
    :return: raw file bytes, or None when inaccessible or not a regular file.
    """
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return None

        return path.read_bytes()
    except OSError:
        return None
    except MemoryError:
        return None


def _load_toml(path: Path) -> dict[str, object] | None:
    """
    Parse ``path`` as UTF-8 TOML, returning ``None`` when unreadable or malformed.

    :param path: TOML file path.
    :return: parsed mapping, or None on read or parse failure.
    """
    raw = _read_regular_bytes(path)

    if raw is None:
        return None

    try:
        return tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return None
    except tomllib.TOMLDecodeError:
        return None
    except ValueError:
        return None
    except RecursionError:
        return None
    except MemoryError:
        return None


def _parse_python(path: Path) -> tuple[ast.Module, list[str]] | None:
    """
    Parse ``path`` into an AST and normalized physical lines, or return ``None`` on error.

    :param path: Python file path.
    :return: ``(tree, lines)`` tuple, or None when unreadable or unparseable.
    """
    raw = _read_regular_bytes(path)

    if raw is None:
        return None

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(raw)
    except UnicodeDecodeError:
        return None
    except SyntaxError:
        return None
    except RecursionError:
        return None
    except ValueError:
        return None
    except MemoryError:
        return None

    lines = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").decode("utf-8", errors="replace").split("\n")

    return tree, lines


def _check_lock_version(pyproject: Path) -> list[Violation]:
    """
    Check that ``uv.lock`` beside ``pyproject`` matches ``[project].version`` for ``[project].name``.

    :param pyproject: path to ``pyproject.toml``.
    :return: ``MXL029`` violations when a matching package entry has a differing version.
    """
    lock_path = pyproject.parent / "uv.lock"
    lock_data = _load_toml(lock_path)

    if lock_data is None:
        return []

    project_data = _load_toml(pyproject)

    if project_data is None:
        return []

    project = project_data.get("project")

    if not isinstance(project, dict):
        return []

    proj_name = project.get("name")
    proj_version = project.get("version")

    if not isinstance(proj_name, str) or not proj_name or not isinstance(proj_version, str) or not proj_version:
        return []

    normalized_name = PEP503_SEPARATORS.sub("-", proj_name).lower()
    packages = lock_data.get("package")

    if not isinstance(packages, list):
        return []

    findings: list[Violation] = []

    for entry in packages:
        if not isinstance(entry, dict):
            continue

        entry_name = entry.get("name")
        entry_ver = entry.get("version")

        if (
            isinstance(entry_name, str)
            and PEP503_SEPARATORS.sub("-", entry_name).lower() == normalized_name
            and isinstance(entry_ver, str)
            and entry_ver != proj_version
        ):
            findings.append(
                Violation(
                    str(lock_path),
                    1,
                    "MXL029",
                    f"uv.lock version '{entry_ver}' does not match pyproject.toml version '{proj_version}'; run 'uv lock'.",
                ),
            )

    return findings


def _count_ast_stmts(stmts: list[ast.stmt]) -> int:
    """
    Count AST statement nodes inside ``stmts`` iteratively.

    :param stmts: statements to traverse.
    :return: total number of ``ast.stmt`` nodes in ``stmts``.
    """
    count = 0
    stack: list[ast.AST] = list(stmts)

    while stack:
        current = stack.pop()

        if isinstance(current, ast.stmt):
            count += 1

        stack.extend(ast.iter_child_nodes(current))

    return count


def _collect_bound_names(node: ast.FunctionDef | ast.AsyncFunctionDef, stmts: list[ast.stmt]) -> tuple[list[str], set[str]]:
    """
    Collect parameter names in signature order and all locally bound variable names in ``node``.

    :param node: helper function AST node.
    :param stmts: body statements excluding leading docstring.
    :return: ``(params, bound_names)`` pair for alpha-renaming.
    """
    params = [
        arg.arg
        for arg in (
            *node.args.posonlyargs,
            *node.args.args,
            node.args.vararg,
            *node.args.kwonlyargs,
            node.args.kwarg,
        )
        if arg is not None
    ]

    local_candidates: set[str] = set()
    nonlocal_names: set[str] = set()
    stack: list[ast.AST] = list(reversed(stmts))

    while stack:
        current = stack.pop()
        stack.extend(reversed(list(ast.iter_child_nodes(current))))

        if isinstance(current, ast.Name):
            if isinstance(current.ctx, (ast.Store, ast.Del)):
                local_candidates.add(current.id)

            continue

        if isinstance(current, (ast.Global, ast.Nonlocal)):
            nonlocal_names.update(current.names)
            continue

        bound_field = _BOUND_NAME_FIELDS.get(type(current))

        if bound_field is not None:
            bound_value = getattr(current, bound_field)

            if isinstance(bound_value, str):
                local_candidates.add(bound_value)

    return params, set(params) | (local_candidates - nonlocal_names)


def _normalized_field_value(
    node: ast.AST,
    field: str,
    local_map: dict[str, str] | None,
    bound_names: set[str],
) -> object:
    """
    Return the normalized value for ``field`` on ``node`` during AST serialization.

    :param node: AST node being serialized.
    :param field: field name on ``node``.
    :param local_map: optional alpha-renaming table for local identifiers.
    :param bound_names: set of locally bound names eligible for renaming.
    :return: field value after optional annotation stripping and local renaming.
    """
    value = getattr(node, field)

    if local_map is None:
        return value

    if field == "type_comment" or (
        field in ("annotation", "returns") and isinstance(node, (ast.arg, ast.FunctionDef, ast.AsyncFunctionDef))
    ):
        return None

    if field == _BOUND_NAME_FIELDS.get(type(node)) and isinstance(value, str) and value in bound_names:
        return local_map.setdefault(value, f"${len(local_map)}")

    return value


def _serialize_ast(roots: Sequence[ast.AST], local_map: dict[str, str] | None, bound_names: set[str]) -> str:
    """
    Serialize ``roots`` iteratively into a normalized structural string without recursion.

    :param roots: top-level AST nodes to serialize in order.
    :param local_map: optional alpha-renaming map for helper normalization.
    :param bound_names: set of locally bound names when ``local_map`` is active.
    :return: canonical serialized AST representation.
    """
    tokens: list[str] = []
    stack: list[object] = list(reversed(roots))

    while stack:
        item = stack.pop()

        if item is _AST_CLOSE:
            tokens.append(")")
            continue

        if item is _LIST_CLOSE:
            tokens.append("]")
            continue

        if isinstance(item, ast.Constant):
            tokens.append("Const")
            continue

        if isinstance(item, ast.AST):
            tokens.append(f"{type(item).__name__}(")
            stack.append(_AST_CLOSE)

            for field in reversed(item._fields):
                stack.append(_normalized_field_value(item, field, local_map, bound_names))

            continue

        if isinstance(item, list):
            tokens.append("[")
            stack.append(_LIST_CLOSE)
            stack.extend(reversed(item))
            continue

        tokens.append(repr(item))

    return "\0".join(tokens)


def _contains_assert(stmts: list[ast.stmt]) -> bool:
    """
    Return whether ``stmts`` contains an ``ast.Assert`` outside nested functions and classes.

    :param stmts: loop body statements to inspect.
    :return: True when at least one ``ast.Assert`` appears inside the loop scope.
    """
    stack: list[ast.AST] = list(reversed(stmts))

    while stack:
        node = stack.pop()

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue

        if isinstance(node, ast.Assert):
            return True

        stack.extend(reversed(list(ast.iter_child_nodes(node))))

    return False


def _check_literal_assert_loops(
    test_node: ast.FunctionDef | ast.AsyncFunctionDef,
    path_str: str,
) -> list[Violation]:
    """
    Report ``MXL028`` for literal-collection loops containing ``assert`` inside ``test_node``.

    :param test_node: test function AST node.
    :param path_str: path string for violation reporting.
    :return: ``MXL028`` violations for loops over literal collections of 2+ items containing ``assert``.
    """
    findings: list[Violation] = []
    stack: list[ast.AST] = list(reversed(test_node.body))

    while stack:
        current = stack.pop()

        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue

        if (
            isinstance(current, (ast.For, ast.AsyncFor))
            and isinstance(current.iter, (ast.List, ast.Tuple, ast.Set))
            and len(current.iter.elts) >= MIN_LITERAL_CASES
            and _contains_assert(current.body)
        ):
            findings.append(
                Violation(
                    path_str,
                    current.lineno,
                    "MXL028",
                    f"loop over literal cases with assert in '{test_node.name}'; use pytest.mark.parametrize.",
                ),
            )

        stack.extend(reversed(list(ast.iter_child_nodes(current))))

    return findings


def _record_helper(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    path_str: str,
    lines: list[str],
    helpers_by_sig: dict[str, list[_HelperDef]],
) -> None:
    """
    Record a qualifying non-test helper function in ``helpers_by_sig`` for ``MXL027`` matching.

    :param node: top-level non-``test_`` function node.
    :param path_str: file path string of ``node``.
    :param lines: normalized source lines of the file.
    :param helpers_by_sig: grouping dictionary keyed by normalized AST signature.
    """
    if is_dunder_name(node.name):
        return

    stmts = node.body[1:] if docstring_node(node) is not None else node.body

    if not stmts:
        return

    body_start = stmts[0].lineno
    body_end = min(node.end_lineno or stmts[-1].end_lineno or body_start, len(lines))
    non_blank_lines = sum(1 for ln in range(body_start, body_end + 1) if lines[ln - 1].strip())

    if _count_ast_stmts(stmts) < MIN_HELPER_STATEMENTS and non_blank_lines < MIN_HELPER_LINES:
        return

    params, bound_names = _collect_bound_names(node, stmts)
    local_map = {name: f"${index}" for index, name in enumerate(params)}
    sig = f"{type(node).__name__}\0{_serialize_ast([node.args, *stmts], local_map, bound_names)}"
    helpers_by_sig.setdefault(sig, []).append(_HelperDef(path_str, node.lineno, node.name))


def _check_test_file(
    path_str: str,
    seen_tests: dict[str, tuple[str, int]],
    helpers_by_sig: dict[str, list[_HelperDef]],
) -> list[Violation]:
    """
    Inspect one test file for ``MXL026``, ``MXL028``, and helper candidates for ``MXL027``.

    :param path_str: path of the test file to inspect.
    :param seen_tests: shared registry of first-seen ``test_*`` names across the suite.
    :param helpers_by_sig: shared registry of normalized helper ASTs across files.
    :return: ``MXL026`` and ``MXL028`` violations found in ``path_str``.
    """
    parsed = _parse_python(Path(path_str))

    if parsed is None:
        return []

    tree, lines = parsed
    findings: list[Violation] = []
    file_clones: dict[str, list[tuple[int, str]]] = {}

    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        if not node.name.startswith("test_"):
            _record_helper(node, path_str, lines, helpers_by_sig)
            continue

        if node.name in seen_tests:
            first_path, first_line = seen_tests[node.name]

            findings.append(
                Violation(
                    path_str,
                    node.lineno,
                    "MXL026",
                    f"duplicate test name '{node.name}' (first defined at {first_path}:{first_line}).",
                ),
            )
        else:
            seen_tests[node.name] = (path_str, node.lineno)

        findings.extend(_check_literal_assert_loops(node, path_str))
        stmts = node.body[1:] if docstring_node(node) is not None else node.body

        is_parametrized = any(
            dotted_name(dec.func if isinstance(dec, ast.Call) else dec) in PARAMETRIZE_DECORATORS for dec in node.decorator_list
        )

        if stmts and not is_parametrized:
            clone_sig = _serialize_ast(stmts, None, set())
            file_clones.setdefault(clone_sig, []).append((node.lineno, node.name))

    for occurrences in file_clones.values():
        if len(occurrences) >= MIN_CLONE_TESTS:
            first_name = occurrences[0][1]
            count = len(occurrences)

            for line_no, _ in occurrences[MIN_CLONE_TESTS - 1 :]:
                findings.append(
                    Violation(
                        path_str,
                        line_no,
                        "MXL028",
                        f"{count} tests share identical structure with '{first_name}'; combine with pytest.mark.parametrize.",
                    ),
                )

    return findings


def find_violations(files: list[str], pyproject: Path) -> list[Violation]:
    """
    Run cross-file test checks (``MXL026``–``MXL028``) and lockfile sync (``MXL029``).

    :param files: test file paths to inspect.
    :param pyproject: path to ``pyproject.toml`` for ``MXL029``.
    :return: deterministically sorted ``Violation`` entries.
    """
    findings = _check_lock_version(pyproject)
    seen_tests: dict[str, tuple[str, int]] = {}
    helpers_by_sig: dict[str, list[_HelperDef]] = {}

    for path_str in sorted(set(files)):
        findings.extend(_check_test_file(path_str, seen_tests, helpers_by_sig))

    for occurrences in helpers_by_sig.values():
        first = occurrences[0]

        for helper in occurrences[1:]:
            if helper.path != first.path:
                findings.append(
                    Violation(
                        helper.path,
                        helper.line,
                        "MXL027",
                        f"duplicate test helper '{helper.name}' matches '{first.name}' in {first.path}:{first.line}.",
                    ),
                )

    findings.sort()

    return findings


def main(argv: list[str]) -> int:
    """
    Run read-only suite and lockfile checks and print ``path:line:1: MXL02x <message>`` findings.

    :param argv: CLI arguments (``[--pyproject <path>] [--] <files...>``).
    :return: 1 when any violation is found, otherwise 0.
    """
    parser = argparse.ArgumentParser(prog="max-lint-suite")
    parser.add_argument("--pyproject", default="pyproject.toml")
    parser.add_argument("files", nargs="*")
    arguments = parser.parse_args(argv)
    violations = find_violations(arguments.files, Path(arguments.pyproject))

    for item in violations:
        print(f"{item.path}:{item.line}:1: {item.code} {item.message}")

    return 1 if violations else 0


if __name__ == "__main__":  # gremlin: pardon[untestable] CLI entrypoint calls sys.exit
    sys.exit(main(sys.argv[1:]))
