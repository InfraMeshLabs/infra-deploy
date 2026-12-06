#!/usr/bin/env bash
# 고정 버전 crane / cosign(linux amd64)을 받아 승인된 SHA-256으로 확인하고 PATH에 넣는다. 버전 / Hash는 이 파일에만 둔다.
#   Usage: install-tools.sh crane [cosign]
# cosign SHA-256 승인 절차(공급망, docs/release-integrity-roadmap.md §11.10): 두 독립 경로가 같은 값일 때만 바꾼다 -
#   (1) GitHub Release API의 Asset digest, (2) 이전에 승인된 cosign으로 검증한 Sigstore 서명 cosign_checksums.txt.
# 이 Script는 checksums 파일을 cosign으로 검증하지 않는다(같은 도구를 믿는 순환) - 고정 Hash 비교만 한다.
set -euo pipefail

CRANE_VERSION=v0.22.1
CRANE_SHA256=0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0
COSIGN_VERSION=v3.1.6
COSIGN_SHA256=318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6

fail() { echo "::error::$*" >&2; exit 1; }
bin="${RUNNER_TEMP:?}/bin"
mkdir -p "$bin"
for tool in "$@"; do
  case "$tool" in
    crane)
      curl -fsSL -o "$RUNNER_TEMP/crane.tgz" \
        "https://github.com/google/go-containerregistry/releases/download/$CRANE_VERSION/go-containerregistry_Linux_x86_64.tar.gz"
      echo "$CRANE_SHA256  $RUNNER_TEMP/crane.tgz" | sha256sum --check --strict - >/dev/null || fail "crane SHA-256 mismatch"
      tar -xzf "$RUNNER_TEMP/crane.tgz" -C "$bin" crane ;;
    cosign)
      curl -fsSL -o "$bin/cosign" "https://github.com/sigstore/cosign/releases/download/$COSIGN_VERSION/cosign-linux-amd64"
      echo "$COSIGN_SHA256  $bin/cosign" | sha256sum --check --strict - >/dev/null || fail "cosign SHA-256 mismatch"
      chmod +x "$bin/cosign"
      "$bin/cosign" version 2>/dev/null | grep -qE "^GitVersion: +$COSIGN_VERSION$" || fail "cosign version is not $COSIGN_VERSION" ;;
    *) fail "unknown tool $tool" ;;
  esac
done
echo "$bin" >> "$GITHUB_PATH"
