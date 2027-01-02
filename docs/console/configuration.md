# Configuration

This page covers the Docker deployment, the current official deployment. (The v0.3.0 standalone packages are described in [Standalone — Configuration](standalone.md#configuration); native distributions are suspended.)

All Console configuration lives in `console/.env`, next to `console/docker-compose.yml`. Start from the template:

```bash
cd console
cp .env.example .env
```

Do not wrap values in quotes. `.env` is ignored by Git; never commit or share it.

## Deployment

| Variable | Default | Description |
| --- | --- | --- |
| `INFRA_CONSOLE_VERSION` | `0.4.0` | Tag of `ghcr.io/inframeshlabs/infra-console`. Pin a version; `latest` is optional (see [upgrade.md](upgrade.md)). This stack needs 0.4.0 or later: with 0.3.0 the inference API answers `503`. |
| `INFRA_CONSOLE_PORT` | `8080` | Host port of the stack (UI, REST API, inference, OUTBOUND WebSocket). HAProxy listens on it; the Console itself publishes no port. An address can be put in front, for example `127.0.0.1:8080`. |

## Required

| Variable | Description |
| --- | --- |
| `POSTGRES_USER` | PostgreSQL user. Used to create the database and passed to the Console as `SPRING_DB_USERNAME`. |
| `POSTGRES_PASSWORD` | PostgreSQL password. Passed to the Console as `SPRING_DB_PASSWORD`. |
| `JWT_SECRET_KEY` | JWT signing key, a Base64 string — `openssl rand -base64 48` |
| `ENCRYPTION_KEY` | Encryption key for stored Node API Keys, Base64 of exactly 32 bytes — `openssl rand -base64 32`. Member API Keys are stored as hashes and do not use it. |
| `INFRA_ADMIN_PASSWORD` | Password of the bootstrap admin account. Used only when the account is created: at least 8 characters with 3 of upper case, lower case, digits and symbols, or the Console does not start (an existing account is not checked) |

Important:

- **The database name is fixed to `infra_mesh`.** The Console has no setting for it.
- **`POSTGRES_USER` / `POSTGRES_PASSWORD` only take effect when the `postgres-data` volume is first created.** Changing them later does not change the existing database credentials, and the Console will fail to connect.
- **Never just edit `ENCRYPTION_KEY` once set.** Node API Keys encrypted with the previous key can no longer be decrypted. To change it, run the offline rotation first ([Rotating ENCRYPTION_KEY](installation.md#rotating-encryption_key), Console releases after 0.3.0).
- Changing `JWT_SECRET_KEY` invalidates every issued token; all users must sign in again.
- **The bootstrap admin** is created on first start only if no account named `INFRA_ADMIN_USERNAME` exists. Changing `INFRA_ADMIN_PASSWORD` afterwards does not change that account's password.

## Optional

| Variable | Default | Description |
| --- | --- | --- |
| `INFRA_ADMIN_USERNAME` | `admin` | Bootstrap admin username |
| `INFRA_ADMIN_NICKNAME` | `admin` | Bootstrap admin nickname |
| `INFRA_ADMIN_EMAIL` | `admin@infra-console.local` | Bootstrap admin email |
| `INFRAMESH_SESSION_AFFINITY_ENABLED` | `false` | Enables Session Affinity on the Console. Requires Redis when enabled — start the stack with `--profile affinity`. Teams can then turn it on or off individually. |
| `INFRAMESH_SESSION_AFFINITY_TTL` | `30m` | Session Affinity TTL |
| `WORKER_CAPACITY_MODE` | `MEMORY` | Where Worker in-flight capacity is kept, independent of Session Affinity. `MEMORY`: Console memory, no Redis, single Console only. `REDIS`: shared across Consoles — start the stack with `--profile redis`. |
| `SPRING_DB_SOCKET_TIMEOUT` | `300` | Seconds the Console waits for a response on an already open database connection (PgJDBC `socketTimeout`). A safety limit so that a stopped database or a silently broken network does not hold request threads and connections forever. With Console 0.4.0 the short queries that decide whether a request is accepted (API key, session, sign-in and session refresh, Worker candidates) end after 10 seconds without a response even when this value is higher. It is **not** a request deadline or a limit on SQL execution time, and it does not guarantee a fast error: a request can still wait for a pool connection (up to 30 s; with Console 0.4.0 see [Database outages](#database-outages)) and run several queries. It applies to every database access, including sign-in, routing, request logs, schedulers and Flyway migrations, so a normal statement that sends no response for this long (a long lock wait, a large migration) also fails - raise the value before such work. `0` disables the limit (a hung database can then block threads indefinitely). Must be an integer from `0` to `2147483`; any other value (negative, empty, `30s`) makes the Console fail to start. Changes require a restart. If you set `socketTimeout` directly in the JDBC URL (`spring.datasource.url`), the URL value wins (the Console logs a warning) and must follow the same rule: a negative value (which the driver would silently treat as no limit), a non-integer or a value above `2147483` makes the Console fail to start, and `0` means no limit. High availability does not allow `socketTimeout` or `connectTimeout` in the URL. |
| `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE` | `10` | Maximum database connections of one Console (HikariCP pool). A request uses a connection briefly several times, so this caps how many requests one Console processes at once. A larger pool also means more database connections and load: keep the sum over all Consoles (both Consoles in high availability, plus one lock connection each) and other clients below PostgreSQL `max_connections` (default 100). Reference measurement on a local development machine with an instant stub Worker (not a production guarantee): at 64 concurrent requests, a pool of 10 handled about 1,800 requests per second (p99 81 ms) and a pool of 30 about 3,577 (p99 35 ms). With real AI runtimes the Worker time dominates. Console 0.4.0, 128 concurrent requests, 20 ms stub Worker, same machine, pool 10 / 20 / 40: team of 100 Workers 1,727 / 2,532 / 2,958 requests per second, 1,000 Workers 1,286 / 1,845 / 2,240, 2,000 Workers 1,178 / 1,688 / 2,018 (PostgreSQL used 2.8 / 4.0 / 5.1 CPU cores there). Suggested start: keep 10 up to 32 concurrent requests; try 20 when `hikaricp_connections_pending` stays above 0; go to 40 only when PostgreSQL has at least 6 free CPU cores. Restart to apply |
| `REDIS_PASSWORD` | (none) | Only used when Redis is used. When set, Redis requires this password and the Console uses it. Empty means no authentication. |
| `INFRAMESH_TRUSTED_PROXIES` | (none) | **Your own** reverse proxy in front of this stack, as HAProxy sees it: comma-separated CIDR (`/32` for one address). The HAProxy of the stack is always trusted and is not listed here (HA stack: list it, see `.env.ha.example`). Needed behind a proxy for the real client IP - without it all clients count as one address, also for rate limits, and the Console logs `sent X-Forwarded-For but is not a trusted proxy` with the address to add. List only the proxy itself. An invalid value stops the Console from starting. See [HTTPS and Reverse Proxy](installation.md#https-and-reverse-proxy). |
| `ALLOWED_ORIGIN_PATTERNS` | `http://localhost:<INFRA_CONSOLE_PORT>` | Only needed when a frontend on a different origin calls the API. Comma-separated list of origins or origin patterns. `localhost` and `127.0.0.1` are different origins; list each one you need. |
| `JWT_EXPIRATION` | `3600000` | Access token lifetime (ms) |
| `JWT_REFRESH_TOKEN_EXPRATION` | `1209600000` | Refresh token lifetime (ms). The spelling matches the Console setting. |
| `JWT_REFRESH_TOKEN_ABSOLUTE_EXPIRATION` | `2592000000` | Absolute session lifetime from sign-in (ms, 30 days). Refreshing does not extend it; after it the user signs in again. Must be greater than zero. |
| `NODE_OUTBOUND_REQUEST_TIMEOUT` | `60s` | How long to wait for an OUTBOUND Worker response |
| `NODE_OUTBOUND_HEARTBEAT_TIMEOUT` | `30s` | OUTBOUND Node heartbeat timeout |
| `NODE_OUTBOUND_HEALTH_TIMEOUT` | `90s` | A connected OUTBOUND Node is marked offline when no HEALTH arrives for this long. The connection stays |
| `NODE_OUTBOUND_STREAM_IDLE_TIMEOUT` | `60s` | Maximum silence before the first and between OUTBOUND streaming chunks |
| `NODE_DIRECT_STREAM_IDLE_TIMEOUT` | value of `NODE_OUTBOUND_STREAM_IDLE_TIMEOUT` (60s) | Maximum silence between elements of a DIRECT Worker stream. Ollama / vLLM: counted from the first real reply (before it, `INFERENCE_DEADLINE` applies); CUSTOM: also before the first element. When exceeded the request fails with `WORKER_REQUEST_TIMEOUT`, the Worker connection is closed and the capacity slot is released. The total length of a stream is not limited. Zero or negative values stop the Console from starting |
| `NODE_OUTBOUND_MAX_TEXT_MESSAGE_SIZE` | `16MB` (16 MiB) | Largest single message (whole UTF-8 message, e.g. a long Worker answer) an OUTBOUND Node may send. A larger message closes that connection with WebSocket 1009; requests in progress on it fail with `WORKER_CONNECTION_FAILED` and their capacity is returned as for any lost OUTBOUND connection (after the Worker ends or the termination grace period). Messages are not preallocated, but each large message being received uses heap roughly a few times its size, so memory grows with how many arrive at once. The highest accepted value is a technical limit, not a safe operating value. No unlimited value |
| `NODE_OUTBOUND_STREAM_BUFFER_MAX_ELEMENTS` | `256` | OUTBOUND stream elements the Console may hold for one stream because the client has not read them yet (the Worker produces faster than the client reads). Beyond it only that stream ends with `503 CONSOLE_STREAM_BUFFER_OVERFLOW` and the Worker gets CANCEL; elements already held are delivered first. If the HTTP response has already started (the usual case), the status cannot change: the Native stream ends with an `ERROR` element and the OpenAI-compatible stream with an error event carrying that code. No automatic retry. At least 1 |
| `NODE_OUTBOUND_STREAM_BUFFER_MAX_SIZE` | `32MB` (32 MiB) | Same limit by size for one stream: the UTF-8 size of the received stream messages not read yet (the same unit as `NODE_OUTBOUND_MAX_TEXT_MESSAGE_SIZE`). Must be at least `NODE_OUTBOUND_MAX_TEXT_MESSAGE_SIZE`, otherwise the Console does not start |
| `NODE_OUTBOUND_STREAM_BUFFER_TOTAL_MAX_SIZE` | `128MB` (128 MiB) | Same size limit for all OUTBOUND streams of this Console instance together; the stream whose element crosses it ends with the same error. In HA each Console instance has its own total (not shared). Must be at least `NODE_OUTBOUND_STREAM_BUFFER_MAX_SIZE`. None of the three is an exact heap limit (parsed JSON, strings and response write buffers take more): keep the total well below the Console heap. The official image starts Java without heap options, so the JVM default applies (maximum heap = 1/4 of the container memory limit, or of host memory without a limit) - with the default 128MB total, give the container well over 512 MiB, or lower the limits |
| `NODE_OUTBOUND_STREAM_BUFFER_TEAM_SHARE` | `1.0` | Share of the total above that one team may hold (0 < share <= 1). The default `1.0` means no team limit (no protection against one team using it all - previous behaviour); `0.5` is the suggested value when several teams share the Console. Never below `NODE_OUTBOUND_STREAM_BUFFER_MAX_SIZE`, so the effective team limit can be higher than the share (for example 64MB x 0.25 = 16MB is raised to a 32MB stream limit). Beyond it only that team's stream ends with the same `CONSOLE_STREAM_BUFFER_OVERFLOW` (the message names the team limit) and the Worker gets one CANCEL. A limit, not a reservation or a fair share. Console 0.4.0+. |
| `NODE_OUTBOUND_SEND_BUFFER_MAX_MESSAGES` | `1024` | Messages the Console holds for one OUTBOUND Node, queued or being written (the opposite direction of the stream buffer above). 1 to 65536. A message beyond the limit is not queued and fails at once; a request fails as not sent (`502 WORKER_CONNECTION_FAILED`). |
| `NODE_OUTBOUND_SEND_BUFFER_MAX_SIZE` | `32MB` | Same limit by size (UTF-8 bytes) for one connection. 1MB to 1GB; keep it above your largest request (inference body limit 10MB by default, plus JSON). One connection never uses more than half of the instance total below, so a single slow Node cannot block sending to the others; see the table below for the values that apply. A single message larger than that is refused even when nothing is queued (`... is larger than the connection send limit`), and the Console logs a warning at startup if the limit is below `INFERENCE_MAX_REQUEST_BODY_SIZE`. The startup line `OUTBOUND send limits` shows the values in use. |
| `NODE_OUTBOUND_SEND_BUFFER_TOTAL_MAX_MESSAGES` | `16384` | Same count limit for all OUTBOUND connections of this Console instance. At least the per-connection count, at most 1048576. |
| `NODE_OUTBOUND_SEND_BUFFER_TOTAL_MAX_SIZE` | empty = an eighth of the maximum heap, 32MB to 128MB | Same size limit for the whole instance. When set: at least the per-connection size and at most an eighth of the maximum heap, but never less than 32MB (the automatic value is always accepted when set explicitly). In memory a message can take up to twice its counted bytes (English text with a few non-Latin characters), and up to about 3.4 times with the G1 collector for such messages of 300KiB or more (measured). Cancellations may use a small fixed extra allowance; beyond it the Console closes that connection rather than losing the cancellation. |
| `NODE_OUTBOUND_REQUIRE_TRUSTED_PROXY` | `false` (`true` with the OUTBOUND mTLS overrides) | Accept OUTBOUND Node connections only when the actual TCP peer is in `INFRAMESH_TRUSTED_PROXIES`; any other connection gets `403` before its credential is checked. Forwarded headers cannot pass it. Needs `INFRAMESH_TRUSTED_PROXIES`, otherwise the Console does not start. It does not check client certificates - see [OUTBOUND mTLS Entry Point](outbound-mtls.md). |
| `NODE_OUTBOUND_HEALTH_THREADS` | `2` | Threads that apply OUTBOUND HEALTH reports (off the connection's receive path). Each uses one database connection while it applies a report, so keep it well below `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE` - the difference is what is left for requests. At least 1, or the Console does not start. |
| `NODE_OUTBOUND_HEALTH_QUEUE_CAPACITY` | `1024` | HEALTH reports waiting to be applied. Only the latest report of each Node waits (an older one is replaced), so this fills only when more Nodes than this wait at once; a report that does not fit is dropped (the Node sends the next one on its interval, counted as `inframesh.outbound.health.dropped{reason=rejected}` with a WARN). At least 1. |
| `NODE_DIRECT_MAX_RESPONSE_SIZE` | `16MB` (16 MiB) | Largest reply the Console accepts from a DIRECT Worker (CUSTOM, Ollama, vLLM): the whole body of a non-streaming reply, or one element of a streamed reply (one SSE event, NDJSON line or JSON array element) - the total length of a stream is not limited. A larger reply fails that request with `WORKER_RESPONSE_ERROR`; the connection and other requests are not affected. Not preallocated; memory grows with the number of large replies received at the same time. No unlimited value (1B to 2 GiB). Unlike `NODE_OUTBOUND_MAX_TEXT_MESSAGE_SIZE`, which limits a whole OUTBOUND WebSocket message. Before 0.4.0 this limit was a fixed 256 KiB. |
| `NODE_DIRECT_MAX_CONNECTIONS` | empty (shared pool: 500 per Worker address) | Most inference connections the Console opens to one DIRECT Worker address (1-65535). Empty keeps the earlier behaviour: the shared Reactor Netty pool (500 connections, 1,000 waiting, 45s wait; the JVM property `reactor.netty.pool.maxConnections` still applies). When set, DIRECT inference uses its own pool with this many connections, twice as many waiting and a 45s wait. Requests beyond that fail with `502 WORKER_CONNECTION_FAILED` and are not sent to another Worker. Set it above the Worker's `concurrency`. The limit and the queue apply per Worker address, so in total the Console can hold up to addresses x value connections (one file descriptor each, plus socket memory) and twice as many waiting requests; the maximum 65535 is a range limit, not a recommended value. Health checks, DIRECT Routers and OUTBOUND Nodes are not affected. Out of range fails startup. |
| `NODE_DIRECT_SSL_BUNDLE` | empty (JVM default TLS) | Name of the Spring Boot SSL bundle for `https://` calls to DIRECT Nodes - inference (including the `NODE_DIRECT_MAX_CONNECTIONS` pool), health checks, Router calls, connection tests and Ollama metadata. See [DIRECT Node TLS](#direct-node-tls). |
| `NODE_REGISTRATION_TOKEN_TTL` | `10m` | Node Registration Token lifetime |
| `WORKER_CAPACITY_INFLIGHT_TTL` | `5m` | Worker In-Flight reservation lease: how long a slot survives without being refreshed, and the longest a slot is held after a crash when nothing confirms that the request ended or still runs. It is **not** the longest a slot can be taken: a Worker that declares its work (SDK 0.1.15, DIRECT with `DIRECT_WORKER_CALL_STATUS` or OUTBOUND) and answers that a request is still running keeps that slot for as long as it says so (Console 0.4.0) - there is no forced release; the Console logs a warning every time this value passes again. With `REDIS` the Redis server clock decides (Console clocks do not matter, Console 0.4.0); do not step that clock forward by more than this value, or running requests lose their slot |
| `WORKER_CAPACITY_OUTBOUND_TERMINATION_GRACE_PERIOD` | `300s` | How long a request to an OUTBOUND Worker keeps its capacity slot after the client side has ended while the Console waits for the Worker to report that it finished. A Worker on SDK 0.1.15 is also asked whether the request still runs; for declared work every such confirmation starts the time again (Console 0.4.0), and without one the slot ends with `WORKER_CAPACITY_INFLIGHT_TTL` at the latest. If nothing is reported within this time, the slot is released with a warning; the Worker may still be running. Must be greater than zero. |
| `WORKER_CAPACITY_REDIS_RESTART_GUARD` | `false` | High availability only (`INFRAMESH_HA_MODE=active-passive`, `docker-compose.ha.yml`); a single Console ignores it and logs one warning. `true`: when Redis started around or after the moment this Console became active, new requests to Workers with a concurrency limit get `429 WORKER_CAPACITY_EXCEEDED` until `WORKER_CAPACITY_INFLIGHT_TTL` (5 min) after the **Redis start**. A Redis start is not proof of a loss, so this **also blocks a new installation and a restart after which the append-only file brought everything back**. Management, health checks, running requests and Workers without a limit are not affected. See [Redis restart guard](high-availability.md#redis-restart-guard-optional). When it is on, the Redis user needs the command `INFO`. Console 0.4.0+. |
| `INFERENCE_MAX_REQUEST_BODY_SIZE` | `10MB` | Maximum request body size of the inference APIs (invoke / stream / simple chat / OpenAI-compatible); larger requests get 413. `MB` is binary (10MB = 10 MiB); a plain number is bytes. Other APIs are not subject to this specific inference request body size limit. |
| `INFERENCE_DEADLINE` | `300s` | Whole-request time budget for an inference request (looking up the API key and waiting for that, routing, Router and Worker calls together; not the time to receive the body), `1s` to `1h`; a request past it ends with `504 INFERENCE_DEADLINE_EXCEEDED`. Console 0.4.0+ (earlier images ignore it). |
| `INFERENCE_STREAM_MAX_DURATION` | `0s` (off) | Optional cap on one stream, measured from when the Console accepts the request (routing and waiting for the first response included) to the end of the stream. `0s` keeps long streams running; otherwise `1s` to `24h`. When it is shorter than `INFERENCE_DEADLINE` it also bounds the wait for the first response. Past it the stream ends with `INFERENCE_DEADLINE_EXCEEDED` (an error element or event once the stream has started, `504` before that) and the Worker call is cancelled. Console 0.4.0+ (earlier images ignore it). |
| `INFERENCE_INVOKE_MAX_CONCURRENCY` | `64` | Native invokes the Console runs at the same time; there is no queue, so requests beyond it get `503 CONSOLE_INFERENCE_BUSY` at once. |
| `INFERENCE_INVOKE_TEAM_SHARE` | `1.0` | Share of `INFERENCE_INVOKE_MAX_CONCURRENCY` one team may use at once for blocking inference - native invokes, simple chat, AI test and OpenAI-compatible non-streaming requests together (0 < share <= 1, rounded down, at least 1). The default `1.0` means no team limit (previous behaviour). `0.5` is the suggested value when several teams share the Console (64 -> 32); it also caps a lone team at 32. Beyond it: the same `503 CONSOLE_INFERENCE_BUSY`, with a message that names the team limit. A fixed cap, not a reservation, a fair share or dynamic sharing. The team comes from the API key. OpenAI-compatible non-streaming requests count toward the team share but are not limited by the native thread pool (unchanged). Streaming requests are not counted here (they hold no thread; OUTBOUND streams are bounded by the stream buffer limits). Console 0.4.0+. |
| `INFERENCE_ADMISSION_INVOKE_MAX_ACTIVE` | `128` | Most active non-streaming inference requests in this Console process - native invokes, simple chat, AI test and OpenAI-compatible non-streaming requests together. Beyond it: `503 CONSOLE_INFERENCE_BUSY` before routing (metric `inframesh.inference.invoke.rejections{scope=admission}`). OpenAI-compatible non-streaming requests hold a web server thread (200 by default) until the Worker answers; without this limit a burst can take every thread and delay the console UI, sign-in and health checks. Keep it well below the web server thread count if you change that. 128 favours console responsiveness; 160 is an option when short-request throughput matters more (it leaves fewer threads for other requests). Neither is a guarantee for every environment, and no threads are reserved for the console UI. Separate from `INFERENCE_INVOKE_MAX_CONCURRENCY` (native threads); a lower value also caps native invokes. `0` = no limit (previous behaviour). Process-local - each Console counts its own requests. Console 0.4.0+. |
| `INFERENCE_ADMISSION_STREAM_MAX_ACTIVE` | `0` | Most active inference streams in this Console process (native, simple, AI test, OpenAI-compatible). The default `0` means stream concurrency is not limited (streams are still bounded by Worker capacity, the outbound stream buffers and DIRECT connection limits). Beyond it: `503 CONSOLE_INFERENCE_BUSY` before the stream starts (metric `inframesh.inference.stream.rejections{scope=global|team}`). Process-local. Console 0.4.0+. |
| `INFERENCE_ADMISSION_STREAM_TEAM_SHARE` | `1.0` | Share of `INFERENCE_ADMISSION_STREAM_MAX_ACTIVE` one team may hold: max(1, floor(limit x share)), 0 < share <= 1. `1.0` = no team limit; no effect while the stream limit is `0`. Separate from `INFERENCE_INVOKE_TEAM_SHARE`. Console 0.4.0+. |
| `INFERENCE_CLIENT_DISCONNECT_DETECTION` | `true` | Inference on port 8080 (listener off, or a client inside the Docker network): the Console checks every 0.25 s whether the client has closed its connection before the answer and then cancels the Worker call. A client that only closes its sending side (half-close) and waits for the answer still gets it: after such a close the Console sends bytes that do not change the answer (`100 Continue` before it starts, an empty comment line in a stream) and cancels only when they cannot be delivered. An HTTP/1.0 client that closes before the answer starts is noticed only when the connection is reset. `false` = noticed only when the answer is written. Console 0.4.0+. |
| `INFERENCE_LISTENER_ENABLED` | `true` in both stacks (`false` for the plain JAR) | Inference listener: a second port in the same Console process that serves only the inference API (native invoke / stream / simple chat, AI test, `POST /v1/chat/completions`), with the same authentication, limits, errors and shared admission / capacity as port 8080. It notices a client that closes the connection before the first response at once and cancels the Worker call (port 8080 checks for it every 0.25 s, see `INFERENCE_CLIENT_DISCONNECT_DETECTION`). HAProxy sends the inference API there. Change it only together with `HAPROXY_INFERENCE_BACKEND`. See "Inference listener" below. Console 0.4.0+. |
| `INFERENCE_LISTENER_ADDRESS` / `INFERENCE_LISTENER_PORT` | `0.0.0.0` / `8081`, fixed by Compose (`127.0.0.1` / `8081` for the plain JAR) | Bind address and port of the listener, inside the Docker network only. Never publish this port. |
| `HAPROXY_INFERENCE_BACKEND` | `consoles_inference` | Where HAProxy sends the inference API: the inference listener, or `consoles` = port 8080 (set `INFERENCE_LISTENER_ENABLED=false` with it). |
| `HAPROXY_FORWARDED_PROTO` | `http` | Set `https` when **every** client reaches this stack through a TLS proxy you run: the Console then marks the refresh cookie `Secure`. A client-sent or proxy-sent `X-Forwarded-Proto` is never used. |
| `HAPROXY_FORWARDED_PORT` | the port HAProxy accepted on | Public port when a proxy in front changes it (digits only) |
| `HAPROXY_BIND` | `:8080` | Addresses HAProxy listens on inside its container. `:8080,[::]:8080` accepts IPv6 clients too - only on a Docker network with IPv6, see [IPv6 clients](installation.md#ipv6-clients). With the OUTBOUND mTLS overrides the mTLS port has `HAPROXY_OUTBOUND_MTLS_BIND` (`:8443`) |
| `HAPROXY_VERSION` | `3.2-alpine` | Tag of the official `haproxy` image |
| `INFRAMESH_SUBNET` / `HAPROXY_IP` | `172.30.251.0/24` / `172.30.251.10` | Docker network between HAProxy and the Console, and HAProxy's fixed address in it. Change both if the subnet is in use on the host or by a second stack. |
| `SIGNUP_ENABLED` | `true` | Self sign-up on the login page. `false` = nobody can create new accounts (there is no administrator account-creation feature); the initial administrator and existing accounts still sign in. Console 0.4.0+ (earlier images ignore it). |
| `INFRAMESH_UPDATE_CHECK_ENABLED` | `false` | Opt-in check for new Console releases - the Console's only outbound call (`api.github.com`, no account or usage data; GitHub sees the IP). Console 0.4.0+ (earlier images ignore it). |
| `AUDIT_RETENTION_ENABLED` | `true` | Deletes Audit Logs older than the retention period every day at 03:00 in the Console JVM's default timezone. The Compose configuration does not set a timezone explicitly. |
| `AUDIT_RETENTION_DAYS` | `180` | Audit Log retention period (days, 1 or more) |
| `AUDIT_RETENTION_BATCH_SIZE` | `1000` | Maximum Audit Log rows deleted per transaction. A run repeats batches until no expired rows remain (up to 1,000 batches); anything left is deleted at the next run. |
| `REQUEST_LOG_RETENTION_ENABLED` | `true` | Deletes Request Logs older than the retention period every day at 03:00 in the Console JVM's default timezone. The Compose configuration does not set a timezone explicitly. |
| `REQUEST_LOG_RETENTION_DAYS` | `30` | Request Log retention period (days, 1 or more) |
| `REQUEST_LOG_RETENTION_BATCH_SIZE` | `1000` | Maximum Request Log rows deleted per transaction. A run repeats batches until no expired rows remain (up to 1,000 batches); anything left is deleted at the next run. |
| `REQUEST_LOG_QUEUE_MAX_RECORDS` | `50000` | Most Request Log entries kept in memory until they are written (see [Request Logs](#request-logs)). Beyond it new entries are dropped and counted. 1 to 1000000. Console 0.4.0+. |
| `REQUEST_LOG_QUEUE_MAX_SIZE` | `32MB` | Most memory these entries may use (an estimate, about 370 bytes each). `1KB` to less than `1GB`. Console 0.4.0+. |
| `REQUEST_LOG_QUEUE_TTL` | `1h` | An entry that could not be written for this long is dropped. `1s` to `24h`. Console 0.4.0+. |

OUTBOUND send limits that apply with the defaults. The image passes no JVM memory options, so the maximum heap is 25% of the container memory, slightly less with fewer than two CPUs (measured):

| Container memory / CPUs | Maximum heap | Instance total | One connection |
|---|---|---|---|
| 1GiB / 1-2 | 247.5MiB | 32MiB | 16MiB |
| 2GiB / 1 | 494.9MiB | 61.9MiB | 30.9MiB |
| 2GiB / 2 | 512MiB | 64MiB | 32MiB |
| 4GiB or more | 990-1024MiB | 123.7-128MiB | 32MiB |

An explicit `NODE_OUTBOUND_SEND_BUFFER_TOTAL_MAX_SIZE` may be at most `max(32MiB, maximum heap / 8)`. 32MiB is the lowest value that upper limit can take, not a minimum setting (smaller values are accepted), so with a heap under 256MiB a value above an eighth of the heap (up to 32MiB) is accepted. The limit is a logical reservation of the queued messages' UTF-8 size, not an absolute bound on heap use.

Send buffers and stream buffers (`NODE_OUTBOUND_STREAM_BUFFER_TOTAL_MAX_SIZE`, 128MB by default) are separate limits. In a 1GiB container (about 250MiB of heap) lower the stream buffer total as well.

When several Consoles share the database, only one of them runs the retention cleanup at a time.

The Active-Passive HA stack uses its own `console/.env.ha` (template `console/.env.ha.example`) with the same variables plus the HA settings; see [High Availability](high-availability.md).

## Database outages

The Console needs PostgreSQL for every request except `/api/health/live`: it checks the API key or the session and reads the Workers of the team each time, and never falls back to earlier results. What a client sees with Console 0.4.0:

| PostgreSQL | New requests |
|---|---|
| Stopped, restarting or refusing connections | Up to 128 wait for up to 10 seconds, so most requests get through a restart of a few seconds. After that all but one fail at once until the database is back. |
| Accepts connections but does not answer, or a long lock blocks the Console's queries | After 10 seconds without progress at most 64 requests wait (up to 30 seconds) and the others fail at once. Queries that were already sent also end after 10 seconds, except management changes: those wait for `SPRING_DB_SOCKET_TIMEOUT`. |
| Slow | Requests get slower but do not fail for this reason. |

`INFERENCE_DEADLINE` also covers the time an inference request waits for the database, both for a connection and for the answer to a query. When the budget ends first, the answer is `504 INFERENCE_DEADLINE_EXCEEDED`, no further query is sent and no Worker is called. Each query gets at least 1 second, so a very short budget can be exceeded by up to about 1 second.

- When 128 requests are already waiting and none of them has got a connection for 1 second, further requests fail at once. This keeps `/api/health/live` answering.
- Inference, sign-in and Node registration answer `503 CONSOLE_DATABASE_UNAVAILABLE` (0.3.0: `500 COMMON_INTERNAL_ERROR`) without `Retry-After`, only when no Worker was called. The metric `inframesh_database_unavailable_total` counts them. OpenAI SDKs retry it twice by default, which covers a few seconds. A failed **change** (`500` or `503`) may have been stored: check before you repeat it. Screens and management APIs answer `503 AUTH_SESSION_CHECK_UNAVAILABLE`, `/api/health/ready` `503`. The Console reconnects by itself, normally within 5 seconds; no restart is needed. With high availability the ACTIVE also gives up its role, see [High Availability](high-availability.md).
- Requests that a Worker was already running are not cancelled and are answered as usual. Their Request Log entries wait in memory and are written when the database is back, see [Request Logs](#request-logs).
- A slow database does not take every request thread: only a few requests at a time (the size of the connection pool plus 6) look up their API key and the others wait their turn without a thread, in the order they arrived. `/api/health/live` keeps answering and the management screens do not have to wait behind them. Waiting ends with `503 CONSOLE_INFERENCE_BUSY` when too many wait (512 with a 256 MB heap, 1,024 with 512 MB, 8,192 from 4 GB), and with `504 INFERENCE_DEADLINE_EXCEEDED` after `INFERENCE_DEADLINE`. The time spent waiting counts towards that budget.
- Workers stay available after a long outage. The Console keeps the last health report it received from each OUTBOUND Worker while it cannot store it, so a Worker that kept reporting takes requests as soon as the database is back.
- Console 0.3.0 let every inference request wait 30 seconds. With more than 200 requests at a time even `/api/health/live` did not answer for that long.

## Request bodies

A request holds a web server thread only after its whole body has arrived, on both ports. A client that announces a body and never sends it costs a connection, not a thread.

| Where | Rule | Answer |
|---|---|---|
| HAProxy, everything except the inference API and `GET` | The body, or its first 16 KB, must arrive within 10 seconds | `408` |
| HAProxy, `POST /api/auth/login`, `/api/auth/signup`, `/api/auth/refresh`, `/api/auth/logout`, `/api/v1/nodes/register` | At most 8 KB. Valid requests need a few hundred bytes | `413` |
| Console, sign-in, sign-up and node registration | At most 64 KB, also without HAProxy | `413` |
| Console, inference API | At most `INFERENCE_MAX_REQUEST_BODY_SIZE` | `413` |
| Console, every API | No data for 18 seconds (2 seconds less than `server.tomcat.connection-timeout`). A slow body that keeps arriving has no total limit | `400` |
| Console, every API | Together the bodies use at most a third of the maximum heap without 96 MB, at least 16 MB. Bodies up to 64 KB are accepted until twice that | `503 CONSOLE_INFERENCE_BUSY` |

- The two HAProxy answers are HAProxy's own short HTML pages, not the JSON errors of the Console. Inference requests, WebSockets, the mTLS port and every response pass through HAProxy as before. Nothing is buffered there beyond those 16 KB.
- Converting a JSON body needs several times its size for a moment. The Console therefore converts only as many large bodies at a time as fit in memory; the others wait, and that time counts towards `INFERENCE_DEADLINE`. A body that could not fit even alone gets `503 CONSOLE_INFERENCE_BUSY`.
- Metrics: `inframesh.inference.body.used` (bytes in use), `inframesh.inference.body.converting` (bytes being converted), `inframesh.http.body.receiving` (requests whose body has not arrived yet).
- This is not a limit for the whole JVM. Tested with a container limit of 1 GiB (heap 248 MiB) and 2 GiB. **512 MiB is not enough**: the container is killed under load. With little memory fewer large requests run at the same time: of 40 simultaneous requests with 9.3 MB each, 6 were accepted with a 256 MB heap and 34 with 1 GB. Give the Console more memory when many clients send images or long prompts at once.
- These rules keep slow and large bodies from taking threads and memory. They do not stop a flood of connections or requests from many addresses. Limit that in front of the Console.

## Stopping the Console

`docker compose stop`, `down`, `restart` and an `up -d` that replaces the container send `SIGTERM`. The Console then takes no new requests, waits up to 30 seconds for running ones, writes the request logs that are left and exits. The Compose files give it 90 seconds (`stop_grace_period: 90s`) before Docker kills the process:

| When it is stopped | It takes about |
|---|---|
| Idle | 1 second |
| Requests are running | As long as they need, at most 35 seconds. Requests that need longer are cut |
| ... and the database does not answer | Up to 70 seconds |

HAProxy stops at the same time. It takes no new connections, but running requests are answered through it (`stop_grace_period: 40s`). In a high availability setup, a request that waits for an OUTBOUND Node ends with `502` instead.

To restart **only** HAProxy, use `docker compose restart -t 5 haproxy`. Without `-t` it waits the full 40 seconds for the connections of OUTBOUND Nodes, and nothing is served meanwhile.

If you start the image without these Compose files, set the same: `docker run --stop-timeout 90 ...`, or `terminationGracePeriodSeconds: 90` in Kubernetes. Docker's default of 10 seconds cuts every request that runs longer than that. `docker kill`, `docker stop -t 0` and a crash end everything at once: running requests fail and waiting request logs are lost without a count.

## Request Logs

A finished inference leaves one Request Log entry: organization, team, member, API key, Worker, success and latency - never the prompt or the answer. The dashboard uses them for request counts, success rate and average latency. Since Console 0.4.0 the entries are written in the background, in batches about every 0.2 seconds:

- The answer does not wait for the database, and the dashboard shows a request a moment later (at most about 0.2 seconds plus the write).
- While the database is away the entries wait in memory and are written with their original time when it is back. Limits: `REQUEST_LOG_QUEUE_MAX_RECORDS`, `REQUEST_LOG_QUEUE_MAX_SIZE`, `REQUEST_LOG_QUEUE_TTL`.
- **Entries can be lost**: when a limit is reached, when the Console process is killed (`docker kill`, out of memory, power loss) and, in a high availability setup, when the ACTIVE loses its role with entries still waiting. After `docker stop` the Console writes what is left for up to 5 seconds; if the database is away at that moment, those entries are lost and their number is in the log. An entry is not stored twice.
- Writing is rarely the limit: on one laptop 4,000 entries per second were written without a growing queue, and 50,000 waiting entries were written in about 2 seconds. When inference works but `request_log` cannot be written (for example a table lock), the default queue holds 50,000 entries: about 50 seconds at 1,000 requests per second.
- `inframesh_request_log_lost_total{reason}` and the log count every loss except one: after a kill nobody knows how many entries were waiting.
- Do not use Request Logs for billing, quotas or as an audit trail. Audit Logs are separate and are not affected.
- Watch `inframesh_request_log_queue_records`, `inframesh_request_log_queue_oldest_age_seconds` and `inframesh_request_log_lost_total`.

## Inference listener (Console 0.4.0+)

A second port of the same Console that serves only the inference API - `POST /api/v1/invoke`, `/api/v1/stream`, `/api/v1/chat/simple`, `/api/ai-test/api-keys/{keyId}/{invoke,stream,chat/simple}` and `/v1/chat/completions` (streaming and non-streaming) - with the same authentication, limits, errors and shared admission / capacity as port 8080. It notices a client that closes the connection before or during the response at once and cancels the Worker call; port 8080 notices it only when response data is written (a non-streaming request keeps the model generating to the end). The UI, every other API, `GET /v1/models` and the OUTBOUND WebSocket stay on port 8080.

**Single Console and HA: one public port.** HAProxy publishes `INFRA_CONSOLE_PORT` and divides the requests; the Consoles publish nothing.

- HAProxy compares the path percent-decoded, as the Console does: `/api/v1/%69nvoke` is an inference path. `{keyId}` is any one segment. A path the Console does not accept as unambiguous - an encoded `/`, `\` or `%` (double encoding), `//`, `.` / `..` segments, `;`, a broken or non-UTF-8 escape - gets `400`. A trailing slash or other letter case is another path and is not an inference API (`401` / `404`).
- Do not publish the Console's ports 8080 or 8081 next to HAProxy: inference on 8080 would work, but without the close detection, and `X-Forwarded-*` rules are made for one entry point.

**No fall back** - HAProxy sends the inference paths to port 8081 of the (active) Console (backend `consoles_inference`) and everything else - the UI, the REST API, `GET /v1/models`, the OUTBOUND WebSocket and the mTLS entry point - to port 8080. The listener port is not published. A server of `consoles_inference` is up only when the Console is ready on port 8080 **and** its listener answers on port 8081; there is no automatic fall back to port 8080 (it would silently lose the close detection), so a listener that is not bound leaves inference at `503` from HAProxy until you fix it or switch explicitly.

To serve inference from port 8080 instead (the behaviour of earlier releases), set both in `.env` (HA: `.env.ha`) and run `up -d` again:

```bash
INFERENCE_LISTENER_ENABLED=false
HAPROXY_INFERENCE_BACKEND=consoles
```

Setting only one of the two is a misconfiguration (listener off with the default backend: inference `503`; listener on with `consoles`: the listener is unused). `docker-compose.ha.inference-listener.yml` is kept for existing commands and changes nothing on top of the default. The mTLS override combines as before. The plain JAR (without Docker) keeps the listener off by default and serves inference on port 8080: there a client that leaves before the answer is noticed within 0.25 s (`INFERENCE_CLIENT_DISCONNECT_DETECTION`).

The listener speaks plain HTTP. In front of it a proxy must pass a client close on to the Console before the response has started - the shipped HAProxy backend sets `option abortonclose` for this (measured without it: a non-streaming request closed after 2 seconds kept running for about 29 seconds; with it the Worker call was cancelled within tens of milliseconds). HAProxy cannot tell a client that has left from one that only closed its sending side (half-close, for example `nc -N`), so on this path a half-closed client counts as gone. Common HTTP clients do not half-close. If you have such clients, serve inference from port 8080 (`HAPROXY_INFERENCE_BACKEND=consoles`): they then get their answer, but a client that leaves is noticed only when the answer is written. With another proxy, do the same, turn off response buffering for streams and list the proxy in `INFRAMESH_TRUSTED_PROXIES`. A standby or fenced HA Console answers `503 CONSOLE_NOT_ACTIVE` on the listener as on port 8080. On a normal shutdown in-flight requests get up to 30 seconds, as on port 8080. When an HA Console is fenced (it lost its lock) it cancels its in-flight DIRECT inference at once, on both ports: non-streaming requests end with `503 CONSOLE_NOT_ACTIVE`, streams with the error event of their API. OUTBOUND requests keep their existing contract (the Console closes the OUTBOUND WebSockets). The Console closes the Worker connection; a runtime that ignores the closed connection keeps generating.

## Fixed by Compose

These Console settings are set in `console/docker-compose.yml` to the internal service addresses and are not read from `.env`:

| Console variable | Value |
| --- | --- |
| `SPRING_DB_HOST` / `SPRING_DB_PORT` | `postgres` / `5432` |
| `REDIS_HOST` / `REDIS_PORT` | `redis` / `6379` (only used when Session Affinity is enabled or `WORKER_CAPACITY_MODE=REDIS`) |
| `SPRING_PROFILES_ACTIVE` | `prod` (set by the image) |

## DIRECT Node TLS

When a DIRECT Node endpoint is `https://` with a certificate from a private CA, or the Node requires a client certificate (mutual TLS), define a Spring Boot SSL bundle and name it in `NODE_DIRECT_SSL_BUNDLE`. Keep the certificate files outside this repository and mount them, for example in a Compose override:

```yaml
services:
  console:            # HA stack: repeat the block for console-a and console-b
    environment:
      NODE_DIRECT_SSL_BUNDLE: direct
      SPRING_SSL_BUNDLE_PEM_DIRECT_TRUSTSTORE_CERTIFICATE: file:/run/inframesh-tls/node-ca.pem
      # Only when Nodes require mutual TLS
      SPRING_SSL_BUNDLE_PEM_DIRECT_KEYSTORE_CERTIFICATE: file:/run/inframesh-tls/console-client.pem
      SPRING_SSL_BUNDLE_PEM_DIRECT_KEYSTORE_PRIVATE_KEY: file:/run/inframesh-tls/console-client-key.pem
    volumes:
      - /etc/inframesh/tls:/run/inframesh-tls:ro
```

- Certificate and hostname verification stay on; there is no trust-all option. `http://` endpoints stay plain HTTP.
- A certificate does not identify the Node: the Node API Key is still required.
- An unknown bundle, a missing file or a wrong password fails startup. An untrusted Node certificate, a hostname mismatch or a rejected client certificate fails the TLS handshake, so the request never reaches the Node (reported like any other connection failure). The Console never retries in plain HTTP.
- One bundle serves every DIRECT Node (put several CAs in one trust store if needed). Restart the Console after replacing certificates; `reload-on-update` does not apply to these calls.
- OUTBOUND Nodes are not affected: they connect to the Console and set their own `inframesh.node.outbound.ssl-bundle` (for a client-certificate entry point in front of the Console, see [OUTBOUND mTLS Entry Point](outbound-mtls.md)).
- Endpoints are still checked by the Node address policy. On OrbStack `host.docker.internal` resolves to `0.250.250.254`, which the policy refuses; register a Node on the Docker host by an address the policy allows, and put that address in the Node certificate (SAN).
