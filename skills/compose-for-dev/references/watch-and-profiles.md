# Compose watch, profiles and env files

## develop.watch

```yaml
services:
  web:
    build: .
    develop:
      watch:
        - action: sync           # copy changed files into the container
          path: ./src            # relative to the project directory
          target: /app/src       # required for sync actions
          ignore:
            - node_modules/      # relative to 'path'
        - action: sync+restart   # copy, then restart the container (config files)
          path: ./config
          target: /app/config
        - action: rebuild        # rebuild the image and recreate the service
          path: package.json
```

| Action | Use for | Notes |
| --- | --- | --- |
| `sync` | source files reloaded by the dev server (Vite, nodemon, `uvicorn --reload`, `air`) | needs `target`; the image must have the dev server |
| `sync+restart` | files read once at startup | restarts the container, not a rebuild |
| `rebuild` | lockfiles, manifests, Dockerfile | full image build; keep it to files that change rarely |

Rules:

- `.dockerignore` patterns also apply to watch; add `ignore:` for anything else.
- The container needs the files' parent directory writable by its user for `sync`.
- `initial_sync: true` (newer Compose versions) syncs before the first change; check the
  docs for your version.
- Start with `docker compose up --watch`, or `docker compose watch` for separate logs.

## Bind mounts vs watch

| | Bind mount | Watch sync |
| --- | --- | --- |
| Speed on macOS/Windows | slow for many small files (VirtioFS helps) | fast: only changed files copied |
| Two-way | yes (container writes appear on host) | no (host -> container) |
| node_modules | hidden by the mount unless an anonymous volume covers it | stays as built in the image |
| Generated files (migrations, lockfile updates) | appear on host | do not; run the generator on the host or use a bind mount for that folder |

The classic bind-mount fix for `node_modules`:

```yaml
volumes:
  - .:/app
  - /app/node_modules     # anonymous volume keeps the image's node_modules
```

## Profiles

```yaml
services:
  mailpit:
    image: axllent/mailpit:v1.21
    profiles: ["tools"]
```

- Services without `profiles` always start.
- `docker compose --profile tools up` or `COMPOSE_PROFILES=tools,worker` in `.env`.
- Naming a profiled service explicitly (`docker compose up mailpit`) starts it anyway.
- A service that a default service `depends_on` must not be hidden behind a profile.

## Env files and interpolation

| Mechanism | Scope |
| --- | --- |
| `.env` in the project directory | `${VAR}` interpolation in the compose file (and `COMPOSE_*` settings) |
| `env_file:` | variables injected into the container |
| `environment:` | explicit variables; wins over `env_file` |
| shell environment | overrides `.env` for interpolation |

- `${VAR:?message}` fails with the message when unset or empty; `${VAR:-default}` supplies a default.
- `env_file` entries with `required: false` (Compose 2.24+) make personal overrides optional.
- Commit `.env.example`, ignore `.env`. Check what Compose resolves with `docker compose config`
  (it prints values: do not share the output).

## Merging files

```bash
docker compose -f compose.yaml -f compose.override.yaml config   # default merge order
docker compose -f compose.yaml -f compose.prod.yaml up -d         # explicit production
```

`compose.override.yaml` is loaded automatically next to `compose.yaml`; put dev-only
extras there if the base file is shared with production. `include:` (Compose 2.20+) pulls
in another project's compose file with its own relative paths.

## Startup order

```yaml
depends_on:
  db:
    condition: service_healthy     # waits for the db healthcheck
  migrate:
    condition: service_completed_successfully
```

`service_started` (the short syntax) only waits for the container to be created and started.
