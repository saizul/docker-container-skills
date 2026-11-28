# docker-container-skills

[![CI](https://github.com/saizul/docker-container-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/saizul/docker-container-skills/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/saizul/docker-container-skills?sort=semver)](https://github.com/saizul/docker-container-skills/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Stars](https://img.shields.io/github/stars/saizul/docker-container-skills?style=social)](https://github.com/saizul/docker-container-skills/stargazers)

**Agent Skills that help Claude Code and Codex build small, fast, secure container images and run them well - with tested scripts that read your Dockerfile, `docker history` and `docker inspect` output instead of guessing.**

Eight skills for the container work that comes up in every project: Dockerfiles that use
the build cache, images that are not 1 GB, a `.dockerignore` that keeps `.env` out,
arm64 + amd64 from one tag, containers that stop in one second instead of ten, a Compose
dev loop with hot reload, runtime settings that do not hand out root on the host, and a
tagging scheme with a retention plan. Every skill ships a standard-library-only Python
script that works offline.

- **Deterministic checks.** Linters and auditors report findings with line numbers or
  container names, rule ids, fixes, JSON output and CI-friendly exit codes.
- **Safe by default.** Scripts are read-only, never call Docker or a registry, and never
  print secret values (ENV values, env vars from `docker inspect`, file contents), only where they are.
- **Tested.** 340+ tests with realistic fixtures (Dockerfiles, `docker history` JSON lines,
  `dive --json`, OCI indexes, `docker inspect`, `docker compose config`, GHCR/Hub tag lists),
  run on Python 3.11-3.13 in CI.
- **Focused on images and runtime.** Production compose review and host hardening live in
  [vps-devops-skills](https://github.com/saizul/vps-devops-skills); the two sets work side by side.

## Skills

| Skill | What it does | Try asking |
| --- | --- | --- |
| [dockerfile-optimizer](skills/dockerfile-optimizer/SKILL.md) | Lints Dockerfiles: cache-busting `COPY . .` before installs, apt/apk/pip without cleanup, ADD vs COPY, missing USER, `latest` tags, many RUN layers, shell-form CMD, secrets in ENV/ARG; multi-stage templates for Node, Python, Go, Java | "Why does my Docker build reinstall npm packages every time?" |
| [image-size-analysis](skills/image-size-analysis/SKILL.md) | Ranks heavy layers from `docker history --format json` or `dive --json`, spots `chown -R` duplication, caches, build tools, deleted-later files; size budget for CI | "Why is this image 1.2 GB and how do I shrink it?" |
| [dockerignore-generator](skills/dockerignore-generator/SKILL.md) | Detects the stack, writes `.dockerignore` (dry run first), audits the build context with Docker's matching rules for `.env`, keys, `.aws/`, `node_modules`, `.git` | "Is my .env ending up in the image?" |
| [multi-arch-builds](skills/multi-arch-builds/SKILL.md) | buildx, QEMU vs native arm64 runners vs cross-compiling, GitHub Actions workflows with caching, checker for pushed image indexes | "Make our image run on Graviton and M-series Macs" |
| [healthchecks-and-signals](skills/healthchecks-and-signals/SKILL.md) | PID 1 and SIGTERM, `exec "$@"`, tini, STOPSIGNAL, graceful shutdown snippets, HEALTHCHECK that works in slim/distroless images; Dockerfile + entrypoint checker | "docker stop always takes 10 seconds" |
| [compose-for-dev](skills/compose-for-dev/SKILL.md) | `develop.watch` sync/rebuild rules, profiles, env files, `service_healthy`; template compose.yaml and a checker for `docker compose config --format json` (watch gaps, hidden node_modules, host port conflicts) | "Set up hot reload for our app in Docker Compose" |
| [container-runtime-security](skills/container-runtime-security/SKILL.md) | Audits `docker inspect` JSON: privileged, host network/PID, docker.sock, sensitive mounts, root, capabilities, seccomp, read-only rootfs, limits; hardened compose/run snippets | "Audit the containers running on this server" |
| [registry-and-tagging](skills/registry-and-tagging/SKILL.md) | Release tag sets (1.4.2, 1.4, 1, latest; backports and prereleases handled), digest pinning, dry-run retention plans from crane/skopeo/GHCR/Hub tag lists, registry lifecycle policies | "Which of our 400 GHCR tags can we delete?" |

## Install

### Claude Code: plugin marketplace (recommended)

```text
/plugin marketplace add saizul/docker-container-skills
/plugin install docker-container-skills@docker-container-skills
```

Or from your shell:

```bash
claude plugin marketplace add saizul/docker-container-skills
claude plugin install docker-container-skills@docker-container-skills
```

Plugin skills are namespaced, e.g. `/docker-container-skills:dockerfile-optimizer`. Claude
also picks them up automatically when your request matches a skill's description. Update
later with `/plugin marketplace update docker-container-skills`.

### Claude Code: copy the skills

```bash
git clone https://github.com/saizul/docker-container-skills.git
# all projects (personal skills)
mkdir -p ~/.claude/skills && cp -r docker-container-skills/skills/* ~/.claude/skills/
# or just one project
mkdir -p .claude/skills && cp -r docker-container-skills/skills/dockerfile-optimizer .claude/skills/
```

Each release also has one zip per skill and an all-skills zip under
[Releases](https://github.com/saizul/docker-container-skills/releases).

### Codex CLI

Codex reads skills from `~/.agents/skills` (all repositories) and `.agents/skills` in a
repository (from the current directory up to the repository root):

```bash
git clone https://github.com/saizul/docker-container-skills.git
mkdir -p ~/.agents/skills && cp -r docker-container-skills/skills/* ~/.agents/skills/
# or per repository
mkdir -p .agents/skills && cp -r docker-container-skills/skills/dockerfile-optimizer .agents/skills/
```

Codex also ships a `$skill-installer` skill that can install skills from a GitHub
repository; ask it to install from `saizul/docker-container-skills`. Skill locations and
the installer are described in the [Codex skills documentation](https://developers.openai.com/codex/skills);
check it if your Codex version behaves differently. [AGENTS.md](AGENTS.md) explains how
Codex and other agents should use these skills.

### Any other agent

The skills follow the open [Agent Skills format](https://agentskills.io/specification):
a folder with `SKILL.md` (YAML frontmatter + instructions), `scripts/`, `references/` and
`assets/`. Point your agent at the folder, or run the scripts yourself; every script has `--help`.

## Usage examples

```text
> Review our Dockerfile, the CI build takes 9 minutes.
  (lint_dockerfile.py: COPY . . on line 6 before npm ci, apt without cleanup, root user,
   node:latest; rewrites it as deps/build/runtime stages with an npm cache mount and
   shows how to confirm the dependency layer is CACHED after a code change.)

> Our API image is 1.4 GB.
  (analyze_layers.py on docker history JSON: a 412 MB `chown -R` layer duplicating the
   app, 300 MB of dev dependencies, compilers in the runtime stage; estimates ~250 MB
   after COPY --chown, npm ci --omit=dev and a slim runtime base.)

> Is anything on this host dangerously configured?
  (audit_inspect.py on `docker inspect $(docker ps -q)`: Portainer with docker.sock and
   host network, an old service running --privileged, everything as root; proposes a
   socket proxy and a hardened compose block per service.)
```

Run the scripts directly too:

```bash
python3 skills/dockerfile-optimizer/scripts/lint_dockerfile.py Dockerfile --fail-on high
docker history --no-trunc --format json app:1.2 | python3 skills/image-size-analysis/scripts/analyze_layers.py - --budget 300MB
python3 skills/dockerignore-generator/scripts/gen_dockerignore.py --check .
docker buildx imagetools inspect --raw ghcr.io/org/app:1.4.2 | python3 skills/multi-arch-builds/scripts/check_manifest.py -
python3 skills/healthchecks-and-signals/scripts/signal_check.py Dockerfile
docker compose config --format json | python3 skills/compose-for-dev/scripts/compose_dev_check.py -
docker inspect $(docker ps -q) | python3 skills/container-runtime-security/scripts/audit_inspect.py -
python3 skills/registry-and-tagging/scripts/plan_tags.py release 1.4.3 --existing tags.txt
```

## How skills work

At startup the agent loads only each skill's `name` and `description` (about 100 tokens
each). When your request matches a description, it reads that skill's `SKILL.md`: the
workflow, decision points and safety rules. Longer material lives in `references/` and is
read only when a step needs it; `assets/` holds files to copy (a compose template).
Scripts run as normal commands, so their output is exact and repeatable.

```
skills/<skill-name>/
  SKILL.md          frontmatter (name, description) + workflow
  scripts/          standalone Python 3 helpers (stdlib only, --help, --json)
  references/       patterns, checklists, rule explanations
  assets/           files to copy (compose.yaml, .env.example)
```

## FAQ

**Do the scripts run Docker or talk to a registry?**
No. They read files or stdin: a Dockerfile, saved `docker history` / `dive` / `docker inspect`
/ `docker compose config` / `imagetools inspect --raw` output, or a tag list. The skills
tell the agent which command to run, and to ask first when it changes anything.

**Is it safe to share `docker inspect` output with an agent?**
It contains every container's environment, which often includes passwords. Save it to a
file and let the script read it: findings name the variables, never the values.

**Does this replace hadolint, dive or Trivy?**
No. The Dockerfile linter focuses on cache order, size and runtime defaults with
explanations an agent can act on; hadolint has many more rules (and ShellCheck). The size
analyzer reads dive's JSON when you have it. Use a vulnerability scanner for CVEs.

**Podman, containerd, Kubernetes?**
Dockerfiles, `.dockerignore`, OCI indexes and tagging apply everywhere. `podman inspect`
output is close to Docker's and mostly works with the runtime audit. Kubernetes uses
probes and securityContext instead of `HEALTHCHECK` and `docker run` flags; the references
explain the mapping.

**Can I use the checks in CI?**
Yes: every script supports `--json` and exits 1 on findings (`--fail-on` / `--budget` to tune).

## Roadmap

Ideas for new skills (great first contributions; see [CONTRIBUTING.md](CONTRIBUTING.md)):

- `image-sbom-review` - read an SPDX/CycloneDX SBOM from `docker buildx imagetools inspect --format '{{json .SBOM}}'` and summarise packages, licences and duplicates
- `image-signing` - cosign keyless signing and verification in CI, with policy examples
- `distroless-migration` - move an app from a slim base to distroless/chiseled step by step, with debug workflows
- `buildkit-cache-tuning` - analyse `--progress=rawjson` build logs to find steps that never hit the cache
- `container-logging` - log drivers, rotation, structured logs and shipping from containers
- `rootless-docker` - set up and troubleshoot rootless Docker and userns-remap
- `kubernetes-securitycontext` - translate the runtime audit into Pod securityContext and admission policies
- `dev-containers` - devcontainer.json for VS Code / Codespaces from an existing Dockerfile

## Contributing

Contributions are welcome: new checks, new skills, fixtures from real projects (redacted),
fixes and better docs. Read [CONTRIBUTING.md](CONTRIBUTING.md) for the skill template, the
quality bar and how to run the validator and tests:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python tools/validate_skills.py && ruff check . && ruff format --check . && pytest
```

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) and report security issues
privately as described in [SECURITY.md](SECURITY.md).

Docker is a trademark of Docker, Inc. This project is independent and not affiliated with Docker, Inc.

## License

[MIT](LICENSE) (c) Saizul Amin
