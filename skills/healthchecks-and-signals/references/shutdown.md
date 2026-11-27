# Graceful shutdown snippets

Goal on SIGTERM: stop accepting new work, finish in-flight work within the grace period,
close resources, exit 0. Keep the drain time below the container stop timeout.

## Entrypoint script

```sh
#!/bin/sh
set -e
# one-off setup (migrations, config templating) here
exec "$@"
```

```dockerfile
COPY --chmod=0755 docker-entrypoint.sh /usr/local/bin/
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["node", "server.js"]
```

If the script must keep running alongside the app, forward signals explicitly:

```sh
app & pid=$!
trap 'kill -TERM "$pid"' TERM INT
wait "$pid"
```

## Node.js (http / Express / Fastify)

```js
const server = app.listen(3000);
function shutdown(signal) {
  console.log(`${signal} received, draining`);
  server.close(() => process.exit(0));          // stop accepting, finish open requests
  setTimeout(() => process.exit(1), 25_000).unref();
}
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
```

Keep-alive connections hold `server.close()` open; call `server.closeIdleConnections()`
(Node 18.2+) or set `server.keepAliveTimeout` low. Fastify: `await app.close()`.

## Python

Gunicorn handles SIGTERM gracefully (`--graceful-timeout 25`). Uvicorn: run
`uvicorn app:app` as PID 1 (exec form) and use `--timeout-graceful-shutdown 25`.
Plain scripts / workers:

```python
import signal, sys

stop = False


def handle(sig, frame):
    global stop
    stop = True


signal.signal(signal.SIGTERM, handle)
while not stop:
    process_next_job()
sys.exit(0)
```

Celery: SIGTERM is a warm shutdown (finishes current tasks); give it enough `stop_grace_period`.

## Go

```go
ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
defer stop()
go func() { _ = srv.ListenAndServe() }()
<-ctx.Done()
shutdownCtx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
defer cancel()
_ = srv.Shutdown(shutdownCtx)
```

## Java (Spring Boot)

```properties
server.shutdown=graceful
spring.lifecycle.timeout-per-shutdown-phase=25s
```

Run `java` as PID 1 (`ENTRYPOINT ["java", "-jar", "/app/app.jar"]`), not through a shell.

## nginx / php-fpm

```dockerfile
STOPSIGNAL SIGQUIT
```

Official `nginx` and `php:*-fpm` images already set it; images that install nginx via apt do not.

## Timeouts by platform

| Platform | Setting | Default |
| --- | --- | --- |
| docker run / stop | `--stop-timeout`, `docker stop -t` | 10 s |
| Compose | `stop_grace_period` | 10 s |
| Swarm | `--stop-grace-period` | 10 s |
| Kubernetes | `terminationGracePeriodSeconds` | 30 s |
