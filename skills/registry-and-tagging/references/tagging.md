# Tagging scheme

## Recommended tags

| Tag | Mutable | Pushed when | Who uses it |
| --- | --- | --- | --- |
| `1.4.2` | no | release `v1.4.2` | deploy configs (with digest), changelogs |
| `1.4` | yes | newest patch of 1.4 | users who want patches automatically |
| `1` | yes | newest release of major 1 | users who accept minors |
| `latest` | yes | newest stable release overall | quick starts only, never production |
| `2.0.0-rc.1` | no | prerelease | testers; never moves `latest`/`2` |
| `sha-ab12cd3` | no | every main-branch build | traceability, staging deploys |
| `pr-123` | yes | pull request builds | preview environments; delete after merge |
| `main` / `edge` | yes | each main build | nightly / bleeding edge |

Rules:

- A version tag is written once. Rebuilding the same version for a base image patch gets a
  new version (`1.4.3`) or a build suffix (`1.4.2-2`), not an overwrite.
- Backports (`1.3.6` after `1.4.0`) move `1.3` only.
- `0.x`: `0` floats across breaking changes; tell consumers to pin `0.y`.
- Use `v`-prefixed git tags if you like, but pick one image tag style (`1.4.2` is the most common).

## Digests

- `image:1.4.2@sha256:...` pins exact content; the tag part is ignored for pulling and
  stays as documentation.
- For multi-platform images, pin the **index** digest (what `imagetools inspect` shows at
  the top), not a per-platform manifest digest.
- Pin base images in Dockerfiles in CI-built production images
  (`FROM node:22-bookworm-slim@sha256:...`) and let Renovate or Dependabot bump them.

## OCI labels

```dockerfile
LABEL org.opencontainers.image.source="https://github.com/org/app" \
      org.opencontainers.image.version="1.4.2" \
      org.opencontainers.image.revision="ab12cd3..." \
      org.opencontainers.image.licenses="MIT"
```

`docker/metadata-action` generates these. `org.opencontainers.image.source` links GHCR
packages to the repository. Put `ARG`s for version/revision at the end of the Dockerfile
so they do not bust the cache.

## Immutability settings

| Registry | Setting |
| --- | --- |
| Amazon ECR | repository `imageTagMutability: IMMUTABLE` (or `IMMUTABLE_WITH_EXCLUSION` for `latest`, where available) |
| Google Artifact Registry | repository option "immutable tags" |
| Azure Container Registry | `az acr repository update --write-enabled false` per tag/manifest |
| Harbor | project tag immutability rules |
| Docker Hub | immutable tags setting on supported plans; otherwise enforce in CI |
| GHCR | no server-side immutability: enforce in CI (`plan_tags.py release` exits 1 if the tag exists) |
