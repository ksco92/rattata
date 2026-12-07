"""Check and format blank-line spacing inside Python statement suites."""

import argparse
import ast
import codecs
import io
import sys
import tokenize
import warnings
from pathlib import Path

from black.comments import FMT_OFF, FMT_SKIP, contains_fmt_directive

from max_lint._rule_checks import docstring_node

COMPOUND_NAMES: dict[type[ast.stmt], str] = {
    ast.If: "if",
    ast.For: "for",
    ast.AsyncFor: "async for",
    ast.While: "while",
    ast.With: "with",
    ast.AsyncWith: "async with",
}
TRY_BLOCKS = (ast.Try, ast.TryStar)
IMPORT_STATEMENTS = (ast.Import, ast.ImportFrom)
TRIVIA_TOKENS = frozenset({tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER})


def _stmt_start_line(stmt: ast.stmt) -> int:
    """
    Return the 1-based start line of ``stmt``, including any leading decorators.

    :param stmt: statement AST node.
    :return: first physical line number of ``stmt``.
    """
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and stmt.decorator_list:
        return min(dec.lineno for dec in stmt.decorator_list)

    return stmt.lineno


def _is_guard_clause(stmt: ast.stmt) -> bool:
    """
    Return whether ``stmt`` is a short ``if <cond>: return ...`` guard clause of at most two lines.

    :param stmt: statement AST node.
    :return: True when ``stmt`` is an ``if`` without ``else`` whose sole body statement is ``return`` within two lines.
    """
    return (
        isinstance(stmt, ast.If)
        and not stmt.orelse
        and len(stmt.body) == 1
        and isinstance(stmt.body[0], ast.Return)
        and (stmt.end_lineno or stmt.lineno) - stmt.lineno <= 1
    )


def _spacing_reason(prev: ast.stmt, curr: ast.stmt) -> str | None:
    """
    Return the missing-blank-line reason for adjacent sibling statements ``prev`` and ``curr``, or ``None``.

    :param prev: preceding statement in the suite.
    :param curr: following statement in the suite.
    :return: diagnostic reason string when a blank line is required, otherwise None.
    """
    if _is_guard_clause(prev) and _is_guard_clause(curr):
        return None

    if isinstance(prev, IMPORT_STATEMENTS) and isinstance(curr, IMPORT_STATEMENTS):
        return None

    if isinstance(curr, ast.Return):
        return "missing blank line before return"

    curr_compound = COMPOUND_NAMES.get(type(curr))

    if curr_compound is not None:
        return f"missing blank line before {curr_compound}"

    prev_compound = COMPOUND_NAMES.get(type(prev))

    if prev_compound is not None:
        return f"missing blank line after {prev_compound}"

    if not isinstance(curr, TRY_BLOCKS) and (curr.end_lineno or curr.lineno) > _stmt_start_line(curr):
        return "missing blank line before multi-line statement"

    if not isinstance(prev, TRY_BLOCKS) and (prev.end_lineno or prev.lineno) > _stmt_start_line(prev):
        return "missing blank line after multi-line statement"

    return None


def _child_suites(stmt: ast.stmt) -> list[tuple[list[ast.stmt], bool]]:
    """
    Return ``(statements, should_check)`` child suites contained inside ``stmt``.

    :param stmt: statement AST node to descend into.
    :return: child suites in source order with a flag indicating whether spacing rules apply to each suite.
    """
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        body = stmt.body[1:] if docstring_node(stmt) is not None else stmt.body

        return [(body, True)]

    if isinstance(stmt, ast.ClassDef):
        return [(stmt.body, False)]

    if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While)):
        return [(stmt.body, True), (stmt.orelse, True)]

    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return [(stmt.body, True)]

    if isinstance(stmt, TRY_BLOCKS):
        return [
            (stmt.body, True),
            *((handler.body, True) for handler in stmt.handlers),
            (stmt.orelse, True),
            (stmt.finalbody, True),
        ]

    if isinstance(stmt, ast.Match):
        return [(case.body, True) for case in stmt.cases]

    return []


def _tokenize_comments(text: str) -> dict[int, int] | None:
    """
    Collect 1-based pure-comment lines and their column offsets, or return ``None`` on a black fmt directive.

    :param text: decoded UTF-8 Python source text.
    :return: mapping of pure-comment line numbers to column offsets, or None when formatting is opted out.
    """
    comments: dict[int, int] = {}
    code_lines: set[int] = set()

    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type in TRIVIA_TOKENS:
            continue

        if token.type == tokenize.COMMENT:
            if contains_fmt_directive(token.string, FMT_OFF | FMT_SKIP):
                return None

            comments[token.start[0]] = token.start[1]
        else:
            code_lines.update(range(token.start[0], token.end[0] + 1))

    return {line: col for line, col in comments.items() if line not in code_lines}


