---
name: dockerfile-optimizer
description: Review and rewrite Dockerfiles for fast cached builds, small images and safe defaults, with a deterministic linter. Checks instruction order that busts the cache (COPY . before npm ci / pip install / go mod download), apt-get without --no-install-recommends or list cleanup, apt-get update in its own layer, apk without --no-cache, pip without --no-cache-dir, ADD where COPY fits, missing or root USER, latest/untagged base images, many consecutive RUN layers, shell-form CMD/ENTRYPOINT, pipes without pipefail, secrets in ENV/ARG, chown -R after COPY, single-stage builds that ship compilers, and a missing .dockerignore. Gives multi-stage templates (Node, Python, Go, Java), BuildKit cache mounts and build secrets. Use when the user shares a Dockerfile, asks why a Docker build is slow or never uses the cache, wants a smaller or more secure image, asks to convert to a multi-stage build, or wants a Dockerfile check in CI.
license: MIT
compatibility: Python 3.8+ standard library only. Static analysis of the Dockerfile text; Docker is only needed to verify the rewrite.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Dockerfile optimizer

Make the Dockerfile build fast (cache hits on every code change), produce a small runtime
image, and run as a non-root user. The linter finds the mechanical problems; you decide
how to restructure stages for the user's stack.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- A Dockerfile is shared, or "review / optimise / clean up my Dockerfile"
- "The build re-installs all dependencies every time", "docker build is slow in CI"
- "Make my image smaller", "convert this to multi-stage", "run as non-root"
- Adding a Dockerfile gate to CI or pre-commit

## When not to use

- The image is already built and the question is *which layer* is big: `image-size-analysis`
- Writing or auditing `.dockerignore`: `dockerignore-generator` (the linter only notes a missing one)
- Graceful shutdown, `HEALTHCHECK`, tini: `healthchecks-and-signals`
- Building for arm64 + amd64: `multi-arch-builds`
- Runtime flags (`--privileged`, capabilities, read-only rootfs): `container-runtime-security`
- Reviewing a production `docker-compose.yml`: a compose review skill (e.g. `docker-compose-review` in vps-devops-skills)

## Workflow

1. **Collect context.** The Dockerfile, the language/framework and package manager
   (lockfile names), what the container runs (server, worker, CLI), and the build context
   directory. Ask whether the image must contain a shell (debugging, entrypoint scripts).
2. **Run the linter (read-only).**
   ```bash
   python3 scripts/lint_dockerfile.py Dockerfile
   python3 scripts/lint_dockerfile.py Dockerfile --json
   python3 scripts/lint_dockerfile.py docker/api.Dockerfile --context . --fail-on high
   python3 scripts/lint_dockerfile.py Dockerfile --ignore layers.many-run --max-run 6
   ```
   Exit 1 = findings at or above `--fail-on` (default `medium`), 2 = unreadable file.
   Secret values in `ENV`/`ARG` are never printed, only the variable name.
3. **Triage** (each rule is explained in [references/rules.md](references/rules.md)):
   1. `secret.env` / `secret.arg`: tell the user the value is in every pushed image and in
      `docker history`; rotate it, then move it to `RUN --mount=type=secret` or runtime env.
   2. `order.copy-before-deps`: the biggest build-time win. Copy manifests, install, then copy source.
   3. `user.missing` / `user.root`, `cmd.shell-form`: security and clean shutdown.
   4. Size: `apt.*`, `apk.no-cache`, `pip.no-cache-dir`, `run.chown-after-copy`,
      `stage.single-with-build`.
   5. Reproducibility: `base.latest`, `base.untagged`, `npm.install`.
   6. Hygiene: `layers.many-run`, `run.pipefail`, `run.cd`, `maintainer.deprecated`.
4. **Decide the structure.**
   - Compiled language (Go, Rust, Java, .NET) or a frontend build: multi-stage is a must.
     Static Go/Rust binary: `gcr.io/distroless/static-debian12:nonroot` or `scratch`.
   - Interpreted (Node, Python, Ruby, PHP): `deps` stage for production dependencies, a
     `build` stage if there is a compile step, a slim runtime stage that copies both.
   - Needs a shell at runtime: `-slim` (Debian) base. Needs glibc wheels: avoid Alpine for Python.
   - Use the templates in [references/patterns.md](references/patterns.md); keep the user's
     versions, ports, commands and env vars.
5. **Rewrite.** Show the new Dockerfile with a short comment per change. Keep `# syntax=docker/dockerfile:1`
   at the top when you use cache mounts, secrets or heredocs. Do not invent a version tag:
   use the one the user runs, or tell them to choose one and look up its digest
   (`docker buildx imagetools inspect node:22-bookworm-slim`).
6. **Verify** (the user runs these, or you run them if Docker is available and they agree):
   ```bash
   docker build -t app:before -f Dockerfile.orig . && docker build -t app:after .
   docker image ls app            # size before/after
   touch src/index.js && docker build -t app:after .   # dependency layers must say CACHED
   docker run --rm app:after id   # uid must not be 0
   python3 scripts/lint_dockerfile.py Dockerfile
   ```

## CI usage

```yaml
- run: python3 path/to/lint_dockerfile.py Dockerfile --fail-on high
```

## Output

```
Dockerfile review: 2 high, 6 medium, 3 low

HIGH  line 4  ENV DB_PASSWORD (value hidden) -> rotate it; pass at runtime / RUN --mount=type=secret
HIGH  line 9  COPY . . (line 6) before pip install -> copy requirements.txt first
MED   line 1  FROM python:latest -> python:3.12-slim-bookworm (pin a digest in CI)
MED   line 8  apt-get without --no-install-recommends and no list cleanup
MED   final stage runs as root -> USER 10001
...
Rewritten Dockerfile (multi-stage, venv copied into slim runtime, non-root):
<Dockerfile>
Expected: deps layer cached on code changes; image ~1.1GB -> ~180MB (verify with docker image ls).
```
