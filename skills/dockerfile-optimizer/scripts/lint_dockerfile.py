#!/usr/bin/env python3
"""Lint a Dockerfile for slow builds, big images and unsafe defaults.

Checks cache-busting instruction order (COPY . before dependency installs), apt/apk/pip
without cleanup or cache flags, ADD where COPY fits, missing USER, floating base tags
(latest / untagged), many consecutive RUN layers, shell-form CMD/ENTRYPOINT, pipes without
pipefail, secrets in ENV/ARG (names only, never values), chown -R after COPY, and more.

Read-only. Exit codes: 0 = no findings at or above --fail-on, 1 = findings, 2 = error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]

RULES = {
    "base.latest": ("medium", "Pin the base image to a version tag (and ideally a digest: image:1.2@sha256:...)."),
    "base.untagged": ("medium", "Add an explicit version tag; an untagged image means :latest."),
    "order.copy-before-deps": (
        "high",
        "Copy only the dependency manifests first (package.json + lockfile, requirements.txt, go.mod/go.sum), "
        "install dependencies, then COPY the rest; otherwise every source change re-installs everything.",
    ),
    "apt.no-install-recommends": ("medium", "Use 'apt-get install -y --no-install-recommends'."),
    "apt.no-cleanup": (
        "medium",
        "End the same RUN with 'rm -rf /var/lib/apt/lists/*', or use "
        "'--mount=type=cache,target=/var/lib/apt' (and /var/cache/apt).",
    ),
    "apt.update-alone": (
        "medium",
        "Run 'apt-get update' and 'apt-get install' in the same RUN; a cached update layer installs stale packages.",
    ),
    "apt.upgrade": ("low", "Avoid apt-get upgrade in images; rebuild on a newer base image tag instead."),
    "apk.no-cache": ("medium", "Use 'apk add --no-cache' (or a cache mount on /var/cache/apk)."),
    "pip.no-cache-dir": (
        "medium",
        "Use 'pip install --no-cache-dir', ENV PIP_NO_CACHE_DIR=1, or '--mount=type=cache,target=/root/.cache/pip'.",
    ),
    "npm.install": ("low", "Use 'npm ci' (lockfile, reproducible) instead of 'npm install' in images."),
    "add.local": ("medium", "Use COPY for local files; ADD also fetches URLs and auto-extracts archives."),
    "user.missing": ("medium", "Create an unprivileged user and switch to it in the final stage: USER app (or 10001)."),
    "user.root": ("medium", "The final stage ends as root; switch to an unprivileged USER after installing packages."),
    "layers.many-run": ("low", "Merge consecutive RUN instructions with && (or a heredoc) to cut layers and size."),
    "run.pipefail": (
        "low",
        'Add SHELL ["/bin/bash", "-o", "pipefail", "-c"] or \'set -o pipefail\' so a failing '
        "command in a pipe fails the build.",
    ),
    "run.cd": ("low", "Use WORKDIR instead of 'cd' at the start of RUN."),
    "run.sudo": ("low", "Do not use sudo in a Dockerfile; build steps already run as the current USER."),
    "run.chown-after-copy": (
        "medium",
        "Use 'COPY --chown=user:group' instead of a later 'RUN chown -R'; chown copies every file into a new layer.",
    ),
    "secret.env": (
        "high",
        "Never bake secrets into ENV; pass them at runtime, or use 'RUN --mount=type=secret,id=...' for build steps.",
    ),
    "secret.arg": (
        "medium",
        "Build args are visible in 'docker history'; use 'RUN --mount=type=secret,id=...' for credentials.",
    ),
    "cmd.shell-form": (
        "medium",
        'Use exec form: CMD ["app", "--flag"]. Shell form runs /bin/sh as PID 1, which does not forward SIGTERM.',
    ),
    "maintainer.deprecated": ("low", "MAINTAINER is deprecated; use LABEL org.opencontainers.image.authors=..."),
    "stage.single-with-build": (
        "info",
        "Build tools end up in the runtime image; use a multi-stage build and COPY --from=build only the artifacts.",
    ),
    "context.no-dockerignore": (
        "info",
        "No .dockerignore next to the build context: .git, node_modules, .env and build output are sent to the "
        "builder. Generate one with the dockerignore-generator skill.",
    ),
}

DEP_INSTALL_RE = re.compile(
    r"\b(npm\s+(ci|install|i)\b|yarn(\s+install\b|\s*($|&&|;))|pnpm\s+(install|i)\b|pip3?\s+install\s+(-r|--requirement)"
    r"|poetry\s+install|uv\s+sync|pipenv\s+install|go\s+mod\s+download|bundle\s+install|composer\s+install"
    r"|mvn\b.*dependency:(go-offline|resolve)|gradle\b.*dependencies|cargo\s+fetch|dotnet\s+restore)"
)
APT_INSTALL_RE = re.compile(r"\bapt(-get)?\s+(?:-\S+\s+)*install\b")
APT_UPDATE_RE = re.compile(r"\bapt(-get)?\s+(?:-\S+\s+)*update\b")
APT_UPGRADE_RE = re.compile(r"\bapt(-get)?\s+(?:-\S+\s+)*(upgrade|dist-upgrade|full-upgrade)\b")
APK_ADD_RE = re.compile(r"\bapk\s+(?:-\S+\s+)*add\b")
PIP_INSTALL_RE = re.compile(r"(?<!uv )\bpip3?\s+install\b")
NPM_INSTALL_RE = re.compile(r"\bnpm\s+(install|i)\b(?!\s+-g)")
BUILD_TOOL_RE = re.compile(
    r"\b(build-essential|gcc|g\+\+|clang|make|cmake|npm\s+run\s+build|yarn\s+build|go\s+build|mvn\s+(-\S+\s+)*package"
    r"|gradle\s+(build|assemble)|cargo\s+build|dotnet\s+publish|tsc\b)"
)
SECRET_NAME_RE = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIALS?)", re.I)
SAFE_SECRET_NAMES = re.compile(r"(_FILE|_PATH|_DIR|_URL_ENV)$", re.I)
ARCHIVE_RE = re.compile(r"\.(tar|tgz|tar\.gz|tar\.bz2|tbz2|tar\.xz|txz|tar\.zst)$", re.I)
HEREDOC_RE = re.compile(r"<<(-?)([\"']?)([A-Za-z_][A-Za-z0-9_]*)\2")


class Instruction:
    __slots__ = ("args", "cmd", "line")

    def __init__(self, cmd: str, args: str, line: int):
        self.cmd = cmd
        self.args = args
        self.line = line


def parse(text: str) -> list[Instruction]:
    """Parse a Dockerfile into instructions (handles continuations, comments, heredocs)."""
    lines = text.splitlines()
    escape = "\\"
    for raw in lines:
        m = re.match(r"^#\s*escape\s*=\s*(\S)\s*$", raw.strip(), re.I)
        if m:
            escape = m.group(1)
            break
        if not raw.strip().startswith("#") or not re.match(r"^#\s*\w+\s*=", raw.strip()):
            break
    out: list[Instruction] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        start = i + 1
        buf = stripped
        while buf.endswith(escape) and i + 1 < len(lines):
            buf = buf[:-1].rstrip() + " "
            i += 1
            nxt = lines[i].strip()
            while nxt.startswith("#") and i + 1 < len(lines):
                i += 1
                nxt = lines[i].strip()
            buf += nxt
        i += 1
        m = re.match(r"^([A-Za-z]+)\s*(.*)$", buf, re.S)
        if not m:
            continue
        cmd, args = m.group(1).upper(), m.group(2).strip()
        for hd in HEREDOC_RE.finditer(args):
            strip_tabs, delim = hd.group(1) == "-", hd.group(3)
            body = []
            while i < len(lines):
                ln = lines[i]
                i += 1
                if (ln.lstrip("\t") if strip_tabs else ln).strip() == delim:
                    break
                body.append(ln)
            args += "\n" + "\n".join(body)
        out.append(Instruction(cmd, args, start))
    return out


def split_flags(args: str) -> tuple[list[str], str]:
    flags = []
    rest = args
    while True:
        m = re.match(r"^(--\S+)\s+(.*)$", rest, re.S)
        if not m:
            break
        flags.append(m.group(1))
        rest = m.group(2)
    return flags, rest


def cache_mount_targets(flags: list[str]) -> list[str]:
    targets = []
    for f in flags:
        if f.startswith("--mount=") and "type=cache" in f:
            m = re.search(r"(?:target|dst|destination)=([^,\s]+)", f)
            if m:
                targets.append(m.group(1))
    return targets


def resolve_args(value: str, arg_defaults: dict) -> str:
    def repl(m):
        name = m.group(1) or m.group(2)
        return arg_defaults.get(name, m.group(0))

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}|\$([A-Za-z_][A-Za-z0-9_]*)", repl, value)


def exec_form_sources(rest: str) -> list[str]:
    rest = rest.strip()
    if rest.startswith("["):
        try:
            parts = json.loads(rest)
            if isinstance(parts, list):
                return [str(p) for p in parts]
        except json.JSONDecodeError:
            pass
    return rest.split()


def lint(text: str, dockerfile_dir: str | None = None, max_run: int = 4) -> list[dict]:
    instrs = parse(text)
    findings: list[dict] = []

    def add(rule: str, line: int, detail: str = "") -> None:
        sev, fix = RULES[rule]
        findings.append({"rule": rule, "severity": sev, "line": line, "detail": detail, "fix": fix})

    global_args: dict = {}
    stages: list[dict] = []
    stage_names: set[str] = set()
    pipefail_shell = False
    pip_env_no_cache = False
    for ins in instrs:
        if ins.cmd == "ARG" and not stages:
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(?:=(.*))?$", ins.args)
            if m and m.group(2) is not None:
                global_args[m.group(1)] = m.group(2).strip("\"'")
        if ins.cmd == "FROM":
            flags, rest = split_flags(ins.args)
            parts = rest.split()
            image = parts[0] if parts else ""
            name = parts[2].lower() if len(parts) >= 3 and parts[1].lower() == "as" else None
            stages.append({"image": image, "name": name, "line": ins.line, "instrs": []})
            if name:
                stage_names.add(name)
            resolved = resolve_args(image, global_args)
            low = resolved.lower()
            if low != "scratch" and low not in stage_names - ({name} if name else set()) and "$" not in resolved:
                ref = resolved.split("@", 1)[0]
                last = ref.rsplit("/", 1)[-1]
                if "@" in resolved:
                    pass
                elif ":" not in last:
                    add("base.untagged", ins.line, f"FROM {image}")
                elif last.endswith(":latest"):
                    add("base.latest", ins.line, f"FROM {image}")
            continue
        if not stages:
            continue
        stages[-1]["instrs"].append(ins)

    for idx, st in enumerate(stages):
        is_final = idx == len(stages) - 1
        whole_copy_line = None
        copy_lines: list[int] = []
        run_streak: list[Instruction] = []
        user = None
        for ins in st["instrs"] + [Instruction("__END__", "", 0)]:
            if ins.cmd == "RUN":
                run_streak.append(ins)
                continue
            if len(run_streak) >= max_run:
                add("layers.many-run", run_streak[0].line, f"{len(run_streak)} consecutive RUN instructions")
            run_streak = []
        for ins in st["instrs"]:
            cmd, args = ins.cmd, ins.args
            if cmd == "SHELL" and "pipefail" in args:
                pipefail_shell = True
            elif cmd == "ENV":
                if re.search(r"\bPIP_NO_CACHE_DIR\b", args):
                    pip_env_no_cache = True
                for key in env_keys(args):
                    if SECRET_NAME_RE.search(key) and not SAFE_SECRET_NAMES.search(key):
                        add("secret.env", ins.line, f"ENV {key}=<value hidden>")
            elif cmd == "ARG":
                key = re.split(r"[=\s]", args, maxsplit=1)[0]
                if SECRET_NAME_RE.search(key) and not SAFE_SECRET_NAMES.search(key):
                    add("secret.arg", ins.line, f"ARG {key}")
            elif cmd == "USER":
                user = args.split(":", 1)[0].strip()
            elif cmd == "MAINTAINER":
                add("maintainer.deprecated", ins.line)
            elif cmd in ("COPY", "ADD"):
                flags, rest = split_flags(args)
                srcs = exec_form_sources(rest)[:-1]
                if any(f.startswith("--from=") for f in flags):
                    continue
                copy_lines.append(ins.line)
                if any(s.rstrip("/") in (".", "./", "") or s in ("./", "*") for s in srcs):
                    whole_copy_line = whole_copy_line or ins.line
                if cmd == "ADD":
                    remote = [s for s in srcs if re.match(r"^(https?://|git@|[a-z]+://)", s)]
                    archives = [s for s in srcs if ARCHIVE_RE.search(s)]
                    if srcs and not remote and not archives:
                        add("add.local", ins.line, f"ADD {' '.join(srcs)}")
            elif cmd == "RUN":
                flags, body = split_flags(args)
                caches = cache_mount_targets(flags)
                is_exec = body.strip().startswith("[")
                if whole_copy_line and DEP_INSTALL_RE.search(body):
                    add(
                        "order.copy-before-deps",
                        ins.line,
                        f"COPY of the whole context on line {whole_copy_line} comes before this dependency install",
                    )
                if APT_INSTALL_RE.search(body):
                    if "--no-install-recommends" not in body and "no-install-recommends" not in body:
                        add("apt.no-install-recommends", ins.line)
                    if "/var/lib/apt/lists" not in body and not any("/var/lib/apt" in c for c in caches):
                        add("apt.no-cleanup", ins.line)
                elif APT_UPDATE_RE.search(body):
                    add("apt.update-alone", ins.line)
                if APT_UPGRADE_RE.search(body):
                    add("apt.upgrade", ins.line)
                if (
                    APK_ADD_RE.search(body)
                    and "--no-cache" not in body
                    and not any("/var/cache/apk" in c for c in caches)
                ):
                    add("apk.no-cache", ins.line)
                if (
                    PIP_INSTALL_RE.search(body)
                    and "--no-cache-dir" not in body
                    and not pip_env_no_cache
                    and not any(".cache/pip" in c or c.endswith("/pip") for c in caches)
                ):
                    add("pip.no-cache-dir", ins.line)
                if NPM_INSTALL_RE.search(body):
                    add("npm.install", ins.line)
                if not is_exec and re.search(r"(?<!\|)\|(?![|&])", body):
                    if not pipefail_shell and "pipefail" not in body:
                        add("run.pipefail", ins.line)
                if re.match(r"^\s*cd\s", body):
                    add("run.cd", ins.line)
                if re.search(r"(^|[;&|]\s*|\s)sudo\s", body):
                    add("run.sudo", ins.line)
                if copy_lines and re.search(r"\bchown\s+(-\S*R\S*|--recursive)\b", body):
                    add("run.chown-after-copy", ins.line)
            elif cmd in ("CMD", "ENTRYPOINT") and is_final:
                if args and not args.strip().startswith("["):
                    add("cmd.shell-form", ins.line, f"{cmd} {args[:60]}")

        if is_final:
            base = st["image"].lower()
            nonroot_base = "nonroot" in base or base.startswith("cgr.dev/")
            from_stage = base in stage_names
            if user is None and not nonroot_base and not from_stage:
                add("user.missing", st["line"], "final stage has no USER instruction")
            elif user is not None and user in ("root", "0"):
                add("user.root", st["line"], f"final USER is {user}")

    if len(stages) == 1:
        for ins in stages[0]["instrs"]:
            if ins.cmd == "RUN" and BUILD_TOOL_RE.search(ins.args):
                add("stage.single-with-build", ins.line)
                break

    if dockerfile_dir is not None and not os.path.exists(os.path.join(dockerfile_dir, ".dockerignore")):
        add("context.no-dockerignore", 0)

    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), f["line"]))
    return findings


def env_keys(args: str) -> list[str]:
    if "=" not in args.split(None, 1)[0]:
        return [args.split(None, 1)[0]] if args.strip() else []
    return re.findall(r"(?:^|\s)([A-Za-z_][A-Za-z0-9_]*)=", args)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dockerfile", help="path to a Dockerfile, or - for stdin")
    p.add_argument("--context", help="build context directory checked for .dockerignore (default: Dockerfile folder)")
    p.add_argument("--no-context-check", action="store_true", help="skip the .dockerignore check")
    p.add_argument("--max-run", type=int, default=4, help="consecutive RUN instructions that trigger a finding")
    p.add_argument("--ignore", action="append", default=[], help="rule id to ignore (repeatable)")
    p.add_argument("--fail-on", choices=SEVERITIES, default="medium", help="lowest severity that makes exit 1")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    try:
        if args.dockerfile == "-":
            text = sys.stdin.read()
            ctx = args.context
        else:
            with open(args.dockerfile, encoding="utf-8") as fh:
                text = fh.read()
            ctx = args.context or os.path.dirname(os.path.abspath(args.dockerfile))
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.no_context_check:
        ctx = None
    findings = [f for f in lint(text, ctx, args.max_run) if f["rule"] not in args.ignore]
    threshold = SEVERITIES.index(args.fail_on)
    failing = [f for f in findings if SEVERITIES.index(f["severity"]) >= threshold]
    if args.json:
        print(json.dumps({"file": args.dockerfile, "findings": findings, "failing": len(failing)}, indent=2))
    else:
        if not findings:
            print(f"{args.dockerfile}: no findings")
        for f in findings:
            loc = f"{args.dockerfile}:{f['line']}" if f["line"] else args.dockerfile
            detail = f" ({f['detail']})" if f["detail"] else ""
            print(f"{loc}  {f['severity'].upper():6} {f['rule']}{detail}\n    fix: {f['fix']}")
        counts = {s: sum(1 for f in findings if f["severity"] == s) for s in reversed(SEVERITIES)}
        print("summary: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
