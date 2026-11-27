#!/usr/bin/env python3
"""Audit running containers from 'docker inspect' JSON for risky runtime settings.

Input: 'docker inspect $(docker ps -q)' output (a JSON array), a single object, or a file
per container. Finds privileged mode, host network/PID/IPC/UTS namespaces, a mounted Docker
socket, sensitive host paths mounted (read-write is worse), root user, dangerous added
capabilities, missing cap_drop ALL, seccomp/AppArmor disabled, no no-new-privileges,
writable root filesystem, host devices, no memory/PID limits, ports on all interfaces and
secret-looking environment variable names (names only; values are never printed).

Read-only; never calls docker. Exit codes: 0 = no findings at or above --fail-on,
1 = findings, 2 = unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high", "critical"]
SOCKETS = ("/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock", "/run/podman/podman.sock")
SENSITIVE = ("/", "/etc", "/root", "/home", "/proc", "/sys", "/boot", "/dev", "/var/lib/docker", "/var/run", "/run")
DANGEROUS_CAPS = {
    "ALL": "critical",
    "SYS_ADMIN": "critical",
    "SYS_PTRACE": "high",
    "SYS_MODULE": "critical",
    "SYS_RAWIO": "high",
    "DAC_READ_SEARCH": "high",
    "NET_ADMIN": "medium",
    "SYS_TIME": "medium",
    "BPF": "high",
    "PERFMON": "medium",
    "SYS_BOOT": "high",
    "MKNOD": "low",
    "NET_RAW": "low",
}
SECRET_ENV = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_KEY|ACCESS_KEY)", re.I)
SAFE_ENV = re.compile(r"(_FILE|_PATH|_DIR)$", re.I)


def load(text: str) -> list[dict]:
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(isinstance(c, dict) for c in data):
        raise ValueError("expected docker inspect JSON (an array of container objects)")
    for c in data:
        if "HostConfig" not in c and "Config" not in c:
            raise ValueError("object without HostConfig/Config: is this 'docker inspect' of a container?")
    return data


def cap_name(c: str) -> str:
    c = c.upper()
    return c[4:] if c.startswith("CAP_") else c


def audit_container(c: dict) -> list[dict]:
    hc = c.get("HostConfig") or {}
    cfg = c.get("Config") or {}
    name = (c.get("Name") or cfg.get("Hostname") or c.get("Id", "")[:12]).lstrip("/")
    out: list[dict] = []

    def add(rule, sev, msg, fix):
        out.append({"container": name, "rule": rule, "severity": sev, "message": msg, "fix": fix})

    if hc.get("Privileged"):
        add(
            "privileged",
            "critical",
            "runs --privileged: all capabilities, all devices, no seccomp/AppArmor; equals root on the host",
            "remove privileged; add only the single capability or device the app needs",
        )
    for key, label in (("NetworkMode", "network"), ("PidMode", "pid"), ("IpcMode", "ipc"), ("UTSMode", "uts")):
        if str(hc.get(key) or "") == "host":
            sev = "high" if key in ("NetworkMode", "PidMode") else "medium"
            add(
                f"host-{label}",
                sev,
                f"shares the host {label} namespace",
                (
                    "drop --network=host / network_mode: host; publish the ports you need on a user-defined network"
                    if key == "NetworkMode"
                    else f"drop --{label}=host ({label}: host in compose); share a namespace with one container instead"
                ),
            )
    if hc.get("UsernsMode") == "host":
        add("host-userns", "medium", "user namespace remapping disabled for this container", "remove --userns=host")

    mounts = []
    for m in c.get("Mounts") or []:
        mounts.append((m.get("Source", ""), m.get("Destination", ""), bool(m.get("RW", True)), m.get("Type", "")))
    if not mounts:
        for b in hc.get("Binds") or []:
            parts = b.split(":")
            if len(parts) >= 2:
                mode = parts[2] if len(parts) > 2 else "rw"
                mounts.append((parts[0], parts[1], "ro" not in mode.split(","), "bind"))
    for src, dst, rw, mtype in mounts:
        if mtype not in ("bind", ""):
            continue
        if src in SOCKETS or dst in SOCKETS:
            add(
                "docker-socket",
                "critical",
                f"container runtime socket mounted ({src} -> {dst}); anyone in the container controls the host",
                "remove it; if a tool really needs the API, use a socket proxy limited to read-only endpoints",
            )
            continue
        clean = src.rstrip("/") or "/"
        if clean in SENSITIVE:
            add(
                "sensitive-mount",
                "high" if rw else "medium",
                f"host path {clean} mounted {'read-write' if rw else 'read-only'} at {dst}",
                "mount only the specific file or directory needed, read-only (:ro)",
            )
    for d in hc.get("Devices") or []:
        add(
            "host-device",
            "medium",
            f"host device {d.get('PathOnHost', '?')} passed in",
            "pass only the device the app needs and document why",
        )

    user = str(cfg.get("User") or "")
    if user in ("", "root", "0") or user.startswith(("0:", "root:")):
        add(
            "root-user",
            "high",
            "process runs as root (Config.User is empty or root)",
            "set USER in the Dockerfile or run with --user 10001:10001 (compose: user: '10001:10001')",
        )

    caps_add = [cap_name(x) for x in hc.get("CapAdd") or []]
    caps_drop = [cap_name(x) for x in hc.get("CapDrop") or []]
    for cap in caps_add:
        sev = DANGEROUS_CAPS.get(cap)
        if sev:
            add(
                "cap-add",
                sev,
                f"capability {cap} added",
                "remove it, or replace it with a narrower capability (e.g. NET_BIND_SERVICE for ports < 1024)",
            )
    if "ALL" not in caps_drop and not hc.get("Privileged"):
        add(
            "cap-drop",
            "low",
            "default capabilities are kept (no cap_drop: [ALL])",
            "cap_drop: [ALL] and add back only what is needed (often nothing, or NET_BIND_SERVICE)",
        )

    sec = [str(s).replace("=", ":", 1) for s in hc.get("SecurityOpt") or []]
    if any(s.startswith("seccomp:unconfined") for s in sec):
        add("seccomp-unconfined", "high", "seccomp is disabled", "remove seccomp=unconfined; use a custom profile")
    if any(s.startswith("apparmor:unconfined") for s in sec):
        add("apparmor-unconfined", "medium", "AppArmor is disabled", "remove apparmor=unconfined")
    if any(s.startswith("label:disable") for s in sec):
        add("selinux-disabled", "medium", "SELinux labelling is disabled", "remove label=disable")
    if not any(s.startswith("no-new-privileges") and not s.endswith("false") for s in sec):
        add(
            "no-new-privileges",
            "low",
            "setuid binaries can still raise privileges",
            "--security-opt no-new-privileges:true (compose: security_opt: [no-new-privileges:true])",
        )
    if not hc.get("ReadonlyRootfs"):
        add(
            "writable-rootfs",
            "low",
            "root filesystem is writable",
            "--read-only with --tmpfs /tmp (compose: read_only: true, tmpfs: [/tmp])",
        )
    if not hc.get("Memory"):
        add("no-memory-limit", "low", "no memory limit", "set --memory (compose: mem_limit or deploy.resources)")
    if not hc.get("PidsLimit") or int(hc.get("PidsLimit") or 0) <= 0:
        add(
            "no-pids-limit",
            "low",
            "no PID limit (fork bombs exhaust the host)",
            "--pids-limit 200 (compose: pids_limit)",
        )

    for cport, binds in sorted((hc.get("PortBindings") or {}).items()):
        for b in binds or []:
            if (b.get("HostIp") or "") in ("", "0.0.0.0", "::"):
                add(
                    "port-all-interfaces",
                    "info",
                    f"{cport} published on all interfaces (host port {b.get('HostPort')})",
                    "bind to 127.0.0.1 if only a local reverse proxy needs it (note: Docker bypasses ufw rules)",
                )
    names = []
    for e in cfg.get("Env") or []:
        key = str(e).split("=", 1)[0]
        if SECRET_ENV.search(key) and not SAFE_ENV.search(key):
            names.append(key)
    if names:
        add(
            "secret-env",
            "medium",
            f"secret-looking environment variables: {', '.join(sorted(names))} (visible to 'docker inspect')",
            "use Docker/compose secrets or *_FILE variables pointing at mounted files",
        )
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Example: docker inspect $(docker ps -q) | audit_inspect.py - --fail-on high",
    )
    p.add_argument("inputs", nargs="+", help="docker inspect JSON file(s), or - for stdin")
    p.add_argument("--fail-on", choices=SEVERITIES, default="high", help="lowest severity that makes exit 1")
    p.add_argument("--min-severity", choices=SEVERITIES, default="info", help="hide findings below this severity")
    p.add_argument("--ignore", action="append", default=[], help="rule id to ignore (repeatable)")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    containers = []
    try:
        for path in args.inputs:
            if path == "-":
                text = sys.stdin.read()
            else:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
            containers += load(text)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    lo = SEVERITIES.index(args.min_severity)
    findings = []
    for c in containers:
        findings += [
            f for f in audit_container(c) if f["rule"] not in args.ignore and SEVERITIES.index(f["severity"]) >= lo
        ]
    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), f["container"], f["rule"]))
    t = SEVERITIES.index(args.fail_on)
    failing = [f for f in findings if SEVERITIES.index(f["severity"]) >= t]
    if args.json:
        print(json.dumps({"containers": len(containers), "findings": findings, "failing": len(failing)}, indent=2))
    else:
        for f in findings:
            print(f"{f['severity'].upper():8} {f['container']}: {f['rule']}: {f['message']}\n         fix: {f['fix']}")
        counts = {s: sum(1 for f in findings if f["severity"] == s) for s in reversed(SEVERITIES)}
        print(f"{len(containers)} container(s): " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
