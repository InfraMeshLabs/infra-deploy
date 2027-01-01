# High Availability (Active-Passive)

Two Consoles share one PostgreSQL and one Redis behind HAProxy. Exactly one Console is **ACTIVE** and serves all traffic; the other is **STANDBY** and takes over when the ACTIVE stops, crashes or loses its database session. This is Console failover only.

> **Availability.** Active-Passive HA ships with a Console release after 0.3.0; 0.3.0 does not include it. `docker-compose.ha.yml` refuses to start without an explicit `INFRA_CONSOLE_VERSION`. The single-Console stack (`docker-compose.yml`) remains the default.
>
> **Never run this stack with a Console version without HA** (0.3.0 or earlier). Such a Console ignores `INFRAMESH_HA_MODE`, so both Consoles serve at the same time against one database. Check the release notes for HA support before setting `INFRA_CONSOLE_VERSION`.

Not covered: Active-Active (both Consoles serving), high availability of PostgreSQL or Redis themselves, and any load balancer other than the configuration below.

## Layout

```text
   Browsers / API clients / OUTBOUND Nodes
                    │  host :INFRA_CONSOLE_PORT
                    ▼
                 HAProxy  ── routes only to the Console whose /api/health/ready is 200
              ┌─────┴─────┐
              ▼           ▼
          console-a   console-b        one ACTIVE, one STANDBY (PostgreSQL advisory lock)
              └─────┬─────┘
          ┌─────────┴─────────┐
          ▼                   ▼
      PostgreSQL            Redis      shared - bundled (single containers) or your own
```

| File | Purpose |
| --- | --- |
| `console/docker-compose.ha.yml` | Console A / B, HAProxy, and with `--profile bundled` a PostgreSQL and a Redis |
| `console/haproxy/haproxy.cfg` | Readiness routing, WebSocket / SSE pass-through, no retries |
| `console/.env.ha.example` | Template for `console/.env.ha` (ignored by Git) |

## Requirements

