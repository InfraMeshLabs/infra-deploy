# Security

This page describes the security characteristics of the Docker deployment — the current official deployment — and what you are responsible for when operating it. The standalone sections apply only to existing v0.3.0 standalone installations (native distributions are suspended).

## Network Exposure

### Standalone (v0.3.0, suspended)

By default the standalone Console listens only on the loopback interface:

```text
127.0.0.1:8080
```

It accepts requests only from the same PC. This is the intended way to use the standalone package.

`SERVER_ADDRESS` changes the listen address so that the Console also accepts requests on other network interfaces. `SERVER_ADDRESS=0.0.0.0` accepts requests on every IPv4 interface of the machine, so anyone who can reach the PC over the network can reach the Console. When it is set to a non-loopback address, the Console logs a warning at startup. Do not do this on untrusted networks.

Needing remote access does not mean you have to change `SERVER_ADDRESS`:

- For private remote access from your own devices or a small private group, keep the default address and use [Tailscale Serve](#private-remote-access-with-tailscale).
- For servers that expose the Console to other users or networks, prefer the [Docker deployment](installation.md) behind a reverse proxy; at minimum, put TLS, a firewall and network access controls in front of it.
- To reach the standalone Console from other PCs or to connect OUTBOUND nodes running elsewhere, follow [Standalone Network Access](standalone-network.md): LAN / VPN binding, a TLS reverse proxy (with an Nginx example), firewall rules and node settings.

```text
Standalone
    │
    ├── Local Access
    │   └── http://127.0.0.1:8080
    │
    └── Private Remote Access
        └── Tailscale Serve
            └── HTTPS (Tailnet)
```

#### Private Remote Access with Tailscale

[Tailscale](https://tailscale.com) builds a private network (a *tailnet*) between the users and devices you authorize. [Tailscale Serve](https://tailscale.com/kb/1312/serve) can publish a local HTTP service to that tailnet over HTTPS. This is optional — InfraMesh does not depend on Tailscale.

With Serve:

- The Console keeps running on `127.0.0.1:8080`. You do not change `SERVER_ADDRESS`.
- Port `8080` is not opened to your LAN or to the internet.
- Tailscale Serve terminates HTTPS and forwards requests to the Console over loopback HTTP.
- Who can actually reach the Console is decided by your tailnet's [grants / access control policy](https://tailscale.com/kb/1018/acls).

```text
Mac / Windows
│
├── InfraMesh Console
│   └── 127.0.0.1:8080 (HTTP)
│
└── Tailscale Serve
    └── HTTPS
         ▲
         │
         │ Tailnet
         │
    Authorized Devices
```

**Prerequisites**

- The standalone Console is installed and running.
- Tailscale is installed on the PC running the Console, and you are logged in.
- The devices you want to connect from are logged in to the same tailnet.
- HTTPS certificates are enabled for your tailnet, as required by Tailscale Serve (see the [Serve documentation](https://tailscale.com/kb/1312/serve)).
- Your tailnet's grants / ACL policy allows those users or devices to reach the Console PC.

**Step 1. Start the Console**

Start the standalone Console as usual and confirm that it opens locally:

```text
http://127.0.0.1:8080
```

**Step 2. Start Tailscale Serve**

On the PC running the Console:

```bash
tailscale serve --bg 8080
```

This proxies HTTPS requests on the tailnet to `http://127.0.0.1:8080` and keeps the configuration running in the background, including after the terminal is closed. The CLI has changed between Tailscale versions; if the command is rejected, check `tailscale serve --help` and the [Serve CLI reference](https://tailscale.com/kb/1242/tailscale-serve).

**Step 3. Find the address**

```bash
tailscale serve status
```

The output shows the HTTPS address, for example:

```text
https://your-device.your-tailnet.ts.net
```

This is only an example. Your machine name and tailnet name will differ.

**Step 4. Connect from another device**

On an authorized device in the tailnet, open that HTTPS address in a browser and sign in to the Console as usual.

```text
Browser
   │
   │ HTTPS
   ▼
Tailscale Serve
   │
   │ HTTP (Loopback)
   ▼
InfraMesh Console
127.0.0.1:8080
```

**Step 5. Remove the configuration**

```bash
tailscale serve reset
```

`reset` clears **all** Serve configuration on this device, including anything else you serve with it. To remove only the Console, turn off its handler instead:

```bash
tailscale serve --https=443 off
```

The command syntax may differ between Tailscale versions. Check `tailscale serve --help` if the command is not supported.

**Security notes**

- **Serve is not Funnel.** Tailscale Funnel publishes a service to the public internet. Do not use Funnel for the Console; this page covers Serve only.
- Being on the tailnet does not grant access to everything. Use grants / ACLs to allow only the users and devices that need the Console.
- Keep `SERVER_ADDRESS` at its default `127.0.0.1`. Serve reaches the Console over loopback, so there is no reason to listen on other interfaces.
- **Direct Tailscale IPv4 access:** You can also access the Console directly over HTTP using its Tailscale IPv4 address if the Console is bound to that address. Bind to the Tailscale IPv4 address itself rather than `0.0.0.0`, which listens on every IPv4 interface. However, this is not the recommended configuration. Direct HTTP access does not provide a browser Secure Context, so some browser features may be unavailable. Prefer Tailscale Serve for private HTTPS access without changing the default loopback binding.
- HTTPS ends at Tailscale Serve; the Console still receives plain HTTP over loopback.
- Serve does not replace InfraMesh authentication or authorization. Console accounts and API Key authentication still apply to every request.
- Do not share the administrator password, Member API Keys or Node API Keys with other people, even inside your tailnet.

### Docker

The Compose stack publishes only `INFRA_CONSOLE_PORT` (default `8080`, HAProxy) on all host interfaces. The Console's own ports, PostgreSQL and Redis are not published; do not add them. Restrict access to that port with your firewall or security groups, and put a reverse proxy in front for HTTPS.

If you use Redis (Session Affinity, `WORKER_CAPACITY_MODE=REDIS` or Redis rate limiting), set `REDIS_PASSWORD` and use `maxmemory-policy noeviction` - it is a support condition. The bundled compose files start Redis with `--maxmemory-policy noeviction` (the Redis default, made explicit); an external or managed Redis must be set the same way. An evicting policy (`allkeys-lru`, `volatile-*`) can drop rate limit counters and capacity reservations under memory pressure, which reopens those limits. The Console logs one warning at startup in either case; it does not refuse to start, and a managed Redis that blocks `CONFIG` only gets an informational message.

#### Redis files

The Redis of the HA stack writes an append-only file to the `redis-data` volume (`appendonlydir`, mode `0700`, files `0600`, owned by the container's `redis` user). It holds capacity slots, Session Affinity keys (team and session ids), rate limit counters under hashed keys, and **one plain random token for every running DIRECT call** to a Worker that declares `DIRECT_WORKER_CALL_STATUS`. No prompt, answer, API key or password is written.

- A token only lets a caller who **also has that Worker's Node API key** ask whether that one call has ended. It cannot start, read or cancel anything, and it is useless about 10 minutes after the call ended.
- **Releasing a slot does not erase the token from disk.** It stays in the file until Redis rewrites it (`BGREWRITEAOF`, automatic when the file has doubled and is over 64 MB), and after that in old disk blocks, volume snapshots and backups. The same is true for RDB files if you turn them on in your own Redis.
- Protect the volume, its snapshots and its backups like the Redis password: restrict who can use Docker on the host, and encrypt the disk if your policy asks for it. InfraMesh does not encrypt these values itself.
- `SLOWLOG`, `MONITOR` and a memory dump of Redis can show tokens too. Do not attach them, or the append-only file, to a public issue. The Console does not write tokens to its logs, metrics or error answers.
- Traffic between the Console and Redis is not encrypted by default. Keep Redis on a private network, as the bundled stack does. Keep the Console's Redis user separate from people and monitoring, see below.

**A Redis user with only the rights the Console needs** (optional; verified with Redis 8.10.3, 7.4 and 6.2 in HA mode: capacity, call recovery after a crash, Session Affinity, rate limiting and the restart guard, no denied command that matters - Redis 6.2 also refuses this user the optional `CLIENT` command and lists it in `ACL LOG`; without the guard the same line works without `+info`):

```
ACL SETUSER console on >CHANGE_ME resetkeys resetchannels -@all +@read +@write +@scripting +@connection -@dangerous +time +info +config|get ~inframesh:*
ACL SETUSER monitoring on >CHANGE_ME_TOO -@all +ping +info +dbsize +slowlog|len
```

- `console` cannot read other keys and cannot use `SLOWLOG GET`, `MONITOR`, `KEYS`, `FLUSHALL`, `CONFIG SET`, `SAVE` or `ACL`. `monitoring` sees numbers only, no keys and no tokens. `+time` is required: without it every Worker with a concurrency limit answers `429`. `+info` is needed only when `WORKER_CAPACITY_REDIS_RESTART_GUARD=true` (off by default) - leave it out otherwise; `+config|get` by the check of the eviction policy at startup.
- Give `SLOWLOG GET`, `MONITOR` and the default user to administrators only. Do not turn the slow log off to hide tokens; it is what shows a slow Redis. `SLOWLOG RESET` clears it before you share a Redis with support.
- The compose files pass a password only. Set the user name `SPRING_DATA_REDIS_USERNAME=console` for the Consoles in an override file, `REDIS_PASSWORD` to that user's password, and keep the users in an ACL file (`--aclfile`) on your own Redis - `ACL SETUSER` alone is lost at a restart.
- Backups: `redis-cli --rdb`, a copy of `appendonlydir`, a volume snapshot and a memory dump contain the same values. Encrypt or delete copies you make for an upgrade.

The Console uses `X-Forwarded-*` headers to determine the original request scheme (which decides whether refresh token cookies get the `Secure` attribute) and the client IP (used by rate limiting), but only on connections that come directly from an address in `INFRAMESH_TRUSTED_PROXIES` (default: none). These headers from any other connection, and `Forwarded`, are ignored. When deploying the Console behind a reverse proxy:

- List only the proxy's own address in `INFRAMESH_TRUSTED_PROXIES` (`/32`), never a network range. A value that trusts every address is reported with a warning at startup.
- Restrict direct access to the Console port so that clients cannot bypass the reverse proxy.
- Configure the reverse proxy to set `X-Forwarded-Proto: https` when it terminates TLS and to overwrite `X-Forwarded-*` values supplied by clients.

See [HTTPS and Reverse Proxy](installation.md#https-and-reverse-proxy).

### Ollama

Ollama has no API key authentication by default. Connecting it from another PC requires binding it to a network interface (`OLLAMA_HOST`), after which any client that can reach that address can call the Ollama API.

- Never expose the Ollama API directly to the internet. Prefer binding to a specific LAN or Tailscale address over `0.0.0.0`, and allow only the Console PC through the firewall.
- InfraMesh Node API Keys do not protect the Ollama API, and the Console sends no credentials when it calls Ollama directly.

See [Ollama Remote Access](ollama-remote-access.md) for setup and further notes.

## TLS

Neither deployment terminates TLS. The Console itself serves plain HTTP; HTTPS must be provided by something in front of it, such as a reverse proxy, a load balancer or Tailscale Serve.

- Do not expose the Console directly to the internet or other untrusted networks.
- If external access is required, terminate TLS in a reverse proxy or load balancer (Nginx, Caddy, Traefik, …) in front of the Console. See [HTTPS and Reverse Proxy](installation.md#https-and-reverse-proxy) for the proxy requirements (forwarded headers, WebSocket upgrades).

```text
Client ──HTTPS──▶ Reverse Proxy ──HTTP──▶ InfraMesh Console
```

- For private remote access to the standalone Console, [Tailscale Serve](#private-remote-access-with-tailscale) can terminate HTTPS inside your tailnet and forward requests over loopback. It is not a replacement for a reverse proxy or load balancer in a general service deployment.

```text
Tailnet Client ──HTTPS──▶ Tailscale Serve ──HTTP (Loopback)──▶ InfraMesh Console
```

- OUTBOUND Nodes can be required to present a client certificate from your CA through an optional HAProxy entry point; see [OUTBOUND mTLS Entry Point](outbound-mtls.md). DIRECT Node calls over `https://` (including mutual TLS) are configured with `NODE_DIRECT_SSL_BUNDLE`; see [DIRECT Node TLS](configuration.md#direct-node-tls).

## Secrets and Credentials

Treat the following as secrets:

| Item | Standalone (v0.3.0, suspended) | Docker |
| --- | --- | --- |
| Administrator and user accounts | Stored in your PostgreSQL database | Stored in PostgreSQL |
| Bootstrap admin password | Not used by default — the first administrator is created in the browser | `INFRA_ADMIN_PASSWORD` in `.env` |
| JWT signing key | Generated into `INFRAMESH_HOME/config/standalone.yml` (`config/secrets.yml` for installations created by v0.2.4 or earlier) | `JWT_SECRET_KEY` in `.env` |
| Encryption key (Node API Keys) | Generated into `INFRAMESH_HOME/config/standalone.yml` (`config/secrets.yml` for installations created by v0.2.4 or earlier) | `ENCRYPTION_KEY` in `.env` |
| Member API Keys | Stored as SHA-256 hashes in the database | Stored as SHA-256 hashes in the database |
| Node API Keys | Stored encrypted in the database | Stored encrypted in the database |
| OUTBOUND node credentials and registration tokens | Stored as SHA-256 hashes in the database | Stored as SHA-256 hashes in the database |
| Database | Your PostgreSQL database; its password in `INFRAMESH_HOME/config/standalone.yml` (owner-only, not encrypted) | `postgres-data` volume, `POSTGRES_PASSWORD` in `.env` |

Recommendations:

- Never commit or share `.env`, `standalone.yml`, `secrets.yml`, database files or database dumps. `.env` is ignored by Git in this repository.
- Keep backups of `INFRAMESH_HOME/config/`, database dumps (`backup.sql`, `pg_dump` files) and `.env` in a location only you or your operators can read.
- Use strong, unique passwords for administrator accounts.
- Never edit the encryption key in `.env` once data exists: previously stored keys can no longer be decrypted. To change it, use the offline rotation command ([Rotating ENCRYPTION_KEY](installation.md#rotating-encryption_key), Console releases after 0.3.0). Changing the JWT signing key signs every user out.
- When setting secrets through environment variables, remember that other processes run by the same user, shell history and process listings may expose them.
- Do not paste real keys, passwords or Node API Keys into issues, logs or screenshots. The examples in this repository never contain real credentials.

Hashed values cannot be recovered: a Member API Key is shown only once when it is created. Encrypted values can be decrypted with the encryption key, which is why the encryption key, the database and their backups must be protected together.

### Credential Compromise

If a credential is exposed:

- **Member API Key:** revoke it (the key owner or a team administrator can) and create a new one. A revoked key cannot be restored.
- **Node API Key:** regenerate it on the node's detail panel (**Regenerate**), then update the key configured on the node. The previous key stops working immediately.
- **OUTBOUND node credential:** issue a new credential for the node in Console (**Manage credentials** on the node - the previous credentials keep working until revoked), configure it on the node and restart the node, then revoke the exposed credential. Revoking disconnects a node that is connected with it.
- **User password:** have an administrator reset the password; this also revokes the account's refresh tokens and forces a new sign-in. Changing your own password does not sign out existing sessions. In both cases, access tokens already issued remain valid until they expire.
- **Activity review:** administrators can review the **Audit Logs** page for unexpected activity, such as key creation, revocation or rotation.
- **JWT signing key:** replace it and restart the Console. Every issued token becomes invalid and every user has to sign in again.

## Package Integrity

The Docker image is the supported distribution. The standalone packages of v0.3.0 and earlier (native distributions are suspended) have these limitations:

- macOS packages are not code-signed.
- macOS packages are not notarized.
- The Windows package is not code-signed.

As a result, macOS Gatekeeper and Windows SmartScreen may warn about or block the packages. Therefore:

1. Download packages only from the official Releases page: <https://github.com/InfraMeshLabs/infra-deploy/releases>
2. Verify the SHA-256 checksum before running a package (see [Standalone Installation](standalone.md)).
3. Do not disable Gatekeeper or SmartScreen system-wide. Allow only the package you verified.

A SHA-256 check confirms that the file you downloaded is identical to the file the published checksum describes — that it was not corrupted or altered in transit. Because the checksum is published in the same place as the package, it does **not** prove who published the package, and it does not replace code signing or publisher verification.
