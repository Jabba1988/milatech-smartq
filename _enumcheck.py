"""Сверяет все обращения UserRole.X / TicketStatus.X / ... со списком членов Enum."""
import ast, pathlib

# члены перечислений, как они объявлены в моделях
members = {
    "UserRole": [],
    "TicketStatus": [],
    "TicketPriority": [],
    "ServicePointType": [],
    "PmoCaseStatus": [],
    "RouteStepStatus": [],
}
model_files = list(pathlib.Path("backend/app/models").glob("*.py"))
for f in model_files:
    tree = ast.parse(f.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name in members:
            for sub in node.body:
                if isinstance(sub, ast.Assign):
                    for t in sub.targets:
                        if isinstance(t, ast.Name):
                            members[node.name].append(t.id)

print("Члены перечислений:")
for k, v in members.items():
    print(f"  {k} ({len(v)}): {', '.join(v)}")

print("\nНевалидные обращения (Enum.ЧЛЕН, которого нет):")
bad = 0
for f in pathlib.Path("backend").rglob("*.py"):
    if "__pycache__" in str(f):
        continue
    src = f.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in members and members[node.value.id]):
            if node.attr not in members[node.value.id]:
                bad += 1
                print(f"  {f}:{node.lineno}  {node.value.id}.{node.attr}")
print(f"  всего: {bad}")
