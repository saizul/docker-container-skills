#!/usr/bin/env python3
"""Check a Dockerfile (and its entrypoint script) for health checks and clean shutdown.

Finds: shell-form CMD/ENTRYPOINT (PID 1 is /bin/sh and SIGTERM never reaches the app),
entrypoint scripts that do not 'exec' the main process, 'npm start'/'yarn start' as PID 1,
no init process for apps that spawn children, missing or untuned HEALTHCHECK, health checks
that call curl/wget in images that do not have them, and missing STOPSIGNAL for servers
whose graceful-stop signal is not SIGTERM (nginx, php-fpm, apache httpd).

Read-only. Exit codes: 0 = no findings at or above --fail-on, 1 = findings, 2 = error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys

SEVERITIES = ["info", "low", "medium", "high"]
NO_SHELL_BASES = ("gcr.io/distroless", "cgr.dev/", "scratch", "chainguard/")
GRACEFUL = {"nginx": "SIGQUIT", "php-fpm": "SIGQUIT", "httpd": "SIGWINCH", "apache2": "SIGWINCH"}
OFFICIAL_SETS_SIGNAL = ("nginx", "php", "httpd")
INIT_NAMES = ("tini", "dumb-init", "s6-svscan", "/init", "supervisord", "catatonit")


def parse(text: str) -> list[tuple[str, str, int]]:
    """Return (INSTRUCTION, args, line) tuples; handles continuations and comments."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        start = i + 1
        buf = s
        while buf.endswith("\\") and i + 1 < len(lines):
            i += 1
            nxt = lines[i].strip()
            if nxt.startswith("#"):
                continue
            buf = buf[:-1].rstrip() + " " + nxt
        i += 1
        m = re.match(r"^([A-Za-z]+)\s*(.*)$", buf)
        if m:
            out.append((m.group(1).upper(), m.group(2).strip(), start))
    return out


def argv_of(args: str) -> tuple[list[str], bool]:
    """Return (argv, exec_form)."""
    s = args.strip()
    if s.startswith("["):
        try:
            v = json.loads(s)
            if isinstance(v, list):
                return [str(x) for x in v], True
        except json.JSONDecodeError:
            pass
    try:
        return shlex.split(s), False
    except ValueError:
        return s.split(), False


def final_stage(instrs):
    idx = max((k for k, ins in enumerate(instrs) if ins[0] == "FROM"), default=-1)
    if idx == -1:
        return "", instrs
    parts = instrs[idx][1].split()
    parts = [p for p in parts if not p.startswith("--")]
    return (parts[0] if parts else ""), instrs[idx + 1 :]


