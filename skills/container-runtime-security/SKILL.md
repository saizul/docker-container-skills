---
name: container-runtime-security
description: Audit and harden how containers run, from `docker inspect` JSON. A script flags privileged mode, host network/PID/IPC/UTS namespaces, a mounted docker.sock or containerd/podman socket, sensitive host paths (/, /etc, /root, /proc, /var/lib/docker) mounted read-write, root user, dangerous added capabilities (SYS_ADMIN, SYS_PTRACE, NET_ADMIN, ALL), no cap_drop ALL, seccomp/AppArmor/SELinux disabled, missing no-new-privileges, writable root filesystem, host devices, no memory or PID limits, ports on all interfaces and secret-looking env var names (values never printed). Includes hardened docker run and compose snippets (read_only + tmpfs, cap_drop, security_opt, user, rootless/userns-remap). Use when the user asks if their containers are secure, wants to harden docker run or compose settings, mounts the Docker socket, runs privileged containers, or needs a runtime security review on a server.
license: MIT
compatibility: Python 3.8+ standard library only. Reads saved 'docker inspect' output; never calls Docker or changes containers.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Container runtime security

The image is only half of it: `--privileged`, a mounted Docker socket or host networking
turn any bug in the app into root on the host. Audit what is actually running, then
harden the run configuration one service at a time.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "Are my containers secure?", "harden this docker run / compose service"
- A container mounts `/var/run/docker.sock`, runs `--privileged` or `network_mode: host`
- Security review of a Docker host before going live or after an incident

## When not to use

- Image contents (root USER in Dockerfile, secrets in layers): `dockerfile-optimizer`
- Image CVE scanning: use a scanner (Trivy, Grype, Docker Scout)
- Host OS hardening (SSH, firewall, updates): a server hardening skill (e.g. `server-hardening-audit`)
- Kubernetes Pod Security / admission policies: similar ideas, different fields

## Workflow

1. **Collect** (read-only commands the user runs on the host; inspect output can contain
   environment values, so save it to a file and run the script on it instead of pasting it):
   ```bash
   docker inspect $(docker ps -q) > inspect.json
   docker info --format '{{json .SecurityOptions}}'     # rootless, userns, seccomp profile
   ```
2. **Run the audit.**
   ```bash
   python3 scripts/audit_inspect.py inspect.json
   python3 scripts/audit_inspect.py inspect.json --min-severity medium
   python3 scripts/audit_inspect.py inspect.json --json --fail-on critical
   python3 scripts/audit_inspect.py inspect.json --ignore port-all-interfaces
   ```
   Exit 1 = findings at or above `--fail-on` (default `high`). Env values are never printed.
3. **Triage.**
   - `critical` (privileged, docker socket, SYS_ADMIN/ALL/SYS_MODULE): host compromise if
     the app is compromised. Fix first or document a strong reason (e.g. a CI runner on a
     dedicated VM). For tools that need the Docker API (Traefik, Portainer, Watchtower),
     use a socket proxy that allows only the endpoints they need, read-only.
   - `high`: host namespaces, root user, read-write sensitive mounts, seccomp off.
   - `medium`/`low`: defence in depth (cap_drop ALL, no-new-privileges, read-only rootfs,
     limits). Roll out per service; test each.
   Meaning and fixes for every rule: [references/hardening.md](references/hardening.md).
4. **Propose hardened settings** as a compose diff or `docker run` flags (template in the
   reference). Explain what each change may break (read-only rootfs needs writable tmpfs
   paths; dropping capabilities breaks binding to ports < 1024 unless NET_BIND_SERVICE).
   Do not restart or recreate containers yourself; the user applies changes in a
   maintenance window.
5. **Verify** after the user recreates the service:
   ```bash
   docker inspect app > after.json && python3 scripts/audit_inspect.py after.json
   docker exec app id                           # uid != 0
   docker exec app sh -c 'touch /x' && echo writable   # should fail with read_only
   ```

## Output

```
Runtime audit: 4 containers - 3 critical, 5 high, 7 medium, 12 low

CRITICAL portainer  docker.sock mounted read-write  -> socket proxy (read-only API) or accept + isolate host
CRITICAL legacy-app --privileged                    -> remove; needs only /dev/ttyUSB0 -> devices:
HIGH     api        runs as root                    -> user: "10001:10001" (image supports it)
HIGH     metrics    network_mode: host              -> publish 9100 on 127.0.0.1
LOW      all        no cap_drop / no-new-privileges / writable rootfs -> hardened block below

Hardened compose block for api: <yaml>
```
