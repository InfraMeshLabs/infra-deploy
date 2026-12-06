#!/usr/bin/env python3
"""Phase 5 PoC: exact Fulcio certificate identity check (stdlib only, no output of cert content).

usage: check_cert.py <bundle.sigstore.json> <expected.json>
expected.json: {"san_uri": "...", "ext": {"1.3.6.1.4.1.57264.1.8": "...", ...}, "absent": ["..."]}
Every listed extension must match exactly; every "absent" OID must be missing.
Prints only PASS / FAIL with OID names (values are public anyway, but not echoed).
"""
import base64
import json
import sys

SAN_OID = "2.5.29.17"


def tlv(buf, i):
    tag = buf[i]
    n = buf[i + 1]
    i += 2
    if n & 0x80:
        k = n & 0x7F
        if k == 0 or k > 4:
            raise ValueError("bad DER length")
        n = int.from_bytes(buf[i:i + k], "big")
        i += k
    if i + n > len(buf):
        raise ValueError("truncated DER")
    return tag, buf[i:i + n], i + n


def children(buf):
    i, out = 0, []
    while i < len(buf):
        tag, val, i = tlv(buf, i)
        out.append((tag, val))
    return out


def oid_str(b):
    parts, v = [], 0
    for x in b:
        v = (v << 7) | (x & 0x7F)
        if not x & 0x80:
            parts.append(v)
            v = 0
    first = min(parts[0] // 40, 2)
    return ".".join(map(str, [first, parts[0] - 40 * first] + parts[1:]))


def extensions(cert_der):
    _, cert, _ = tlv(cert_der, 0)
    _, tbs = children(cert)[0]
    ext = {}
    for tag, val in children(tbs):
        if tag != 0xA3:  # [3] extensions
            continue
        _, seq, _ = tlv(val, 0)
        for _, e in children(seq):
            parts = children(e)
            oid = oid_str(parts[0][1])
            if oid in ext:
                raise ValueError("duplicate extension " + oid)
            ext[oid] = parts[-1][1]  # OCTET STRING content (critical flag skipped)
    return ext


def der_string(b):
    tag, val, end = tlv(b, 0)
    if tag != 0x0C or end != len(b):  # UTF8String, whole value
        raise ValueError("not a DER UTF8String")
    return val.decode("utf-8")


def san_values(b):
    _, seq, _ = tlv(b, 0)
    return [(tag, val.decode("utf-8")) for tag, val in children(seq)]


def check(cert_der, expected):
    ext = extensions(cert_der)
    errors = []
    san = san_values(ext.get(SAN_OID, b"\x30\x00"))
    if san != [(0x86, expected["san_uri"])]:  # exactly one URI SAN
        errors.append("SAN")
    for oid, want in expected["ext"].items():
        try:
            got = der_string(ext[oid]) if oid in ext else None
        except ValueError:
            got = None
        if got != want:
            errors.append(oid)
    errors += [oid for oid in expected.get("absent", []) if oid in ext]
    return errors


def main():
    bundle = json.load(open(sys.argv[1], encoding="utf-8"))
    expected = json.load(open(sys.argv[2], encoding="utf-8"))
    vm = bundle["verificationMaterial"]
    if "certificate" in vm:
        raw = vm["certificate"]["rawBytes"]
    else:
        chain = vm["x509CertificateChain"]["certificates"]
        raw = chain[0]["rawBytes"]
    errors = check(base64.b64decode(raw, validate=True), expected)
    if errors:
        print("cert-identity: FAIL " + " ".join(errors))
        return 1
    print("cert-identity: PASS (%d extensions + SAN)" % len(expected["ext"]))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, IndexError, ValueError, UnicodeDecodeError) as exc:
        print("cert-identity: FAIL malformed (%s)" % type(exc).__name__)
        sys.exit(1)
