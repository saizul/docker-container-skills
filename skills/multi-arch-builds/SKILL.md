---
name: multi-arch-builds
description: Build and publish multi-platform container images (linux/amd64 + linux/arm64, arm/v7) with docker buildx - QEMU emulation vs native arm64 runners vs cross-compilation (BUILDPLATFORM, TARGETOS, TARGETARCH), GitHub Actions workflows with setup-qemu/setup-buildx/build-push, the Docker GitHub Builder reusable workflow, per-platform runners merged by digest, gha and registry build caches, provenance/SBOM attestations, and a script that checks a pushed index (docker buildx imagetools inspect --raw) contains every required platform. Use when the user needs an image that runs on Apple Silicon, AWS Graviton, Raspberry Pi or ARM servers, sees "exec format error" or "no matching manifest for linux/arm64", has slow QEMU builds in CI, or sets up buildx in GitHub Actions.
license: MIT
compatibility: Python 3.8+ standard library for the checker. Builds need Docker with buildx (BuildKit) and, for emulated platforms, QEMU binfmt handlers.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Multi-arch builds

One tag, several platforms: the registry stores an image index that points at one
manifest per platform, and each client pulls the one it needs. Prefer cross-compilation or
native runners; QEMU emulation works for everything but can be 5-20x slower.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "Make my image work on arm64 / M1 / Graviton / Raspberry Pi"
- `exec format error`, `no matching manifest for linux/arm64/v8 in the manifest list entries`
- `The requested image's platform (linux/amd64) does not match the detected host platform`
- Slow multi-arch builds in CI, buildx caching, verifying a pushed image's platforms

## When not to use

- Single-platform Dockerfile tuning: `dockerfile-optimizer`
- Which tags to push and keep: `registry-and-tagging`
- Running amd64-only images on a Mac for local dev: `--platform linux/amd64` is a workaround, not a fix

## Workflow

1. **Check the inputs.**
   - Base images: every `FROM` must publish the target platforms
     (`docker buildx imagetools inspect node:22-bookworm-slim`). Save the raw index and run the checker on it.
   - Native dependencies: downloaded binaries (`curl .../linux-amd64.tar.gz`), npm/pip packages
     with prebuilt wheels, `apt` packages that do not exist on arm.
2. **Pick a strategy** (details and Dockerfiles in [references/strategies.md](references/strategies.md)):
   | Situation | Strategy |
   | --- | --- |
   | Go, Rust, .NET, Java, frontend builds | Cross-compile: `FROM --platform=$BUILDPLATFORM` build stage, `TARGETOS`/`TARGETARCH` |
   | Native extensions, apt-heavy builds, long compiles | Native runners per platform, merged by digest |
   | Small images, occasional builds | QEMU emulation (`docker/setup-qemu-action`) |
3. **Local build** (needs a `docker-container` builder or the containerd image store to hold multi-platform results):
   ```bash
   docker buildx create --name multi --driver docker-container --use
   docker buildx build --platform linux/amd64,linux/arm64 -t registry.example.com/app:1.4.0 --push .
   # emulation on Linux hosts, if needed (privileged, installs binfmt handlers on the host - ask first):
   docker run --privileged --rm tonistiigi/binfmt --install arm64
   ```
   Without `--push`, the classic image store cannot keep a multi-platform result; use
   `--load` with a single platform for local testing.
4. **CI.** Use one of the GitHub Actions workflows in
   [references/github-actions.md](references/github-actions.md): emulation (simplest),
   native runners merged by digest (fastest for heavy builds), or Docker's reusable GitHub
   Builder workflow. Add a cache (`type=gha` or `type=registry`), one scope per image and platform.
5. **Verify the pushed index.**
   ```bash
   docker buildx imagetools inspect --raw registry.example.com/app:1.4.0 > index.json
   python3 scripts/check_manifest.py index.json
   python3 scripts/check_manifest.py index.json --platform linux/amd64,linux/arm64,linux/arm/v7 --json
   python3 scripts/check_manifest.py index.json --require-attestations
   docker run --rm --platform linux/arm64 registry.example.com/app:1.4.0 uname -m   # aarch64
   ```
   Exit 1 = a required platform is missing, the tag is a single-platform manifest, or
   (with `--require-attestations`) no provenance/SBOM is attached.

## Output

```
Strategy: cross-compile in a $BUILDPLATFORM stage (Go), runtime distroless/static.
Dockerfile diff: <diff>
Workflow: .github/workflows/image.yml (buildx, gha cache, push on tags)
Check: check_manifest.py -> linux/amd64, linux/arm64, 2 attestation manifests: OK
Expected CI time: ~3 min instead of ~25 min under QEMU.
```
