"""Pure AST and token rule checks supporting ``MaxLintPlugin`` (``MXL013``–``MXL024``)."""

import ast
import re
import tokenize
from collections.abc import Iterator

MAX_FUNCTION_CODE_LINES = 60
MAX_DOCSTRING_PROSE_LINES = 4
SPHINX_FIELD = re.compile(r"^[ \t]*:(?:param|type|return|returns|rtype|yield|yields|ytype|raises|raise|ivar|cvar|var)\b")
DOCSTRING_DELIMITER = re.compile(r'^[rRuUfFbB]{0,2}(?:"""|\'\'\')$')
TEST_PARAM_FIELD = re.compile(r"^[ \t]*:param\b", re.MULTILINE)
UPPER_SNAKE = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
WRAPPER_SUFFIXES = ("Manager", "Helper", "Handler", "Service")
PATCH_SLEEP_NAMES = frozenset({"patch", "mock.patch", "unittest.mock.patch"})


def is_dunder_name(name: str) -> bool:
    """
    Return whether ``name`` is a dunder identifier such as ``__init__``.

    :param name: Python identifier name.
    :return: True when ``name`` starts and ends with ``__`` and has an inner name.
    """
    return name.startswith("__") and name.endswith("__") and len(name) > 4


def is_private_name(name: str) -> bool:
    """
    Return whether ``name`` is a non-dunder private identifier starting with ``_``.

    :param name: Python identifier name.
    :return: True when ``name`` begins with ``_`` and is not a dunder name.
    """
    return name.startswith("_") and not is_dunder_name(name)


def dotted_name(expr: ast.expr) -> str | None:
    """
    Return the dotted name for a chain of ``Attribute`` nodes rooted at a ``Name``, or ``None``.

    :param expr: expression AST node to inspect.
    :return: dotted attribute path, or None when the root is not a simple name.
    """
    parts: list[str] = []
    current = expr

    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value

    if not isinstance(current, ast.Name):
        return None

    parts.append(current.id)
    parts.reverse()

    return ".".join(parts)


