# GitHub Actions workflows for multi-platform images

Action major versions below match Docker's documentation at the time of writing
(`docker/login-action@v4`, `setup-qemu-action@v4`, `setup-buildx-action@v4`,
`build-push-action@v7`, `metadata-action@v6`). Check the actions' release pages and let
Dependabot keep them current. Pin to a commit SHA if your policy requires it.

## A. Emulation, one job (simplest)

```yaml
name: image
on:
  push:
    branches: [main]
    tags: ["v*.*.*"]
  pull_request:

permissions:
  contents: read
  packages: write

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: docker/setup-qemu-action@v4
      - uses: docker/setup-buildx-action@v4
      - uses: docker/login-action@v4
        if: github.event_name != 'pull_request'
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: meta
        uses: docker/metadata-action@v6
        with:
          images: ghcr.io/${{ github.repository }}
          tags: |
            type=ref,event=branch
            type=ref,event=pr
            type=semver,pattern={{version}}
            type=semver,pattern={{major}}.{{minor}}
            type=semver,pattern={{major}}
            type=sha
      - uses: docker/build-push-action@v7
        with:
          platforms: linux/amd64,linux/arm64
          push: ${{ github.event_name != 'pull_request' }}
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
          provenance: mode=max
          sbom: true
```

Use the checkout major version your other workflows use. `type=semver` tags are only
produced for `v1.2.3` git tags. With the default `flavor: latest=auto`, metadata-action
also adds `latest` when a stable semver tag is pushed, including backport releases such as
`v1.3.6` after `v1.4.0`; set `flavor: latest=false` on maintenance branches (the
`registry-and-tagging` skill computes the right tag set).

## B. Native runner per platform, merged by digest (fastest for heavy builds)

```yaml
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        include:
          - platform: linux/amd64
            runner: ubuntu-24.04
          - platform: linux/arm64
            runner: ubuntu-24.04-arm
    runs-on: ${{ matrix.runner }}
    steps:
      - uses: actions/checkout@v7
      - uses: docker/setup-buildx-action@v4
      - uses: docker/login-action@v4
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: build
        uses: docker/build-push-action@v7
        with:
          platforms: ${{ matrix.platform }}
          outputs: type=image,name=ghcr.io/${{ github.repository }},push-by-digest=true,name-canonical=true,push=true
          cache-from: type=gha,scope=${{ matrix.platform }}
          cache-to: type=gha,scope=${{ matrix.platform }},mode=max
      - name: Save digest
        run: |
          mkdir -p /tmp/digests
          d="${{ steps.build.outputs.digest }}"
          touch "/tmp/digests/${d#sha256:}"
      - uses: actions/upload-artifact@v4
        with:
          name: digest-${{ strategy.job-index }}
          path: /tmp/digests/*

  merge:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          pattern: digest-*
          merge-multiple: true
          path: /tmp/digests
      - uses: docker/setup-buildx-action@v4
      - uses: docker/login-action@v4
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: meta
        uses: docker/metadata-action@v6
        with:
          images: ghcr.io/${{ github.repository }}
      - name: Create index
        working-directory: /tmp/digests
        run: |
          docker buildx imagetools create \
            $(jq -cr '.tags | map("-t " + .) | join(" ")' <<< "$DOCKER_METADATA_OUTPUT_JSON") \
            $(printf 'ghcr.io/${{ github.repository }}@sha256:%s ' *)
      - name: Verify platforms
        run: |
          docker buildx imagetools inspect --raw "ghcr.io/${{ github.repository }}:${{ steps.meta.outputs.version }}" > index.json
          python3 path/to/check_manifest.py index.json
```

Use the artifact action versions your repository already uses. `ubuntu-24.04-arm` runners
are available for public repositories and on paid plans; check GitHub's runner docs for your plan.

## C. Docker GitHub Builder (reusable workflow)

Docker maintains a reusable workflow that computes the platform matrix, runs each
platform on a native runner and assembles the index:

```yaml
jobs:
  build:
    uses: docker/github-builder/.github/workflows/build.yml@v1
    permissions:
      contents: read
      packages: write
    with:
      output: image
      push: ${{ github.event_name != 'pull_request' }}
      platforms: linux/amd64,linux/arm64
```

See Docker's "Multi-platform image with GitHub Actions" documentation for its inputs
(metadata tags, registry auths, cache scope).

## Caches

| Backend | Use when | Notes |
| --- | --- | --- |
| `type=gha` | GitHub Actions | 10 GB repository cache limit shared with other caches; set `scope=` per image/platform |
| `type=registry,ref=REG/app:buildcache` | any CI, shared between branches/runners | use `mode=max` to cache all stages; keep the cache tag out of retention deletes |
| `type=local,src=/tmp/cache` | self-hosted runners with persistent disk | rotate the directory to avoid unbounded growth |
