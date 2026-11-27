# .dockerignore syntax

Docker (BuildKit and the classic builder) uses Go's `filepath.Match` rules plus `**`,
implemented in `moby/patternmatcher`. `gen_dockerignore.py --check` follows the same logic.

| Pattern | Matches | Does not match |
| --- | --- | --- |
| `node_modules` | `node_modules`, `node_modules/x/y` | `packages/a/node_modules` |
| `**/node_modules` | any `node_modules` at any depth | |
| `*.log` | `app.log` | `logs/app.log` |
| `**/*.log` | `app.log`, `logs/app.log` | |
| `logs/*` | `logs/a`, `logs/a/b` (via parent) | `logs` itself |
| `/build` or `./build` | same as `build` (leading `/` and `./` are dropped) | |
| `?.txt` | `a.txt` | `ab.txt` |
| `[ab].txt` | `a.txt`, `b.txt` | `c.txt` |
| `#comment` | comment line | |

## Exceptions

```text
*.md
!README.md
```

`README.md` is sent; other Markdown files are not. Order matters: the last line that
matches a path decides.

```text
config
!config/defaults.yaml
```

Works: `config/defaults.yaml` matches the exception last. But:

```text
!config/defaults.yaml
config
```

does not, because `config` matches last.

## Per-Dockerfile ignore files

With BuildKit, `docker build -f docker/api.Dockerfile .` first looks for
`docker/api.Dockerfile.dockerignore`, then `.dockerignore` in the context root. Use this
when one repository builds several images with different needs.

## Differences from .gitignore

| | `.gitignore` | `.dockerignore` |
| --- | --- | --- |
| `foo` without slash | matches at any depth | only at the root |
| trailing `/` | directories only | ignored |
| nested ignore files | yes | no, one file per context |

## Check what is actually sent

```bash
# BuildKit: build a throwaway stage that lists the context
cat > /tmp/ctx.Dockerfile <<'EOF'
FROM busybox
COPY . /ctx
RUN find /ctx -type f | head -200 && du -sh /ctx
EOF
docker build --no-cache --progress=plain -f /tmp/ctx.Dockerfile .
```