- Both Consoles run the **same image version** and read the **same** `.env.ha`: `JWT_SECRET_KEY`, `ENCRYPTION_KEY` and the database credentials must be identical. With different `JWT_SECRET_KEY` values everyone is signed out at every takeover.
- **PostgreSQL** with real sessions. The HA lock is a session advisory lock on a dedicated connection: do not put the Console behind a transaction-pooling proxy (for example PgBouncer in transaction mode).
- **Redis** is required. The compose file fixes `WORKER_CAPACITY_MODE=REDIS`, `RATE_LIMIT_MODE=REDIS` and `INFRAMESH_SESSION_AFFINITY_ENABLED=true`; a Console in HA mode refuses to start with in-memory state.
- **OUTBOUND Nodes** (Workers / Routers connecting over WebSocket) use `inframesh-node` **0.1.13 or later** — see [OUTBOUND Nodes](#outbound-nodes).

## Start

```bash
cd console
cp .env.ha.example .env.ha        # set INFRA_CONSOLE_VERSION, POSTGRES_PASSWORD, JWT_SECRET_KEY, ENCRYPTION_KEY, INFRA_ADMIN_PASSWORD

# Bundled PostgreSQL and Redis
docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled up -d

# Your own PostgreSQL and Redis: set SPRING_DB_HOST / SPRING_DB_PORT / REDIS_HOST / REDIS_PORT in .env.ha
docker compose -f docker-compose.ha.yml --env-file .env.ha up -d
```

Use the same `-f docker-compose.ha.yml --env-file .env.ha` options for every later `docker compose` command (`ps`, `logs`, `stop`, ...).

The Docker network is `172.30.250.0/24` and HAProxy has the fixed address `172.30.250.10`, the only address the Consoles accept `X-Forwarded-*` from (`INFRAMESH_TRUSTED_PROXIES`). If the subnet is taken, change `INFRAMESH_HA_SUBNET`, `HAPROXY_IP` and `INFRAMESH_TRUSTED_PROXIES` together.

## Health: Liveness and Readiness

| Endpoint | ACTIVE | STANDBY | Used by |
| --- | --- | --- | --- |
| `GET /api/health/live` | 200 | 200 | Container healthcheck / orchestrator restart decisions |
| `GET /api/health/ready` | 200 | **503** | Load balancer routing only |

- **A STANDBY answering 503 on readiness is normal.** Never restart a Console because its readiness is 503, and never use readiness as the container healthcheck — that would restart the STANDBY forever.
- A STANDBY answers `503 CONSOLE_NOT_ACTIVE` on `/api/**` and `/v1/**` and refuses OUTBOUND WebSocket handshakes. Only HAProxy should reach the Consoles; their port 8080 is not published.
- A Console that loses the active role (lock connection lost, lock taken over) closes its OUTBOUND connections and **exits by itself**. `restart: unless-stopped` starts it again and it rejoins as STANDBY.

```bash
docker compose -f docker-compose.ha.yml --env-file .env.ha exec console-a curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/api/health/ready
```

## Load Balancer Contract

`haproxy/haproxy.cfg` implements this. If you replace HAProxy with your own load balancer, it must provide all of the following:

| Requirement | Why | HAProxy setting |
| --- | --- | --- |
| Active health check on `GET /api/health/ready`, route only to 200 | Only the ACTIVE serves; the STANDBY returns 503 | `option httpchk`, `http-check expect status 200`, `inter 1s fall 2 rise 2` |
| Send everything to one Console | Avoid splitting traffic in the short moment both may report ready | `balance first` |
| WebSocket upgrade, long tunnel timeout | OUTBOUND Nodes keep `/ws/v1/nodes/connect` open | `timeout tunnel 24h` |
| No response buffering, long server timeout | SSE inference streams must arrive chunk by chunk | HTTP mode streams by default; `timeout server 1h` |
| **No automatic retry or redispatch** | A request may already have run on a Worker; replaying it on the other Console runs it twice | `retries 0`, `retry-on none` |
| Do not answer WebSocket pings itself | SDK 0.1.13 detects an unresponsive Console from missing replies | HAProxy tunnels frames unchanged |
| Forward client address, trusted by the Console | Rate Limiting and logs use the real client IP | `option forwardfor` + `INFRAMESH_TRUSTED_PROXIES` |
| Overwrite `X-Forwarded-Proto` / `-Port` / `-Host` | The Console trusts these from the load balancer; a client-sent value must not pass through | `http-request set-header ...` |

A load balancer that only marks a backend down after failed client requests (passive checks, as in nginx open source) does not meet the first requirement: it would send traffic to the STANDBY. TLS can be terminated in front of HAProxy or in HAProxy itself. The shipped `haproxy.cfg` overwrites `X-Forwarded-Proto` with `http` by default. With a TLS terminator in front of HAProxy, set `HAPROXY_FORWARDED_PROTO=https` (and `HAPROXY_FORWARDED_PORT` to the public port, e.g. `443`) - otherwise refresh cookies are issued without `Secure`. Only `https` switches it; any other value keeps `http`, and a `X-Forwarded-Proto` sent by the client or the front proxy is never passed on (HAProxy states what you configured, not what it was told). Set it only when every client reaches HAProxy through TLS; then also stop publishing HAProxy's plain port to other hosts. If HAProxy itself terminates TLS (`bind ... ssl`), replace the line with `http-request set-header X-Forwarded-Proto https if { ssl_fc }`. Keep `INFRAMESH_TRUSTED_PROXIES` at HAProxy's address: the Consoles see only HAProxy. With a TLS proxy in front of HAProxy, HAProxy appends that proxy's address to `X-Forwarded-For`, so the client IP the Console sees is the proxy's unless you also add the front proxy's address (as HAProxy sees it) to `INFRAMESH_TRUSTED_PROXIES` - which is only safe if nothing else can reach HAProxy from that address. In the browser, the Web Locks API used to coordinate refresh between tabs is only available over HTTPS (or `localhost`).

## Failover Behaviour

Measured on this stack (HAProxy 3.2, bundled PostgreSQL / Redis, real Worker on SDK 0.1.13):

| Event | Lock released | New ACTIVE ready | First DIRECT request OK | First OUTBOUND request OK |
| --- | --- | --- | --- | --- |
| Graceful stop of the ACTIVE (`docker compose stop`) | immediately | 1.2 s | 2.2 s | 12.7 s (Node reconnect backoff) |
| ACTIVE crashes (`SIGKILL`) | about 0.1 s | about 0.6 s | about 1 s | about 1.2 s |
| ACTIVE cut off from PostgreSQL (network) | about 10 s (Console 0.4.0 or later, PostgreSQL 14 or later: `idle_session_timeout`; before: about 25 s, PostgreSQL TCP keepalive 10 / 5 / 3) | 10.8–11.0 s after the cut in total | | |
| ACTIVE process frozen (`docker pause`, `SIGSTOP`, a long JVM pause) | about 10 s (Console 0.4.0 or later, PostgreSQL 14 or later; before: not until the process ended) | then at once (9.8–10.1 s after the freeze, two Consoles on one machine) | | up to about 40 s after the takeover (SDK `response-timeout` 30 s) |

- **In-flight requests.** On a graceful stop the old ACTIVE finishes requests it already accepted for DIRECT Nodes (an in-flight 6-second request completed with 200 and ran once). It closes its OUTBOUND connections first, so a request still waiting for an OUTBOUND Node fails with `502` (`WORKER_CONNECTION_FAILED`); the Node reconnects to the new ACTIVE. On a crash or network loss those requests fail; **they are not retried** by HAProxy or the Console. Clients retry if the operation is safe to repeat. Requests an OUTBOUND Node was processing are cancelled when its connection moves. The Compose file gives a stopping Console 90 seconds (`stop_grace_period`), see [Stopping the Console](configuration.md#stopping-the-console).
- **DIRECT Workers right after a takeover** (Console 0.4.0): the new ACTIVE asks every DIRECT Node for its health and capabilities at once, not at the next 5-second check. Until a Node has answered, requests that need a capability (tools, a response format) are refused with `422` (measured with one Worker: 3-5 s before, none now).
- **Frozen ACTIVE** (Console 0.4.0). The ACTIVE sets `idle_session_timeout` on its own lock session to twice `INFRAMESH_HA_ACTIVE_VALIDITY` (default 10 s). When no lock check arrives for that long - the process is stopped, the JVM hangs or the host has no CPU time - PostgreSQL ends the session and the STANDBY takes over. By then the frozen Console has already stopped being active by its own clock (5 s), and when it moves again it fences itself and exits instead of serving. A pause shorter than that changes nothing (checked with pauses up to 8 s and with 5 % CPU time for 30 s). A PostgreSQL that does not answer for longer than `INFRAMESH_HA_CHECK_TIMEOUT` (1 s) does cause a takeover, as before: raise that value, and `INFRAMESH_HA_ACTIVE_VALIDITY` with it, if your database stalls for longer. No server setting is needed. The limit applies to that one session only, not to the connection pool, and follows `INFRAMESH_HA_ACTIVE_VALIDITY`: a larger value tolerates longer pauses and takes over later. PostgreSQL 13 or older does not know the setting: the Console logs a warning and a frozen ACTIVE keeps its lock as before.
- **No failback.** When the old Console comes back it stays STANDBY until the current ACTIVE goes away.
- **Short overlap.** Since Console 0.4.0 the ACTIVE watches its lock connection between checks, so when PostgreSQL ends that session (for example `pg_terminate_backend` or a database restart) the old ACTIVE fences itself at once (measured locally: about 0.05–0.11 s, before the standby took over at 0.7–2.3 s - no overlap was seen). A lost network path is still noticed by the regular checks, as before (see the table above). `balance first` keeps traffic on one Console in that window. On fencing the old ACTIVE also cancels its in-flight DIRECT inference at once (`503 CONSOLE_NOT_ACTIVE` or a stream error event) instead of letting it run through the 30-second graceful period, so it stops sending work to Workers while the new ACTIVE starts. A runtime that ignores the closed connection may still finish generating.
- **What a resumed ACTIVE still does.** Requests that waited at the frozen Console get `503`. It accepts no new work, sends nothing to a Worker and renews no slot. A request that had just been accepted when the freeze began can still reserve a slot for a moment; the limit of the Worker applies to it, and it gives the slot back at once (measured: within 0.03 s). It only finishes what it had already sent before the pause: it returns the answers that have arrived and frees the slots of those requests.
- **Management changes of the old ACTIVE** (Console 0.4.0). A change of accounts, roles, API keys, teams, Nodes or other settings that was running when the ACTIVE froze or lost its lock is never committed after the new ACTIVE has taken over. It is rolled back and the client gets `503 CONSOLE_NOT_ACTIVE` or `500`; repeat it on the new ACTIVE. PostgreSQL ends a frozen change after `INFRAMESH_HA_ACTIVE_VALIDITY` (5 s), and the new ACTIVE ends a long-running one that keeps it from starting for longer than that, so no row stays locked. It ends only sessions that it recognizes as such a change: they hold the Console's own lock, use the same database user and carry `application_name = 'inframesh-console guarded write'` while the change runs. Any other session is left alone - the log then says `activation is blocked by a database session that is not a management write`, and the takeover waits for it. Checked by freezing the ACTIVE before, inside and at the end of such changes; the takeover still takes about 10 s. This covers the database only: a call that was already sent to a Worker is not taken back.
- **Request Logs of the old ACTIVE** (Console 0.4.0). Entries are written in the background. An ACTIVE that loses its lock drops the entries it has not written yet and says how many in its log; it does not write them after the takeover. One that is killed loses them without a count. A normal stop (`docker stop`) writes them first. See [Request Logs](configuration.md#request-logs).
- **Node health is not overwritten by the old ACTIVE** (Console 0.4.0). In that window the old ACTIVE may still serve requests, but it cannot write Node runtime state (online / health values) after the new ACTIVE takes over: a health update it had already started finishes before the new ACTIVE starts, and the takeover waits for it (usually milliseconds). Each statement of such an update, and each pause inside it, is limited to `INFRAMESH_HA_ACTIVE_VALIDITY` (default 5 s); the database ends one that goes over. This is a limit per statement and per pause, not a limit on the whole takeover. While the old update is still running, the new ACTIVE retries every `INFRAMESH_HA_CHECK_INTERVAL` (default 2 s) and waits at most half of `INFRAMESH_HA_CHECK_TIMEOUT` each time. The log line `guarded writes of the previous active console are still running` means the takeover is waiting.
- **Database user.** Inside one Console, the lock connection and the connection pool both use `SPRING_DB_USERNAME`. Keep it that way: do not give the pool a different user (for example with `SPRING_DATASOURCE_HIKARI_USERNAME`). Before a Node health write, the Console looks up **its own** lock session in `pg_stat_activity` with its pool connection, and PostgreSQL shows that session's details only to the same role, a member of that role, `pg_read_all_stats` or a superuser. If the session is not visible, the Console refuses its health writes: Node health stops updating, but nothing is written without the lock.
  Different Consoles may use different database users; each Console checks only its own session and the locks themselves do not depend on the user. One user for all Consoles (as the HA Compose does) is the simplest setup and is recommended, but it is not required. With different users the new ACTIVE cannot end a long-running management change of the old one, so the takeover waits until that change ends by itself.

## OUTBOUND Nodes

- Use **`inframesh-node` 0.1.13 or later**. It sends a WebSocket ping with every heartbeat and reconnects when nothing arrives for `inframesh.node.outbound.response-timeout` (default `30s`). Keep the default; `0` disables it.
- Older SDKs reconnect only when the TCP connection closes. A frozen or half-dead ACTIVE can leave them connected to it indefinitely, with no traffic.
- Optional: require a client certificate for OUTBOUND Nodes with `docker-compose.ha.outbound-mtls.yml` ([OUTBOUND mTLS Entry Point](outbound-mtls.md)); the Nodes then point at `OUTBOUND_MTLS_PORT`, and failover works the same way.
- The inference API is served from the active Console's inference listener by default (same public URL; HAProxy sends only the inference paths to port 8081, everything else to port 8080). To use port 8080 for inference, set `INFERENCE_LISTENER_ENABLED=false` and `HAPROXY_INFERENCE_BACKEND=consoles`. See [Configuration - Inference listener](configuration.md#inference-listener-optional-console-040).
- Point `INFRAMESH_CONSOLE_URL` at HAProxy, never at one Console. After a failover the Node reconnects with the same Node ID and credential; no re-registration.
- A pong only proves the TCP path and the Console process respond, not that this Console is ACTIVE; a STANDBY refuses the handshake and the SDK retries until it reaches the ACTIVE.

## Shared PostgreSQL and Redis

**Bundled** (`--profile bundled`): one `postgres:16` with `tcp_keepalives_idle=10`, `tcp_keepalives_interval=5`, `tcp_keepalives_count=3` (`PG_TCP_KEEPALIVES_*`), and one `redis:8.10.3` with an append-only file on the `redis-data` volume ([below](#bundled-redis-persistence)). They are single points of failure.

**Your own** PostgreSQL / Redis: set `SPRING_DB_HOST`, `SPRING_DB_PORT`, `REDIS_HOST`, `REDIS_PORT` (and `REDIS_PASSWORD`) in `.env.ha` and start without `--profile bundled`. Their own failover (replicas, Sentinel, managed services) is outside InfraMesh; for connecting to your own Redis Sentinel see [Redis Sentinel](#redis-sentinel-your-own). Set TCP keepalive on the PostgreSQL server too. Console 0.4.0 on PostgreSQL 14 or later already releases the lock of a silent Console by `idle_session_timeout`; with an older Console or PostgreSQL, keepalive is the only thing that does — without it a Console that disappears from the network keeps its lock until the operating system gives up (often hours), and no failover happens. Lower values detect faster but react to short network hiccups; detection time is roughly `idle + interval × count`.

### Bundled Redis persistence

The bundled Redis of this HA stack writes its state to an append-only file (`appendonly yes`, `appendfsync everysec`) on the `redis-data` volume, so the capacity slots of running requests survive a restart or a recreated Redis container - also when the ACTIVE Console is lost at the same moment. The single-Console stack and your own Redis are not changed.

**It does not prevent every loss.** Tested with four running calls on a Worker with `concurrency` 4:

| What happened to Redis | Slots kept | Calls that really ran at once: Console stays up | ... and the ACTIVE Console is killed too |
| --- | --- | --- | --- |
| Restart, `SIGKILL`, container recreated | 4 of 4 | 4 | 4 (without persistence: 8) |
| The last writes are lost (simulated: a host crash or power loss can lose about the last second) | 1 of 4 | 4 | **7** |
| The volume is lost | 0 of 4 | 4 | **8** |

While the ACTIVE Console stays up it counts its own running requests itself. Only when Redis loses data **and** the Console is replaced within the same few minutes can a Worker exceed its limit, until the old calls end. After such a double failure, drain Workers that must not exceed their limit for `WORKER_CAPACITY_INFLIGHT_TTL` (5 min), or let the Console refuse new requests by itself: [Redis restart guard](#redis-restart-guard-optional). Redis is still one container without a replica.

- **Cost** (local measurement, Docker on one machine): inference throughput and p95 / p99 did not change measurably with `everysec`, also while the file was rewritten; `always` cost about 25 % of the throughput and is not used. A slot writes about 300 bytes. Redis rewrites the file by itself (when it has doubled and is over 64 MB); 1,000,000 keys were back about 1 s after a kill.
- **Disk full**: Redis refuses writes until there is space again. Workers with a concurrency limit then answer `429` and rate-limited APIs `503`. It resumes by itself.
- **Damaged file**: a cut-off end is repaired at start. Damage in the middle stops Redis from starting (its log says `Bad file format`). Repair it, which drops everything after the damage, or delete the volume:

  ```bash
  docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled stop redis
  docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled run --rm --no-deps redis \
    sh -c 'cd /data/appendonlydir && redis-check-aof --fix appendonly.aof.manifest'
  docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled up -d redis
  ```

- **Backup**: not needed. Everything in it expires by itself; an old copy brings back outdated rate limit counters and affinity, not running requests. `down -v` deletes this volume together with the database.
- **Upgrading an existing HA installation**: do not simply run `up -d` while requests are running - the old Redis has nothing on disk and is recreated once. Follow [First upgrade to the persistent Redis](#first-upgrade-to-the-persistent-redis).

### Redis restart guard (optional)

`WORKER_CAPACITY_REDIS_RESTART_GUARD=true` (default `false`, high availability only) makes the Console refuse new requests to Workers with a concurrency limit while slots of older requests may be missing in Redis:

- It blocks when Redis started **less than `WORKER_CAPACITY_INFLIGHT_TTL` (5 min) ago** and this Console became active after that start, or less than the same time before it. A Redis restart later than that does not block: the ACTIVE knows its own requests.
- Blocked requests get `429 WORKER_CAPACITY_EXCEEDED` (no new error code). The end is always **Redis start + 5 min**. Another failover in between does not extend it; another Redis restart does.
- A single Console (`docker-compose.yml`) never blocks, whatever the setting says. While the guard is off the Console sends Redis no extra command.
- Everything else goes on: running requests, the release of their slots, health, management, Workers without a limit.
- Log: `Redis restart guard: ... remainingSeconds=...` when it starts to refuse and about every 30 seconds after that, `Redis restart guard ended` with the first accepted request. Metric: `inframesh_capacity_reservations_total{result="restart_guard"}`.

**Before you turn it on:** a Redis start is not proof that anything was lost. The guard therefore also blocks for 5 minutes after a **new installation**, after an upgrade that restarts Redis and both Consoles, and after a restart in which the append-only file **brought everything back**. Turn it on only if exceeding a Worker's limit is worse for you than up to 5 minutes of `429`.

**What it does not cover:** data lost without a Redis restart (`FLUSHALL`, a Sentinel promotion, an old backup restored into a server that then runs longer than 5 minutes), requests that run longer than 5 minutes after the loss, and a runtime that goes on after its handler has ended. Each Console, also the STANDBY, looks at Redis every 5 seconds, takes the age of a newly started Redis once and then counts the remaining time with its own monotonic clock, so stepping the clock of the Redis server afterwards changes nothing. A clock that was stepped before any Console saw the new Redis cannot be noticed. Independent of the guard, slots expire by the clock of the Redis server: a large step forward makes slots of running requests expire early. Slew that clock (NTP), do not step it.

### First upgrade to the persistent Redis

Only for an HA stack that was started with a compose file without `redis-data`. The old Redis container has nothing on disk, so it cannot be recreated without a moment of empty state; the steps make sure nothing depends on that state.

1. **Stop new requests** at your clients or load balancer (or switch the Workers to drain mode in the Console).
2. **Wait until running requests have ended**: `docker compose -f docker-compose.ha.yml --env-file .env.ha exec redis sh -c 'redis-cli --scan --pattern "inframesh:inflight:*"'` prints nothing any more. Slots left by a crash disappear 5 minutes after their last refresh; do not delete them.
3. **Stop both Consoles**: `docker compose -f docker-compose.ha.yml --env-file .env.ha stop console-a console-b`. Back up the database.
4. **Get the new files** and start Redis alone: `docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled up -d redis`.
5. **Check it**: `... exec redis redis-cli config get appendonly` answers `yes`, and `... exec redis ls /data/appendonlydir` lists files.
6. **Start `console-a`**, wait for readiness `200`, then `console-b` ([runbook](#operations-runbook)). OUTBOUND Nodes reconnect by themselves (up to 30 s).
7. **Allow new requests** again.

If you cannot wait for step 2 (for example very long requests), you can carry the state over. In the **old** container, before step 3, turn the file on while Redis runs, and copy it into the new volume after the Consoles are stopped:

```bash
C="docker compose -f docker-compose.ha.yml --env-file .env.ha --profile bundled"
$C exec redis redis-cli config set appendonly yes          # writes the current state to /data/appendonlydir
$C exec redis redis-cli info persistence | grep aof_rewrite_in_progress    # wait for :0
$C stop console-a console-b
docker cp "$($C ps -q redis)":/data/appendonlydir ./appendonlydir      # contains tokens - see security.md; delete it afterwards
# now replace the compose file, then:
$C create redis
docker cp ./appendonlydir "$($C ps -aq redis)":/data/
$C up -d redis
rm -rf ./appendonlydir
```

**Going back** to the old file: stop both Consoles the same way first. The old Redis starts empty. **Do not delete the `redis-data` volume** and never use `down -v` (it also deletes the database). The volume is read again when you return to the new file; anything in it that has expired is dropped.

Effects of a store outage:

- **PostgreSQL unavailable**: the ACTIVE loses its lock, fences and restarts; no Console is ACTIVE until PostgreSQL is back. A PostgreSQL failover therefore causes a Console failover.
- **Redis unavailable or slow**: login and rate-limited APIs answer `503 RATE_LIMIT_UNAVAILABLE` (HA mode fails closed instead of skipping limits). Inference to a Worker with a concurrency limit answers `429 WORKER_CAPACITY_EXCEEDED` - each Capacity command waits at most 1 s and each Session Affinity command at most 200 ms (per command, not per request), and a Worker is never called without a confirmed reservation. The Console stays ACTIVE. While Redis is down an OUTBOUND Node that has to reconnect is refused as well (`503`); after Redis is back the Console accepts it within about a second, but the Node waits out its own reconnect delay first - up to 30 s after a longer outage (`inframesh.node.outbound.reconnect.max-delay` on the Node). Measured with the ACTIVE killed during the outage: next OUTBOUND request accepted about 2 s after a 5 s or 15 s outage, 17 s after a 30 s outage.

### Redis Sentinel (your own)

Supported Redis setups: a single Redis (bundled or your own), or your own Redis Sentinel deployment. Redis Cluster is not supported. InfraMesh does not install, configure or monitor Sentinel; the Console only connects to it. Verified with Redis 7.4 (one master, one replica, three Sentinels, password authentication for the data nodes and the Sentinels, database 0) and a single Console in HA mode: capacity, lease renewal, Session Affinity (including the admin screen), rate limiting, health, and one master failover (see below). Not verified: TLS, ACL user names, Sentinel host names, NAT, and two Consoles connected at the same time.

The HA compose file passes only the variables it lists - adding Sentinel variables to `.env.ha` alone has **no effect**. Put them into an override file next to it, which hands the same values to both Consoles (values in `.env.ha`, never in the override file):

```yaml
# docker-compose.ha.sentinel.yml
services:
  console-a: &sentinel
    environment:
      SPRING_DATA_REDIS_SENTINEL_MASTER: ${REDIS_SENTINEL_MASTER}        # Sentinel master name, e.g. mymaster
      SPRING_DATA_REDIS_SENTINEL_NODES: ${REDIS_SENTINEL_NODES}          # host1:26379,host2:26379,host3:26379
      SPRING_DATA_REDIS_SENTINEL_PASSWORD: ${REDIS_SENTINEL_PASSWORD:-}  # the Sentinels' own password (their requirepass)
      SPRING_DATA_REDIS_LETTUCE_READ_FROM: upstream                       # required - see below
  console-b: *sentinel
```

```bash
docker compose -f docker-compose.ha.yml -f docker-compose.ha.sentinel.yml --env-file .env.ha up -d   # without --profile bundled
```

- **Master name / nodes**: when `SPRING_DATA_REDIS_SENTINEL_MASTER` and `_NODES` are set, the Console connects through Sentinel and ignores `REDIS_HOST` / `REDIS_PORT`. List at least three Sentinels.
- **Authentication is separate**: `REDIS_PASSWORD` is the password of the Redis master / replicas; `SPRING_DATA_REDIS_SENTINEL_PASSWORD` is the password of the Sentinels. ACL user names (`SPRING_DATA_REDIS_USERNAME`, `SPRING_DATA_REDIS_SENTINEL_USERNAME`) exist but were not verified.
- **`SPRING_DATA_REDIS_LETTUCE_READ_FROM=upstream` is required.** It keeps every read and write on the master and makes the Console follow Sentinel's failover announcements. Without it, a Console stays connected to a master that stopped responding (frozen process, lost network) until that connection breaks, and after the old master comes back it keeps writing there until Sentinel demotes it - those writes are lost. Set it only together with Sentinel, never for a single Redis. It does not rule out every split-brain: it was verified for a master that stops responding and later returns, not for a network split in which a Console still reaches the old master but no Sentinel.
- **Addresses**: Sentinel hands out the master's address as the Sentinels see it. The Consoles must reach exactly that address - with Docker / NAT in between, configure `replica-announce-ip` / `sentinel announce-ip` on the Redis side.
- **TLS** (`SPRING_DATA_REDIS_SSL_ENABLED`, `SPRING_DATA_REDIS_SSL_BUNDLE`) is available but not verified with Sentinel.
- **Console HA**: both Consoles must use the same Sentinel settings. A Redis failover does not cause a Console failover (the HA lock is in PostgreSQL).

During a master failover (measured once on one host - an environment result, not an SLA; Sentinel `down-after-milliseconds 3000`):

| | Observed |
|---|---|
| Master stops responding → Sentinel promotes the replica | about 5 s |
| Inference to a Worker with a concurrency limit | `429` until the Console reaches the new master (about 4 s after the promotion); the Worker is not called |
| Session Affinity | skipped meanwhile (requests are routed normally), then used again |
| Login / rate-limited APIs | `503 RATE_LIMIT_UNAVAILABLE`; shared counters are used again about 1 s after recovery |
| `/api/health/ready` | stays `200`; `/api/admin/health` reports Redis `DOWN` |
| Old master returns | Sentinel demotes it; it answers `READONLY` to writes. The Console did not use it in this test |

**Consistency limits.** Sentinel replicates asynchronously, so writes the old master acknowledged shortly before it failed can be missing on the new master:

- a lost **capacity reservation** lets that request keep running while its slot looks free - a Worker can briefly run more requests than its concurrency limit (at most the number of lost reservations, until those requests finish);
- a lost **release** keeps a finished request's slot taken until its lease expires (`WORKER_CAPACITY_INFLIGHT_TTL`, 5 min) - do not delete keys to speed this up;
- lost **rate-limit counters** briefly relax the limits; lost **Session Affinity** entries only cause a new Worker selection.

Replica acknowledgement settings on the Redis servers narrow the window in which an isolated old master accepts writes; they do not make reservations strongly consistent. A candidate, not a default:

```
min-replicas-to-write 1
min-replicas-max-lag 10
```

With these, a master that has had no replica for more than about 10 s refuses writes - the Console then answers `429` for Workers with a concurrency limit (it never runs them unreserved) and `503` for rate-limited APIs. Use them only with **at least two replicas**: with a single replica, the promoted master has no replica left until the old one rejoins, and refuses all writes.

## Known Constraints

- **Worker capacity after failover.** When the previous ACTIVE is stopped normally or fences itself, it cancels its running requests first and frees the slots of those that end (OUTBOUND: confirmed by the Worker within 1 s in total). When it is killed or its host is lost, recovery depends on the Worker. A slot that is not freed earlier stays in Redis until `WORKER_CAPACITY_INFLIGHT_TTL` (5 min) after it was last renewed - a Worker that confirms that declared work still runs keeps renewing it, see below - and a Worker running at its configured concurrency answers `429` until then:

  | What happened (Console 0.4.0) | OUTBOUND Worker on SDK 0.1.15 (not yet released) | OUTBOUND Worker on SDK 0.1.14 or earlier | DIRECT Worker on SDK 0.1.15 that declares `DIRECT_WORKER_CALL_STATUS` | Other DIRECT Workers, Ollama and vLLM connected directly |
  | --- | --- | --- | --- | --- |
  | Graceful stop of the ACTIVE | about 2-6 s (Node reconnect) | same, for requests confirmed within 1 s | running requests finish first | running requests finish first |
  | ACTIVE lost its lock (fencing) | about 2-5 s | same, for requests confirmed within 1 s | about 2 s | about 2 s |
  | ACTIVE killed, or its host lost and the lock released | about 1-3 s after the failure: the Worker reports the ended requests after it reconnects | up to the TTL | about 1-2 s after the failure: the new ACTIVE asks the Worker about each call | up to the TTL |
  | Worker killed or restarted | up to the TTL, or the 5 min termination grace period if the ACTIVE is still running | same | killed: up to the TTL. Stopped normally: running requests finish first | freed when the Console sees the connection close; if the ACTIVE is lost too, up to the TTL |
  | Redis unavailable while slots are being freed | retried every 5 s after a report; otherwise the TTL | up to the TTL | asked again every 1-2 s; otherwise the TTL | up to the TTL |

  The times are local measurements of two Consoles on one machine and add to the time the standby needs to take over. A slot is freed only when the Worker says that the request's handler has ended: a handler that ignores its cancel keeps the slot until it really ends, and nothing here proves that an external AI runtime stopped generating. For DIRECT calls the Console stores one random token per running call next to its slot in Redis (same lifetime). It only lets a caller who also has the Node API key ask whether that one call has ended; keep Redis on a private network with a password as before.

  "Killed or restarted" Workers are not treated as ended on purpose: the external AI runtime behind a killed Worker can keep computing, and behind a shared address another Worker process answers "unknown" for a call that is still running. A cancelled WebFlux stream counts as ended only when the Worker's code says so (`WorkerCalls.endsOnCancel`), otherwise its slot returns with the TTL. After you rotate a Node API key while a failover is in progress, the slots of that Worker return with the TTL as well. When many Workers are unreachable, the reachable ones are still handled first (measured: 2,000 Workers, half unreachable - 95 % of the reachable slots free after about 10 s).

  The same `WorkerCalls` declaration works while the Console is running (SDK 0.1.15), for OUTBOUND Workers and for DIRECT Workers with `DIRECT_WORKER_CALL_STATUS`: when a client leaves or a deadline passes, the slot of a call whose handler goes on is kept until that handler has ended. The Console asks the Worker and renews the slot only when the Worker confirms that the call runs, so the slot can be taken for longer than 5 min - there is no upper limit and no forced release. A new ACTIVE goes on asking for the slots that the old one left. Without it the slot is free at once, and more calls than `concurrency` can run. A Worker that is killed or hangs answers nothing, so such slots return at most about 5 min after the last confirmation - for OUTBOUND streams on SDK 0.1.15 also without the declaration, because the Console cannot know that there was none.

  The Redis files contain the per-call tokens of running calls - see [Security](security.md#redis-files).

  Times are local measurements with a Worker at concurrency 1, not guarantees. A request that ignores cancellation keeps its slot until its handler really ends. "Ended" means the Worker's handler returned: an external runtime that ignores the closed connection may still be generating. Do **not** delete Redis keys to speed this up — the reservations may still belong to requests in progress.
- **Redis is a single point of failure unless you run your own Sentinel** ([Redis Sentinel](#redis-sentinel-your-own)). The bundled Redis has no replica. Its slots survive a restart, but not every loss - see [Bundled Redis persistence](#bundled-redis-persistence).
- **Many OUTBOUND Nodes behind one address reconnect in steps after failover.** The Console counts OUTBOUND handshakes that are still being authenticated against the `ws-handshake-fail-ip` limit (60 per 5 minutes per source IP). When more than 60 Nodes behind one NAT or proxy address reconnect at the same moment, some get `429`. While other handshakes from that address are still being checked on this Console, the `429` carries `Retry-After: 1` (Console 0.4.0), so a Node on SDK 0.1.15 (not yet released; 0.1.14 is the published version and retries on its normal backoff) tries again a second later; the limit itself is unchanged. In a local test with 1,000 Nodes on one address (single Console restart, not a full failover test), all were back about 25 s after the restart with Redis or in-memory rate limits. When the limit is filled by real failed attempts, or by attempts this Console cannot see (another Console, or the previous ACTIVE in the shared Redis counter), `Retry-After` is the rest of the window (up to 5 minutes). If many Nodes share one address on a trusted network and a larger failure budget is acceptable, raise `inframesh.rate-limit.buckets.ws-handshake-fail-ip.limit` (this also raises the number of failed attempts allowed from that address).
- Only one Console serves at a time — HA adds availability, not capacity.
- **HAProxy is a single point of failure.** If it stops, nothing reaches either Console (`restart: unless-stopped` restarts a crashed HAProxy). For load balancer redundancy run two load balancers with a floating address (for example keepalived / VRRP) or a managed load balancer that meets the [contract](#load-balancer-contract); this is outside this stack.
- **One Docker host is not host redundancy.** `docker-compose.ha.yml` runs everything on one host, so it protects against a Console process failure, not against losing the host, its disk or its network. Protection against host failure needs the Consoles (and PostgreSQL / Redis) on separate hosts, with your own orchestration.

## Operations Runbook

| Situation | Action |
| --- | --- |
| Planned switchover (maintenance of the ACTIVE's host) | `docker compose -f docker-compose.ha.yml --env-file .env.ha stop console-a` (graceful, finishes in-flight DIRECT requests; requests waiting for an OUTBOUND Node fail). Start it again later; it rejoins as STANDBY. |
| A Console reports readiness 503, liveness 200 | Normal for the STANDBY. Check that exactly one Console answers 200. |
| Neither Console answers readiness 200 | Check PostgreSQL reachability and the Console logs (`HA`, `advisory lock`). |
| A Console keeps exiting and restarting | It is losing its lock connection: check the network and PostgreSQL between that Console and the database. |
| The old ACTIVE is unreachable but may still be running | Wait for PostgreSQL to release its lock: about 10 s with Console 0.4.0 on PostgreSQL 14 or later, otherwise TCP keepalive (about 25 s). Terminate its lock session only when you know it can no longer serve (host powered off, container killed). |
| The ACTIVE is frozen (readiness times out, liveness times out, the container still runs) | The STANDBY takes over after about 10 s by itself (Console 0.4.0). A Console that is resumed later fences itself and exits; its restart policy brings it back as STANDBY. If nothing takes over, check the log for `HA lock session has no idle timeout`, and end the frozen container: `docker compose -f docker-compose.ha.yml --env-file .env.ha kill console-a`, then start it again. |
| Nodes stay disconnected after a failover | Check their SDK version (0.1.13+), `response-timeout`, and that they point at HAProxy. |

**Changes that require stopping both Consoles** — the two must never run different versions, schemas or secrets:

- Upgrading the Console image (every version change may include database migrations)
- Rotating or changing `JWT_SECRET_KEY`, `ENCRYPTION_KEY` or other secrets
- Changing database credentials or `INFRAMESH_HA_*` timing

```bash
docker compose -f docker-compose.ha.yml --env-file .env.ha stop console-a console-b
# back up the database, then edit .env.ha (for example INFRA_CONSOLE_VERSION)
docker compose -f docker-compose.ha.yml --env-file .env.ha up -d console-a
# wait until console-a answers readiness 200 (migrations run here), then
docker compose -f docker-compose.ha.yml --env-file .env.ha up -d console-b
```

The Console is unavailable between the stop and the first ready. Rolling upgrades (one Console at a time) are not supported.
