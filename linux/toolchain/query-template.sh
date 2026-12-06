#!/usr/bin/env bash
# AI-facing query helper for the local-toolchain-linux skill.
# Reads only the inventory.json beside this script; no source directory needed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
INV="$HERE/inventory.json"
MD="$HERE/inventory.md"

JSON=0
ARGS=()
for arg in "$@"; do
  case "$arg" in
    --json|-json|-Json) JSON=1 ;;
    *) ARGS+=("$arg") ;;
  esac
done
export JSON
CMD="${ARGS[0]:-help}"
ARG="${ARGS[1]:-}"

if [ ! -f "$INV" ]; then
  echo "inventory.json not found beside query.sh: $INV" >&2
  echo "Ask the maintainer to run 'bash toolchain.sh refresh'." >&2
  exit 2
fi

case "$CMD" in
  list)
    python3 - "$INV" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
tools = data.get("tools", [])
if os.environ.get("JSON") == "1":
    print(json.dumps(tools, ensure_ascii=False, indent=2))
else:
    print(f"{'ID':20} {'CATEGORY':18} {'VERSION':38} {'STATUS':10} PATH")
    for t in sorted(tools, key=lambda x: (x.get("category", ""), x.get("id", ""))):
        print(f"{t.get('id',''):20} {t.get('category',''):18} {str(t.get('version') or '')[:38]:38} {t.get('status',''):10} {t.get('path') or t.get('command') or ''}")
PY
    ;;
  find)
    python3 - "$INV" "$ARG" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
q = sys.argv[2].lower()
if not q:
    print("Usage: query.sh find <query>")
    raise SystemExit(0)
items = []
for t in data.get("tools", []):
    parts = [t.get("id"), t.get("name"), t.get("category"), t.get("command"), t.get("path"),
             t.get("notes"), t.get("update_channel"), t.get("update_note")]
    parts += t.get("tags", []) or []
    haystack = " ".join(str(p) for p in parts if p).lower()
    if q in haystack:
        items.append(t)
if os.environ.get("JSON") == "1":
    print(json.dumps(items, ensure_ascii=False, indent=2))
else:
    print(f"Matches for '{sys.argv[2]}': {len(items)}")
    for t in items:
        print(f"{t.get('id',''):20} {t.get('category',''):18} {t.get('status',''):10} {t.get('path') or t.get('command') or ''}  {t.get('version') or ''}")
PY
    ;;
  config)
    python3 - "$INV" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
facts = data.get("config_facts", [])
if os.environ.get("JSON") == "1":
    print(json.dumps(facts, ensure_ascii=False, indent=2))
else:
    for f in facts:
        print(f"{f.get('id','')}: {f.get('title','')}")
        print(f"  value: {f.get('value','')}")
        print(f"  usage: {f.get('usage','')}")
    print("\nConventions:")
    conventions = data.get("conventions", {})
    if isinstance(conventions, dict):
        for k, v in conventions.items():
            print(f" - {k}: {v}")
    else:
        for c in conventions:
            print(" -", c)
    print("\nEnv facts:")
    for k, v in data.get("env_facts", {}).items():
        print(f" {k} = {v}")
    print("\nProject dirs:")
    for k, v in data.get("project_dirs", {}).items():
        print(f" {k} = {v}")
PY
    ;;
  doctor)
    python3 - "$INV" <<'PY'
import json, os, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
required = [
    "python3", "uv", "node", "npm", "npx", "pnpm", "git", "gh", "opencode",
    "java", "javac", "adb", "sdkmanager", "apktool", "jadx", "jadx-headless-mcp",
    "ghidra", "rizin", "tshark", "capinfos", "objdump", "wabt", "ilspycmd",
    "dotnet", "chrome", "rea-mcp", "rea-skill", "jq", "curl", "wget", "unzip",
    "zip", "tar",
]
tool_map = {t.get("id"): t for t in data.get("tools", [])}
results = []
problems = 0
for tool_id in required:
    t = tool_map.get(tool_id)
    if not t or t.get("status") != "installed":
        results.append({"id": tool_id, "status": "missing"})
        problems += 1
    else:
        results.append({"id": tool_id, "status": "ok", "version": t.get("version")})
if os.environ.get("JSON") == "1":
    print(json.dumps({"problems": problems, "results": results}, ensure_ascii=False, indent=2))
else:
    for r in results:
        if r["status"] == "missing":
            print(f"MISSING  {r['id']}")
        else:
            print(f"OK       {r['id']}  {r.get('version') or ''}")
    print("")
    print(f"doctor: {problems} problem(s). Missing entries may be optional on this host.")
raise SystemExit(1 if problems else 0)
PY
    ;;
  summary)
    python3 - "$INV" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print(json.dumps({
    "summary": data.get("summary", {}),
    "generated_at": data.get("generated_at"),
    "scope": data.get("scope", ""),
    "skill_id": data.get("skill_id", ""),
}, ensure_ascii=False, indent=2))
PY
    ;;
  raw)
    cat "$INV"
    ;;
  md)
    if [ -f "$MD" ]; then cat "$MD"; else echo "inventory.md not found: $MD" >&2; exit 2; fi
    ;;
  help|*)
    cat <<'TXT'
Usage: query.sh <command> [arg] [--json]

  list             List all tools (--json for manifest records)
  find <query>     Filter by id/name/category/path/tag/notes/update channel
  config           Show config facts, conventions, env facts, project dirs
  doctor           Check the core tool set (exit 1 if anything is missing)
  summary          Show summary, generation time, scope, skill id
  raw              Print the full inventory.json manifest
  md               Print the generated inventory.md mirror
  help             Show this help

Before claiming a tool is missing, run `find <name>` or read inventory.json.
TXT
    ;;
esac
