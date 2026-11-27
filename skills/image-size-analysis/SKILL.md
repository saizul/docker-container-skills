---
name: image-size-analysis
description: Find out why a container image is big and how to shrink it. A script parses `docker history --no-trunc --format json` or `dive --json` output, ranks the heaviest layers with percentages, detects recursive chown/chmod layers that duplicate files, apt/apk/pip/npm layers without cleanup, large COPY of the build context, build tools left in the runtime image, files deleted in a later layer (still shipped), dive's wasted bytes and duplicated files, oversized base images, and can enforce a size budget in CI. Includes a base image comparison (slim, alpine, distroless, chiseled, scratch). Use when the user asks why their Docker image is so large, wants to reduce image size, compares two image versions, sees slow pulls or deploys, or wants an image size budget check in CI.
license: MIT
compatibility: Python 3.8+ standard library only. Reads saved output of docker history or dive; never calls Docker itself.
metadata:
  author: Saizul Amin
  version: "0.1.0"
---

# Image size analysis

Measure first, then fix the biggest layer. The script turns `docker history` or `dive`
output into a ranked list with concrete suggestions; the Dockerfile fixes themselves come
from `dockerfile-optimizer`.

Paths below are relative to this skill's folder (in Claude Code: `${CLAUDE_SKILL_DIR}`).

## When to use

- "Why is my image 1.2 GB?", "make the image smaller", "pulls are slow"
- Comparing an image before and after a change
- A size budget gate in CI (`--budget 250MB`)

## When not to use

- No image is built yet and the user has only a Dockerfile: run `dockerfile-optimizer` first
- The build context upload is slow ("Sending build context 2GB"): `dockerignore-generator`
- Vulnerability scanning (Trivy, Grype, Docker Scout) is a different task; size work often
  reduces CVEs, but do not claim a CVE count without a scanner

## Workflow

1. **Get the data.** Ask the user to run (or run it yourself if Docker is available and they agree):
   ```bash
   docker image ls myapp:1.2                                  # total size
   docker history --no-trunc --format json myapp:1.2 > history.jsonl
   # older Docker without 'json': --format '{{json .}}'
   # optional, more detail (wasted space, duplicated files):
   dive myapp:1.2 --json dive.json
   ```
   For a remote image, `docker pull` it first. `docker history` sizes are uncompressed;
   registry sizes are compressed (often 2-3x smaller). Say which one you report.
2. **Run the analyzer.**
   ```bash
   python3 scripts/analyze_layers.py history.jsonl
   python3 scripts/analyze_layers.py dive.json --top 15
   docker history --no-trunc --format json myapp:1.2 | python3 scripts/analyze_layers.py -
   python3 scripts/analyze_layers.py history.jsonl --budget 300MB --json
   ```
   Exit 1 when `--budget` is exceeded or, with `--fail-on medium`, when such suggestions exist.
3. **Explain the top layers.** For each of the 3-5 biggest: what created it (the command),
   why it is big, and the fix with an estimated saving. Typical causes, in order of payoff:
   1. Wrong base image (full `node:22`, `python:3.12` = ~1 GB). Compare options in
      [references/base-images.md](references/base-images.md).
   2. Build toolchain in the runtime image: multi-stage build.
   3. `chown -R` / `chmod -R` layers: they duplicate every file; use `COPY --chown`.
   4. Package manager caches and dev dependencies (`--no-install-recommends`, list cleanup,
      `--no-cache-dir`, `npm ci --omit=dev`).
   5. Context bloat copied in (`.git`, `node_modules`, test data): `.dockerignore`.
   6. Files removed in a later `RUN`: deleting never shrinks earlier layers.
4. **Propose the change** (a Dockerfile diff), never apply it to the user's registry or
   delete images. Use `dockerfile-optimizer` for the rewrite if installed.
5. **Verify.** Rebuild, re-run the analyzer, report before/after total and per-layer:
   ```bash
   docker build -t myapp:slim . && docker history --no-trunc --format json myapp:slim \
     | python3 scripts/analyze_layers.py - --budget 300MB
   ```

## CI usage

```yaml
- run: |
    docker build -t app:ci .
    docker history --no-trunc --format json app:ci > history.jsonl
    python3 path/to/analyze_layers.py history.jsonl --budget 250MB
```

## Output

```
myapp:1.2 is 1.2GB (uncompressed) in 9 layers.

Top layers
  412MB 35%  RUN chown -R node:node /app      -> COPY --chown=node:node; saves ~412MB
  298MB 26%  RUN npm install                   -> npm ci --omit=dev in runtime stage; ~200MB
  221MB 19%  apt-get install python3 make g++  -> build stage only; ~220MB
  117MB 10%  base debian layer                 -> node:22-bookworm-slim

Estimated result: ~250MB. Dockerfile diff below; verify with the command at the end.
```
