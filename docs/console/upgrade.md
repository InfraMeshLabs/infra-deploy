# Upgrading

Always back up before upgrading. Automatic rollback and database schema downgrades are not supported: once a newer Console has migrated the database, an older version may not start against it. To go back, restore the backup taken before the upgrade.

## Standalone

> [!IMPORTANT]
> **Suspended.** Native standalone distributions are temporarily suspended; v0.3.0 is the last standalone release and there is no newer standalone package to upgrade to. Move a v0.3.0 installation to Docker — see [Moving from Standalone (v0.3.0) to Docker](#moving-from-standalone-v030-to-docker). Installations on v0.2.4 or earlier first move their H2 data to PostgreSQL with the v0.3.0 package (next section), then move to Docker.

## Standalone from v0.2.x (H2) to v0.3.0

This step uses the **v0.3.0 standalone package** (kept on the [Releases page](https://github.com/InfraMeshLabs/infra-deploy/releases)); newer Consoles, including the Docker image, cannot read H2 data. After the migration, [move to Docker](#moving-from-standalone-v030-to-docker).

v0.2.0 to v0.2.4 stored all data in an embedded H2 file, `INFRAMESH_HOME/data/console.mv.db`, with the secrets in `INFRAMESH_HOME/config/secrets.yml`. v0.3.0 uses PostgreSQL only: it does not start on the H2 file, and the data is **not** moved automatically. The `inframesh migrate-h2` command copies it into an empty PostgreSQL database.

| Source | H2 schema | Handling |
| --- | --- | --- |
| v0.2.4 | V9 | Read as is |
| v0.2.0 – v0.2.3 | V1 – V7 | Upgraded on a temporary working copy inside `INFRAMESH_HOME/run/`; the original file is not changed |

Data created by v0.2.0 to v0.2.4 packages was migrated with the v0.3.0 packages during release testing (Windows x64: v0.2.0 – v0.2.4; macOS arm64: v0.2.0 and v0.2.4, including an H2 backup ZIP of v0.2.4).

### 1. Prepare

1. **Stop the running Console.** `migrate-h2` refuses to run while a Console or another command uses the same `INFRAMESH_HOME`.
2. **Back up the whole `INFRAMESH_HOME`.** `data/console.mv.db` and `config/secrets.yml` belong together: the encryption key in `secrets.yml` is the only way to read the Node API Keys stored in the H2 file.

   ```bash
   cp -Rp ~/.inframesh ~/inframesh-backup-$(date +%Y%m%d-%H%M%S)
   ```

   ```powershell
   Copy-Item -Recurse "$env:USERPROFILE\.inframesh" "$env:USERPROFILE\inframesh-backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
   ```

3. **Prepare an empty PostgreSQL database** and a user that owns it (see [PostgreSQL](standalone.md#postgresql)). 16 is the verified version.
4. **Install v0.3.0** into a new directory (see [Standalone Installation](standalone.md)). Keep the same `INFRAMESH_HOME`.

### 2. Save the target database

Run the v0.3.0 launcher. Because no PostgreSQL connection is stored yet, the database connection setup page opens. It shows **"An embedded database (H2) of an earlier version exists"** with the path of the H2 file.

1. Enter the connection of the empty database and choose **Test connection**. The result should say that the database does not hold the existing data yet.
2. Choose **Save and exit**. The connection is saved and the Console stops without creating anything in the database.

> Do **not** choose **Save and start** here. That starts a new, empty installation in that database. You can still migrate into it only until you create an administrator or other data; after that, prepare another empty database.

If you give the connection with environment variables (`SPRING_DB_*` or `SPRING_DATASOURCE_*`) instead, set them in the same way for the migration command.

### 3. Check

```bash
"./inframesh-console-${VERSION}/bin/inframesh" migrate-h2 --check
```

```bat
inframesh-console-%VERSION%\bin\inframesh.cmd migrate-h2 --check
```

The check reads the H2 file, the target database and the encryption key, and shows the tables and row counts to be moved. It changes nothing (it does not create tables in the target either).

### 4. Migrate

```bash
"./inframesh-console-${VERSION}/bin/inframesh" migrate-h2
```

The command repeats the checks, shows the summary and asks for confirmation; type `migrate` to start (anything else cancels). In a non-interactive run, use `migrate-h2 --yes`.

```text
[1/8] Checking the source H2 database
[2/8] Checking the target PostgreSQL database
[3/8] Validating the secrets and the encryption key
[4/8] Preparing the PostgreSQL schema (Flyway migrations of this Console, up to V9)
[5/8] Migrating application data
[6/8] Validating migrated data (every row, every column)
[7/8] Finalizing (identity counters, completion record, commit)
[8/8] Migration completed
```

- The copy is one PostgreSQL transaction, and every row is compared after the copy.
- The output is also written to `INFRAMESH_HOME/logs/h2-migration-<time>.log`. It contains no passwords, secrets or user data.
- Accounts and password hashes, organizations, teams, members, member API keys, nodes and node credentials, request logs and audit logs are moved as they are. The existing encryption key and JWT secret are used as they are; nothing is regenerated.
- Team keys of v0.2.0 / v0.2.1 cannot be used after the migration (as for any upgrade to v0.2.2 or later). Issue member API keys instead.

Exit codes: `0` completed, already migrated or check passed; `1` failed or refused; `2` invalid option; `3` the commit result could not be confirmed; `4` cancelled.

### 5. Start and check

Start the Console with the launcher as usual. It starts on PostgreSQL with your existing data.

1. Sign in with your existing accounts. Browsers may have to sign in again.
2. Check organizations, teams, members and nodes.
3. Check that existing member API keys work for inference and that OUTBOUND nodes reconnect with their existing credentials.

### Running the command again

On a database that already holds this migration, `migrate-h2` reports `ALREADY MIGRATED` and changes nothing. A database that holds other data, or data migrated from a different H2 file, is refused.

### If the migration fails

- **A check fails** — nothing has been changed. The message names the cause:

  | Message | Action |
  | --- | --- |
  | `INFRAMESH_HOME is in use` | Stop the Console or the other command first. |
  | `TARGET_NOT_CONFIGURED` | Save the target database with **Save and exit** (step 2). |
  | `TARGET_HAS_DATA` / `TARGET_MIGRATED_FROM_ANOTHER_SOURCE` | Prepare another empty database. Existing data is never merged or deleted. |
  | `SECRETS_MISSING` / `ENCRYPTION_KEY_MISMATCH` | Put the original `config/secrets.yml` of this installation back (from your backup), or remove an `ENCRYPTION_KEY` of another installation from the environment. |
  | `SOURCE_NEWER` / `SOURCE_DAMAGED` / `SOURCE_NOT_INFRAMESH` | The H2 file is newer than this Console, damaged, or not an InfraMesh database. Restore it from your backup. |
  | Connection errors (`TARGET_AUTHENTICATION_FAILED`, `TARGET_CONNECTION_REFUSED`, `TARGET_TLS_FAILED`, …) | Check PostgreSQL and the stored connection (`inframesh db-config`). |

- **The migration fails or is interrupted** before it commits — no data is left in the target. Remove the cause and run the same command again; you do not need to clear the target.
- **Exit code `3`** (the connection dropped while committing) — do not start the Console and do not prepare another database. When PostgreSQL is reachable again, run the same command again: it reports `ALREADY MIGRATED` if the commit succeeded, and migrates otherwise.
- If the original encryption key is lost, the stored Node API Keys cannot be recovered. Start a new installation and register the nodes again.

### H2 backup ZIP only

If you have only an H2 backup ZIP made by v0.2.4 (`inframesh backup` or the administration API of that version), restore it into a **new** `INFRAMESH_HOME` with the v0.3.0 launcher, then follow steps 2 to 5 with that home:

```bash
INFRAMESH_HOME="$HOME/inframesh-restored" "./inframesh-console-${VERSION}/bin/inframesh" restore --input ~/inframesh-backup.zip
INFRAMESH_HOME="$HOME/inframesh-restored" "./inframesh-console-${VERSION}/bin/inframesh"
```

`restore` puts the H2 file and `secrets.yml` of the backup into that home; the ZIP is not changed. If a restore is interrupted, run `inframesh recover`. A restored H2 file is used only as the migration source. v0.3.0 cannot create H2 backups: `inframesh backup` exits with code `1`.

### After the migration

- **Do not delete `config/secrets.yml`.** The migrated installation keeps using the encryption key and JWT secret in it.
- Back up the PostgreSQL database together with `config/secrets.yml` and `config/standalone.yml` from now on (see [Backup and Restore](standalone.md#backup-and-restore)).
- The Console no longer opens the H2 file and does not delete it. Keep it and your backup until you have checked accounts, organizations, teams, nodes and inference; deleting it afterwards is your decision. While it exists, the setup page keeps mentioning it.
- To go back to v0.2.4, stop v0.3.0 and run the v0.2.4 launcher with the backup of `INFRAMESH_HOME` you made in step 1. Changes made in v0.3.0 are not moved back to H2.

## Docker

Run these commands from the `console/` directory.

1. **Back up PostgreSQL:**

   ```bash
   docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" infra_mesh' > backup.sql
   ```

   Make sure the command finishes without errors before continuing. A failed `pg_dump` can leave an incomplete or empty `backup.sql`.

   Also keep a secure copy of the `ENCRYPTION_KEY` this database uses (it is in `.env`, not in `backup.sql`). Without the original key, Node API Keys in a restored database cannot be decrypted. Store database backups and secrets securely, and do not commit them.

2. **Change the version** in `console/.env`:

   ```env
   INFRA_CONSOLE_VERSION=0.4.0
   ```

3. **Pull the new image and restart:**

   ```bash
   docker compose pull
   docker compose up -d
   ```

   If you run Redis, pass the same profile you started the stack with to both commands. Redis is not part of the default stack, so a command without the profile does not include it.

   ```bash
   docker compose --profile affinity pull
   docker compose --profile affinity up -d
   ```

   Use `--profile redis` instead if that is the profile you use. If you set `COMPOSE_PROFILES` in `.env`, the profile is applied automatically and `--profile` is not needed. Starting Redis does not change any Console setting; Session Affinity and `WORKER_CAPACITY_MODE` are still controlled by `.env`.

   The bundled Redis keeps no data on disk (no volume, persistence off). When a release changes its image (for example `redis:7.4` to `redis:8.10.3`), `up -d` recreates the container and its state starts empty: Session Affinity mappings are rebuilt on the next requests, and with `WORKER_CAPACITY_MODE=REDIS` in-flight reservations of requests still running are lost. The Console keeps counting its own running requests (0.4.0), but if it is restarted in the same step a Worker can exceed its concurrency limit until the old requests end - let running requests finish first. Going back to the previous image behaves the same way. If you run your own Redis, it is not changed; Redis 7.4 remains supported.

   The HA stack (`docker-compose.ha.yml`) is different: its Redis keeps an append-only file on the `redis-data` volume. For the first upgrade to it follow [First upgrade to the persistent Redis](high-availability.md#first-upgrade-to-the-persistent-redis); do not run `up -d` while requests are running, and never delete the volume when you go back.

   To update only the Console image without starting or recreating its dependencies:

   ```bash
   docker compose pull console
   docker compose up -d --no-deps console
   ```

   `--no-deps` does not start PostgreSQL or Redis. Use it only when PostgreSQL, and Redis if your configuration needs it, are already running. If a release changes the services or dependencies in `docker-compose.yml`, use the full-stack commands above instead.

4. **Check health:**

   ```bash
   docker compose ps                # console and postgres (and redis, with a profile) should be "healthy"
   docker compose logs -f console
   ```

5. **Check that your data is still there** by signing in and confirming that organizations, teams and nodes are present.

Pull the latest `infra-deploy` changes first (`git pull`) when a release changes `console/docker-compose.yml` or `console/.env.example`. Check `git status` for local changes before pulling. `.env` is not tracked by Git and is not updated by the pull: compare `.env.example` with your existing `.env`, add any newly required variables by hand, and keep your existing secrets. Never overwrite `.env` with `.env.example`.

### To 0.4.0: HAProxy is part of the default stack

Up to 0.3.0 the Console published `INFRA_CONSOLE_PORT` itself. From 0.4.0 a small HAProxy container publishes it, and the Console is reachable only through HAProxy. The port, all URLs, `.env` secrets, volumes, API keys and Node settings stay the same. The reason: a client that leaves before an answer has started is now noticed, and the Worker call is cancelled ([Inference listener](configuration.md#inference-listener-console-040)).

**Files and image belong together.** The new `docker-compose.yml` needs image 0.4.0 or later: 0.3.0 has no inference listener, so inference would answer `503`. Change `INFRA_CONSOLE_VERSION` in `.env` in the same step.

The 0.4.0 image is about 47 MB larger to download and starts faster. The program is no longer a single file: `/app` holds `infra-console.jar` and `lib/`. The command is the same; only a Dockerfile of your own that copies just the JAR out of the image has to copy both.

Steps, from the `console/` directory:

```bash
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" infra_mesh' > backup.sql   # and keep a copy of .env
git pull
# .env: INFRA_CONSOLE_VERSION=0.4.0
docker compose pull          # with your --profile, if you use Redis
docker compose up -d
docker compose ps            # haproxy, console, postgres
curl -fsS http://localhost:8080/api/health/ready
```

- **No `docker compose down` is needed.** PostgreSQL and Redis are not recreated, and the network they are in does not change; HAProxy and the Console get a second one. Measured on one machine with a small database: 8.5 s without answers (the Console restart), DIRECT and OUTBOUND Workers served again after 8-10 s. OUTBOUND Nodes reconnect by themselves, also on SDK 0.1.14. A large database adds the time of its migrations - see the release notes.
- Users sign in once more: access tokens of 0.3.0 are not accepted by 0.4.0.
- HAProxy refuses sign-in, sign-up, token refresh, sign-out and node registration requests larger than 8 KB (`413`) and every non-inference request whose body does not arrive within 10 seconds (`408`). Inference requests are not affected. See [Request bodies](configuration.md#request-bodies).
- Password checks use at most half of the CPUs. While many sign-in attempts are waiting (more than 32), sign-in and sign-up answer `429` with `Retry-After: 1`; signed-in users and inference are not affected.
- Request Logs (the numbers on the dashboard) are written about 0.2 seconds after the answer and can be lost when the Console is killed; see [Request Logs](configuration.md#request-logs). Stop the Console with `docker compose stop` (or `down`, `restart`, `up -d`), not `docker kill`.
- The new Compose file gives the Console 90 seconds to finish running requests when it is stopped ([Stopping the Console](configuration.md#stopping-the-console)). The 0.3.0 container that this first `up -d` replaces was created without it: Docker gives that one 10 seconds. To let longer requests finish, run `docker compose stop -t 90 console` just before `up -d`.
- **Check before**, only if it applies to you:

| You have | Do |
|---|---|
| Your own reverse proxy in front (HTTPS) | Set `HAPROXY_FORWARDED_PROTO=https`, and change `INFRAMESH_TRUSTED_PROXIES` to the address **HAProxy** sees. For a proxy on the Docker host that is `172.30.251.1/32`, no longer the gateway of the old network. If you leave the old value, all clients count as one address and share one rate limit, and the cookie loses `Secure`. See [HTTPS and Reverse Proxy](installation.md#https-and-reverse-proxy) |
| An override file that sets `ports` of `console` (for example loopback only) | Remove it and use `INFRA_CONSOLE_PORT=127.0.0.1:8080`. Otherwise the Console keeps a second, direct entry point, or `up` fails because the port is used twice |
| A container that calls `http://console:8080` in the Compose network | It still works for the REST API and OUTBOUND Nodes. Inference clients should use the published port, where abandoned requests are cancelled |
| The range `172.30.251.0/24` in use, or a second stack on this host | Set `INFRAMESH_SUBNET` and `HAPROXY_IP`. On a conflict `up -d` stops with `Pool overlaps` before anything is changed |
| `docker-compose.inference-proxy.yml` or `docker-compose.inference-listener.yml` from a development version | Drop them from your command - they are gone, the default does the same. That stack had another network: run `docker compose down` once (without `-v`), then `up -d` |

**Going back.** Two different cases:

- *Only the inference path*: set `INFERENCE_LISTENER_ENABLED=false` and `HAPROXY_INFERENCE_BACKEND=consoles`, then `docker compose up -d`. HAProxy stays; inference is served from port 8080 as in 0.3.0.
- *To 0.3.0*: the database schema was migrated, so 0.3.0 does not start on it. Stop the Console and HAProxy, check out the old files, and restore `backup.sql` into an **empty** database. Keep the migrated one until you are sure, for example by renaming it - nothing below deletes a volume, and data written after the upgrade is not in the backup:

```bash
docker compose stop console haproxy && docker compose rm -f haproxy
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "ALTER DATABASE infra_mesh RENAME TO infra_mesh_v040" -c "CREATE DATABASE infra_mesh"'
docker compose exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d infra_mesh' < backup.sql
git checkout v0.3.0          # then in .env: INFRA_CONSOLE_VERSION=0.3.0 and a new JWT_SECRET_KEY (see below)
docker compose up -d
docker network rm inframesh-console_edge
```

**Close old sessions after going back to 0.3.0.** The backup brings back accounts as they were when it was taken: an account deleted, demoted or given a new password since then has its old role and old password again. 0.3.0 checks only the signature of an access token, so tokens issued before **and** after the upgrade work again for up to one hour (`JWT_EXPIRATION`), including those of users who had signed out, and refresh tokens from before the backup work until they expire (14 days by default). **These steps are part of the rollback**, not an option; the Console does not do them for you. Before `docker compose up -d`:

1. Set a new `JWT_SECRET_KEY` in `.env` (`openssl rand -base64 48`). This ends every access and refresh token of both versions. Everyone signs in again, and the counters of failed sign-ins start from zero; API keys, Node credentials and connected Nodes are not affected. Keep `ENCRYPTION_KEY` **unchanged**.
2. A new key ends tokens only. It does not undo what the backup restored, so after signing in, repeat the security changes made since the backup: deleted accounts, role and password changes, revoked API keys and Node credentials.

### Version policy

Two kinds of tags are published to `ghcr.io/inframeshlabs/infra-console`:

```text
0.4.0     a specific release
latest    the newest release
```

The default is a pinned version, so the same `.env` always deploys the same Console:

```text
infra-deploy
      │
      └── INFRA_CONSOLE_VERSION=<version>
            ↓
      always the same Console version
```

If you explicitly want to keep tracking the newest release, set:

```env
INFRA_CONSOLE_VERSION=latest
```

With `latest`, `docker compose up -d` alone keeps using the image already on disk. Run `docker compose pull` to actually move to a newer release.

### Active-Passive HA stack

With `docker-compose.ha.yml`, stop **both** Consoles before changing the version and start one at a time — the two must never run different versions or schemas. See [High Availability — Operations Runbook](high-availability.md#operations-runbook). Rolling upgrades are not supported.

### Things to keep in mind

- Never use `docker compose down -v` during an update; it deletes the database volume.
- Schema changes are applied by Flyway when the new Console starts. After the schema has moved forward, rolling back to an older image may not work — restore the backup instead.
- Keep `ENCRYPTION_KEY` and `JWT_SECRET_KEY` unchanged. See [configuration.md](configuration.md).
- When the Console restarts, WebSocket connections from OUTBOUND nodes drop. The Node SDK reconnects automatically with exponential backoff (up to 30 seconds between attempts by default) and keeps retrying until the node itself is stopped. Requests in flight during the restart fail and are not retried.

## Moving from Standalone (v0.3.0) to Docker

A v0.3.0 standalone Console already keeps its data in PostgreSQL. The Docker Console uses the same data — accounts and roles, organizations, teams, nodes and their API keys, logs — when it gets that database and the **same `ENCRYPTION_KEY`**. Nothing is converted.

The steps below copy the database into the Docker stack, so the standalone database stays untouched as a fallback.

1. **Stop the standalone Console** (`Ctrl+C`) and do not start it again. Never run the standalone and the Docker Console against the same database at the same time.
2. **Dump the database** with PostgreSQL's tools (the Console has no backup feature):

   ```bash
   pg_dump -Fc -h <host> -p <port> -U <user> <database> > standalone.dump
   ```

   The values are in `INFRAMESH_HOME/config/standalone.yml` (`database.host`, `port`, `name`, `username`, `password`). `INFRAMESH_HOME` defaults to `~/.inframesh` (Windows `%USERPROFILE%\.inframesh`).
3. **Prepare `console/.env`** as in [Docker Installation](installation.md), taking the secrets from the standalone installation:

   | Standalone (`INFRAMESH_HOME/config/`) | `console/.env` |
   | --- | --- |
   | `standalone.yml` → `secrets.encryption-key` (installations created by v0.2.4 or earlier: `secrets.yml` → `security.encryption.key`) | `ENCRYPTION_KEY` — **must be the same value**, otherwise stored Node API keys cannot be decrypted |
   | `standalone.yml` → `secrets.jwt-secret` (or `secrets.yml` → `jwt.secret`) | `JWT_SECRET_KEY` — a new value only signs everyone out |
   | Name of your existing administrator account | `INFRA_ADMIN_USERNAME` — an existing account is left unchanged (`INFRA_ADMIN_PASSWORD` is still required by Compose but does not change its password). A name that does not exist creates an additional administrator. |

   If you had set these values as environment variables (`ENCRYPTION_KEY`, `JWT_SECRET_KEY`) instead, use those. Keep `INFRAMESH_HOME/config/` private and keep it until the Docker Console works.
4. **Restore the dump into the stack's empty database and start the Console:**

   ```bash
   docker compose up -d postgres
   docker compose exec -T postgres pg_restore --no-owner --role=<POSTGRES_USER> -U <POSTGRES_USER> -d infra_mesh < standalone.dump
   docker compose up -d
   ```

   Restore only into the new, empty `infra_mesh` database of a fresh stack. The Console applies any newer schema changes when it starts.
5. **Check** that `http://localhost:8080` opens, you can sign in with your existing account, and organizations, teams and nodes are present. Re-check a DIRECT node (its API key must still work) and wait for OUTBOUND nodes to reconnect.

To keep using the existing PostgreSQL server instead of the stack's database, run the Console image with `SPRING_DB_HOST` / `SPRING_DB_PORT` / `SPRING_DB_USERNAME` / `SPRING_DB_PASSWORD` pointing at it (and `SPRING_DATASOURCE_URL=jdbc:postgresql://<host>:<port>/<name>` if the database is not named `infra_mesh` or needs SSL options). Inside a container, `127.0.0.1` is the container itself — use an address the container can reach.

The standalone Console listened on `127.0.0.1` only; the Docker Console listens on the published host port. Put a TLS reverse proxy or firewall in front of it before exposing it (see [Security](security.md)).
