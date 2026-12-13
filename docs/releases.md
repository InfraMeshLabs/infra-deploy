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

### Verifying Image Signatures

You can verify a signed release yourself. No GitHub account, registry login or access to any InfraMesh repository is needed - the image, the signatures and the Sigstore transparency log are public.

> **Status:** no Docker release has been signed by the release signing workflow yet, and the public signature repository below does not exist yet. The steps below match the signing policy, but they have not yet been run anonymously against a published release. Images up to and including **0.3.0** are not signed (see [Images Without Signatures](#images-without-signatures)).

#### 1. Prepare

- [Cosign](https://docs.sigstore.dev/cosign/system_config/installation/) v3. The release signing workflow uses Cosign v3.1.6; other versions have not been tested.
- Docker with the `buildx` plugin (included in Docker Desktop and current Docker Engine packages), to list the platform images.
- The image digest from the release notes. A Docker release lists it in its **Docker Image** section:

  ```text
  ghcr.io/inframeshlabs/infra-console:<version>
  ghcr.io/inframeshlabs/infra-console@sha256:<index-digest>
  ```

Signatures are not stored next to the image. They are kept in a separate public repository, `ghcr.io/inframeshlabs/infra-console-signatures`, so Cosign must be told where to look:

```bash
export COSIGN_REPOSITORY=ghcr.io/inframeshlabs/infra-console-signatures
IMAGE=ghcr.io/inframeshlabs/infra-console
INDEX_DIGEST=sha256:<index-digest>   # from the release notes
```

Every signature must come from exactly this signer. Use the exact values below - do not use `--certificate-identity-regexp` or any prefix match, which would also accept signatures from other workflows or branches:

| Certificate field | Value |
| --- | --- |
| Identity | `https://github.com/InfraMeshLabs/infra-deploy/.github/workflows/release-sign.yml@refs/heads/main` |
| OIDC issuer | `https://token.actions.githubusercontent.com` |
| Workflow repository | `InfraMeshLabs/infra-deploy` |
| Workflow ref | `refs/heads/main` |
| Workflow trigger | `workflow_dispatch` |

#### 2. Verify the image index

The image index is what the version tag points to. Verify it by digest, never by tag - a tag is a movable name, a digest identifies exact content:

```bash
cosign verify \
  --certificate-identity "https://github.com/InfraMeshLabs/infra-deploy/.github/workflows/release-sign.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  --certificate-github-workflow-repository "InfraMeshLabs/infra-deploy" \
  --certificate-github-workflow-ref "refs/heads/main" \
  --certificate-github-workflow-trigger "workflow_dispatch" \
  "$IMAGE@$INDEX_DIGEST"
```

The command must exit with status 0 and report that the signature was verified against the transparency log and the certificate identity. Any other result means the image is not verified.

#### 3. Verify the platform images

The index signature covers the index document - the list of platform images and their digests. Docker pulls the platform image for your machine (`linux/amd64` or `linux/arm64`), and each platform image carries its own signature. Verify both, or at least the one you run.

List the platform image digests of the verified index:

```bash
docker buildx imagetools inspect "$IMAGE@$INDEX_DIGEST"
```

The `Manifests` section lists one entry per platform (`linux/amd64` and `linux/arm64`) with its `Name: ...@sha256:<platform-digest>`. Verify each platform digest with the same signer values:

```bash
PLATFORM_DIGEST=sha256:<platform-digest>   # repeat for linux/amd64 and linux/arm64
cosign verify \
  --certificate-identity "https://github.com/InfraMeshLabs/infra-deploy/.github/workflows/release-sign.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  --certificate-github-workflow-repository "InfraMeshLabs/infra-deploy" \
  --certificate-github-workflow-ref "refs/heads/main" \
  --certificate-github-workflow-trigger "workflow_dispatch" \
  "$IMAGE@$PLATFORM_DIGEST"
```

#### 4. Pull by digest

1. Check that `INDEX_DIGEST` is exactly the digest in the release notes, and that the tag still points to it:

   ```bash
   docker buildx imagetools inspect "$IMAGE:<version>"
   ```

   The `Digest:` line must equal `INDEX_DIGEST`. Published version tags are never moved, so a different digest means something is wrong.

2. Pull the verified digest, not the tag:

   ```bash
   docker pull "$IMAGE@$INDEX_DIGEST"
   ```

   `docker pull $IMAGE:<version>` resolves the tag at the moment of the pull. `docker pull $IMAGE@$INDEX_DIGEST` always fetches the exact content you verified. To use the verified image with Docker Compose, set the image reference in `console/docker-compose.yml` to `ghcr.io/inframeshlabs/infra-console@sha256:<index-digest>`.

If any step fails - a signature cannot be verified, the signer values differ, the tag points to another digest, or the digest differs from the release notes - do not use the image.

### Images Without Signatures

Images up to and including **0.3.0** (`0.3.0`, `0.2.4`, `0.2.3`, `0.2.2` and `latest`, which points to 0.3.0) were published before image signing was introduced. They have no signatures, the steps above do not apply to them, and they will not be signed afterwards. Only the release that introduces image signing and later releases can be verified this way.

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
