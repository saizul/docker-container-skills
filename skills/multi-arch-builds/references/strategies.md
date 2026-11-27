# Multi-platform strategies

## Build arguments BuildKit sets automatically

| Arg | Example | Meaning |
| --- | --- | --- |
| `BUILDPLATFORM` | `linux/amd64` | platform of the machine running the build |
| `TARGETPLATFORM` | `linux/arm64` | platform being built |
| `TARGETOS` / `TARGETARCH` / `TARGETVARIANT` | `linux` / `arm64` / `` | parts of `TARGETPLATFORM` |

Declare them with `ARG TARGETOS TARGETARCH` inside the stage that uses them.

## 1. Cross-compilation (fastest)

The build stage runs natively on the builder (`--platform=$BUILDPLATFORM`) and emits a
binary for the target; only the final stage is per platform.

Go:

```dockerfile
FROM --platform=$BUILDPLATFORM golang:1.23 AS build
ARG TARGETOS TARGETARCH
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -o /out/app ./cmd/app
FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/app /app
ENTRYPOINT ["/app"]
```

Rust: use `cargo-zigbuild` or `tonistiigi/xx` (`xx-cargo build --release --target-dir ...`).
CGO / C toolchains: `tonistiigi/xx` provides `xx-apt-get`, `xx-clang`, `xx-go` wrappers.

Node/Java/Python frontend assets: build them in a `$BUILDPLATFORM` stage (output is
architecture-independent), then copy into a per-platform runtime stage. Do **not** copy
`node_modules` with native addons across platforms; install them in a per-platform stage.

Downloaded binaries:

```dockerfile
ARG TARGETARCH
RUN curl -fsSLo /usr/local/bin/tool \
    "https://example.com/releases/v1.2.3/tool-linux-${TARGETARCH}" \
 && chmod +x /usr/local/bin/tool
```

Check how the vendor names architectures (`amd64`/`x86_64`, `arm64`/`aarch64`) and map them in a `case`.

## 2. Native runners merged by digest

Each platform builds on its own runner (GitHub-hosted `ubuntu-24.04-arm` for arm64, or
self-hosted), pushes by digest only, then one job creates the index:

```bash
docker buildx imagetools create -t registry.example.com/app:1.4.0 \
  registry.example.com/app@sha256:<amd64-digest> \
  registry.example.com/app@sha256:<arm64-digest>
```

Alternatively, attach remote native nodes to one builder:

```bash
docker buildx create --name multi --node amd64 --platform linux/amd64 ssh://build-amd64.example.com
docker buildx create --name multi --append --node arm64 --platform linux/arm64 ssh://build-arm64.example.com
docker buildx build --builder multi --platform linux/amd64,linux/arm64 --push -t registry.example.com/app:1.4.0 .
```

## 3. QEMU emulation (simplest)

Works with any Dockerfile; every `RUN` of the foreign platform is emulated. Typical
slowdowns: package installs 2-5x, compiles (npm native addons, pip wheels from source,
Rust) 10-20x. Some programs crash under emulation (older JITs, `valgrind`). Install
handlers with `docker/setup-qemu-action` in CI, or `tonistiigi/binfmt` on Linux hosts.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `exec format error` at runtime | image for the wrong platform; check with `check_manifest.py` and `docker image inspect --format '{{.Os}}/{{.Architecture}}'` |
| `no matching manifest for linux/arm64/v8` | a base image or the pushed tag lacks arm64 |
| `docker exporter does not currently support exporting manifest lists` | use `--push`, a `docker-container` builder, or enable the containerd image store |
| arm64 build hangs at `npm ci` / `pip install` | compiling native code under QEMU; use native runners or prebuilt wheels |
| index shows `unknown/unknown` entries | attestation manifests (provenance/SBOM); expected, the checker skips them |
| old tools fail on OCI index media type | disable attestations (`--provenance=false`) only if a consumer really cannot read OCI indexes |
