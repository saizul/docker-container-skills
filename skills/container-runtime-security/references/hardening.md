# Runtime hardening reference

## Rules reported by audit_inspect.py

| Rule | Severity | Field in docker inspect | Fix |
| --- | --- | --- | --- |
| `privileged` | critical | `HostConfig.Privileged` | remove; grant one capability or device instead |
| `docker-socket` | critical | `Mounts[].Source` = `/var/run/docker.sock` (or containerd/podman sockets) | socket proxy with read-only endpoints, or a dedicated host |
| `cap-add` | critical-low | `HostConfig.CapAdd` | remove; see capability table |
| `host-network` / `host-pid` | high | `NetworkMode`, `PidMode` = `host` | publish ports; share namespaces with one container (`pid: service:app`) instead |
| `host-ipc` / `host-uts` / `host-userns` | medium | `IpcMode`, `UTSMode`, `UsernsMode` | remove |
| `sensitive-mount` | high (rw) / medium (ro) | `Mounts[]` with `/`, `/etc`, `/root`, `/home`, `/proc`, `/sys`, `/dev`, `/var/lib/docker`, `/run` | mount one file or subfolder, `:ro` |
| `host-device` | medium | `HostConfig.Devices` | only the device needed |
| `root-user` | high | `Config.User` empty / `root` / `0` | `USER` in the image or `--user 10001:10001` |
| `seccomp-unconfined` | high | `SecurityOpt` contains `seccomp=unconfined` | default profile, or a custom one that adds the needed syscalls |
| `apparmor-unconfined` / `selinux-disabled` | medium | `SecurityOpt` | remove |
| `secret-env` | medium | `Config.Env` names | Docker/compose secrets, `*_FILE` variables |
| `cap-drop` | low | `HostConfig.CapDrop` lacks `ALL` | `cap_drop: [ALL]`, add back what is needed |
| `no-new-privileges` | low | `SecurityOpt` | `no-new-privileges:true` |
| `writable-rootfs` | low | `HostConfig.ReadonlyRootfs` | `read_only: true` + `tmpfs` |
| `no-memory-limit` / `no-pids-limit` | low | `HostConfig.Memory`, `PidsLimit` | `mem_limit`, `pids_limit` |
| `port-all-interfaces` | info | `PortBindings[].HostIp` empty | `127.0.0.1:` when only a local proxy connects; Docker's iptables rules bypass ufw |

## Capabilities

| Capability | Risk | Usually needed by |
| --- | --- | --- |
| `SYS_ADMIN` | near-root (mount, namespaces, many kernel APIs) | almost never; FUSE, some VPN/storage tools |
| `SYS_MODULE` | load kernel modules | never in app containers |
| `SYS_PTRACE` | read other processes' memory | debuggers, some APM agents |
| `DAC_READ_SEARCH` | bypass file read permission checks (container breakout history) | never |
| `NET_ADMIN` | change routes, iptables, interfaces | VPN, CNI, network tools |
| `NET_RAW` | raw sockets, spoofing | `ping` (modern kernels allow unprivileged ICMP) |
| `NET_BIND_SERVICE` | bind ports < 1024 | web servers on :80/:443 as non-root (or listen on 8080) |
| `CHOWN`, `SETUID`, `SETGID` | change ownership / identity | entrypoints that drop privileges (gosu, su-exec) |

## Hardened compose service

```yaml
services:
  api:
    image: registry.example.com/api:1.4.2@sha256:<digest>
    user: "10001:10001"
    read_only: true
    tmpfs:
      - /tmp:size=64m
    cap_drop: [ALL]
    # cap_add: [NET_BIND_SERVICE]   # only if it binds < 1024
    security_opt:
      - no-new-privileges:true
    mem_limit: 512m
    pids_limit: 200
    ports:
      - "127.0.0.1:3000:3000"
    secrets:
      - db_password
    environment:
      DB_PASSWORD_FILE: /run/secrets/db_password
secrets:
  db_password:
    file: ./secrets/db_password.txt
```

## Hardened docker run

```bash
docker run -d --name api \
  --user 10001:10001 --read-only --tmpfs /tmp:size=64m \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 512m --pids-limit 200 \
  -p 127.0.0.1:3000:3000 \
  registry.example.com/api:1.4.2
```

## Things that break, and fixes

| Symptom after hardening | Fix |
| --- | --- |
| `EACCES` writing cache/uploads | `tmpfs` for scratch dirs, named volume owned by the app uid for data |
| nginx fails with read-only rootfs | tmpfs for `/var/cache/nginx`, `/var/run`, `/tmp` (or use `nginxinc/nginx-unprivileged`) |
| `bind: permission denied` on :80 | listen on 8080 and map `80:8080`, or `cap_add: [NET_BIND_SERVICE]` |
| entrypoint `chown` fails with cap_drop ALL | fix ownership at build time (`COPY --chown`) instead of at start |
| Postgres/MySQL official images fail with `user:` | they start as root and drop privileges; keep defaults, or set `user:` and pre-own the data volume |

## Docker socket access

Mounting the socket read-only (`:ro`) does **not** make it safe: it only stops replacing
the socket file; API calls (create a privileged container) still work. Options:

1. A socket proxy (e.g. Tecnativa docker-socket-proxy, LinuxServer socket-proxy) that
   allows only `GET` on the endpoints a tool needs, on an internal network.
2. Run the tool on a separate host or VM.
3. Rootless Docker, so the daemon itself is not root.

## Daemon-level options (host changes: plan and confirm with the user)

- Rootless mode, or `userns-remap` in `/etc/docker/daemon.json`
- `"no-new-privileges": true` as a daemon default
- `"icc": false` to block traffic between containers on the default bridge
- Live restore and log rotation (`"log-opts": {"max-size": "10m", "max-file": "3"}`)
