#!/usr/bin/env python3
"""Check a Compose project's developer experience: watch rules, mounts, profiles, startup order.

Input: the resolved model from 'docker compose config --format json' (file or - for stdin).
Finds: built services without develop.watch, sync rules without target, sync rules that also
have a bind mount on the same path, syncing the project root without ignoring node_modules /
.venv, dependency manifests that do not trigger a rebuild, bind mounts that hide the image's
node_modules, databases published on all interfaces, two services publishing the same
host port, dev tools without a profile, and depends_on that does not wait for a healthy
dependency.

Read-only. Exit codes: 0 = no findings at or above --fail-on, 1 = findings, 2 = error.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import sys

SEVERITIES = ["info", "low", "medium", "high"]
DB_PORTS = {
    5432: "postgres",
    3306: "mysql/mariadb",
    6379: "redis",
    27017: "mongodb",
    9200: "elasticsearch",
    11211: "memcached",
}
TOOL_NAMES = (
    "adminer",
    "pgadmin",
    "phpmyadmin",
    "mailhog",
    "mailpit",
    "redis-commander",
    "redisinsight",
    "mongo-express",
    "kafka-ui",
    "debug",
    "docs",
    "storybook",
    "jaeger",
    "grafana",
    "prometheus",
)
MANIFESTS = (
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "requirements.txt",
    "pyproject.toml",
    "poetry.lock",
    "uv.lock",
    "go.mod",
    "go.sum",
    "Gemfile.lock",
    "composer.lock",
    "Cargo.lock",
)
HEAVY_DIRS = ("node_modules", ".venv", "vendor", "target", ".git")
ANY_IP = ("", "0.0.0.0", "::")
MAX_RANGE = 1024


def published_ports(port: dict) -> list[int]:
    """Host ports of one long-syntax port entry ("8080" or a "8000-8010" range)."""
    raw = str(port.get("published") or "").strip()
    if not raw:
        return []  # ephemeral host port, cannot collide
    lo, _, hi = raw.partition("-")
    try:
        first, last = int(lo), int(hi or lo)
    except ValueError:
        return []
    if last < first or last - first > MAX_RANGE:
        return []
    return list(range(first, last + 1))


def port_conflicts(services: dict) -> list[dict]:
    """Pairs of services that bind the same host port and protocol on overlapping addresses."""
    seen: dict[tuple[int, str], list[tuple[str, str]]] = {}
    out = []
    for name, svc in sorted(services.items()):
        for port in svc.get("ports") or []:
            if not isinstance(port, dict):
                continue
            proto = str(port.get("protocol") or "tcp").lower()
            ip = str(port.get("host_ip") or "")
            for host_port in published_ports(port):
                for other, other_ip in seen.get((host_port, proto), []):
                    if other != name and (ip in ANY_IP or other_ip in ANY_IP or ip == other_ip):
                        out.append({"service": name, "other": other, "port": host_port, "protocol": proto})
                seen.setdefault((host_port, proto), []).append((name, ip))
    return out


def norm(p: str) -> str:
    return posixpath.normpath(p.replace("\\", "/")) if p else p


def check(model: dict, project_dir: str | None = None) -> list[dict]:
    services = model.get("services") or {}
    findings: list[dict] = []

    def add(svc, rule, sev, msg, fix):
        findings.append({"service": svc, "rule": rule, "severity": sev, "message": msg, "fix": fix})

    for name, svc in sorted(services.items()):
        build = svc.get("build")
        ctx = None
        if isinstance(build, dict):
            ctx = build.get("context")
        elif isinstance(build, str):
            ctx = build
        ctx = norm(ctx) if ctx else None
        watch = ((svc.get("develop") or {}).get("watch")) or []
        volumes = [v for v in (svc.get("volumes") or []) if isinstance(v, dict)]
        binds = [v for v in volumes if v.get("type") == "bind"]

        if build and not watch and not binds:
            add(
                name,
                "watch.missing",
                "info",
                "service is built from source but has no develop.watch rules",
                "add develop.watch (sync for source, rebuild for dependency manifests) and run 'docker compose watch'",
            )
        sync_paths = []
        rebuild_paths = []
        for i, rule in enumerate(watch):
            action = rule.get("action", "")
            path = norm(rule.get("path", ""))
            if action.startswith("sync"):
                if not rule.get("target"):
                    add(name, "watch.no-target", "high", f"watch rule {i} ({action}) has no target", "set target: /app")
                sync_paths.append((path, rule))
            elif action == "rebuild":
                rebuild_paths.append(path)
            for b in binds:
                src = norm(b.get("source", ""))
                if src and path and (src == path or path.startswith(src + "/")):
                    add(
                        name,
                        "watch.bind-overlap",
                        "medium",
                        f"watch path {path} is also bind-mounted ({src}:{b.get('target')})",
                        "use either a bind mount or watch sync for the same files, not both",
                    )
                    break
        for path, rule in sync_paths:
            ignore = " ".join(rule.get("ignore") or [])
            is_root = ctx is not None and path == ctx
            if is_root or (project_dir and path == norm(os.path.abspath(project_dir))):
                missing = [d for d in ("node_modules", ".venv", ".git") if d not in ignore]
                if missing:
                    add(
                        name,
                        "watch.sync-heavy",
                        "medium",
                        f"syncing the whole context ({path}) without ignoring {', '.join(missing)}",
                        "add ignore: [node_modules/, .venv/, .git/] to the sync rule",
                    )
        if sync_paths and ctx:
            covered = [p for p in rebuild_paths]
            present = [m for m in MANIFESTS if os.path.exists(os.path.join(ctx, m))]
            uncovered = [m for m in present if not any(norm(posixpath.join(ctx, m)) == p or p == ctx for p in covered)]
            if uncovered:
                add(
                    name,
                    "watch.no-rebuild",
                    "low",
                    f"changes to {', '.join(uncovered)} are synced or ignored but never rebuild the image",
                    "add a rule: - action: rebuild, path: ./" + uncovered[0],
                )
        for b in binds:
            src, tgt = norm(b.get("source", "")), norm(b.get("target", ""))
            if src and os.path.exists(os.path.join(src, "package.json")):
                shadow = any(norm(v.get("target", "")) == posixpath.join(tgt, "node_modules") for v in volumes)
                if not shadow:
                    add(
                        name,
                        "mount.hides-node-modules",
                        "medium",
                        f"bind mount {src}:{tgt} hides the node_modules installed in the image",
                        f"add an anonymous volume for {tgt}/node_modules, or switch to develop.watch sync",
                    )
        for port in svc.get("ports") or []:
            if not isinstance(port, dict):
                continue
            try:
                target = int(port.get("target", 0))
            except (TypeError, ValueError):
                continue
            host_ip = port.get("host_ip") or ""
            if target in DB_PORTS and port.get("published") and host_ip in ("", "0.0.0.0", "::"):
                add(
                    name,
                    "ports.db-public",
                    "low",
                    f"{DB_PORTS[target]} port {target} is published on all interfaces",
                    f'bind it to localhost in dev: "127.0.0.1:{port.get("published")}:{target}"',
                )
        lname = name.lower()
        image = str(svc.get("image") or "").lower()
        if not svc.get("profiles") and any(t in lname or t in image.split(":")[0] for t in TOOL_NAMES):
            add(
                name,
                "profiles.tool-always-on",
                "info",
                "developer tool starts with every 'docker compose up'",
                'put it behind a profile: profiles: ["tools"]; start with --profile tools',
            )
        deps = svc.get("depends_on") or {}
        if isinstance(deps, list):
            deps = {d: {"condition": "service_started"} for d in deps}
        for dep, spec in sorted(deps.items()):
            target_svc = services.get(dep) or {}
            hc = target_svc.get("healthcheck")
            if hc and not hc.get("disable") and (spec or {}).get("condition", "service_started") == "service_started":
                add(
                    name,
                    "depends.not-healthy",
                    "low",
                    f"depends_on {dep} only waits for the container to start, although {dep} has a healthcheck",
                    f"depends_on: {{{dep}: {{condition: service_healthy}}}}",
                )
    reported = set()
    for c in port_conflicts(services):
        key = (c["service"], c["other"], c["port"])
        if key in reported:
            continue
        reported.add(key)
        add(
            c["service"],
            "ports.conflict",
            "high",
            f"host port {c['port']}/{c['protocol']} is also published by {c['other']}; "
            "'docker compose up' fails with 'port is already allocated'",
            "publish a different host port, or drop the host side to let Docker pick one",
        )
    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), f["service"]))
    return findings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Example: docker compose config --format json | compose_dev_check.py -",
    )
    p.add_argument("input", help="output of 'docker compose config --format json', or - for stdin")
    p.add_argument("--project-dir", help="project directory, used to detect manifests (default: build contexts)")
    p.add_argument("--fail-on", choices=SEVERITIES, default="medium", help="lowest severity that makes exit 1")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--ignore", action="append", default=[], metavar="RULE", help="skip a rule id (repeatable)")
    args = p.parse_args(argv)
    try:
        if args.input == "-":
            model = json.load(sys.stdin)
        else:
            with open(args.input, encoding="utf-8") as fh:
                model = json.load(fh)
        if not isinstance(model, dict) or "services" not in model:
            raise ValueError("expected 'docker compose config --format json' output with a services key")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    findings = [f for f in check(model, args.project_dir) if f["rule"] not in args.ignore]
    t = SEVERITIES.index(args.fail_on)
    failing = [f for f in findings if SEVERITIES.index(f["severity"]) >= t]
    if args.json:
        print(json.dumps({"findings": findings, "failing": len(failing)}, indent=2))
    else:
        if not findings:
            print("no findings")
        for f in findings:
            print(f"{f['severity'].upper():6} {f['service']}: {f['rule']}: {f['message']}\n       fix: {f['fix']}")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
