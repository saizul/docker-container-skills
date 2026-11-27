# AGENTS.md

Guidance for Codex CLI and other coding agents that use or work on this repository.

## Using the skills

The skills live in `skills/<name>/SKILL.md` and follow the Agent Skills format. Codex
discovers them when they are copied to `~/.agents/skills/` or `.agents/skills/` (see
README "Install"). If you are reading this file inside the repository instead:

1. Pick the skill whose `description` matches the user's request:

   | Request is about | Skill |
   | --- | --- |
   | Dockerfile review, slow builds, cache misses, multi-stage, non-root | `dockerfile-optimizer` |
   | big images, which layer is heavy, size budget | `image-size-analysis` |
   | `.dockerignore`, build context size, `.env` or keys in the context | `dockerignore-generator` |
   | arm64/amd64, buildx, QEMU, `exec format error`, CI caching | `multi-arch-builds` |
   | `docker stop` slow, SIGTERM, PID 1, tini, HEALTHCHECK, unhealthy | `healthchecks-and-signals` |
   | Compose for local dev: watch, hot reload, profiles, env files | `compose-for-dev` |
   | privileged, docker.sock, capabilities, read-only rootfs, `docker inspect` audit | `container-runtime-security` |
   | image tags, `latest`, digests, registry cleanup / retention | `registry-and-tagging` |

2. Read that `SKILL.md` completely and follow its Workflow section in order.
3. Paths such as `scripts/x.py`, `references/y.md` and `assets/z.yaml` are relative to the
   skill folder. `${CLAUDE_SKILL_DIR}` in the text means that folder; Codex does not expand it.
4. Read files in `references/` only when a workflow step points to them.

## Safety rules (apply to every skill)

- The scripts are read-only and work on files or stdin. Unless the user explicitly asks,
  do not build, push, stop, recreate or delete containers, images, volumes or registry
  tags, and do not change Docker daemon settings; show the exact command first and wait
  for confirmation.
- Never print, paste or commit secrets: registry tokens, `.env` contents, environment
  values from `docker inspect` or `docker compose config`, build secrets. The scripts show
  names and paths only; keep it that way when summarising.
- When a secret is found in an image, a layer or a build context, tell the user to rotate
  it; deleting the file or the tag is not enough.
- Registry deletes are irreversible: produce a dry-run plan, check that nothing deployed
  uses the digests, and let the user run the delete.
- Commands that need root on the host (`docker run --privileged tonistiigi/binfmt`,
  daemon.json changes) need explicit confirmation.

## Working on this repository

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python tools/validate_skills.py   # frontmatter, sections, links, assets, marketplace listing
ruff check . && ruff format --check .
pytest
```

- Scripts: Python 3.8+ standard library only, `#!/usr/bin/env python3`, `argparse` with
  `--help`, `--json` where output is structured, exit 0/1/2 (ok / findings / error).
- Scripts must stay standalone (one file each, no shared module) so a single skill folder
  can be copied on its own.
- Every script needs tests in `tests/test_<skill_with_underscores>.py`. Fixtures live in
  `tests/fixtures/<area>/`. Use `example.com`, fake digests and obviously fake secrets
  built so that secret scanners do not match them. Files named `.env` are git-ignored:
  create them in `tmp_path` inside the test.
- Keep each `SKILL.md` under 400 lines; move detail to `references/`.
- A new skill must be added to `.claude-plugin/marketplace.json` (`plugins[0].skills`), the
  README table, the table above, the bug report dropdown and `CHANGELOG.md`. The validator
  enforces the manifest.