def docstring_node(node: ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> ast.Constant | None:
    """
    Return the docstring ``ast.Constant`` of ``node``, or ``None`` when absent.

    :param node: AST node that may begin with a string literal docstring.
    :return: leading docstring constant node, or None when absent.
    """
    if not node.body:
        return None

    first = node.body[0]

    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        return first.value

    return None


def single_docstring_prose_lines(doc: ast.Constant, lines: list[str]) -> set[int]:
    """
    Return 1-based prose line numbers for one docstring, excluding delimiters, Sphinx fields and doctests.

    :param doc: docstring constant node.
    :param lines: physical source lines of the module.
    :return: set of 1-based line numbers containing prose in ``doc``.
    """
    prose: set[int] = set()
    end_line = min(doc.end_lineno or doc.lineno, len(lines))
    in_doctest = False
    in_sphinx_field = False
    field_indent = 0

    for line_no in range(doc.lineno, end_line + 1):
        raw = lines[line_no - 1]
        stripped = raw.strip()

        if not stripped:
            in_doctest = False
            in_sphinx_field = False
            continue

        if DOCSTRING_DELIMITER.match(stripped):
            in_doctest = False
            in_sphinx_field = False
            continue

        if stripped.startswith(">>>"):
            in_doctest = True
            continue

        if in_doctest:
            continue

        if SPHINX_FIELD.match(raw):
            in_sphinx_field = True
            field_indent = len(raw) - len(raw.lstrip())
            continue

        if in_sphinx_field and (len(raw) - len(raw.lstrip())) > field_indent:
            continue

        in_sphinx_field = False
        prose.add(line_no)

    return prose


def pure_comment_lines(tokens: list[tokenize.TokenInfo]) -> set[int]:
    """
    Return 1-based line numbers that contain only a comment token and trivia.

    :param tokens: token stream of the module.
    :return: line numbers with a comment and no code tokens.
    """
    comment_only: set[int] = set()
    code_tokens_on_line: set[int] = set()

    for token in tokens:
        if token.type in (
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
            tokenize.ENCODING,
        ):
            continue

        if token.type == tokenize.COMMENT:
            comment_only.add(token.start[0])
        else:
            for line_no in range(token.start[0], token.end[0] + 1):
                code_tokens_on_line.add(line_no)

    return comment_only - code_tokens_on_line


def _function_code_line_count(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    lines: list[str],
    pure_comments: set[int],
) -> int:
    if not lines:
        return 0

    excluded: set[int] = set(pure_comments)
    doc = docstring_node(node)

    if doc is not None:
        excluded.update(range(doc.lineno, (doc.end_lineno or doc.lineno) + 1))

    stack: list[ast.AST] = list(node.body)

    while stack:
        child = stack.pop()

        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            excluded.update(range(child.lineno, (child.end_lineno or child.lineno) + 1))
            continue

        stack.extend(ast.iter_child_nodes(child))

    start = node.body[0].lineno
    end = min(node.end_lineno or start, len(lines))

    return sum(1 for line_no in range(start, end + 1) if line_no not in excluded and lines[line_no - 1].strip())


def check_function_rules(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    lines: list[str],
    pure_comments: set[int],
    is_test: bool,
) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL013``, ``MXL016`` and ``MXL022`` violations for a function or async function definition.

    :param node: function or async function AST node.
    :param lines: physical source lines of the module.
    :param pure_comments: 1-based line numbers of comment-only lines.
    :param is_test: whether the file is classified as a test module.
    :yields: ``(line, col, message)`` violation tuples for ``node``.
    """
    code_lines = _function_code_line_count(node, lines, pure_comments)

    if not is_test and code_lines > MAX_FUNCTION_CODE_LINES:
        yield (
            node.lineno,
            node.col_offset,
            f"MXL013 function {node.name!r} has {code_lines} code lines (max {MAX_FUNCTION_CODE_LINES})",
        )

    doc = docstring_node(node)

    if doc is None:
        return

    prose_count = len(single_docstring_prose_lines(doc, lines))

    if prose_count > MAX_DOCSTRING_PROSE_LINES:
        yield (
            doc.lineno,
            doc.col_offset,
            f"MXL016 docstring has {prose_count} prose lines (max {MAX_DOCSTRING_PROSE_LINES})",
        )
    elif is_private_name(node.name) and prose_count > code_lines:
        yield (
            doc.lineno,
            doc.col_offset,
            f"MXL016 private helper docstring ({prose_count} prose lines) exceeds body ({code_lines} code lines)",
        )

    if is_test and node.name.startswith("test_") and isinstance(doc.value, str) and TEST_PARAM_FIELD.search(doc.value):
        yield doc.lineno, doc.col_offset, "MXL022 do not document fixtures with :param: in test function docstrings"


def check_raise_message(node: ast.Raise) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL014`` when a raised exception literal string does not end with a period.

    :param node: ``ast.Raise`` statement node.
    :yields: ``(line, col, message)`` violation tuple when the message lacks a trailing period.
    """
    exc = node.exc

    if not isinstance(exc, ast.Call) or not exc.args:
        return

    first_arg = exc.args[0]
    tail: str | None = None

    if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
        tail = first_arg.value
    elif isinstance(first_arg, ast.JoinedStr) and first_arg.values:
        last = first_arg.values[-1]

        if isinstance(last, ast.Constant) and isinstance(last.value, str):  # gremlin: pardon[equivalent] JoinedStr holds str
            tail = last.value

    if tail and not tail.endswith("."):
        yield node.lineno, node.col_offset, "MXL014 exception message string should end with '.'"


def check_class_rules(node: ast.ClassDef) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL015`` method-ordering and ``MXL023`` stateless-wrapper violations for a class definition.

    :param node: ``ast.ClassDef`` node.
    :yields: ``(line, col, message)`` violation tuples for ``node``.
    """
    highest_rank = 0
    is_wrapper_candidate = (
        node.name.endswith(WRAPPER_SUFFIXES)
        and not node.decorator_list
        and not node.keywords
        and all(isinstance(base, ast.Name) and base.id == "object" for base in node.bases)
    )
    doc = docstring_node(node)
    method_count = 0

    for stmt in node.body:
        if doc is not None and isinstance(stmt, ast.Expr) and stmt.value is doc:
            continue

        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name == "__init__":
                is_wrapper_candidate = False

            method_count += 1
            rank = 0 if is_dunder_name(stmt.name) else 2 if stmt.name.startswith("_") else 1

            if rank < highest_rank:
                yield (
                    stmt.lineno,
                    stmt.col_offset,
                    f"MXL015 method {stmt.name!r} is out of order (expected dunder, public, then _private)",
                )
            else:
                highest_rank = rank
        elif not isinstance(stmt, ast.Pass):
            is_wrapper_candidate = False

    if is_wrapper_candidate and 1 <= method_count <= 2:
        yield node.lineno, node.col_offset, f"MXL023 stateless wrapper class {node.name!r} can be module-level function(s)"


def _count_name_refs_outside(tree: ast.Module, excluded_node: ast.AST, name: str) -> int:
    count = 0
    stack: list[ast.AST] = [tree]

    while stack:
        current = stack.pop()

        if current is excluded_node:
            continue

        if isinstance(current, ast.Name) and current.id == name:
            count += 1

        stack.extend(ast.iter_child_nodes(current))

    return count


def check_single_use_helpers(tree: ast.Module) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL017`` for undecorated module-level one-statement private helpers used at most once.

    :param tree: parsed module AST.
    :yields: ``(line, col, message)`` violation tuples for inlineable helpers.
    """
    for stmt in tree.body:
        if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        if not is_private_name(stmt.name) or stmt.decorator_list:
            continue

        body = stmt.body[1:] if docstring_node(stmt) is not None else stmt.body

        if len(body) == 1 and _count_name_refs_outside(tree, stmt, stmt.name) <= 1:
            yield (
                stmt.lineno,
                stmt.col_offset,
                f"MXL017 inline single-use one-statement helper {stmt.name!r}",
            )


def _exported_names(tree: ast.Module) -> set[str]:
    exported: set[str] = set()

    for stmt in tree.body:
        value: ast.expr | None = None

        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and stmt.targets[0].id == "__all__"
        ):
            value = stmt.value
        elif (
            isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) and isinstance(stmt.target, ast.Name) and stmt.target.id == "__all__"
        ):
            value = stmt.value

        if isinstance(value, (ast.List, ast.Tuple)):
            for elt in value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    exported.add(elt.value)

    return exported


