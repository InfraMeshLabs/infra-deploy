"""Self-check for check_cert.py with a synthetic DER certificate (python3 -I test_check_cert.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_cert as cc  # noqa: E402


def der(tag, body):
    n = len(body)
    ln = bytes([n]) if n < 128 else bytes([0x82]) + n.to_bytes(2, "big")
    return bytes([tag]) + ln + body


def oid(s):
    p = [int(x) for x in s.split(".")]
    out = bytes([40 * p[0] + p[1]])
    for v in p[2:]:
        enc = [v & 0x7F]
        v >>= 7
        while v:
            enc.insert(0, 0x80 | (v & 0x7F))
            v >>= 7
        out += bytes(enc)
    return der(0x06, out)


def ext(o, value_der, critical=False):
    crit = der(0x01, b"\xff") if critical else b""
    return der(0x30, oid(o) + crit + der(0x04, value_der))


def cert(exts):
    tbs = der(0x30, der(0x02, b"\x01") + der(0xA3, der(0x30, b"".join(exts))))
    return der(0x30, tbs + der(0x30, b"") + der(0x03, b"\x00"))


SAN = "https://github.com/O/R/.github/workflows/p.yml@refs/heads/b"
REPO = "1.3.6.1.4.1.57264.1.15"
EXP = {"san_uri": SAN, "ext": {REPO: "123"}, "absent": ["1.3.6.1.4.1.57264.1.23"]}
san = ext("2.5.29.17", der(0x30, der(0x86, SAN.encode())), critical=True)
good = cert([san, ext(REPO, der(0x0C, b"123"))])

assert cc.check(good, EXP) == []
assert cc.check(cert([san, ext(REPO, der(0x0C, b"124"))]), EXP) == [REPO]
assert cc.check(cert([san]), EXP) == [REPO]
assert cc.check(cert([san, ext(REPO, der(0x13, b"123"))]), EXP) == [REPO]  # wrong string type
two_san = ext("2.5.29.17", der(0x30, der(0x86, SAN.encode()) + der(0x86, b"x")))
assert cc.check(cert([two_san, ext(REPO, der(0x0C, b"123"))]), EXP) == ["SAN"]
env = ext("1.3.6.1.4.1.57264.1.23", der(0x0C, b"prod"))
assert cc.check(cert([san, ext(REPO, der(0x0C, b"123")), env]), EXP) == ["1.3.6.1.4.1.57264.1.23"]
# 1.24 Token Subject: immutable sub 형식은 정확히 일치할 때만 통과(legacy 형식 / ID 불일치 / prefix 거부)
SUB = "1.3.6.1.4.1.57264.1.24"
IMM = "repo:O@1/R@123:ref:refs/heads/b"
sub_cert = cert([san, ext(REPO, der(0x0C, b"123")), ext(SUB, der(0x0C, IMM.encode()))])
assert cc.check(sub_cert, {**EXP, "ext": {REPO: "123", SUB: IMM}}) == []
assert cc.check(sub_cert, {**EXP, "ext": {REPO: "123", SUB: "repo:O/R:ref:refs/heads/b"}}) == [SUB]
assert cc.check(sub_cert, {**EXP, "ext": {REPO: "123", SUB: "repo:O@2/R@123:ref:refs/heads/b"}}) == [SUB]
assert cc.check(sub_cert, {**EXP, "ext": {REPO: "123", SUB: "repo:O@1/R@123"}}) == [SUB]
try:
    cc.extensions(cert([san, san]))
    raise AssertionError("duplicate extension accepted")
except ValueError:
    pass
print("check_cert self-test: PASS")
