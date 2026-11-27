---
name: healthchecks-and-signals
description: Make containers start, report health and stop cleanly. Covers PID 1 and signal forwarding (exec-form CMD/ENTRYPOINT, exec "$@" in entrypoint scripts, tini / docker run --init, npm start as PID 1), graceful shutdown (SIGTERM handling, STOPSIGNAL for nginx/php-fpm/httpd, stop_grace_period, draining connections), and health checks (HEALTHCHECK options, liveness vs readiness, curl/wget missing in slim or distroless images, compose depends_on service_healthy, Kubernetes probes). A script checks the Dockerfile and its entrypoint script; a checklist and per-language shutdown snippets are included. Use when docker stop takes 10 seconds, containers are killed with exit code 137, requests fail during deploys, a container shows unhealthy, zombie processes pile up, or the user asks to add a health check or graceful shutdown.
license: MIT
compatibility: Python 3.8+ standard library only. Static checks on the Dockerfile and entrypoint script; never runs them.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Health checks and signals

`docker stop` sends SIGTERM to PID 1, waits (10 s by default), then SIGKILLs. If PID 1 is
a shell, npm, or an app without a handler, every deploy drops in-flight requests and waits
the full timeout. Health checks tell Docker and compose when the app is actually ready.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "docker stop takes 10 seconds", exit code 137 / `OOMKilled: false` after stop
- 502s or dropped jobs during deploys and restarts
- `(unhealthy)` in `docker ps`, `dependency failed to start: container ... is unhealthy`
- Zombie (`<defunct>`) processes, entrypoint scripts, adding a `HEALTHCHECK`

## When not to use

- Image size and layer caching: `dockerfile-optimizer`, `image-size-analysis`
- Compose dev workflow (watch, profiles): `compose-for-dev`
- OOM kills from memory limits: that is resource sizing, not signals (check `docker inspect --format '{{.State.OOMKilled}}'`)

## Workflow

1. **Collect.** Dockerfile, entrypoint script (if any), how it runs (compose, Swarm,
   Kubernetes, plain `docker run`), the app's language/framework and how long a graceful
   stop should take.
2. **Run the checker (read-only).**
   ```bash
   python3 scripts/signal_check.py Dockerfile
   python3 scripts/signal_check.py docker/Dockerfile --context . --json
   python3 scripts/signal_check.py Dockerfile --fail-on high
   ```
   It finds the entrypoint script in the build context by name and checks it for `exec`.
3. **Confirm at runtime** (the user runs these, or you do if Docker is available and they agree):
   ```bash
   docker run -d --name t app:dev && docker exec t ps -o pid,comm   # what is PID 1?
   time docker stop t                                               # ~0-2 s is good, 10 s = signal ignored
   docker inspect --format '{{.State.ExitCode}} {{json .State.Health}}' t
   ```
   Exit 143 = terminated by SIGTERM without a handler (usually fine); 137 = SIGKILL after timeout.
4. **Fix PID 1** in this order:
   1. Exec form: `CMD ["node", "server.js"]`, not `CMD node server.js`.
   2. Entrypoint scripts end with `exec "$@"` (or `exec myapp ...`).
   3. Run the runtime directly, not `npm start` / `yarn start`.
   4. Apps that spawn children (shell scripts, Chrome, workers): add an init:
      `docker run --init`, compose `init: true`, or `ENTRYPOINT ["tini", "--"]`.
   5. Servers with a different graceful signal: `STOPSIGNAL SIGQUIT` (nginx, php-fpm).
5. **Handle SIGTERM in the app** and make the timeout fit: stop accepting connections,
   finish in-flight work, close DB pools, exit 0. Snippets for Node, Python, Go, Java and
   nginx in [references/shutdown.md](references/shutdown.md). Set `stop_grace_period`
   (compose) or `--stop-timeout` to the drain time plus margin.
6. **Add a health check** that tests the app, not just the port, and that the image can
   run (no curl in distroless). Patterns and the full checklist:
   [references/checklist.md](references/checklist.md).
   ```dockerfile
   HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --retries=3 \
     CMD ["/app", "healthcheck"]
   ```
7. **Verify** with step 3 again and show `time docker stop` before/after.

## Output

```
PID 1 today: /bin/sh -c "npm start" -> SIGTERM ignored, stop takes 10 s, requests dropped.

HIGH   docker-entrypoint.sh has no exec      -> last line: exec "$@"
MEDIUM CMD npm start                          -> CMD ["node", "server.js"]
MEDIUM HEALTHCHECK uses curl on node:22-alpine (not installed) -> wget -qO- or node script
LOW    HEALTHCHECK without --start-period     -> --start-period=30s

Patched Dockerfile + SIGTERM handler for Express (server.close, 25 s drain).
compose: stop_grace_period: 30s, depends_on: {db: {condition: service_healthy}}
Verify: time docker stop api  -> expect < 2 s idle, exit code 0.
```
