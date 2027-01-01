# Docker Installation

Runs InfraMesh Console and PostgreSQL with Docker Compose. Redis is [optional](#redis-optional): it is only needed for Session Affinity or shared Worker Capacity. The Compose project lives in [`console/`](../../console); run every `docker compose` command below from that directory.

Docker is the current official way to run the Console (Docker-first). Native standalone distributions are temporarily suspended after v0.3.0; Homebrew (macOS) and a Windows installer are planned. To move a standalone installation to Docker, see [Moving from Standalone (v0.3.0) to Docker](upgrade.md#moving-from-standalone-v030-to-docker).

```text
                 HAProxy  (:8080 = INFRA_CONSOLE_PORT, the only published port)
                    │
              InfraMesh Console  (Frontend + REST API + Node WebSocket, inference)
                 /          \
                ▼            ▼
          PostgreSQL        Redis (optional)
```

## Requirements

- Docker Engine with Docker Compose v2 (`docker compose`)
- At least 1 GiB of memory for the Console container; 2 GiB or more is recommended. If you set a memory limit, do not go below that: with 512 MiB the Console starts, but Docker kills and restarts it under load.
- Network access to `ghcr.io` and Docker Hub to pull images

Not required: an `infra-console` checkout, Java, Node.js, Gradle, a Docker build, `docker login ghcr.io`, or a GitHub Personal Access Token. The Console image is public:

```bash
docker pull ghcr.io/inframeshlabs/infra-console:0.4.0
```

## Install

```bash
git clone https://github.com/InfraMeshLabs/infra-deploy.git
cd infra-deploy/console

cp .env.example .env
```

Set the required values in `.env`:

| Variable | How to set it |
| --- | --- |
| `POSTGRES_PASSWORD` | Any strong password |
| `JWT_SECRET_KEY` | `openssl rand -base64 48` |
| `ENCRYPTION_KEY` | `openssl rand -base64 32` (Base64 of exactly 32 bytes) |
| `INFRA_ADMIN_PASSWORD` | Password of the bootstrap admin account. Used only when the account is created: at least 8 characters with 3 of upper case, lower case, digits and symbols, or the Console does not start (an existing account is not checked) |

Then start the stack:

```bash
docker compose up -d
docker compose ps              # console and postgres should become healthy
docker compose logs -f console
```

Open `http://localhost:8080` (or the port set in `INFRA_CONSOLE_PORT`) and sign in with `INFRA_ADMIN_USERNAME` / `INFRA_ADMIN_PASSWORD`.

Notes:

- `.env` holds secrets and is ignored by Git. Never commit or share it.
- `docker compose up` fails immediately if a required value is empty.
- The Console starts after PostgreSQL is healthy, and creates its schema with Flyway on startup. An empty database is fine.
- When Redis is started with the `affinity` or `redis` profile, Compose also waits for it to become healthy. The Redis dependency is optional (`required: false`), so without a profile it is ignored, and if Redis does not start or become healthy Compose warns instead of failing — check `docker compose ps` and the Console log.
- The image runs with `SPRING_PROFILES_ACTIVE=prod`. Do not override it; the `local` profile and its development defaults are not part of the image.
- Only HAProxy is published to the host. The Console, PostgreSQL and Redis are not.
- Until the Console has started completely (database migrated, bootstrap admin created) HAProxy answers `503`. `GET /api/health/ready` returns `200` from then on, and the first sign-in works at once.
- HAProxy and the Console share a small Docker network of their own (`172.30.251.0/24`). If that range is in use, `up -d` stops with `Pool overlaps` and changes nothing: set `INFRAMESH_SUBNET` and `HAPROXY_IP` in `.env`.
- The default stack has no Redis. Authentication, organizations and teams, node management, every routing strategy and inference all work without it.

## Redis (optional)

Redis is optional infrastructure. It may be used for:

- **Session Affinity** — sends requests that carry the same `sessionId` to the same Worker when possible.
- **Shared Worker Capacity coordination** — lets several Console instances share each Worker's concurrency limit.

The two are independent settings; enable either, both, or neither. Without Redis, Session Affinity is unavailable and Worker Capacity uses the Console's memory (`WORKER_CAPACITY_MODE=MEMORY`, the default). Redis is required only when you select `WORKER_CAPACITY_MODE=REDIS`.

### Session Affinity

Off by default.

To enable it, set this in `.env`:

```env
INFRAMESH_SESSION_AFFINITY_ENABLED=true
```

and start the stack with the `affinity` profile so Redis runs too:

```bash
docker compose --profile affinity up -d
```

- Do both. With the value set to `true` but no profile, the Console still starts, logs an ERROR that Redis is unreachable, and routes without Session Affinity.
- To avoid typing `--profile` every time, add `COMPOSE_PROFILES=affinity` to `.env`.
- Once enabled, each Team can turn Session Affinity on or off in its settings (on by default). While it is disabled on the Console, the Team setting has no effect but its stored value is kept.
- Use the same profile when stopping so Redis is removed as well: `docker compose --profile affinity down`.
- With a profile active, `docker compose ps` also lists `redis`, which should become healthy.
- If Redis fails while Session Affinity is enabled, inference keeps working: the Console logs the failure and routes as if there were no affinity.

### Shared Worker Capacity

Each Worker's concurrency limit is enforced with in-flight reservations. By default (`WORKER_CAPACITY_MODE=MEMORY`) they live in the Console's memory, which needs no Redis but is only accurate with a single Console instance. To share the limit across several Console instances, set:

```env
WORKER_CAPACITY_MODE=REDIS
```

and start Redis with `docker compose --profile redis up -d` (the `affinity` and `redis` profiles start the same Redis).

- Unlike Session Affinity, this does not fail open. If Redis is unreachable in `REDIS` mode, Workers that have a concurrency limit stop receiving requests (`429`) until Redis is back; Workers without a limit keep working. The Console logs an ERROR at startup when it cannot reach Redis.
- There is no automatic mode: the Console never switches stores on its own. In particular, it does not fall back to `MEMORY` when Redis becomes unavailable.

These settings require a Console image that supports `INFRAMESH_SESSION_AFFINITY_ENABLED` and `WORKER_CAPACITY_MODE`. Older images use Redis unconditionally and need Redis to be running.

See [configuration.md](configuration.md) for every variable.

## Connecting AI Runtimes

Inside the Console container, `localhost` means **the Console container itself**, not the Docker host. The address you register for a runtime depends on where it runs.

### Runtime on the Docker host

```text
Console Container
       │
       ▼
host.docker.internal
       │
       ▼
Ollama / vLLM
```

| Runtime | Address on the host | Address to register in the Console |
| --- | --- | --- |
| Ollama | `http://localhost:11434` | `http://host.docker.internal:11434` |
| vLLM (OpenAI-compatible API) | `http://localhost:8000/v1` | `http://host.docker.internal:8000/v1` |

The `console` service declares `extra_hosts: host.docker.internal:host-gateway`, so the same address works on Linux as well as Docker Desktop.

On Linux, a runtime bound only to `127.0.0.1` is not reachable from a container. Make it listen on the Docker bridge address too (for Ollama: `OLLAMA_HOST=0.0.0.0`). On Docker Desktop (macOS/Windows), `host.docker.internal` resolves to the host machine. However, whether a runtime bound to `127.0.0.1` is reachable depends on Docker Desktop's networking behavior. If the connection fails, configure the runtime to listen on an interface reachable from the container.

### Runtime on the same Docker network

If the runtime runs in the same Compose project or Docker network, use its service name:

```text
http://ollama:11434
```

### Runtime on another server

Use the IP address or domain of that server:

```text
http://192.168.x.x:11434
https://runtime.example.com
```

To let Ollama accept requests from another machine, see [Ollama Remote Access](ollama-remote-access.md).

Only the host part of the address changes between these cases. The Console uses the registered address exactly as entered and never converts `localhost` to `host.docker.internal`.

## HTTPS and Reverse Proxy

The stack serves HTTP on `INFRA_CONSOLE_PORT` through its own HAProxy, which does not terminate TLS. If you need HTTPS, put your own reverse proxy or load balancer in front:

```text
Client
   │ HTTPS
   ▼
Nginx / Caddy / Traefik / Load Balancer   (terminates TLS)
   │ HTTP
   ▼
HAProxy of this stack (INFRA_CONSOLE_PORT) ──▶ InfraMesh Console
```

For any deployment that other users or networks reach, use HTTPS. The Console does not refuse plain HTTP (local and closed-network use), but over HTTP the login password, tokens and the refresh token cookie travel unencrypted.

Put these in `console/.env` for a proxy in front of the stack:

```env
HAPROXY_FORWARDED_PROTO=https
INFRAMESH_TRUSTED_PROXIES=<address of your proxy as HAProxy sees it>/32
```

HAProxy sets `X-Forwarded-Proto`, `-Host` and `-Port` itself and appends to `X-Forwarded-For`; what clients send in the first three is never passed on. The Console takes the client address from `X-Forwarded-For`: the right-most one that is neither this HAProxy nor listed in `INFRAMESH_TRUSTED_PROXIES`. The default is empty: private and loopback addresses are not trusted automatically. RFC 7239 `Forwarded` and `X-Forwarded-Prefix` are not supported.

The proxy must:

- Terminate TLS, append the client address to `X-Forwarded-For` and pass on the `Host` header.
- Close its connection to HAProxy when a client goes away, and not buffer streamed responses, so that an abandoned request is cancelled.
- Be listed in `INFRAMESH_TRUSTED_PROXIES` in `console/.env` with the address HAProxy sees it connect from - comma-separated CIDR, a single address as `/32` (IPv6 `/128`). A value without `/` is read as a regular expression, and an invalid value stops the Console from starting. List only your real proxy; never a whole network range or `0.0.0.0/0`, since every address listed can set the client IP and the HTTPS flag.
- Pass WebSocket upgrades for `/ws/v1/nodes/connect` (used by OUTBOUND Worker/Router nodes) and keep idle connections open longer than the node heartbeat interval (10 seconds by default).

With this in place the refresh token cookie is issued as `HttpOnly; Secure; SameSite=Lax` (path `/api/auth`) and token refresh works over HTTPS. Without `HAPROXY_FORWARDED_PROTO=https` sign-in still works but the cookie has no `Secure` attribute. Without `INFRAMESH_TRUSTED_PROXIES` every client has the address of your proxy: they share one rate limit, so one client's failed sign-ins can lock out the others. The Console then logs a warning, at most once an hour, that names the address to add: `<address> sent X-Forwarded-For but is not a trusted proxy`. A client cannot turn `Secure` on or change its client IP by sending these headers.

Where the proxy runs decides what to list:

- **Proxy container in this Compose project**: attach it to the `edge` network with a fixed address, let it call `http://haproxy:8080` and list that address as `/32`. Listing the network range would let any container in it (for example a Worker) forge the headers.
- **Proxy on the Docker host**: HAProxy sees the gateway address of the `edge` network (`172.30.251.1` by default). Then publish only on loopback (`INFRA_CONSOLE_PORT=127.0.0.1:8080` in `.env`; set `ALLOWED_ORIGIN_PATTERNS` too, its default is built from this value), so that nothing else reaches HAProxy through the same gateway address. Without a proxy of your own never list the gateway: Docker can show direct clients (IPv6, some Docker Desktop setups) under it too, and each of them could then set its own address.
- Either way, make sure clients cannot reach `INFRA_CONSOLE_PORT` directly, bypassing your proxy (by default it is published on all host interfaces).

#### IPv6 clients

The Docker network of the stack is IPv4 only. IPv6 clients of `INFRA_CONSOLE_PORT` still get in, but Docker passes them on from the gateway address of the network, so they share one rate limit. To see their own addresses, give the network IPv6 in a `docker-compose.override.yml` (choose your own `fd..` prefix; HA stack: network `console-ha` with `172.30.250.0/24`, and add the file with `-f`):

```yaml
networks:
  edge:
    enable_ipv6: true
    ipam:
      config:      # replaces the list of the shipped file - keep the IPv4 subnet
        - subnet: 172.30.251.0/24
        - subnet: fd12:3456:789a::/64
```

and set `HAPROXY_BIND=:8080,[::]:8080` in `.env` (without it HAProxy refuses IPv6 clients on such a network). Then recreate the network with `docker compose down` and `docker compose up -d` (no `-v` - the data volumes stay). HAProxy keeps using IPv4 to the Console, so `INFRAMESH_TRUSTED_PROXIES` for the HAProxy of the stack does not change. List your own proxy with every address it connects from (`/32` and `/128`). The Console counts an IPv6 client by its `/64`.

In the browser, tabs of the same Console coordinate sign-in, refresh and sign-out with the Web Locks API, which browsers only offer on secure origins (HTTPS or `localhost`). Over plain HTTP from another host the Console still works and resolves concurrent refreshes on the server side.

### One host name per independent Console

Browser cookies are scoped to the host name, **not the port**. Two independent Consoles (each with its own database and `JWT_SECRET_KEY`) on the same host name with different ports - for example `localhost:8080` and `localhost:8081`, or a test Console next to a production one - share one `refresh_token` cookie (same name, same path `/api/auth`). Signing in to one replaces the other's cookie; the other Console's next refresh is refused (`401`) and the user is sent back to the sign-in page. Up to Console 0.3.0 that happened when its access token expired. From Console 0.4.0 the access token is kept in memory only, so every page reload refreshes - the other Console asks to sign in again on its next reload, not only after the token expires (the sign-in page then says the session has ended). This was reproduced locally with two Consoles on `localhost`; it is not specific to any frontend build.

Give each independent Console its own host name (for example `console.example.com` and `console-test.example.com`, or `console-a.localhost` / `console-b.localhost` locally). This is about separate Consoles only: the Consoles of one Active-Passive deployment are reached through one address and are covered in [High Availability](high-availability.md). The cookie name, path and attributes are not configurable and are not changed for this.

| Setup | Cookie conflict |
|---|---|
| Independent Consoles, same host name, different ports | Yes - avoid |
| Independent Consoles, different host names (or sub-domains of separate hosts) | No |
| Independent Consoles behind one reverse proxy under one host name but different paths | Yes - the cookie path is always `/api/auth`, so give each Console its own host name instead |
| HTTPS (`Secure` cookie) | Does not help - `Secure` restricts the scheme, not the port or Console |
| The two Consoles of one Active-Passive deployment (one address, shared database and `JWT_SECRET_KEY`) | No conflict by design - but sharing a host name and a database is not what makes them one deployment; follow [High Availability](high-availability.md) (same secrets and image, HAProxy, Redis) |


For the Active-Passive stack (`docker-compose.ha.yml`) see [High Availability](high-availability.md): there HAProxy is the trusted proxy and TLS is terminated in front of it or in it.

OUTBOUND nodes connect to the same port as everything else:

```text
OUTBOUND Worker / Router ──WebSocket──▶ ws://<console-host>:8080/ws/v1/nodes/connect
```

## Operations

```bash
docker compose stop          # stop containers, keep data
docker compose down          # remove containers and network, keep the volume
docker compose down -v       # also delete the volume - all database data is lost
```

| Volume | Contents | If deleted |
| --- | --- | --- |
| `postgres-data` | Organizations, teams, accounts, nodes, audit logs and all other persistent data | Everything is lost |

The Console container has no persistent state. Redis (optional) holds only TTL-based state (Session Affinity, and Worker in-flight capacity in `REDIS` mode) that is rebuilt after a restart, so it has no volume. With the default `WORKER_CAPACITY_MODE=MEMORY`, Worker in-flight capacity lives in the Console's memory and is not shared between Console instances.

## Backup and Restore

All persistent data is in PostgreSQL. Run these commands from the `console/` directory while the stack is running.

Back up:

```bash
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" infra_mesh' > backup.sql
```

Make sure the command finishes without errors before treating `backup.sql` as a valid backup. A failed `pg_dump` can leave an incomplete or empty file.

Restore into an empty database (for example on a new host with a fresh `postgres-data` volume), before the Console has started for the first time:

- Do not start the Console before restoring. The Console runs Flyway migrations on startup and creates its tables, so the restore would then conflict with them. Use `docker compose up -d postgres`, which starts only PostgreSQL.
- Do not restore into a database that already contains data, and never while a Console is running: stop it first (`docker compose stop console`). A running Console keeps writing, and its writes and the restore disturb each other.
- Run the commands in the directory that contains `backup.sql`, or adjust the path.

```bash
docker compose up -d postgres
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d infra_mesh' < backup.sql
docker compose up -d
```

- When the Console starts after the restore, Flyway applies any migrations the backup does not have yet (for example, when restoring into a newer Console version).
- A backup is only usable together with the same `ENCRYPTION_KEY`. Keep `.env` (or at least `ENCRYPTION_KEY` and `JWT_SECRET_KEY`) with your backups, and store both securely.
- `backup.sql` contains account data and encrypted keys. Do not commit or share it.

## Rotating ENCRYPTION_KEY

Available in Console releases **after 0.3.0** - the 0.3.0 image and earlier do not contain this command; with them, do not change `ENCRYPTION_KEY` once data exists.

`ENCRYPTION_KEY` encrypts one kind of stored value: the API Key of each Router / Worker node (`node.api_key`). Passwords, Member API Keys, node credentials, registration and refresh tokens are hashes and `JWT_SECRET_KEY` is a signing key - none of them depend on this key and the command does not change them. The node API Keys keep their values, so nothing changes on your Routers and Workers.

How the command works:

- It runs offline, while **every** Console using the database is stopped. If any other session is connected to the database it changes nothing and stops.
- It is one transaction: every value is decrypted with the current key, re-encrypted with the new key and read back with the new key before it commits. Any value that cannot be decrypted, any damaged value or database error rolls everything back - there is never a partly rotated database. Values that cannot be decrypted are never deleted or replaced.
- Keys are read only from environment variables - `ENCRYPTION_KEY` (the current key, from `.env`) and `NEW_ENCRYPTION_KEY` - never from command arguments. It prints counts and the result only. A new key equal to the current one, or a publicly known development key, is refused.
- It does not start the Console application (no web server, schedulers, migrations or node connections). Exit code 0 = success, 1 = failure (nothing changed), 2 = usage error.

Run from the `console/` directory:

```bash
# 1. Stop the Console (and every other Console using the same database)
docker compose stop console

# 2. Back up, and keep the CURRENT key with this backup - the backup can only be read with it
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" infra_mesh' > backup-before-key-rotation.sql

# 3. Enter the new key without echoing it or saving it in shell history (create it with: openssl rand -base64 32)
read -rs NEW_ENCRYPTION_KEY && export NEW_ENCRYPTION_KEY

# 4. Dry run - changes nothing; checks that every value decrypts with the current key and re-encrypts with the new one
docker compose run --rm --no-deps -e NEW_ENCRYPTION_KEY --entrypoint java console \
  -cp /app/infra-console.jar -Dloader.main=koboolean.bootstrap.EncryptionKeyRotation \
  org.springframework.boot.loader.launch.PropertiesLauncher --dry-run

# 5. Rotate - the same command without --dry-run. Expect "re-encrypted and verified" and "OK: committed"
docker compose run --rm --no-deps -e NEW_ENCRYPTION_KEY --entrypoint java console \
  -cp /app/infra-console.jar -Dloader.main=koboolean.bootstrap.EncryptionKeyRotation \
  org.springframework.boot.loader.launch.PropertiesLauncher

# 6. Put the new key into ENCRYPTION_KEY in .env (keep the old key with the step-2 backup), then clear the shell variable
unset NEW_ENCRYPTION_KEY

# 7. Start the Console and check that DIRECT nodes are online again (node detail / runtime status, or an inference request)
docker compose up -d console
```

For the Active-Passive stack, stop **both** Consoles first (`docker compose -f docker-compose.ha.yml --env-file .env.ha stop console-a console-b`), run steps 4 and 5 with `docker compose -f docker-compose.ha.yml --env-file .env.ha run --rm --no-deps -e NEW_ENCRYPTION_KEY --entrypoint java console-a ...`, put the new key into `.env.ha` (both Consoles read it) and start the Consoles one at a time as in [High Availability](high-availability.md). With your own PostgreSQL, back it up with your usual tooling.

If something goes wrong:

- Step 4 or 5 ends with `FAILED: ... nothing was changed` (or `rolled back`): the database is unchanged. Leave `.env` as it is and start the Console again after fixing the reported cause (key format, another session, or the id of the node that could not be decrypted).
- **The result is unclear** - step 5 lost its database connection right after committing (`could not roll back`, no output, the terminal or container was interrupted): do not assume nothing changed. Keep the Console stopped, make sure both keys are stored safely, and run the step-4 dry run again:
  - `DRY RUN: ... N row(s)`: still on the old key - nothing was committed. Repeat step 5, or start the Console with `.env` unchanged.
  - `already encrypted with NEW_ENCRYPTION_KEY`: it was committed - continue with steps 6 and 7.
  - `0 row(s)`: there are no nodes, so no key can be confirmed (and nothing changed) - choose the key to keep and put it into `.env`.
  - Anything else (`wrong key or damaged value`, another session, a database error): it cannot be decided yet - do not start the Console until the cause is fixed.
  Restore the step-2 backup only if you decide to and the state cannot be determined (restoring returns to the old key).
- After step 5 succeeded the database can only be read with the new key. **Starting the Console with the old key is not a rollback**: it starts, but DIRECT node calls fail because the node API Keys cannot be decrypted. To go back, rotate in the other direction (`ENCRYPTION_KEY` = new key, `NEW_ENCRYPTION_KEY` = old key), or restore the step-2 backup together with the old key. If the new key is lost, only the backup with the old key remains.
- Keep the old key as long as you keep backups taken with it; destroy it together with those backups.

To update the Console, see [upgrade.md](upgrade.md).
