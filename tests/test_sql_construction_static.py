import ast
from pathlib import Path


SQL_METHODS = {"execute", "executemany", "executescript"}


def _format_call(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"


def test_storage_sql_construction_has_no_dynamic_formatting():
    storage_path = Path("src/decision_mirror/storage")
    sql_calls = []
    violations = []

    for source_path in sorted(storage_path.glob("*.py")):
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in SQL_METHODS:
                continue

            sql_argument = node.args[0] if node.args else next(
                (
                    keyword.value
                    for keyword in node.keywords
                    if keyword.arg in {"sql", "query"}
                ),
                None,
            )
            sql_calls.append((source_path, node, sql_argument))

            if sql_argument is None:
                violations.append((source_path, node.lineno, "<missing SQL argument>"))
                continue

            for child in ast.walk(sql_argument):
                if isinstance(child, ast.JoinedStr):
                    violations.append((source_path, child.lineno, "f-string"))
                if isinstance(child, ast.BinOp) and isinstance(child.op, (ast.Add, ast.Mod)):
                    violations.append((source_path, child.lineno, "BinOp Add/Mod"))
                if _format_call(child):
                    violations.append((source_path, child.lineno, ".format()"))
            if not isinstance(sql_argument, ast.Constant) or not isinstance(sql_argument.value, str):
                violations.append((source_path, node.lineno, "non-literal SQL argument"))

    assert sql_calls, "Expected SQLite statements in storage/"
    assert not violations, f"Dynamically constructed SQL found: {violations}"
