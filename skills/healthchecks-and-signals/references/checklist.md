# Health and shutdown checklist

## PID 1 and signals

- [ ] `CMD` / `ENTRYPOINT` in exec (JSON) form
- [ ] Entrypoint scripts end with `exec "$@"` (or `exec app ...`); no `app &` + `wait` without a `trap`
- [ ] The runtime is PID 1 (`node`, `python`, `java`, the binary), not `npm`, `yarn`, `sh -c`
- [ ] An init (tini, `--init`, `init: true`) when the app spawns children or runs shell scripts
- [ ] `STOPSIGNAL` set when the server's graceful signal is not SIGTERM (nginx, php-fpm: SIGQUIT; httpd: SIGWINCH)
- [ ] The app handles SIGTERM: stop accepting, drain, close resources, exit 0
- [ ] Stop timeout >= drain time: `stop_grace_period` (compose), `--stop-timeout`, `terminationGracePeriodSeconds` (Kubernetes)
- [ ] Logs go to stdout/stderr unbuffered (`PYTHONUNBUFFERED=1`) so the last lines before exit are not lost

## Health checks

- [ ] One cheap endpoint/command that checks the process can serve (`/healthz`), separate from deep dependency checks
- [ ] Liveness does not depend on the database: a DB outage should not restart every app container
- [ ] Readiness (Kubernetes) or `service_healthy` (compose) may check dependencies
- [ ] The command exists in the image: no curl in distroless/scratch; Alpine has busybox `wget`
- [ ] `curl -f` (or `--fail`) so HTTP 500 fails the check
- [ ] `--timeout` shorter than `--interval`; `--start-period` covers slow starts (migrations, JIT warm-up)
- [ ] Runs as the container user and does not write files (read-only root filesystem)
- [ ] Not used as a cron job or for side effects

## HEALTHCHECK options

| Option | Default | Typical |
| --- | --- | --- |
| `--interval` | 30s | 10-30s |
| `--timeout` | 30s | 2-5s |
| `--start-period` | 0s | 10-60s (failures do not count during it) |
| `--start-interval` | 5s | probe frequency during start period (Docker Engine 25+) |
| `--retries` | 3 | 3 |

## Check commands without curl

| Image | Command |
| --- | --- |
| Alpine / busybox | `CMD wget -qO- http://127.0.0.1:8080/healthz \|\| exit 1` |
| Node (any) | `CMD ["node", "-e", "fetch('http://127.0.0.1:3000/healthz').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]` |
| Python | `CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=2).status==200 else 1)"]` |
| Go / distroless | build a `healthcheck` subcommand into the binary: `CMD ["/app", "healthcheck"]` |
| Postgres | `pg_isready -U postgres -d app` |
| MySQL/MariaDB | `mysqladmin ping -h 127.0.0.1` / `healthcheck.sh --connect --innodb_initialized` (MariaDB image) |
| Redis | `redis-cli ping` |

Use `127.0.0.1` instead of `localhost` when the app listens on IPv4 only (localhost may resolve to `::1`).

## Compose

```yaml
services:
  api:
    init: true
    stop_grace_period: 30s
    healthcheck:
      test: ["CMD", "/app", "healthcheck"]
      interval: 10s
      timeout: 3s
      start_period: 30s
      retries: 3
    depends_on:
      db:
        condition: service_healthy
  db:
    image: postgres:17
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      timeout: 3s
      retries: 10
```

## Kubernetes note

Kubernetes ignores `HEALTHCHECK`. Translate it into `startupProbe` (start period),
`livenessProbe` (process stuck) and `readinessProbe` (can take traffic). Add a `preStop`
sleep of a few seconds so the endpoint is removed from load balancers before SIGTERM.
