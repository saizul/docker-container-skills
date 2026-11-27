# Choosing a base image

Sizes are rough uncompressed figures for amd64 and change with every release; check the
current tag with `docker image ls` after pulling. Pick the smallest base that still runs
the app *and* that your team can debug.

| Family | Example | Approx. size | Shell / pkg manager | libc | Good for |
| --- | --- | --- | --- | --- | --- |
| Full Debian | `node:22`, `python:3.12` | 900 MB-1.1 GB | yes / apt | glibc | build stages only |
| Debian slim | `node:22-bookworm-slim`, `python:3.12-slim` | 120-250 MB | yes / apt | glibc | default runtime for interpreted apps |
| Alpine | `node:22-alpine`, `python:3.12-alpine` | 50-150 MB | yes / apk | musl | small Node/Go images; avoid for Python with native wheels (musl builds from source) |
| Distroless | `gcr.io/distroless/nodejs22-debian12`, `.../python3-debian12`, `.../static-debian12` | 2-150 MB | no / no | glibc | production runtime, smallest attack surface; use `:nonroot` and `:debug` variants |
| Chiseled Ubuntu | `mcr.microsoft.com/dotnet/runtime:8.0-noble-chiseled` | 20-120 MB | no / no | glibc | .NET, Java |
| Chainguard / Wolfi | `cgr.dev/chainguard/...` | 5-150 MB | varies | glibc | minimal, frequently rebuilt images (check licence/tag policy for free tier) |
| scratch | `scratch` | 0 | no / no | none | static Go/Rust binaries (add CA certs and tzdata yourself) |

## Trade-offs to mention

- **No shell** (distroless, scratch): `docker exec sh` does not work. Debug with
  `docker debug` (Docker Desktop), an ephemeral debug container (`kubectl debug`), or the
  `:debug` distroless tag. Entrypoint shell scripts and `HEALTHCHECK CMD curl` cannot run.
- **musl vs glibc**: Alpine binaries and wheels differ; DNS resolution and some locales behave differently.
- **Static binaries on scratch** need `/etc/ssl/certs/ca-certificates.crt` (copy from the
  build stage) for HTTPS, `/usr/share/zoneinfo` for time zones, and a numeric `USER 65532`.
- **Updates**: smaller bases have fewer packages to patch, but you still need to rebuild
  regularly to pick up base image fixes.

## Quick size wins checklist

- [ ] Runtime stage is not a full SDK/`latest` image
- [ ] No compilers (`gcc`, `build-essential`, `*-dev` packages) in the final stage
- [ ] Production dependencies only (`npm ci --omit=dev`, `pip install` without dev extras, `bundle config set without development test`)
- [ ] Package caches removed in the same layer or kept in cache mounts
- [ ] `COPY --chown` instead of `RUN chown -R`
- [ ] `.dockerignore` excludes `.git`, `node_modules`, build output, test data
- [ ] Large assets (models, datasets) mounted or downloaded at runtime, not baked in, if they change independently
- [ ] Debug symbols stripped (`go build -ldflags="-s -w"`, `cargo build --release` + `strip`)
