"""Parse pulled DIM modules into a field dependency graph for index.html.

Usage: python build.py [root ...]   (default: ../module_dump)
Writes data.js next to this script.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
CLASS_ALIASES = {"ConductorSpan": "Span", "ConductorSpanEnvironment": "SpanEnvironment"}
CORE_NAV = {"stack": "SpanStack", "stacks": "SpanStack", "model": "Model"}

FIELD_RE = re.compile(r"^  ([A-Za-z_]\w*):\s*(public_formula|formula|public_property|property)\(")
HEADER_RE = re.compile(r"^(class|class_extension)\(\s*(\"[^\"]+\"|[^,\s]+)\s*,")
SEG = r"(?:[a-z_]\w*~|~)?[A-Za-z_]\w*(?:\(\))?(?:\[[^\[\]]*\])*"
CHAIN_RE = re.compile(rf"(?<![\w.~\"]){SEG}(?:\s*\.\s*{SEG})*")
SEG_RE = re.compile(rf"{SEG}")


def strip_code(text):
    """Blank out comments and string literals, keeping offsets and newlines."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i)); i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", text[i:j])); i = j
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out.append('"' + re.sub(r"[^\n]", " ", text[i + 1:j - 1]) + '"'); i = j
        else:
            out.append(c); i += 1
    return "".join(out)


def class_key(raw, module):
    raw = raw.strip('"')
    owner, _, rest = raw.rpartition("~")
    parts = rest.split(":C:")
    parts[0] = CLASS_ALIASES.get(parts[0], parts[0])
    return owner or module, ":C:".join(parts)


def parse_module(mod_dir, key):
    fields = []
    for f in sorted((mod_dir / "Types").glob("*.dim")) if (mod_dir / "Types").is_dir() else []:
        text = f.read_text(encoding="utf-8")
        lines = text.split("\n")
        stripped = strip_code(text).split("\n")
        cls, owner, cur = None, None, None
        for ln, (line, sline) in enumerate(zip(lines, stripped)):
            m = HEADER_RE.match(line)
            if m:
                owner, cls = class_key(m.group(2), key)
                continue
            m = FIELD_RE.match(line)
            if m and cls:
                cur = {"module": key, "cls": cls, "owner": owner, "name": m.group(1),
                       "kind": m.group(2), "file": str(f.relative_to(mod_dir.parent)).replace("\\", "/"),
                       "line": ln + 1, "lines": [line], "slines": [sline], "doc": []}
                k = ln - 1
                while k >= 0 and lines[k].strip().startswith("///"):
                    cur["doc"].insert(0, lines[k].strip()[3:].strip()); k -= 1
                fields.append(cur)
            elif cur is not None:
                if line.startswith(")") or (line.startswith("  ") and line.strip().startswith("///")):
                    cur = None
                else:
                    cur["lines"].append(line); cur["slines"].append(sline)
    return fields


def resolve_project(modules):
    fields = [f for fs in modules.values() for f in fs]
    by_mod_name = defaultdict(list)
    classes = set()
    for i, f in enumerate(fields):
        f["id"] = i
        by_mod_name[(f["module"], f["name"])].append(i)
        classes.add(f["cls"])
    edges = {}

    def next_classes(cls, name, pos, qualified, hits, own):
        if hits:
            return None
        if name.startswith("c_") and cls:
            nxt = {f"{c}:C:{name}" for c in cls} & classes
            if nxt:
                return nxt
        if pos == 0 and not qualified and name.endswith("_item"):
            nxt = {c for c in classes if c.endswith(":C:c_" + name[:-5]) and c != own}
            if nxt:
                return nxt
        if not qualified:
            pascal = "".join(p.capitalize() for p in name.split("_"))
            for cand in (CORE_NAV.get(name.lower()), pascal, pascal[:-1]):
                if cand in classes:
                    return {cand}
        return None

    def link(src, dst, amb):
        if src == dst:
            return
        prev = edges.get((src, dst))
        edges[(src, dst)] = amb if prev is None else (prev and amb)

    for f in fields:
        code = "\n".join(f["slines"])
        code = code[code.index(":") + 1:]
        for m in CHAIN_RE.finditer(code):
            after = code[m.end():m.end() + 3].lstrip()
            segs = SEG_RE.findall(m.group(0))
            if after.startswith("(") or (after.startswith(":") and not after.startswith("::")):
                segs = segs[:-1]
            cls = {f["cls"]}
            for pos, seg in enumerate(segs):
                base = re.sub(r"(\(\)|\[[^\[\]]*\])+$", "", seg)
                if seg.endswith("()") and base == "model":
                    cls = {"Model"}; continue
                mod, _, name = base.rpartition("~")
                qualified = mod not in ("", "~")
                mod = mod if qualified else f["module"]
                cands = by_mod_name.get((mod, name), [])
                hits = [c for c in cands if fields[c]["cls"] in cls] if cls else []
                if hits:
                    for c in hits:
                        link(c, f["id"], len(hits) > 1)
                elif pos > 0 or "~" in base:
                    for c in cands:
                        link(c, f["id"], len(cands) > 1)
                cls = next_classes(cls, name, pos, qualified, hits, f["cls"])
    return fields, edges


def find_projects(roots):
    projects = defaultdict(dict)
    for root in roots:
        root = Path(root).resolve()
        for hj in sorted(root.rglob("module.neara.hjson")):
            mod_dir = hj.parent
            m = re.search(r'^\s*key:\s*"([^"]+)"', hj.read_text(encoding="utf-8"), re.M)
            key = m.group(1) if m else mod_dir.name
            proj = mod_dir.parent.name if mod_dir.parent != root else root.name
            projects[proj][key] = parse_module(mod_dir, key)
    return projects


def main():
    roots = sys.argv[1:] or [HERE / ".." / "module_dump"]
    out = {}
    for proj, modules in sorted(find_projects(roots).items()):
        fields, edges = resolve_project(modules)
        out[proj] = {
            "fields": [{k: f[k] for k in ("module", "cls", "owner", "name", "kind", "file", "line", "doc")}
                       | {"code": "\n".join(f["lines"])} for f in fields],
            "edges": [[s, d, int(a)] for (s, d), a in edges.items()],
        }
        amb = sum(1 for a in edges.values() if a)
        print(f"{proj}: {len(modules)} modules, {len(fields)} fields, {len(edges)} edges ({amb} ambiguous)")
    (HERE / "data.js").write_text("window.FIELD_DATA = " + json.dumps(out, separators=(",", ":")) + ";\n",
                                  encoding="utf-8")


if __name__ == "__main__":
    main()
