---
name: compose-for-dev
description: Set up a fast local development loop with Docker Compose - develop.watch (sync, sync+restart, rebuild) instead of slow bind mounts, ignore rules for node_modules/.venv, profiles for optional services (worker, mailpit, adminer), env files and ${VAR:?} interpolation, depends_on with service_healthy, dev vs prod files with merge/override, localhost-only ports. Ships a ready compose.yaml template and .env.example, plus a script that checks 'docker compose config --format json' for watch rules without target, watch paths that are also bind-mounted, syncing the whole context without ignoring node_modules, manifests that never trigger a rebuild, bind mounts hiding node_modules, databases published on all interfaces, two services on the same host port, dev tools without a profile and depends_on that ignores health checks. Use when the user wants hot reload in Docker, says file changes are not picked up or the app is slow on macOS bind mounts, asks how to use compose watch or profiles, or sets up compose for a new project's local development.
license: MIT
compatibility: Python 3.8+ standard library for the checker. Compose watch needs Docker Compose 2.22+; env_file 'required' needs 2.24+.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Compose for development

A dev loop where saving a file updates the running container in about a second, new
dependencies rebuild automatically, and optional services start only when asked.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "Hot reload in Docker", "file changes are not picked up", "bind mounts are slow on my Mac"
- `docker compose watch` / `develop.watch` / profiles / env files questions
- New project: "set up docker compose for local development"
- `node_modules` disappears or is the wrong platform inside the container

## When not to use

- Reviewing a production compose file (restart policies, resource limits, secrets, exposure):
  use a production compose review skill such as `docker-compose-review` from vps-devops-skills
- Runtime hardening of running containers: `container-runtime-security`
- Dockerfile caching and size: `dockerfile-optimizer`

## Workflow

1. **Collect.** Existing `compose.yaml` / `docker-compose.yml`, the Dockerfile (is there a
   dev stage?), the dev command (`npm run dev`, `uvicorn --reload`, `air`), and the OS
   (macOS/Windows bind mounts are the slow case). Check the version: `docker compose version`.
2. **Check the resolved model (read-only).**
   ```bash
   docker compose config --format json > compose.json
   python3 scripts/compose_dev_check.py compose.json
   docker compose config --format json | python3 scripts/compose_dev_check.py - --json
   python3 scripts/compose_dev_check.py compose.json --ignore watch.missing
   ```
   `ports.conflict` (high) means two services bind the same host port and protocol on
   overlapping addresses (ranges included): `docker compose up` would stop with "port is
   already allocated". `--ignore RULE` skips a rule you have accepted.
   `docker compose config` resolves paths to absolute paths and merges override files, so
   the script sees what Compose will run. Its output contains interpolated environment
   values: do not paste it into chat; run the script on the file.
3. **Design the loop** (patterns in [references/watch-and-profiles.md](references/watch-and-profiles.md)):
   - Source that the dev server reloads: `action: sync` to the container path.
   - Config read only at startup: `sync+restart`.
   - Dependency manifests and lockfiles, Dockerfile changes: `rebuild`.
   - Keep `node_modules` / `.venv` inside the image; never sync them from the host
     (wrong platform binaries, slow).
   - Bind mounts remain fine on Linux and for data you edit in place; do not combine a
     bind mount and a watch rule for the same path.
4. **Structure files.** `compose.yaml` = dev defaults (safe to run locally);
   `compose.prod.yaml` or a separate deployment for production. Optional services behind
   `profiles`. Secrets for local use in `.env` (git-ignored) with `${VAR:?message}` so a
   missing value fails loudly. Start from [assets/compose.yaml](assets/compose.yaml) and
   [assets/.env.example](assets/.env.example).
5. **Propose the change** as a diff; the user applies it. Never commit `.env` or put real
   credentials in compose files.
6. **Verify.**
   ```bash
   docker compose up --watch          # or: docker compose up -d && docker compose watch
   # edit a source file -> "Syncing ... after changes were detected"
   # edit package.json  -> "Rebuilding service(s)"
   docker compose --profile tools up -d mailpit
   python3 scripts/compose_dev_check.py compose.json
   ```

## Output

```
Dev loop plan for "shop" (macOS, Node 22):

HIGH   web: sync+restart rule without target              -> target: /app/config
HIGH   web: host port 8080 also published by admin        -> "8081:80" for admin
MEDIUM web: bind mount .:/app hides image node_modules    -> replace with watch sync ./src -> /app/src
MEDIUM web: watch and bind mount on the same path         -> keep watch, drop the bind mount
LOW    db: 5432 published on all interfaces               -> "127.0.0.1:5432:5432"
INFO   mailpit always starts                              -> profiles: ["tools"]

compose.yaml diff: <diff>
Run: docker compose up --watch
```
