# lint_dockerfile.py rules

Each finding has a rule id (use it with `--ignore`), a severity and a fix. Known false
positives are listed per rule.

| Rule | Severity | Why it matters |
| --- | --- | --- |
| `secret.env` | high | `ENV` values are stored in the image config; anyone who can pull the image reads them with `docker inspect`. |
| `secret.arg` | medium | Build args are recorded in `docker history` for the step that uses them. Use `RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci` and `docker build --secret id=npmrc,src=$HOME/.npmrc`. |
| `order.copy-before-deps` | high | Any changed file invalidates the `COPY . .` layer and every layer after it, so dependencies are re-installed on each code change. |
| `apt.no-install-recommends` | medium | Recommended packages often double the size (docs, X11 libs, extra tools). |
| `apt.no-cleanup` | medium | `/var/lib/apt/lists` is 20-50 MB and useless at runtime. It must be deleted in the *same* `RUN`. |
| `apt.update-alone` | medium | A cached `apt-get update` layer combined with a later changed `install` line installs from stale indexes (or 404s). |
| `apt.upgrade` | low | Makes builds non-reproducible; rebuild on a newer base tag instead. Acceptable when policy demands patched packages between base releases. |
| `apk.no-cache` | medium | Leaves the index in `/var/cache/apk`. |
| `pip.no-cache-dir` | medium | pip's wheel cache stays in `/root/.cache/pip` (often 100+ MB). Not reported when `PIP_NO_CACHE_DIR` is set or a cache mount is used. |
| `npm.install` | low | `npm install` can rewrite the lockfile and resolve different versions; `npm ci` is reproducible. |
| `add.local` | medium | `ADD` also downloads URLs and auto-extracts archives, which surprises reviewers. Not reported for remote sources or archives. |
| `user.missing` / `user.root` | medium | Containers run as root by default; a breakout or a writable mount then has root rights. Not reported for `*:nonroot` distroless and `cgr.dev` bases, or a final stage built `FROM` an earlier stage. |
| `layers.many-run` | low | Every `RUN` is a layer; merging cuts size when later steps delete files. Default threshold: 4 consecutive `RUN`s (`--max-run`). |
| `run.pipefail` | low | `curl ... \| sh` succeeds even when `curl` fails, because only the last command's exit code counts. |
| `run.cd` | low | `cd` does not persist between `RUN`s; `WORKDIR` does and is clearer. |
| `run.sudo` | low | sudo is not needed in builds and adds a setuid binary. |
| `run.chown-after-copy` | medium | `chown -R` writes a full copy of every file into a new layer. `COPY --chown=app:app` sets ownership in the same layer. |
| `cmd.shell-form` | medium | `CMD node server.js` runs `/bin/sh -c`, which ignores SIGTERM; `docker stop` waits 10 s and kills. |
| `maintainer.deprecated` | low | Use `LABEL org.opencontainers.image.authors`. |
| `stage.single-with-build` | info | Compilers, dev dependencies and caches end up in the runtime image. |
| `context.no-dockerignore` | info | Without `.dockerignore`, `.git`, `node_modules`, `.env` and build output are sent to the builder and can be copied into the image. |
| `base.latest` / `base.untagged` | medium | `latest` changes under you; builds are not reproducible and rollbacks pull a different base. Pin `image:1.2.3` and, in CI, a digest. |

## Not checked (review by hand)

- Whether the chosen base image is maintained and patched
- `EXPOSE` matching the port the app listens on
- `WORKDIR` before relative `COPY` destinations
- Build-time network calls that are not reproducible (`curl latest.tar.gz`)
- Order of rarely- vs. frequently-changing `ENV`/`ARG` lines (an `ARG` used early busts the cache for every later step when its value changes, e.g. `ARG GIT_SHA`; declare it as late as possible)
