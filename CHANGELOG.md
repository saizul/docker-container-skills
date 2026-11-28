# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `compose-for-dev`: `compose_dev_check.py` reports `ports.conflict` (high) when two
  services publish the same host port and protocol on overlapping addresses, including
  port ranges; new `--ignore RULE` option.

## [0.1.0] - 2026-11-27

### Added

- `dockerfile-optimizer`: `lint_dockerfile.py` (cache-busting instruction order, apt/apk/pip
  cleanup and cache flags, apt-get update alone, ADD vs COPY, missing/root USER, latest and
  untagged base images, consecutive RUN layers, shell-form CMD/ENTRYPOINT, pipefail, cd and
  sudo in RUN, chown -R after COPY, secrets in ENV/ARG, MAINTAINER, single-stage builds with
  toolchains, missing .dockerignore; continuations, heredocs and escape directive) and
  multi-stage patterns for Node, Python, Go and Java.
- `image-size-analysis`: `analyze_layers.py` for `docker history --format json` and
  `dive --json` (ranked layers, chown/chmod duplication, package caches, context copies,
  build tools, deleted-later files, wasted bytes, duplicated files, size budget) and a
  base image comparison.
- `dockerignore-generator`: `gen_dockerignore.py` (stack detection, generation with
  dry run / merge / force, context audit with Docker's matching rules for secrets and
  heavy folders).
- `multi-arch-builds`: `check_manifest.py` for OCI indexes and Docker manifest lists
  (required platforms, attestations, duplicates), strategies and GitHub Actions workflows.
- `healthchecks-and-signals`: `signal_check.py` (shell form, entrypoint without exec,
  npm start, sh -c, init, STOPSIGNAL, HEALTHCHECK options and missing tools, curl without
  --fail), checklist and shutdown snippets.
- `compose-for-dev`: `compose_dev_check.py` for `docker compose config --format json`,
  compose.yaml template with watch and profiles, `.env.example`, watch/profile/env reference.
- `container-runtime-security`: `audit_inspect.py` for `docker inspect` JSON and a
  hardening reference.
- `registry-and-tagging`: `plan_tags.py` (release tag sets and dry-run retention plans
  from crane, skopeo, Docker Hub and GHCR tag lists), tagging scheme and registry guides.
- Claude Code plugin marketplace manifest, `tools/validate_skills.py`, CI and release workflows.

[Unreleased]: https://github.com/saizul/docker-container-skills/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/saizul/docker-container-skills/releases/tag/v0.1.0
