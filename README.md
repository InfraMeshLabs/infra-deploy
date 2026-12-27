# InfraMesh

InfraMesh is a distributed AI inference platform designed to connect and utilize heterogeneous GPU and CPU resources across multiple nodes.

This repository is the official download and deployment entry point for **InfraMesh Console**. It provides:

- A Docker Compose deployment (Console + PostgreSQL, optional Redis) using the public image `ghcr.io/inframeshlabs/infra-console`
- Installation, configuration, upgrade and security documentation
- [GitHub Releases](https://github.com/InfraMeshLabs/infra-deploy/releases), including the standalone packages of v0.3.0 and earlier

> [!IMPORTANT]
> **Docker-first distribution.** InfraMesh currently follows a Docker-first distribution strategy to focus on core functionality, operational stability, and sustainable maintenance. Native standalone distributions for Windows and macOS are temporarily suspended. Existing releases and downloadable assets remain available. Native installation and operating system service management are planned for a future stage, including Homebrew support on macOS and a dedicated Windows installer. **v0.3.0** is the last standalone release before the suspension. Standalone installations can move to Docker with their existing PostgreSQL data — see [Standalone (suspended)](#standalone-suspended).

**Contents:**
[Overview](#overview) ·
[Standalone (suspended)](#standalone-suspended) ·
[Quick Start](#quick-start) ·
[Docker Stack](#docker-stack) ·
[Configuration](#configuration) ·
[Data Persistence](#data-persistence) ·
[Upgrading](#upgrading) ·
[Security](#security) ·
[Documentation](#documentation) ·
[Releases](#releases) ·
[Repository](#repository)

## Overview

```text
                          Console
                             │
                    ┌────────┴────────┐
                    │                 │
                 Router            Worker
                    │                 │
                    └────────┬────────┘
                             │
                         AI Runtime
```

- **Console** — Control plane and inference orchestration layer.
- **Node SDK** — Common contracts and integrations used by Router and Worker nodes.
- **Router** — Selects an appropriate Worker for an inference request.
- **Worker** — Executes AI inference using the configured runtime.

This repository currently deploys the **Console**.

| Component | Docker | Status |
| --- | --- | --- |
| Console | [`console/`](console) (with PostgreSQL, optional Redis) — Linux amd64 / arm64 image; runs on macOS / Windows with Docker Desktop | Available |
| Router | — | Planned |
| Worker | — | Planned |

## Standalone (suspended)

Native standalone distributions are temporarily suspended; v0.3.0 is the last standalone release, and its ZIP-based packages (bundled Java runtime and launcher) will not be updated. Its packages, checksums and release notes remain on the [Releases page](https://github.com/InfraMeshLabs/infra-deploy/releases) and [Standalone Installation](docs/console/standalone.md) still describes them. Native installation is planned to return in a different form: Homebrew with a background service on macOS, and a dedicated installer with a Windows service on Windows. No date has been set.

- **v0.3.0 standalone (PostgreSQL):** stop the standalone Console and start the Docker Console against the same PostgreSQL database with the same `ENCRYPTION_KEY` — see [Moving from Standalone (v0.3.0) to Docker](docs/console/upgrade.md#moving-from-standalone-v030-to-docker).
- **v0.2.4 or earlier (embedded H2):** first move the data to PostgreSQL with the v0.3.0 standalone package ([Standalone from v0.2.x (H2) to v0.3.0](docs/console/upgrade.md#standalone-from-v02x-h2-to-v030)), then move to Docker. Newer Consoles cannot read H2 data.

## Quick Start

### Docker

Requires Docker Engine with Docker Compose v2 (`docker compose`). The image `ghcr.io/inframeshlabs/infra-console` is public; no source checkout, build, or registry login is required.

**1. Get the Compose files and create `.env`**

```bash
git clone https://github.com/InfraMeshLabs/infra-deploy.git
cd infra-deploy/console
cp .env.example .env
```

**2. Set the required values in `.env`**

| Variable | Value |
| --- | --- |
| `POSTGRES_PASSWORD` | Database password of your choice |
| `JWT_SECRET_KEY` | `openssl rand -base64 48` |
| `ENCRYPTION_KEY` | `openssl rand -base64 32` — must be exactly 32 bytes; **never change it afterwards** |
| `INFRA_ADMIN_PASSWORD` | Password of the bootstrap admin account. Used only when the account is created: at least 8 characters with 3 of upper case, lower case, digits and symbols, or the Console does not start (an existing account is not checked) |

Everything else has a default. `docker compose up` refuses to start while a required value is empty. Each variable in `.env.example` is marked `[Required]`, `[Default]` or `[Optional]`.

**3. Start the stack**

```bash
docker compose up -d
```

**4. Sign in**

Open <http://localhost:8080> and sign in with the bootstrap admin account (`INFRA_ADMIN_USERNAME` / `INFRA_ADMIN_PASSWORD`).

Redis is not started by default — see [Redis](docs/console/installation.md#redis-optional) to enable it. See [Docker Installation](docs/console/installation.md) for the full guide.

## Docker Stack

```text
                  ┌───────────────────────┐
                  │        HAProxy        │   host :INFRA_CONSOLE_PORT → :8080
                  ├───────────────────────┤
                  │   InfraMesh Console   │   not published
                  └───────────┬───────────┘
                ┌─────────────┴─────────────┐
                ▼                           ▼
           PostgreSQL                 Redis (optional)
            required             Session Affinity /
                                 shared Worker Capacity
```

| Service | Image | Notes |
| --- | --- | --- |
| `haproxy` | `haproxy:3.2-alpine` | The only published entry point. Sends the inference API to the Console's inference listener and everything else to its port 8080. |
| `console` | `ghcr.io/inframeshlabs/infra-console:${INFRA_CONSOLE_VERSION:-0.4.0}` | Frontend, REST API, inference and Node WebSocket. Runs with the `prod` profile. |
| `postgres` | `postgres:16` | Database `infra_mesh`. Data persisted in the `postgres-data` volume. |
| `redis` | `redis:8.10.3` | Optional, only started with `--profile affinity` or `--profile redis`. Holds Session Affinity and shared Worker Capacity state (TTL-based, no volume). |

- Only one port is published to the host. Change it with `INFRA_CONSOLE_PORT` in `console/.env`.
- Coming from 0.3.0 or earlier, where the Console published the port itself: see [Upgrading](docs/console/upgrade.md#to-040-haproxy-is-part-of-the-default-stack).
- For two Consoles in Active-Passive mode behind HAProxy use `console/docker-compose.ha.yml` instead — see [High Availability](docs/console/high-availability.md). It needs a Console release with HA (after 0.3.0).
- Router and Worker nodes are not part of this stack. To run actual inference, deploy or connect them separately (see [Related Projects](#related-projects)).

## Configuration

All settings are in `console/.env` — see [Configuration](docs/console/configuration.md).

### Docker Console Version

The Console image tag is set in `console/.env`:

```env
INFRA_CONSOLE_VERSION=0.4.0
```

The default is a pinned version so that a deployment always reproduces the same Console. `INFRA_CONSOLE_VERSION=latest` is also available if you explicitly want to track the newest release. See [Upgrading](docs/console/upgrade.md).

### Connecting AI Runtimes

Inside the Console container, `localhost` is the container itself. Register runtimes with an address that matches where they run:

| Runtime location | Address to register | Example |
| --- | --- | --- |
| Docker host | `http://host.docker.internal:<port>` | Ollama: `http://host.docker.internal:11434`<br>vLLM: `http://host.docker.internal:8000/v1` |
| Same Docker network | `http://<service-name>:<port>` | `http://ollama:11434` |
| Another server | IP or domain of that server | `http://192.168.x.x:11434`, `https://runtime.example.com` |

The Console uses the registered address as-is; it never rewrites `localhost`. See [Connecting AI Runtimes](docs/console/installation.md#connecting-ai-runtimes). To connect Ollama running on another PC, see [Ollama Remote Access](docs/console/ollama-remote-access.md).

## Data Persistence

| Persistent data | Survives |
| --- | --- |
| `postgres-data` volume (or your own PostgreSQL), plus the secrets in `.env` | `docker compose stop` / `down` / image updates |

> [!CAUTION]
> `docker compose down -v` deletes the `postgres-data` volume and all Console data.

Back up before every upgrade. See [Backup and Restore](docs/console/installation.md#backup-and-restore).

## Upgrading

Back up PostgreSQL, change `INFRA_CONSOLE_VERSION`, then `docker compose pull` and `docker compose up -d`. Standalone installations move to Docker instead of upgrading — see [Standalone (suspended)](#standalone-suspended).

See [Upgrading](docs/console/upgrade.md).

## Security

- The Console serves plain HTTP. Do not expose it directly to untrusted networks without a reverse proxy that terminates TLS.
- Keep `.env` and backups private — they contain secrets and encrypted keys. When moving from a standalone installation, keep its `INFRAMESH_HOME/config/` just as private.

```text
Internet
   │
   ▼
Nginx / Caddy / Traefik / Load Balancer
   │ HTTPS
   ▼
InfraMesh Console :8080
```

See [Security](docs/console/security.md) and [HTTPS and Reverse Proxy](docs/console/installation.md#https-and-reverse-proxy).

To report a vulnerability in the Console or in this repository, see [SECURITY.md](SECURITY.md). Do not open public issues with vulnerability details.

## Documentation

| Document | Covers |
| --- | --- |
| [Docker Installation](docs/console/installation.md) | Docker Compose, Redis, runtime addresses, HTTPS, operations, backup |
| [Configuration](docs/console/configuration.md) | Every Docker `.env` variable |
| [High Availability](docs/console/high-availability.md) | Active-Passive Console pair behind HAProxy, health checks, failover, runbook |
| [Upgrading](docs/console/upgrade.md) | Upgrading Docker deployments, moving a standalone installation to Docker, moving v0.2.x H2 data to PostgreSQL |
| [Security](docs/console/security.md) | Network exposure, TLS, secrets |
| [OUTBOUND mTLS Entry Point](docs/console/outbound-mtls.md) | Optional client-certificate entry point for OUTBOUND Nodes (single and HA) |
| [Standalone Installation](docs/console/standalone.md) / [Standalone Network Access](docs/console/standalone-network.md) | v0.3.0 standalone packages (suspended) — kept for existing installations and the H2 migration |
| [Ollama Remote Access](docs/console/ollama-remote-access.md) | Connecting Ollama on another PC, network binding, troubleshooting |
| [Releases](docs/releases.md) | Release channels, assets, checksums, versioning |

## Releases

Official releases are published on the [GitHub Releases page](https://github.com/InfraMeshLabs/infra-deploy/releases).

- Docker images are published to `ghcr.io/inframeshlabs/infra-console`.
- Releases up to v0.3.0 also carry standalone packages and their `.sha256` files as release assets; they are kept and never committed to this repository.

See [docs/releases.md](docs/releases.md).

## Repository

### Scope

| Repository | Responsible for |
| --- | --- |
| `infra-console` (private) | Console source code, official image build and GHCR publishing, release promotion |
| `infra-deploy` (this repository) | Public releases and downloads, Docker Compose, environment template, deployment documentation |

This repository never rebuilds the Console image.

### Structure

```text
infra-deploy
├── README.md
├── console/
│   ├── .env.example
│   ├── docker-compose.yml
│   ├── .env.ha.example        (Active-Passive HA)
│   ├── docker-compose.ha.yml  (Active-Passive HA)
│   └── haproxy/               (single.cfg, haproxy.cfg for HA)
└── docs/
    ├── releases.md
    └── console/
        ├── installation.md
        ├── configuration.md
        ├── upgrade.md
        ├── high-availability.md
        ├── security.md
        ├── ollama-remote-access.md
        ├── standalone.md            (v0.3.0, suspended)
        └── standalone-network.md    (v0.3.0, suspended)
```

### Related Projects

| Project | Description |
| --- | --- |
| [`infra-node`](https://github.com/InfraMeshLabs/infra-node) | Common SDK, contracts, and integrations for InfraMesh nodes |
| [`infra-router`](https://github.com/InfraMeshLabs/infra-router) | Reference implementation for Router nodes |
| [`infra-worker`](https://github.com/InfraMeshLabs/infra-worker) | Reference implementation for Worker nodes |

## License

Licensed under the **Apache License 2.0**.
