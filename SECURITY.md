# Security Policy

This policy covers **InfraMesh Deploy**. Security policy is shared across the InfraMesh repositories
(infra-console, infra-node, infra-router, infra-worker, infra-deploy); only the supported versions and the scope differ.

## Supported Versions

InfraMesh is in pre-1.0 development. Security fixes are made only in the **latest released version**;
we do not backport fixes to older 0.x releases. Versions that have not been released - including the
version under development on the `dev` branch - are not supported releases.

| Version | Supported |
| --- | --- |
| Latest release on the [Releases page](https://github.com/InfraMeshLabs/infra-deploy/releases) (Docker Compose files and Console image) | Yes |
| Older releases | No - upgrade to the latest release |
| Standalone packages (v0.3.0 and earlier - standalone distribution is suspended) | No security fixes are planned; move to Docker ([Upgrading](docs/console/upgrade.md)) |

Support periods and end-of-life dates for 1.x have not been set yet; they will be published with 1.0.

## Scope

- Deployment configuration: the Docker Compose files, `.env` examples and their defaults.
- Container and release integrity: the published Console image, release assets and their checksums.
- Operational security settings documented here: trusted proxies, TLS termination, secrets, backups, Active-Passive operation ([Security](docs/console/security.md)).

This repository also receives reports about the **InfraMesh Console** while the Console source repository is private.

Out of scope: vulnerabilities in third-party AI runtimes and services (for example Ollama, vLLM,
OpenAI-compatible providers, Laya), in your own reverse proxy, database or Redis, and deployments that
deviate from the documented security settings (for example exposing plain HTTP to untrusted networks).
Report those to their own projects.

## Reporting a Vulnerability

Please do **not** report security vulnerabilities through public GitHub issues, discussions or pull requests.

The reporting channel for InfraMesh is **GitHub Private Vulnerability Reporting**. There is no separate security email address.

1. Open the repository's **Security** tab and choose **Report a vulnerability**
   (direct link: <https://github.com/InfraMeshLabs/infra-deploy/security/advisories/new>).
2. Describe the issue as below. The report stays private between you and the maintainers.

Private vulnerability reporting has to be enabled by the maintainers for each repository. If the
**Report a vulnerability** button is not shown, it is not enabled for this repository yet. In that case
open a public issue titled `Security contact request` that contains **no** details of the problem
(no description, affected component, logs or proof of concept), and wait until a private channel is offered.

## Information to Include

- The affected repository, component and version (release, image tag or commit).
- What is affected and who can trigger it (for example an unauthenticated client, a team member, a node, a Worker).
- Steps or conditions to reproduce it.
- The security impact you expect (for example authentication bypass, data reaching an external provider, credential exposure).
- Logs only where needed, with secrets and personal data removed.

Never send real credentials, API keys, node credentials, tokens, passwords, personal data or production data.
Use placeholders or test values. We will never ask you for them.

## Coordinated Disclosure

InfraMesh is maintained by a small team and handles reports on a best-effort basis. We do not
guarantee a response time or a fix within a fixed period.

1. **Review** - we confirm the report and may ask for clarification.
2. **Assessment** - we determine the affected versions and components and the impact.
3. **Fix** - the fix is prepared privately where possible and released in a new version.
4. **Advisory** - after a fixed version is available, we publish a GitHub Security Advisory in the
   affected repository, crediting you unless you prefer otherwise. A CVE may be requested through GitHub at that point.

The maintainers decide when a fix and its advisory are published. Please keep the details private
until the advisory is published.
