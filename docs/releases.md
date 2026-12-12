# Releases

## Official Release Page

<https://github.com/InfraMeshLabs/infra-deploy/releases>

GitHub Releases of this repository are the official distribution channel for InfraMesh Console.

## Release Policy

- Every release is published on the Releases page of this repository.
- Docker images are published to the GitHub Container Registry as `ghcr.io/inframeshlabs/infra-console:<version>`. Docker is the current official deployment (Docker-first).
- Releases up to **v0.3.0** also carry standalone packages as **Release Assets**, each with a `.sha256` checksum file. Native standalone distributions are temporarily suspended after v0.3.0; those assets are kept and are never committed to this Git repository.
- Releases are versioned by Git tag (`v<version>`, for example `v0.3.0`). Package file names and Docker image tags use the same version without the `v` prefix.
- Releases after v0.3.0 are **Docker releases**: they have no release assets. The release notes give the image tag, the verified OCI image index digest and the supported platforms. A Docker release is published only after that image has been promoted in the registry, which requires valid signatures (see [Image Signatures](#image-signatures)).
- A published release, its assets and an image version tag are never replaced. Fixes are shipped as a new version.

## Release Assets

Each release with a Standalone Distribution (v0.3.0 and earlier) contains six assets:

| Asset | Platform |
| --- | --- |
| `inframesh-console-<version>-macos-arm64.tar.gz` | macOS, Apple Silicon |
| `inframesh-console-<version>-macos-arm64.tar.gz.sha256` | Checksum |
| `inframesh-console-<version>-macos-x64.tar.gz` | macOS, Intel |
| `inframesh-console-<version>-macos-x64.tar.gz.sha256` | Checksum |
| `inframesh-console-<version>-windows-x64.zip` | Windows x64 |
| `inframesh-console-<version>-windows-x64.zip.sha256` | Checksum |

Each `.sha256` file contains one line in the standard `sha256sum` format:

```text
<sha256-hex>  inframesh-console-<version>-<platform>.<ext>
```

Verify a download with `shasum -a 256 -c <file>.sha256` on macOS, or `Get-FileHash` on Windows. See [Standalone Installation](console/standalone.md) (suspended).

The Docker deployment does not use release assets. It pulls the image tag set by `INFRA_CONSOLE_VERSION` in `console/.env`. See [Upgrading](console/upgrade.md#docker).

## How Releases Are Produced

The Console is built and tested in a separate private repository. This repository only publishes the results.

```text
infra-console (private)
    └── Build / Test / Image inspection / Registry push by digest / Promotion

infra-deploy (public)
    └── Image signing / Release notes / Installation / Deployment
```

Releases are published by an automated release process after the image has been promoted. This repository contains no workflow that builds Console packages or images, and none that modifies published releases or their assets.

## Image Signatures

The Console image index and each platform image (`linux/amd64`, `linux/arm64`) are signed with Sigstore keyless signing by this repository's release signing workflow. A version tag is added to an image only after all three signatures have been verified, and a release is published only for such a promoted image.

- Use the digest from the release notes to pull exactly the published image: `docker pull ghcr.io/inframeshlabs/infra-console@sha256:<digest>`.
- A step-by-step guide for verifying the signatures yourself is being prepared and will be added to this page.

## Release Notes

Release notes are written in English and describe only what users need to install, configure and upgrade:

- New features and changes visible to users
- Supported image platforms
- Installation and upgrade notes
- Known limitations
- For releases that support Active-Passive HA: the minimum `inframesh-node` SDK version for OUTBOUND Nodes (0.1.13), whether both Consoles must be stopped for the upgrade (always, for any version change), and the HA constraints in [High Availability](console/high-availability.md#known-constraints)

Public release notes do not include links to private repositories, internal issues or pull requests, private infrastructure details, credentials, or internal build paths.

## Language

README, installation guides, upgrade guides, release notes and all other public documentation in this repository are written in English.