def script_execs(path: str) -> dict:
    """Inspect an entrypoint shell script without executing it."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = [ln.strip() for ln in fh.read().splitlines()]
    code = [ln for ln in lines if ln and not ln.startswith("#")]
    has_exec = any(re.match(r"^exec\s+\S", ln) for ln in code)
    traps = any(ln.startswith("trap ") for ln in code)
    last = code[-1] if code else ""
    return {"has_exec": has_exec, "traps": traps, "last": last}


def check(text: str, context: str | None = None) -> list[dict]:
    instrs = parse(text)
    base, stage = final_stage(instrs)
    base_l = base.lower()
    findings: list[dict] = []

    def add(rule, sev, line, msg, fix):
        findings.append({"rule": rule, "severity": sev, "line": line, "message": msg, "fix": fix})

    entry = next((ins for ins in reversed(stage) if ins[0] == "ENTRYPOINT"), None)
    cmd = next((ins for ins in reversed(stage) if ins[0] == "CMD"), None)
    health = next((ins for ins in reversed(stage) if ins[0] == "HEALTHCHECK"), None)
    stopsig = next((ins for ins in reversed(stage) if ins[0] == "STOPSIGNAL"), None)
    runs = " ".join(ins[1] for ins in stage if ins[0] == "RUN")

    entry_argv, entry_exec = argv_of(entry[1]) if entry else ([], True)
    cmd_argv, cmd_exec = argv_of(cmd[1]) if cmd else ([], True)
    for ins, is_exec in ((entry, entry_exec), (cmd, cmd_exec)):
        if ins and not is_exec:
            add(
                "signal.shell-form",
                "high",
                ins[2],
                f"{ins[0]} uses shell form; /bin/sh -c becomes PID 1 and does not forward SIGTERM",
                f"use exec form: {ins[0]} {json.dumps(argv_of(ins[1])[0])}",
            )
    process = entry_argv + cmd_argv if entry else cmd_argv
    joined = " ".join(process)

    if re.search(r"\b(npm|yarn|pnpm)\b.*\b(start|run)\b", joined):
        add(
            "signal.npm-start",
            "medium",
            (cmd or entry)[2],
            "npm/yarn/pnpm is PID 1; they do not reliably forward SIGTERM and add a process",
            'run node directly: CMD ["node", "server.js"]',
        )
    if len(process) >= 3 and process[0] in ("sh", "/bin/sh", "bash", "/bin/bash") and process[1] == "-c":
        if not process[2].lstrip().startswith("exec "):
            add(
                "signal.sh-c",
                "medium",
                (entry or cmd)[2],
                "the process is wrapped in 'sh -c' without exec",
                'start it with exec: ["sh", "-c", "exec myapp --port $PORT"]',
            )

    has_init = any(n in joined for n in INIT_NAMES)
    script = next((a for a in entry_argv if a.endswith(".sh") or "entrypoint" in a), None) if entry else None
    if script and context:
        candidates = [os.path.join(context, script.lstrip("/")), os.path.join(context, os.path.basename(script))]
        for c in candidates:
            if os.path.isfile(c):
                info = script_execs(c)
                if not info["has_exec"]:
                    add(
                        "signal.entrypoint-no-exec",
                        "high",
                        entry[2],
                        f"{os.path.basename(c)} never uses 'exec'; the app runs as a child of the shell and "
                        f"misses SIGTERM (last line: {info['last'][:60]!r})",
                        'end the script with: exec "$@"',
                    )
                break
    if not has_init and (
        re.search(r"\b(node|python3?|ruby|java|bash|sh|php)\b", os.path.basename(process[0]) if process else "")
        or script
    ):
        add(
            "signal.no-init",
            "info",
            (entry or cmd or ("", "", 0))[2],
            "no init process: zombie child processes are not reaped and signals depend on the app",
            "run with 'docker run --init' / compose 'init: true', or ENTRYPOINT [\"tini\", \"--\"]",
        )

    for prog, sig in GRACEFUL.items():
        if re.search(rf"\b{re.escape(prog)}\b", joined) and not stopsig:
            official = any(base_l.split("/")[-1].startswith(o) for o in OFFICIAL_SETS_SIGNAL)
            if not official:
                add(
                    "signal.stopsignal",
                    "low",
                    (cmd or entry)[2],
                    f"{prog} stops gracefully on {sig}, but Docker sends SIGTERM (fast shutdown, dropped requests)",
                    f"add STOPSIGNAL {sig}",
                )
            break

    if health is None:
        add(
            "health.missing",
            "low",
            0,
            "no HEALTHCHECK in the final stage (compose 'depends_on: condition: service_healthy' and "
            "'docker ps' health status need one; Kubernetes ignores it and uses probes)",
            'HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 CMD ["/app", "healthcheck"]',
        )
    else:
        hargs = health[1]
        if hargs.upper().startswith("NONE"):
            add("health.disabled", "info", health[2], "HEALTHCHECK NONE disables the base image's check", "")
        else:
            for opt, default in (("--timeout", "30s"), ("--start-period", "0s")):
                if opt not in hargs:
                    add(
                        f"health.no-{opt[2:]}",
                        "low",
                        health[2],
                        f"HEALTHCHECK without {opt} (default {default})",
                        f"set {opt} explicitly (e.g. --timeout=3s, --start-period=30s for slow starters)",
                    )
            m = re.search(r"\bCMD\b\s*(.*)$", hargs, re.S)
            hcmd = m.group(1) if m else ""
            tool = re.search(r"\b(curl|wget)\b", hcmd)
            if tool:
                t = tool.group(1)
                no_shell = base_l.startswith(NO_SHELL_BASES) or base_l == "scratch"
                minimal = re.search(r"(alpine|slim|busybox)", base_l)
                installed = re.search(rf"\b(apt-get|apk|dnf|yum|microdnf)\b[^&;]*\b{t}\b", runs)
                if no_shell or (minimal and not installed and not (t == "wget" and "alpine" in base_l)):
                    add(
                        "health.tool-missing",
                        "medium",
                        health[2],
                        f"health check calls {t}, which {base or 'the base image'} probably does not contain; "
                        "the container will be marked unhealthy",
                        "install it, or use the app binary itself (e.g. 'app healthcheck') or a static probe",
                    )
            if "localhost" in hcmd and re.search(r"\b(curl|wget)\b", hcmd) and "-f" not in hcmd and "wget" not in hcmd:
                add(
                    "health.curl-no-fail",
                    "medium",
                    health[2],
                    "curl without -f/--fail exits 0 on HTTP 500, so the check never fails",
                    "use: curl -fsS http://localhost:PORT/healthz || exit 1",
                )
    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), f["line"]))
    return findings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dockerfile", help="Dockerfile path, or - for stdin")
    p.add_argument("--context", help="build context used to find the entrypoint script (default: Dockerfile folder)")
    p.add_argument("--fail-on", choices=SEVERITIES, default="medium", help="lowest severity that makes exit 1")
    p.add_argument("--json", action="store_true", help="print JSON")
    args = p.parse_args(argv)
    try:
        if args.dockerfile == "-":
            text, ctx = sys.stdin.read(), args.context
        else:
            with open(args.dockerfile, encoding="utf-8") as fh:
                text = fh.read()
            ctx = args.context or os.path.dirname(os.path.abspath(args.dockerfile))
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    findings = check(text, ctx)
    t = SEVERITIES.index(args.fail_on)
    failing = [f for f in findings if SEVERITIES.index(f["severity"]) >= t]
    if args.json:
        print(json.dumps({"findings": findings, "failing": len(failing)}, indent=2))
    else:
        if not findings:
            print("no findings")
        for f in findings:
            loc = f"line {f['line']}" if f["line"] else "image"
            print(f"{f['severity'].upper():6} {f['rule']} ({loc}): {f['message']}")
            if f["fix"]:
                print(f"       fix: {f['fix']}")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
