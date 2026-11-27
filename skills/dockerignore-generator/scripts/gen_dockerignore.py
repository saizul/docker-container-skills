#!/usr/bin/env python3
"""Generate a .dockerignore for a project and check what a build context would send.

Modes:
  (default)  detect the project type(s) and print a suggested .dockerignore (dry run)
  --write    write it to DIR/.dockerignore (refuses to overwrite; use --merge or --force)
  --check    apply DIR/.dockerignore (or --ignore-file) with Docker's matching rules and
             report secrets that would be sent to the builder (.env, keys, cloud
             credentials), large included folders and the total context size

Never reads or prints file contents, only names and sizes. Exit codes: 0 = ok,
1 = secrets or high findings in --check, 2 = error.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys

COMMON = [
    "# Version control and editor files",
    ".git",
    "**/.gitignore",
    ".github",
    ".gitlab-ci.yml",
    "**/.DS_Store",
    ".idea",
    ".vscode",
    "**/*.swp",
    "",
    "# Docker files themselves (keep the build context small; they are not needed inside the image)",
    "**/Dockerfile*",
    "**/*.Dockerfile",
    "**/.dockerignore",
    "**/compose*.y*ml",
    "**/docker-compose*.y*ml",
    "",
    "# Secrets and local configuration: never send these to the builder",
    "**/.env",
    "**/.env.*",
    "!**/.env.example",
    "!**/.env.sample",
    "!**/.env.template",
    "**/*.pem",
    "**/*.key",
    "**/*.p12",
    "**/*.pfx",
    "**/id_rsa*",
    "**/id_ed25519*",
    "**/.npmrc",
    "**/.pypirc",
    "**/.netrc",
    "**/.git-credentials",
    "**/*.tfstate*",
    "**/*.tfvars",
    ".aws",
    ".ssh",
    ".kube",
    "secrets",
    "",
    "# Logs, coverage, temp files",
    "**/*.log",
    "**/coverage",
    "**/tmp",
    "**/.cache",
    "",
    "# Docs (remove these lines if the image serves them)",
    "**/*.md",
    "!README.md",
    "docs",
]

TYPES = {
    "node": {
        "markers": ["package.json"],
        "lines": [
            "**/node_modules",
            "**/npm-debug.log*",
            "**/yarn-error.log*",
            "**/.pnpm-store",
            ".yarn/cache",
            ".next",
            ".nuxt",
            ".svelte-kit",
            ".turbo",
            "dist",
            "build",
            "out",
            "**/.eslintcache",
        ],
    },
    "python": {
        "markers": ["pyproject.toml", "requirements.txt", "setup.py", "Pipfile", "uv.lock", "poetry.lock"],
        "lines": [
            "**/__pycache__",
            "**/*.py[cod]",
            "**/.venv",
            "**/venv",
            "**/.tox",
            "**/.nox",
            "**/.pytest_cache",
            "**/.mypy_cache",
            "**/.ruff_cache",
            "**/*.egg-info",
            "**/.ipynb_checkpoints",
            "dist",
            "build",
            "htmlcov",
            ".coverage",
        ],
    },
    "go": {
        "markers": ["go.mod"],
        "lines": ["bin", "**/*.test", "**/*.out", "vendor"],
    },
    "java": {
        "markers": ["pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"],
        "lines": ["target", "build", ".gradle", "**/*.class", "out", ".mvn/wrapper/maven-wrapper.jar"],
    },
    "ruby": {
        "markers": ["Gemfile"],
        "lines": ["vendor/bundle", ".bundle", "log", "tmp", "storage", "public/assets", "public/packs", "spec"],
    },
    "php": {
        "markers": ["composer.json"],
        "lines": [
            "vendor",
            "**/node_modules",
            "storage/logs",
            "storage/framework/cache",
            "bootstrap/cache",
            ".phpunit*",
        ],
    },
    "rust": {
        "markers": ["Cargo.toml"],
        "lines": ["target", "**/*.rs.bk"],
    },
    "dotnet": {
        "markers": ["*.csproj", "*.fsproj", "*.sln"],
        "lines": ["**/bin", "**/obj", "**/*.user", "**/TestResults"],
    },
}

SECRET_GLOBS = [
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa",
    "id_rsa.*",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    "id_ed25519.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    ".htpasswd",
    "credentials.json",
    "credentials",
    "service-account*.json",
    "*.tfstate",
    "*.tfstate.backup",
    "*.tfvars",
    "kubeconfig",
]
SECRET_DIRS = {".aws", ".ssh", ".gnupg", ".kube", ".docker"}
SAFE_SUFFIXES = (".example", ".sample", ".template", ".dist", ".pub")
BIG_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "target",
    "dist",
    "build",
    ".next",
    "vendor",
    "__pycache__",
    "coverage",
    ".terraform",
}


def detect(root: str) -> list[str]:
    try:
        names = os.listdir(root)
    except OSError as exc:
        raise ValueError(str(exc)) from exc
    found = []
    for t, spec in TYPES.items():
        if any(fnmatch.filter(names, m) for m in spec["markers"]):
            found.append(t)
    return found


def generate(types: list[str]) -> str:
    out = [
        "# .dockerignore generated by dockerignore-generator",
        f"# project types: {', '.join(types) or 'generic'}",
        "",
    ]
    out += COMMON
    seen = {ln for ln in COMMON if ln and not ln.startswith("#")}
    for t in types:
        lines = [ln for ln in TYPES[t]["lines"] if ln not in seen]
        if lines:
            out += ["", f"# {t}"] + lines
            seen.update(lines)
    return "\n".join(out).rstrip() + "\n"


def _pattern_to_regex(pattern: str) -> re.Pattern:
    """Translate a .dockerignore pattern the way moby/patternmatcher does."""
    out = "^"
    i = 0
    n = len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                i += 1
                if i + 1 < n and pattern[i + 1] == "/":
                    i += 1
                    out += "(.*/)?"
                else:
                    out += ".*"
            else:
                out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out += re.escape(c)
            else:
                cls = pattern[i + 1 : j]
                if cls.startswith("!") or cls.startswith("^"):
                    cls = "^" + cls[1:]
                out += "[" + cls.replace("\\", "\\\\") + "]"
                i = j
        elif c == "\\" and i + 1 < n:
            i += 1
            out += re.escape(pattern[i])
        else:
            out += re.escape(c)
        i += 1
    return re.compile(out + "$")


def compile_patterns(text: str) -> list[tuple[bool, str, re.Pattern]]:
    rules = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        neg = line.startswith("!")
        if neg:
            line = line[1:].strip()
        line = os.path.normpath(line).replace(os.sep, "/").lstrip("/")
        if line in ("", "."):
            continue
        rules.append((neg, line, _pattern_to_regex(line)))
    return rules


def is_excluded(rel: str, rules) -> bool:
    """Docker semantics: last matching rule wins; a rule also matches if it matches a parent dir."""
    parts = rel.split("/")
    candidates = ["/".join(parts[: k + 1]) for k in range(len(parts))]
    excluded = False
    for neg, _src, rx in rules:
        if any(rx.match(c) for c in candidates):
            excluded = not neg
    return excluded


def is_secret(name: str) -> bool:
    low = name.lower()
    if low.endswith(SAFE_SUFFIXES):
        return False
    return any(fnmatch.fnmatch(low, g) for g in SECRET_GLOBS)


def check(root: str, ignore_text: str | None, large_dir_bytes: int = 10_000_000) -> dict:
    rules = compile_patterns(ignore_text or "")
    has_negation = any(neg for neg, _, _ in rules)
    secrets, big_dirs = [], []
    total_bytes, total_files = 0, 0
    dir_sizes: dict = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        keep = []
        for d in sorted(dirnames):
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if os.path.islink(os.path.join(dirpath, d)):
                continue
            excluded = is_excluded(rel, rules)
            if not excluded and d in SECRET_DIRS:
                secrets.append({"path": rel + "/", "kind": "credential directory"})
            if excluded and not has_negation:
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in filenames:
            rel = f"{rel_dir}/{f}" if rel_dir else f
            if is_excluded(rel, rules):
                continue
            try:
                size = os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                continue
            total_bytes += size
            total_files += 1
            top = rel.split("/")[0] if "/" in rel else "."
            dir_sizes[top] = dir_sizes.get(top, 0) + size
            for part in rel.split("/")[:-1]:
                if part in BIG_DIRS:
                    dir_sizes.setdefault("__flag__" + part, 0)
            if is_secret(f):
                secrets.append({"path": rel, "kind": "secret-like file"})
    flagged = sorted(k[len("__flag__") :] for k in dir_sizes if k.startswith("__flag__"))
    for name in flagged:
        big_dirs.append({"name": name, "reason": "dependency/build/VCS folder included in the context"})
    sizes = sorted(((k, v) for k, v in dir_sizes.items() if not k.startswith("__flag__")), key=lambda kv: -kv[1])
    large = [{"path": k, "bytes": v} for k, v in sizes if v >= large_dir_bytes and k != "."]
    return {
        "dockerignore": ignore_text is not None,
        "rules": len(rules),
        "context_bytes": total_bytes,
        "context_files": total_files,
        "secrets": sorted(secrets, key=lambda s: s["path"]),
        "included_heavy_dirs": big_dirs,
        "large_paths": large[:10],
    }


def human(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1000
    return f"{n:.1f}GB"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dir", nargs="?", default=".", help="build context / project directory (default: .)")
    p.add_argument("--type", action="append", choices=sorted(TYPES), help="force project type(s) (repeatable)")
    p.add_argument("--write", action="store_true", help="write DIR/.dockerignore")
    p.add_argument("--merge", action="store_true", help="with --write: append missing lines to an existing file")
    p.add_argument("--force", action="store_true", help="with --write: overwrite an existing file")
    p.add_argument("--check", action="store_true", help="audit what the current .dockerignore lets through")
    p.add_argument("--ignore-file", help="with --check: use this file instead of DIR/.dockerignore")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    root = args.dir
    if not os.path.isdir(root):
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2
    target = os.path.join(root, ".dockerignore")

    if args.check:
        path = args.ignore_file or target
        text = None
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            except OSError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        report = check(root, text)
        bad = bool(report["secrets"])
        if args.json:
            print(json.dumps(report, indent=2))
            return 1 if bad else 0
        src = path if text is not None else "none (everything is sent)"
        print(f"context: {root}  .dockerignore: {src}")
        print(f"would send {report['context_files']} files, {human(report['context_bytes'])}")
        for s in report["secrets"]:
            print(f"  HIGH   secret sent to builder: {s['path']} ({s['kind']})")
        for d in report["included_heavy_dirs"]:
            print(f"  MEDIUM {d['name']}/ included: {d['reason']}")
        for lp in report["large_paths"]:
            print(f"  INFO   large: {lp['path']} {human(lp['bytes'])}")
        if bad:
            print("fix: add the paths above to .dockerignore, then rotate any secret that was already in an image.")
        return 1 if bad else 0

    try:
        types = args.type or detect(root)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    content = generate(types)
    if not args.write:
        if args.json:
            print(json.dumps({"types": types, "content": content}, indent=2))
        else:
            print(content, end="")
        return 0
    if os.path.exists(target) and not (args.merge or args.force):
        print(f"error: {target} exists; use --merge to append missing lines or --force to overwrite", file=sys.stderr)
        return 2
    added = content.count("\n")
    try:
        if os.path.exists(target) and args.merge:
            with open(target, encoding="utf-8") as fh:
                existing = fh.read()
            have = {ln.strip() for ln in existing.splitlines()}
            new = [ln for ln in content.splitlines() if ln and not ln.startswith("#") and ln not in have]
            added = len(new)
            if new:
                with open(target, "a", encoding="utf-8") as fh:
                    sep = "" if existing.endswith("\n") or not existing else "\n"
                    fh.write(sep + "\n# added by dockerignore-generator\n" + "\n".join(new) + "\n")
        else:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(content)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"types": types, "written": target, "lines_added": added}, indent=2))
    else:
        print(f"wrote {target} ({added} lines added, types: {', '.join(types) or 'generic'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