def _check_suite(stmts: list[ast.stmt], lines: list[str], comment_cols: dict[int, int]) -> list[tuple[int, str]]:
    r"""
    Return ``(line, reason)`` violations for consecutive sibling statements in one suite.

    :param stmts: statements in a single suite.
    :param lines: source lines split on ``\n`` only.
    :param comment_cols: pure-comment line numbers mapped to column offsets.
    :return: missing blank-line violations in ``stmts``.
    """
    violations: list[tuple[int, str]] = []

    for index in range(1, len(stmts)):
        prev, curr = stmts[index - 1], stmts[index]
        reason = _spacing_reason(prev, curr)

        if reason is None:
            continue

        prev_end = prev.end_lineno or prev.lineno
        curr_start = _stmt_start_line(curr)

        if curr_start <= prev_end:
            continue

        effective_start = curr_start

        while effective_start - 1 in comment_cols and comment_cols[effective_start - 1] <= curr.col_offset:
            effective_start -= 1

        if lines[effective_start - 2].strip():
            violations.append((effective_start, reason))

    return violations


def find_violations(text: str, comment_cols: dict[int, int]) -> list[tuple[int, str]]:
    """
    Find all missing blank-line spacing violations in ``text`` using an iterative traversal.

    :param text: decoded UTF-8 Python source text.
    :param comment_cols: mapping of 1-based pure-comment line numbers to their column offsets.
    :return: sorted ``(line, reason)`` pairs where each ``line`` is the 1-based line needing a blank line above it.
    """
    tree = ast.parse(text)
    lines = text.split("\n")
    violations: list[tuple[int, str]] = []
    stack: list[tuple[list[ast.stmt], bool]] = [(tree.body, False)]

    while stack:
        stmts, check_suite = stack.pop()

        if check_suite:
            violations.extend(_check_suite(stmts, lines, comment_cols))

        children: list[tuple[list[ast.stmt], bool]] = []

        for stmt in stmts:
            children.extend(_child_suites(stmt))

        stack.extend(reversed(children))

    violations.sort()

    return violations


def _insert_blank_lines(text: str, mark: bytes, insert_at: set[int]) -> bytes:
    """
    Insert one empty line before each 1-based line number in ``insert_at``, preserving BOM and line endings.

    :param text: decoded UTF-8 Python source text without BOM.
    :param mark: original UTF-8 BOM prefix, or empty bytes.
    :param insert_at: 1-based line numbers before which an empty line is inserted.
    :return: rewritten UTF-8 bytes.
    """
    rebuilt: list[str] = []

    for line_no, line in enumerate(text.split("\n"), start=1):
        if line_no in insert_at:
            rebuilt.append("\r" if line.endswith("\r") else "")

        rebuilt.append(line)

    return mark + "\n".join(rebuilt).encode("utf-8")


def _inserts_only_blank_lines(raw: bytes, fixed: bytes) -> bool:
    """
    Return whether ``fixed`` is ``raw`` with one or more empty lines inserted and nothing else changed.

    :param raw: original file bytes.
    :param fixed: rewritten file bytes.
    :return: True when every line of ``raw`` appears unchanged in order and every added line is empty.
    """
    old = raw.split(b"\n")
    new = fixed.split(b"\n")
    matched = 0

    for line in new:
        if matched < len(old) and line == old[matched]:
            matched += 1
        elif line not in (b"", b"\r"):
            return False

    return matched == len(old) < len(new)


def main(argv: list[str]) -> int:
    """
    Check or rewrite blank-line spacing in each eligible UTF-8 Python file named in ``argv``.

    A file with a bare carriage return, non-UTF-8 encoding, black fmt directive, or syntax/read error is skipped; a write error stops.

    :param argv: CLI arguments (``[--check] [--] <files...>``).
    :return: 0 when every eligible file is clean or rewritten safely, otherwise 1.
    """
    parser = argparse.ArgumentParser(prog="max-lint-spacing")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("files", nargs="*")
    arguments = parser.parse_args(argv)
    failed = False

    for name in arguments.files:
        path = Path(name)

        try:
            raw = path.read_bytes()

            if b"\r" in raw.replace(b"\r\n", b""):
                continue

            if codecs.lookup(tokenize.detect_encoding(io.BytesIO(raw).readline)[0]).name not in ("utf-8", "utf-8-sig"):
                continue

            mark = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
            text = raw.removeprefix(mark).decode("utf-8")
            comment_cols = _tokenize_comments(text)

            if comment_cols is None:
                continue

            violations = find_violations(text, comment_cols)
        except Exception:
            continue

        if not violations:
            continue

        if arguments.check:
            for line_no, reason in violations:
                print(f"{name}:{line_no}:1: MXL025 {reason}")

            failed = True
            continue

        fixed = _insert_blank_lines(text, mark, {line_no for line_no, _ in violations})

        try:
            safe = _inserts_only_blank_lines(raw, fixed) and ast.dump(ast.parse(fixed)) == ast.dump(ast.parse(raw))
            stream = path.open("wb") if safe else None
        except Exception:
            stream = None

        if stream is None:
            for line_no, reason in violations:
                print(f"{name}:{line_no}:1: MXL025 {reason}")

            failed = True
            continue

        with stream:
            stream.write(fixed)

    return 1 if failed else 0


if __name__ == "__main__":  # gremlin: pardon[untestable] CLI entrypoint calls sys.exit
    warnings.simplefilter("ignore")
    sys.exit(main(sys.argv[1:]))
