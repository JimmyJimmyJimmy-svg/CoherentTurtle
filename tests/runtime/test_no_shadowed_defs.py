"""A class or module that defines the same name twice keeps only the last definition. The first real-Mac CI run of
the P1 engine commit lost the macOS process backend this way (a second _Darwin._sysctl_int with another signature made
__init__ fail; the code fell back to ps-only and doctor failed on every Mac). The emulated backend never runs that path,
so this checks every Python file in the toolkit for a function or method defined twice in one scope."""
import ast
import pathlib
import sys

KIT = pathlib.Path(__file__).resolve().parents[2]
SKIP = {"node_modules", ".tools", ".git", "vendor"}


def dups(tree):
    out = []

    def scope(body, where):
        seen = {}
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decos = {ast.unparse(d) for d in n.decorator_list}
                # property setters / overloads / singledispatch registrations legitimately reuse a name
                if not any(d.endswith((".setter", ".deleter", ".register")) or d in ("overload", "typing.overload")
                           for d in decos):
                    if n.name in seen:
                        out.append(f"{where}{n.name} (lines {seen[n.name]} and {n.lineno})")
                    seen[n.name] = n.lineno
                scope(n.body, f"{where}{n.name}.")
            elif isinstance(n, ast.ClassDef):
                scope(n.body, f"{where}{n.name}.")
    scope(tree.body, "")
    return out


bad = []
n = 0
for p in sorted(KIT.rglob("*.py")):
    if SKIP & set(p.relative_to(KIT).parts):
        continue
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
    except (SyntaxError, UnicodeDecodeError):
        continue
    n += 1
    bad += [f"{p.relative_to(KIT)}: {d}" for d in dups(tree)]
print(f"{n} files checked")
if bad:
    print("defined twice in one scope (the first is silently lost):")
    print("\n".join("  " + b for b in bad))
    sys.exit(1)
print("ok")
