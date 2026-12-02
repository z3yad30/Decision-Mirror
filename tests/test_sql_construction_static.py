import ast
from pathlib import Path


def test_storage_sql_statements_are_literal_strings():
    source_path = Path("src/decision_mirror/storage/sqlite_store.py")
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    sql_calls = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"execute", "executemany", "executescript"}:
            continue
        sql_argument = node.args[0] if node.args else next(
            (
                keyword.value
                for keyword in node.keywords
                if keyword.arg in {"sql", "query"}
            ),
            None,
        )
        sql_calls.append((node, sql_argument))

    assert sql_calls, "Expected SQLite statements in SQLiteStore"
    dynamic_statements = [
        (
            call.lineno,
            ast.unparse(sql_argument) if sql_argument is not None else "<missing SQL argument>",
        )
        for call, sql_argument in sql_calls
        if not isinstance(sql_argument, ast.Constant)
        or not isinstance(sql_argument.value, str)
    ]
    assert not dynamic_statements, (
        "SQL text must be a string literal; bind runtime values with placeholders. "
        f"Dynamic SQL at {dynamic_statements}"
    )
