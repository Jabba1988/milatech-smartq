import pathlib, py_compile, traceback

ok = True
for p in sorted(pathlib.Path("backend").rglob("*.py")):
    try:
        py_compile.compile(str(p), doraise=True, cfile=None)
    except Exception as e:
        ok = False
        print("SYNTAX FAIL", p, e)
print("== syntax ok ==" if ok else "== syntax failures ==")

# duplicate top-level class/function definitions in a module (real bug markers)
import ast
for p in sorted(pathlib.Path("backend/app").rglob("*.py")):
    tree = ast.parse(p.read_text(encoding="utf-8"))
    seen = {}
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            seen.setdefault(node.name, []).append(node.lineno)
    for name, lines in seen.items():
        if len(lines) > 1:
            print(f"DUPLICATE DEF {p}: {name} at lines {lines}")
