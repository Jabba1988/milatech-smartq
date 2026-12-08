import pathlib

for p in sorted(pathlib.Path(".").rglob("*")):
    s = str(p)
    if any(x in s for x in ("__pycache__", ".pyc", "node_modules", ".git\\")):
        continue
    if p.is_file():
        print(f"{p.stat().st_size:>8}  {s}")
