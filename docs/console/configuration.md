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
| `INFRA_CONSOLE_VERSION` | `0.3.0` | Tag of `ghcr.io/inframeshlabs/infra-console`. Pin a version; `latest` is optional (see [upgrade.md](upgrade.md)). |
| `INFRA_CONSOLE_PORT` | `8080` | Host port for the Console. The container port is always `8080`. |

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
| `SPRING_DB_SOCKET_TIMEOUT` | `300` | Seconds the Console waits for a response on an already open database connection (PgJDBC `socketTimeout`). A safety limit so that a stopped database or a silently broken network does not hold request threads and connections forever. It is **not** a request deadline or a limit on SQL execution time, and it does not guarantee a fast error: a request can still wait for a pool connection (30 s) and run several queries. It applies to every database access, including sign-in, routing, request logs, schedulers and Flyway migrations, so a normal statement that sends no response for this long (a long lock wait, a large migration) also fails - raise the value before such work. `0` disables the limit (a hung database can then block threads indefinitely). Must be an integer from `0` to `2147483`; any other value (negative, empty, `30s`) makes the Console fail to start. Changes require a restart. If you set `socketTimeout` directly in the JDBC URL (`spring.datasource.url`), the URL value wins (the Console logs a warning) and must follow the same rule: a negative value (which the driver would silently treat as no limit), a non-integer or a value above `2147483` makes the Console fail to start, and `0` means no limit. High availability does not allow `socketTimeout` or `connectTimeout` in the URL. |
| `SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE` | `10` | Maximum database connections of one Console (HikariCP pool). A request uses a connection briefly several times, so this caps how many requests one Console processes at once. A larger pool also means more database connections and load: keep the sum over all Consoles (both Consoles in high availability, plus one lock connection each) and other clients below PostgreSQL `max_connections` (default 100). Reference measurement on a local development machine with an instant stub Worker (not a production guarantee): at 64 concurrent requests, a pool of 10 handled about 1,800 requests per second (p99 81 ms) and a pool of 30 about 3,577 (p99 35 ms). With real AI runtimes the Worker time dominates. Console 0.4.0, 128 concurrent requests, 20 ms stub Worker, same machine, pool 10 / 20 / 40: team of 100 Workers 1,727 / 2,532 / 2,958 requests per second, 1,000 Workers 1,286 / 1,845 / 2,240, 2,000 Workers 1,178 / 1,688 / 2,018 (PostgreSQL used 2.8 / 4.0 / 5.1 CPU cores there). Suggested start: keep 10 up to 32 concurrent requests; try 20 when `hikaricp_connections_pending` stays above 0; go to 40 only when PostgreSQL has at least 6 free CPU cores. Restart to apply |
| `REDIS_PASSWORD` | (none) | Only used when Redis is used. When set, Redis requires this password and the Console uses it. Empty means no authentication. |
| `INFRAMESH_TRUSTED_PROXIES` | (none) | Reverse proxy addresses whose `X-Forwarded-For` / `-Proto` / `-Host` / `-Port` the Console honours, as comma-separated CIDR (`/32` for one address). Empty = trust no proxy. Behind an HTTPS proxy it is needed for the `Secure` refresh cookie and the real client IP. List only the proxy itself. An invalid value stops the Console from starting. See [HTTPS and Reverse Proxy](installation.md#https-and-reverse-proxy). |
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
| `WORKER_CAPACITY_INFLIGHT_TTL` | `5m` | Worker In-Flight reservation lease: how long a slot survives without being refreshed, and the longest a slot is held after a crash when nothing confirms that the request ended or still runs. A DIRECT Worker that declares its work (SDK 0.1.15) and answers that a call is still running keeps that slot for as long as it says so (Console 0.4.0) - there is no forced release; the Console logs a warning every time this value passes again. With `REDIS` the Redis server clock decides (Console clocks do not matter, Console 0.4.0); do not step that clock forward by more than this value, or running requests lose their slot |
| `WORKER_CAPACITY_OUTBOUND_TERMINATION_GRACE_PERIOD` | `300s` | How long a non-streaming request to an OUTBOUND Worker keeps its capacity slot after the client side has ended (timeout, interruption or lost connection) while the Console waits for the Worker to report that it finished. If the Worker does not report within this time, the slot is released with a warning; the Worker may still be running. Must be greater than zero. |
| `WORKER_CAPACITY_REDIS_RESTART_GUARD` | `false` | High availability only (`INFRAMESH_HA_MODE=active-passive`, `docker-compose.ha.yml`); a single Console ignores it and logs one warning. `true`: when Redis started around or after the moment this Console became active, new requests to Workers with a concurrency limit get `429 WORKER_CAPACITY_EXCEEDED` until `WORKER_CAPACITY_INFLIGHT_TTL` (5 min) after the **Redis start**. A Redis start is not proof of a loss, so this **also blocks a new installation and a restart after which the append-only file brought everything back**. Management, health checks, running requests and Workers without a limit are not affected. See [Redis restart guard](high-availability.md#redis-restart-guard-optional). When it is on, the Redis user needs the command `INFO`. Console 0.4.0+. |
| `INFERENCE_MAX_REQUEST_BODY_SIZE` | `10MB` | Maximum request body size of the inference APIs (invoke / stream / simple chat / OpenAI-compatible); larger requests get 413. `MB` is binary (10MB = 10 MiB); a plain number is bytes. Other APIs are not subject to this specific inference request body size limit. |
| `INFERENCE_DEADLINE` | `300s` | Whole-request time budget for an inference request (routing, Router and Worker calls together), `1s` to `1h`; a request past it ends with `504 INFERENCE_DEADLINE_EXCEEDED`. Console 0.4.0+ (earlier images ignore it). |
| `INFERENCE_STREAM_MAX_DURATION` | `0s` (off) | Optional cap on one stream, measured from when the Console accepts the request (routing and waiting for the first response included) to the end of the stream. `0s` keeps long streams running; otherwise `1s` to `24h`. When it is shorter than `INFERENCE_DEADLINE` it also bounds the wait for the first response. Past it the stream ends with `INFERENCE_DEADLINE_EXCEEDED` (an error element or event once the stream has started, `504` before that) and the Worker call is cancelled. Console 0.4.0+ (earlier images ignore it). |
| `INFERENCE_INVOKE_MAX_CONCURRENCY` | `64` | Native invokes the Console runs at the same time; there is no queue, so requests beyond it get `503 CONSOLE_INFERENCE_BUSY` at once. |
| `INFERENCE_INVOKE_TEAM_SHARE` | `1.0` | Share of `INFERENCE_INVOKE_MAX_CONCURRENCY` one team may use at once for blocking inference - native invokes, simple chat, AI test and OpenAI-compatible non-streaming requests together (0 < share <= 1, rounded down, at least 1). The default `1.0` means no team limit (previous behaviour). `0.5` is the suggested value when several teams share the Console (64 -> 32); it also caps a lone team at 32. Beyond it: the same `503 CONSOLE_INFERENCE_BUSY`, with a message that names the team limit. A fixed cap, not a reservation, a fair share or dynamic sharing. The team comes from the API key. OpenAI-compatible non-streaming requests count toward the team share but are not limited by the native thread pool (unchanged). Streaming requests are not counted here (they hold no thread; OUTBOUND streams are bounded by the stream buffer limits). Console 0.4.0+. |
| `INFERENCE_ADMISSION_INVOKE_MAX_ACTIVE` | `128` | Most active non-streaming inference requests in this Console process - native invokes, simple chat, AI test and OpenAI-compatible non-streaming requests together. Beyond it: `503 CONSOLE_INFERENCE_BUSY` before routing (metric `inframesh.inference.invoke.rejections{scope=admission}`). OpenAI-compatible non-streaming requests hold a web server thread (200 by default) until the Worker answers; without this limit a burst can take every thread and delay the console UI, sign-in and health checks. Keep it well below the web server thread count if you change that. 128 favours console responsiveness; 160 is an option when short-request throughput matters more (it leaves fewer threads for other requests). Neither is a guarantee for every environment, and no threads are reserved for the console UI. Separate from `INFERENCE_INVOKE_MAX_CONCURRENCY` (native threads); a lower value also caps native invokes. `0` = no limit (previous behaviour). Process-local - each Console counts its own requests. Console 0.4.0+. |
| `INFERENCE_ADMISSION_STREAM_MAX_ACTIVE` | `0` | Most active inference streams in this Console process (native, simple, AI test, OpenAI-compatible). The default `0` means stream concurrency is not limited (streams are still bounded by Worker capacity, the outbound stream buffers and DIRECT connection limits). Beyond it: `503 CONSOLE_INFERENCE_BUSY` before the stream starts (metric `inframesh.inference.stream.rejections{scope=global|team}`). Process-local. Console 0.4.0+. |
| `INFERENCE_ADMISSION_STREAM_TEAM_SHARE` | `1.0` | Share of `INFERENCE_ADMISSION_STREAM_MAX_ACTIVE` one team may hold: max(1, floor(limit x share)), 0 < share <= 1. `1.0` = no team limit; no effect while the stream limit is `0`. Separate from `INFERENCE_INVOKE_TEAM_SHARE`. Console 0.4.0+. |
| `INFERENCE_LISTENER_ENABLED` | `false` (`true` in `docker-compose.ha.yml`) | Optional inference listener: a second port in the same Console process that serves only the inference API (native invoke / stream / simple chat, AI test, `POST /v1/chat/completions`), with the same authentication, limits, errors and shared admission / capacity as port 8080. It notices a client that closes the connection before the first response at once and cancels the Worker call (port 8080 notices it only when the first response is written). Off by default (no port is opened); on in the HA stack. See "Inference listener" below. Console 0.4.0+. |
| `INFERENCE_LISTENER_ADDRESS` | `127.0.0.1` | Bind address of the inference listener. Inside a container use `0.0.0.0` and limit exposure with the published port. Console 0.4.0+. |
| `INFERENCE_LISTENER_PORT` | `8081` | Port of the inference listener. Must differ from the Console and management ports (startup fails otherwise). Console 0.4.0+. |
| `SIGNUP_ENABLED` | `true` | Self sign-up on the login page. `false` = nobody can create new accounts (there is no administrator account-creation feature); the initial administrator and existing accounts still sign in. Console 0.4.0+ (earlier images ignore it). |
| `INFRAMESH_UPDATE_CHECK_ENABLED` | `false` | Opt-in check for new Console releases - the Console's only outbound call (`api.github.com`, no account or usage data; GitHub sees the IP). Console 0.4.0+ (earlier images ignore it). |
| `AUDIT_RETENTION_ENABLED` | `true` | Deletes Audit Logs older than the retention period every day at 03:00 in the Console JVM's default timezone. The Compose configuration does not set a timezone explicitly. |
| `AUDIT_RETENTION_DAYS` | `180` | Audit Log retention period (days, 1 or more) |
| `AUDIT_RETENTION_BATCH_SIZE` | `1000` | Maximum Audit Log rows deleted per transaction. A run repeats batches until no expired rows remain (up to 1,000 batches); anything left is deleted at the next run. |
| `REQUEST_LOG_RETENTION_ENABLED` | `true` | Deletes Request Logs older than the retention period every day at 03:00 in the Console JVM's default timezone. The Compose configuration does not set a timezone explicitly. |
| `REQUEST_LOG_RETENTION_DAYS` | `30` | Request Log retention period (days, 1 or more) |
| `REQUEST_LOG_RETENTION_BATCH_SIZE` | `1000` | Maximum Request Log rows deleted per transaction. A run repeats batches until no expired rows remain (up to 1,000 batches); anything left is deleted at the next run. |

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

## Inference listener (optional, Console 0.4.0+)

A second port of the same Console that serves only the inference API - `POST /api/v1/invoke`, `/api/v1/stream`, `/api/v1/chat/simple`, `/api/ai-test/api-keys/{keyId}/{invoke,stream,chat/simple}` and `/v1/chat/completions` (streaming and non-streaming) - with the same authentication, limits, errors and shared admission / capacity as port 8080. It notices a client that closes the connection before or during the response at once and cancels the Worker call; port 8080 notices it only when response data is written (a non-streaming request keeps the model generating to the end). The UI, every other API, `GET /v1/models` and the OUTBOUND WebSocket stay on port 8080 (the listener does not bypass the OUTBOUND mutual TLS entry point). Not part of the default stacks and never published by default.

**Single Console** - `console/docker-compose.inference-listener.yml` publishes it on the loopback interface (`INFERENCE_LISTENER_PUBLISH_PORT`, default `8081`); port 8080 is unchanged:

```bash
docker compose -f docker-compose.yml -f docker-compose.inference-listener.yml up -d
```

With the OUTBOUND mTLS override, put the listener override last. The mTLS override clears the Console's published ports (HAProxy publishes 8080 and 8443 instead), so if it comes after the listener override it removes the listener's loopback port as well and the listener can only be reached from inside the Compose network. The single-Console HAProxy does not send inference paths to the listener:

```bash
docker compose -f docker-compose.yml -f docker-compose.outbound-mtls.yml -f docker-compose.inference-listener.yml up -d
```

**Single Console, same URL (recommended when you want the listener)** - `console/docker-compose.inference-proxy.yml` adds HAProxy (one more container) in front of the Console on the same public port (`INFRA_CONSOLE_PORT`) and sends only the inference paths to the listener, as in the HA stack - clients, the UI and OUTBOUND Nodes keep their URL. The Console publishes no port; `X-Forwarded-*` is trusted only from HAProxy. Same health checks and no fall back to port 8080 as in the HA stack (below). It combines with the OUTBOUND mTLS override in either order (Nodes then use the mTLS entry point, as before):

```bash
docker compose -f docker-compose.yml -f docker-compose.inference-proxy.yml up -d
docker compose -f docker-compose.yml -f docker-compose.outbound-mtls.yml -f docker-compose.inference-proxy.yml up -d
```

Back to the plain stack: drop the file, then `docker compose down` and `up -d` (the network changes). The plain stack (`docker-compose.yml` alone) and the plain JAR are unchanged and keep the listener off.

**HA stack (default)** - `console/docker-compose.ha.yml` turns the listener on and keeps the public URL: HAProxy sends only the inference paths to port 8081 of the active Console (backend `consoles_inference`) and everything else - the UI, the REST API, `GET /v1/models`, the OUTBOUND WebSocket and the mTLS entry point - to port 8080. The listener port is not published. A server of `consoles_inference` is up only when the Console is ready on port 8080 **and** its listener answers on port 8081; there is no automatic fall back to port 8080 (it would silently lose the close detection), so a listener that is not bound leaves inference at `503` from HAProxy until you fix it or switch explicitly.

To serve inference from port 8080 instead (the behaviour of earlier releases), set both in `.env.ha` and recreate the stack:

```bash
INFERENCE_LISTENER_ENABLED=false
HAPROXY_INFERENCE_BACKEND=consoles
```

Setting only one of the two is a misconfiguration (listener off with the default backend: inference `503`; listener on with `consoles`: the listener is unused). `docker-compose.ha.inference-listener.yml` is kept for existing commands and changes nothing on top of the default. The mTLS override combines as before. The single Console (`docker-compose.yml` alone) and the plain JAR keep the listener off by default.

The listener speaks plain HTTP. In front of it a proxy must pass a client close on to the Console before the response has started - the shipped HAProxy backend sets `option abortonclose` for this (measured without it: a non-streaming request closed after 2 seconds kept running for about 29 seconds; with it the Worker call was cancelled within tens of milliseconds). With another proxy, do the same, turn off response buffering for streams and list the proxy in `INFRAMESH_TRUSTED_PROXIES`. A standby or fenced HA Console answers `503 CONSOLE_NOT_ACTIVE` on the listener as on port 8080. On a normal shutdown in-flight requests get up to 30 seconds, as on port 8080. When an HA Console is fenced (it lost its lock) it cancels its in-flight DIRECT inference at once, on both ports: non-streaming requests end with `503 CONSOLE_NOT_ACTIVE`, streams with the error event of their API. OUTBOUND requests keep their existing contract (the Console closes the OUTBOUND WebSockets). The Console closes the Worker connection; a runtime that ignores the closed connection keeps generating.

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
