#!/usr/bin/env python3
"""根据代码事实生成 docs/_meta.json，作为文档数字的单一事实源。"""
import json
import re
import pathlib
import ast
import argparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
migrations_dir = ROOT / "scripts" / "db" / "migrations"
migration_paths = sorted(migrations_dir.glob("v[0-9][0-9][0-9][0-9]_*.py"))
core_path = ROOT / "scripts" / "db" / "core.py"
schema_text = "\n".join(path.read_text(encoding="utf-8") for path in migration_paths)
core_text = core_path.read_text(encoding="utf-8")
raw_tables = re.findall(r"CREATE TABLE IF NOT EXISTS\s+(\w+)", schema_text)
# 只保留小写字母与下划线组成的表名，排除注释片段。
retired = set()
for path in migration_paths:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "RETIRED_TABLES"
                for target in node.targets):
            retired.update(ast.literal_eval(node.value))
tables = list(dict.fromkeys(t for t in raw_tables
                          if re.match(r"^[a-z_]+$", t) and t not in retired))
space_m = re.search(r"SPACE_TABLES\s*=\s*\[(.*?)\]", core_text, re.S)
space_tables = re.findall(r'"([^"]+)"', space_m.group(1)) if space_m else []

router_path = ROOT / "backend/server/routers/__init__.py"
registry = ast.parse(router_path.read_text(encoding="utf-8"))
router_modules = {
    alias.asname or alias.name: node.module.rsplit(".", 1)[-1]
    for node in registry.body if isinstance(node, ast.ImportFrom) and node.module
    for alias in node.names if alias.name == "router"
}
registered = next(node.value for node in registry.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == "routers" for target in node.targets))
routers = [router_modules[entry.id] for entry in registered.elts]

app_text = (ROOT / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
hub_imports = re.findall(r"""const\s+(\w+)\s*=\s*lazy\(\(\)\s*=>\s*import\(['"]@/hubs/""", app_text)
route_elements = re.findall(r"<Route\s[^>]*?element=\{(.*?)\}\s*/>", app_text, re.S)
hubs = sum(any(re.search(rf"<{name}\b", element) for element in route_elements) for name in hub_imports)

main_text = (ROOT / "backend" / "server" / "main.py").read_text(encoding="utf-8")
version_m = re.search(r'version="([^"]+)"', main_text)
version = version_m.group(1)

meta = {
    "version": version,
    "tables": len(tables),
    "tableList": tables,
    "spaceTables": len(space_tables),
    "routers": len(routers),
    "routerList": sorted(routers),
    "hubs": hubs,
    "generatedFrom": [
        *[path.relative_to(ROOT).as_posix() for path in migration_paths],
        "scripts/db/core.py",
        "backend/server/routers/__init__.py",
        "frontend/src/App.tsx",
        "backend/server/main.py",
    ],
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="仅检查仓库中的元数据是否与代码一致")
    args = parser.parse_args()
    out = ROOT / "docs" / "_meta.json"
    expected = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if not out.is_file() or out.read_text(encoding="utf-8") != expected:
            raise SystemExit("docs/_meta.json 已过期，请运行 python -m scripts.gen_docs_meta")
        print("docs/_meta.json is up to date")
    else:
        out.write_text(expected, encoding="utf-8")
        print("Wrote docs/_meta.json")