def check_constant_aliases(tree: ast.Module) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL018`` for module-level ``UPPER_SNAKE = OTHER_UPPER_SNAKE`` bare name aliases.

    :param tree: parsed module AST.
    :yields: ``(line, col, message)`` violation tuples for constant aliases.
    """
    exported = _exported_names(tree)

    for stmt in tree.body:
        target: ast.expr | None = None
        value: ast.expr | None = None

        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target = stmt.targets[0]
            value = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            ann = stmt.annotation
            is_type_alias = (isinstance(ann, ast.Name) and ann.id == "TypeAlias") or (
                isinstance(ann, ast.Attribute) and ann.attr == "TypeAlias"
            )

            if not is_type_alias:
                target = stmt.target
                value = stmt.value

        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Name)
            and target.id not in exported
            and UPPER_SNAKE.match(target.id)
            and UPPER_SNAKE.match(value.id)
        ):
            yield stmt.lineno, stmt.col_offset, f"MXL018 do not alias constant {target.id!r} to {value.id!r}"


def json_loads_aliases(tree: ast.Module) -> tuple[set[str], set[str]]:
    """
    Collect module and function names referring to ``json`` and ``json.loads`` in ``tree``.

    :param tree: parsed module AST.
    :return: pair of ``(json_module_names, loads_function_names)``.
    """
    module_names = {"json"}
    loads_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "json":
                    module_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "json":
            for alias in node.names:
                if alias.name == "loads":
                    loads_names.add(alias.asname or alias.name)

    return module_names, loads_names


def check_json_loads_membership(
    node: ast.Compare,
    module_names: set[str],
    loads_names: set[str],
) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL019`` for direct ``in`` or ``not in`` tests on ``json.loads(...)`` calls.

    :param node: ``ast.Compare`` expression node.
    :param module_names: names bound to the ``json`` module.
    :param loads_names: names bound to ``json.loads``.
    :yields: ``(line, col, message)`` violation tuples for unvalidated ``json.loads()`` membership tests.
    """
    for op, comparator in zip(node.ops, node.comparators):
        if not isinstance(op, (ast.In, ast.NotIn)) or not isinstance(comparator, ast.Call):
            continue

        func = comparator.func
        is_json_loads = (
            isinstance(func, ast.Attribute)
            and func.attr == "loads"
            and isinstance(func.value, ast.Name)
            and func.value.id in module_names
        ) or (isinstance(func, ast.Name) and func.id in loads_names)

        if is_json_loads:
            yield (
                node.lineno,
                node.col_offset,
                "MXL019 check isinstance(..., dict) before membership test on json.loads()",
            )


def check_sleep_patch_call(node: ast.Call) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL021`` for ``patch`` calls targeting ``<module>.time.sleep``.

    :param node: ``ast.Call`` AST node.
    :yields: ``(line, col, message)`` violation tuple when patching ``.time.sleep``.
    """
    if (
        dotted_name(node.func) in PATCH_SLEEP_NAMES
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
        and node.args[0].value.endswith(".time.sleep")
    ):
        yield node.lineno, node.col_offset, "MXL021 patch the module's time attribute instead of '<module>.time.sleep'"


def _same_pure_expr(left: ast.expr, right: ast.expr) -> bool:
    if isinstance(left, ast.Attribute) and isinstance(right, ast.Attribute):
        return left.attr == right.attr and _same_pure_expr(left.value, right.value)

    if isinstance(left, ast.Name) and isinstance(right, ast.Name):
        return left.id == right.id

    return (
        isinstance(left, ast.Constant)
        and isinstance(right, ast.Constant)
        and type(left.value) is type(right.value)
        and left.value == right.value
    )


def check_vacuous_assert(node: ast.Assert) -> Iterator[tuple[int, int, str]]:
    """
    Yield ``MXL024`` for vacuous ``assert True`` or ``assert X == X`` / ``assert X is X`` checks.

    :param node: ``ast.Assert`` statement node.
    :yields: ``(line, col, message)`` violation tuple when the assertion is trivially true.
    """
    test = node.test

    if isinstance(test, ast.Constant) and test.value is True:
        yield node.lineno, node.col_offset, "MXL024 remove vacuous 'assert True'"
        return

    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Eq, ast.Is))
        and _same_pure_expr(test.left, test.comparators[0])
    ):
        yield node.lineno, node.col_offset, "MXL024 vacuous self-comparison assertion always passes"
