"""signature_gate.py 로컬 시나리오 테스트(D51 / D54 / D55, R22 / R25~R29). crane / cosign / gh는 이 파일의 가짜(JSON State)로 바꿔 끼운다.

    python3 .github/docker-publish/test_signature_gate.py

Registry / Sigstore / GitHub에 아무것도 요청하지 않는다. 서명은 합성 인증서(DER) + 합성 Bundle이고 암호 검증은 가짜 cosign이 State로 흉내 낸다.
저장 형식은 Phase 6B 로컬 실측(cosign v3.1.6, COSIGN_REPOSITORY → 서명 저장소의 Referrers Tag Schema)과 같은 모양이다.
"""
import base64, copy, hashlib, json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GATE, POLICY = os.path.join(HERE, 'signature_gate.py'), os.path.join(HERE, 'signing-policy.json')
POL = json.load(open(POLICY))
IMAGE, SIGREPO, P = POL['image'], POL['signatureRepository'], '1.3.6.1.4.1.57264.1'
BUNDLE, PRED = 'application/vnd.dev.sigstore.bundle.v0.3+json', 'https://sigstore.dev/cosign/sign/v1'
SECRET = 'PRIVATE-MARKER-c0ffee'    # 가짜 도구의 stderr / API 응답에 섞는다 - 출력에 나오면 실패(R23 / R30)
IDENTITY = f'https://github.com/{POL["repository"]}/{POL["workflow"]}@{POL["ref"]}'
SUBJECT = f'{POL["oidcSubjectConfig"]["sub_claim_prefix"]}:ref:{POL["ref"]}'
SIGNER_SHA, RUN_ID = 'a' * 40, 123
CODE = {POL['workflow']: b'name: Release Sign\n', '.github/release-sign/signature_gate.py': b'# gate\n'}
# R33 Marker: 로컬 registry:2 실측(crane v0.22.1 append --oci-empty-base -f <1024 Byte 0>) - 두 번 Push해도 같은 Digest(sha256:3cbe5d5a…)
MARKER = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json","config":{"mediaType":"application/vnd.oci.image.config.v1+json","size":233,"digest":"sha256:11ca5a3e0512e736790815a5fb6fb8f8d1694f6c279cf0b794e716712c05ebce"},"layers":[{"mediaType":"application/vnd.oci.image.layer.v1.tar+gzip","size":39,"digest":"sha256:89732bc7504122601f40269fc9ddfb70982e633ea9caf641ae45736f2846b004"}]}'


def sha(b):
    return 'sha256:' + hashlib.sha256(b).hexdigest()


# ---- 가짜 도구 ----
def load():
    return json.load(open(os.environ['FAKE_STATE']))


def save(st):
    json.dump(st, open(os.environ['FAKE_STATE'], 'w'))


def repo_of(st, name):
    return st['repos'].get(name)


def fake_crane(argv):
    st = load(); st['calls'].append('crane ' + ' '.join(argv)); save(st)
    if argv[0] == 'append':    # prepare(R33): Marker Push만 흉내 낸다
        assert argv[1:4] == ['--oci-empty-base', '-f', argv[3]] and argv[4] == '-t' and open(argv[3], 'rb').read() == bytes(1024), argv
        name, _, tag = argv[5].rpartition(':')
        if os.environ.get('FAKE_PUSH_DENIED') == name: sys.stderr.write(f'DENIED: permission_denied: write_package {SECRET}\n'); sys.exit(1)
        r = st['repos'].setdefault(name, {'tags': {}, 'manifests': {}, 'blobs': {}}); r['tags'][tag] = put(r, 'manifests', os.environ.get('FAKE_MARKER_BYTES', '').encode() or MARKER); save(st); sys.exit(0)
    cmd, ref = argv[0], argv[1]
    if os.environ.get('FAKE_CRANE_FAIL') and os.environ['FAKE_CRANE_FAIL'] in ref:
        sys.stderr.write(f'GET https://ghcr.io/v2/x: unexpected status code 500 {SECRET}\n'); sys.exit(1)
    name, at, d = ref.partition('@')
    if not at: name, _, tag = ref.rpartition(':')
    if os.environ.get('FAKE_DENIED') == name: sys.stderr.write(f'DENIED: requested access to the resource is denied {SECRET}\n'); sys.exit(1)
    r = repo_of(st, name)
    if r is None and os.environ.get('FAKE_MISSING_REPO_AS_MANIFEST_UNKNOWN'): sys.stderr.write('MANIFEST_UNKNOWN: manifest unknown\n'); sys.exit(1)    # registry:2
    if r is None: sys.stderr.write('NAME_UNKNOWN: repository name not known to registry\n'); sys.exit(1)
    if not at: d = r['tags'].get(tag)
    store = r['blobs'] if cmd == 'blob' else r['manifests']
    if not d or d not in store: sys.stderr.write('MANIFEST_UNKNOWN: manifest unknown\n' if cmd == 'manifest' else 'BLOB_UNKNOWN\n'); sys.exit(1)
    sys.stdout.buffer.write(base64.b64decode(store[d])); sys.exit(0)


def bundles_for(st, d):
    r = repo_of(st, os.environ.get('COSIGN_REPOSITORY') or IMAGE)
    idx = r and r['tags'].get('sha256-' + d[7:])
    if not idx: return []
    out = []
    for e in json.loads(base64.b64decode(r['manifests'][idx]))['manifests']:
        m = json.loads(base64.b64decode(r['manifests'][e['digest']]))
        out.append(base64.b64decode(r['blobs'][m['layers'][0]['digest']]))
    return out


def fake_ok(st, raw, flags, hexd):
    """가짜 암호 검증: Bundle Byte가 crypto_ok에 있고 cosign이 보는 SAN / Issuer / Statement Digest가 맞는가."""
    b = json.loads(raw)
    stmt = json.loads(base64.b64decode(b['dsseEnvelope']['payload']))
    return (sha(raw) in st['crypto_ok'] and b['_san'] == flags['--certificate-identity'] and b['_issuer'] == flags['--certificate-oidc-issuer']
            and stmt['subject'][0]['digest']['sha256'] == hexd)


def fake_cosign(argv):
    st = load(); st['calls'].append(f'cosign[{os.environ.get("COSIGN_REPOSITORY", "")}] ' + ' '.join(argv)); save(st)
    if argv[0] == 'version': print('GitVersion:    v3.1.6'); sys.exit(0)
    if argv[0] == 'verify-blob-attestation':
        flags = dict(zip(argv[1::2], argv[2::2]))
        assert flags['--type'] == PRED and flags['--digestAlg'] == 'sha256', argv
        sys.exit(0 if fake_ok(st, open(flags['--bundle'], 'rb').read(), flags, flags['--digest']) else 1)
    ref = argv[-1]; d = ref.split('@')[1]
    if argv[0] == 'verify':
        if os.environ.get('FAKE_COSIGN_NET'): sys.stderr.write(f'Error: dial tcp: {SECRET}\n'); sys.exit(1)
        flags = dict(zip(argv[1:-1:2], argv[2:-1:2]))
        sigs = bundles_for(st, d)
        if not sigs:
            if os.environ.get('FAKE_COSIGN_ELSEWHERE'): sys.exit(0)    # Referrers API 등 Gate가 읽지 않는 위치에서 찾은 경우
            sys.stderr.write('Error: no signatures found\n'); sys.exit(10)
        sys.exit(0 if any(fake_ok(st, raw, flags, d[7:]) for raw in sigs) else 1)
    if argv[0] == 'sign':
        assert argv[1:-1] == ['--yes'], argv
        if os.environ.get('FAKE_SIGN_FAIL'): sys.stderr.write(f'Error: signing failed after rekor upload {SECRET}\n'); sys.exit(1)
        attach(st, d, repo=os.environ.get('COSIGN_REPOSITORY') or IMAGE, **json.loads(os.environ.get('FAKE_SIGN_KIND', '{}'))); save(st); sys.exit(0)
    raise SystemExit(f'fake cosign: unsupported {argv}')


def fake_gh(argv):
    st = load(); st['calls'].append('gh ' + ' '.join(argv)); save(st)
    if os.environ.get('FAKE_GH_FAIL'): sys.stderr.write(f'HTTP 403: {SECRET}\n'); sys.exit(1)
    path = argv[-1]
    if path == f'repos/{POL["repository"]}/actions/oidc/customization/sub': print(json.dumps(st['oidc'])); sys.exit(0)
    if path.startswith(f'repos/{POL["repository"]}/actions/runs/'):
        r = st['runs'].get(path.rsplit('/', 1)[1])
        if r is None: sys.stderr.write('HTTP 404\n'); sys.exit(1)
        print(json.dumps(r)); sys.exit(0)
    if '/contents/' in path:
        f, _, ref = path.split('/contents/', 1)[1].partition('?ref=')
        files = st['code'].get(ref, {})
        if '-H' not in argv and any(k.startswith(f + '/') for k in files):    # 폴더 목록(Contents API)
            names = {(('dir', f + '/' + k[len(f) + 1:].split('/')[0]) if '/' in k[len(f) + 1:] else ('file', k)) for k in files if k.startswith(f + '/')}
            print(json.dumps([{'type': t, 'path': n, 'name': n.rsplit('/', 1)[1]} for t, n in sorted(names)])); sys.exit(0)
        body = files.get(f)
        if body is None: sys.stderr.write('HTTP 404\n'); sys.exit(1)
        sys.stdout.buffer.write(base64.b64decode(body)); sys.exit(0)
    raise SystemExit(f'fake gh: unsupported {argv}')


# ---- 합성 Image / 인증서 / Bundle ----
def der(tag, body):
    n = len(body)
    return bytes([tag]) + (bytes([n]) if n < 128 else bytes([0x82]) + n.to_bytes(2, 'big')) + body


def oid(s):
    p = [int(x) for x in s.split('.')]
    out = bytes([40 * p[0] + p[1]])
    for v in p[2:]:
        enc = [v & 0x7F]; v >>= 7
        while v: enc.insert(0, 0x80 | (v & 0x7F)); v >>= 7
        out += bytes(enc)
    return der(0x06, out)


def good_ext():
    return {f'{P}.8': POL['issuer'], f'{P}.9': IDENTITY, f'{P}.10': SIGNER_SHA, f'{P}.11': 'github-hosted',
            f'{P}.12': f'https://github.com/{POL["repository"]}', f'{P}.13': SIGNER_SHA, f'{P}.14': POL['ref'], f'{P}.15': POL['repositoryId'],
            f'{P}.16': f'https://github.com/{POL["owner"]}', f'{P}.17': POL['ownerId'], f'{P}.18': IDENTITY, f'{P}.19': SIGNER_SHA,
            f'{P}.20': POL['trigger'], f'{P}.21': f'https://github.com/{POL["repository"]}/actions/runs/{RUN_ID}/attempts/1',
            f'{P}.22': 'public', f'{P}.24': SUBJECT}


def cert_der(san, ext):
    exts = [der(0x30, oid('2.5.29.17') + der(0x04, der(0x30, der(0x86, san.encode()))))]
    exts += [der(0x30, oid(o) + der(0x04, der(0x0C, v.encode()))) for o, v in ext.items()]
    return der(0x30, der(0x30, der(0x02, b'\x01') + der(0xA3, der(0x30, b''.join(exts)))) + der(0x30, b'') + der(0x03, b'\x00'))


def put(r, kind, data):
    d = sha(data); r[kind][d] = base64.b64encode(data).decode(); return d


def attach(st, target, repo=SIGREPO, san=IDENTITY, ext=None, drop=(), stmt_digest=None, crypto=True, tlog=True, subject_digest=None):
    """cosign v3.1.6 저장 형식(COSIGN_REPOSITORY): 서명 저장소에 Bundle Blob → subject 붙은 Manifest → Tag Schema Index(sha256-<hex>)."""
    r = st['repos'].setdefault(repo, {'tags': {}, 'manifests': {}, 'blobs': {}})
    e = {**good_ext(), **(ext or {})}
    for o in drop: e.pop(o, None)
    stmt = {'_type': 'https://in-toto.io/Statement/v1', 'predicateType': PRED, 'predicate': {},
            'subject': [{'digest': {'sha256': (stmt_digest or target)[7:]}, 'annotations': {}}]}
    bundle = {'mediaType': BUNDLE, 'verificationMaterial': {'certificate': {'rawBytes': base64.b64encode(cert_der(san, e)).decode()},
              'tlogEntries': [{'logIndex': '1', 'inclusionProof': {'logIndex': '1'}}] if tlog else []},
              'dsseEnvelope': {'payloadType': 'application/vnd.in-toto+json', 'payload': base64.b64encode(json.dumps(stmt).encode()).decode(),
                               'signatures': [{'sig': 'eA=='}]},
              '_san': san, '_issuer': e.get(f'{P}.8')}
    b = json.dumps(bundle).encode(); bd = put(r, 'blobs', b)
    if crypto: st['crypto_ok'].append(sha(b))
    m = {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'artifactType': BUNDLE,
         'config': {'mediaType': 'application/vnd.oci.empty.v1+json', 'digest': sha(b'{}'), 'size': 2},
         'layers': [{'mediaType': BUNDLE, 'digest': bd, 'size': len(b)}],
         'subject': {'mediaType': 'application/vnd.oci.image.index.v1+json', 'digest': subject_digest or target, 'size': 1}}
    md = put(r, 'manifests', json.dumps(m).encode())
    tag = 'sha256-' + target[7:]
    idx = json.loads(base64.b64decode(r['manifests'][r['tags'][tag]])) if tag in r['tags'] else \
        {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json', 'manifests': []}
    idx['manifests'].append({'mediaType': m['mediaType'], 'digest': md, 'size': 1, 'artifactType': BUNDLE})
    r['tags'][tag] = put(r, 'manifests', json.dumps(idx).encode())


def new_state(extra_platform=False, sigrepo_exists=True, prepared=True, marker=MARKER):
    img = {'tags': {}, 'manifests': {}, 'blobs': {}}
    st = {'repos': {IMAGE: img}, 'calls': [], 'crypto_ok': [], 'oidc': copy.deepcopy(POL['oidcSubjectConfig']),
          'runs': {str(RUN_ID): {'id': RUN_ID, 'path': POL['workflow'], 'head_sha': SIGNER_SHA, 'event': POL['trigger'], 'head_branch': 'main',
                                 'run_attempt': 1, 'repository': {'id': int(POL['repositoryId'])}}},
          'code': {SIGNER_SHA: {f: base64.b64encode(b).decode() for f, b in CODE.items()}}}
    if sigrepo_exists:
        r = st['repos'][SIGREPO] = {'tags': {}, 'manifests': {}, 'blobs': {}}
        if prepared: r['tags']['signature-repository'] = put(r, 'manifests', marker)
    plats = {}
    for arch in ['amd64', 'arm64'] + (['s390x'] if extra_platform else []):
        plats[f'linux/{arch}'] = put(img, 'manifests', json.dumps({'schemaVersion': 2, 'arch': arch}).encode())
    idx = {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
           'manifests': [{'mediaType': 'application/vnd.oci.image.manifest.v1+json', 'digest': d, 'size': 1,
                          'platform': {'os': 'linux', 'architecture': p.split('/')[1]}} for p, d in plats.items()]}
    st['index'] = put(img, 'manifests', json.dumps(idx).encode())
    img['tags']['1.2.3'] = st['index']
    st['platforms'] = {k: v for k, v in plats.items() if k in ('linux/amd64', 'linux/arm64')}
    return st


class Env:
    def __init__(self, st):
        self.d = tempfile.mkdtemp(); self.state = os.path.join(self.d, 'state.json'); json.dump(st, open(self.state, 'w'))
        bindir = os.path.join(self.d, 'bin'); os.makedirs(bindir)
        for tool in ('crane', 'cosign', 'gh'):
            p = os.path.join(bindir, tool)
            open(p, 'w').write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.abspath(__file__)}" --fake-{tool} "$@"\n'); os.chmod(p, 0o755)
        self.targets = os.path.join(self.d, 'targets.json')
        json.dump({'version': '1.2.3', 'commit': 'b' * 40, 'index': st['index'], 'platforms': st['platforms']}, open(self.targets, 'w'))
        self.code_policy = os.path.join(self.d, 'code.json')
        json.dump({'schema': 'signer-code-policy/1', 'note': 'test', 'repository': POL['repository'], 'workflow': POL['workflow'],
                   'files': {f: hashlib.sha256(b).hexdigest() for f, b in CODE.items()}}, open(self.code_policy, 'w'))
        self.event = os.path.join(self.d, 'event.json'); json.dump({'repository': {'visibility': 'public'}}, open(self.event, 'w'))
        self.home = os.path.join(self.d, 'home'); os.makedirs(self.home)
        self.env = {'PATH': f'{bindir}:{os.environ["PATH"]}', 'FAKE_STATE': self.state, 'HOME': self.home,
                    'GITHUB_EVENT_PATH': self.event, 'GITHUB_REPOSITORY': POL['repository'], 'GITHUB_REPOSITORY_ID': POL['repositoryId'],
                    'GITHUB_REPOSITORY_OWNER_ID': POL['ownerId'], 'GITHUB_REF': POL['ref'], 'GITHUB_EVENT_NAME': POL['trigger'],
                    'GITHUB_WORKFLOW_REF': f'{POL["repository"]}/{POL["workflow"]}@{POL["ref"]}', 'RUNNER_ENVIRONMENT': 'github-hosted'}

    def st(self):
        return json.load(open(self.state))

    def run(self, *args, **env):
        p = subprocess.run([sys.executable, '-I', GATE, *args], capture_output=True, text=True, env={**self.env, **env})
        out = p.stdout + p.stderr
        OUTPUTS.append((p.returncode, out))
        return p.returncode, out

    def require(self, code=True, **env):
        return self.run('require', POLICY, self.targets, *(['--code-policy', self.code_policy] if code else []), **env)

    def sign(self, approve=False, **env):
        return self.run('sign', POLICY, self.targets, *(['--approve-new'] if approve else []), **env)

    def signs(self):
        return [c for c in self.st()['calls'] if c.startswith('cosign[') and '] sign ' in c]


OUTPUTS = []


def expect(cond, label, out=''):
    if not cond:
        print(f'FAIL {label}\n{out}'); sys.exit(1)
    print(f'ok   {label}')


def all_signed(st, **kw):
    attach(st, st['index'], **kw)
    for d in st['platforms'].values(): attach(st, d, **kw)
    return st


def state_line(out, role, state):
    return any(l.startswith(f'signature {role} ') and l.endswith(f': {state}') for l in out.splitlines())


def main():
    # ---- require: 정상 / 누락 / 부분 ----
    e = Env(all_signed(new_state())); rc, o = e.require()
    expect(rc == 0 and all(state_line(o, r, 'VALID') for r in ('index', 'linux/amd64', 'linux/arm64')) and 'all 3 required signatures valid' in o,
           'require: index + 2 platform signatures valid (signature package, code policy) -> pass', o)
    calls = e.st()['calls']
    expect(not e.signs() and sum(' verify ' in f' {c} ' and '] verify ' in c for c in calls) == 3
           and sum('verify-blob-attestation' in c for c in calls) == 3, 'require: never signs; one image verify + one per-bundle verify per target', o)
    expect(all(c.startswith(f'cosign[{SIGREPO}]') for c in calls if c.startswith('cosign[')), 'D51: every cosign call uses the policy signature repository', o)
    e = Env(all_signed(new_state())); rc, o = e.require(COSIGN_REPOSITORY='ghcr.io/evil/elsewhere')
    expect(rc == 0 and all(c.startswith(f'cosign[{SIGREPO}]') for c in e.st()['calls'] if c.startswith('cosign[')),
           'D51: an inherited COSIGN_REPOSITORY cannot redirect the signature lookup', o)
    st = new_state(); attach(st, st['index']); e = Env(st); rc, o = e.require()
    expect(rc == 1 and state_line(o, 'index', 'VALID') and state_line(o, 'linux/amd64', 'NONE') and state_line(o, 'linux/arm64', 'NONE')
           and 'promotion blocked' in o, 'require: index signed, platforms missing -> blocked (NONE x2)', o)
    st = new_state(); attach(st, st['index']); attach(st, st['platforms']['linux/amd64']); e = Env(st); rc, o = e.require()
    expect(rc == 1 and state_line(o, 'linux/arm64', 'NONE'), 'require: one platform unsigned -> blocked', o)
    e = Env(new_state()); rc, o = e.require()
    expect(rc == 1 and o.count(': NONE') == 3, 'require: unsigned version -> docker promotion blocked', o)

    # ---- D51 / R27: 저장소 분리 ----
    st = new_state(); all_signed(st, repo=IMAGE); e = Env(st); rc, o = e.require()
    expect(rc == 1 and o.count(': NONE') == 3, 'D51: signatures stored in the image package (same-package style) are not used', o)
    st = new_state(); all_signed(st, repo='ghcr.io/inframeshlabs/other-signatures'); e = Env(st); rc, o = e.require()
    expect(rc == 1 and o.count(': NONE') == 3, 'D51: signatures in another signature package are not used', o)
    other = 'sha256:' + '9' * 64
    st = new_state(); attach(st, other); r = st['repos'][SIGREPO]
    for t in [st['index'], *st['platforms'].values()]: r['tags']['sha256-' + t[7:]] = r['tags']['sha256-' + other[7:]]    # 다른 Digest의 서명 목록 복사
    e = Env(st); rc, o = e.require()
    expect(rc == 1 and o.count(': INVALID') == 3, 'R27: signatures of another image digest copied into the listing -> INVALID', o)
    st = new_state(); all_signed(st, subject_digest=other); e = Env(st); rc, o = e.require()
    expect(rc == 1 and o.count(': INVALID') == 3, 'R27: referrer manifest subject is another digest -> INVALID', o)
    st = all_signed(new_state()); e = Env(st)
    t = json.load(open(e.targets)); st2 = e.st(); st2['repos'][IMAGE]['manifests'].pop(t['platforms']['linux/arm64']); json.dump(st2, open(e.state, 'w'))
    rc, o = e.require()
    expect(rc == 1 and 'not in the image repository' in o and not any(c.startswith('cosign[') for c in e.st()['calls']),
           'R27: a digest that is not in the image repository is rejected before signatures are looked at (cosign alone would accept it)', o)
    for label, mut in {'same repository for image and signatures': lambda p: p.update({'signatureRepository': p['image']}),
                       'signature repository outside ghcr.io': lambda p: p.update({'signatureRepository': 'docker.io/x/y'}),
                       'missing signature repository': lambda p: p.pop('signatureRepository')}.items():
        e = Env(new_state()); pol = json.load(open(POLICY)); mut(pol); pp = os.path.join(e.d, 'pol.json'); json.dump(pol, open(pp, 'w'))
        rc, o = e.run('require', pp, e.targets)
        expect(rc == 1 and 'signing policy' in o and not e.st()['calls'], f'policy: {label} -> rejected before any call', o)

    # ---- D55: 공존 / 위반 ----
    cases = {'legacy subject (D47)': {'ext': {f'{P}.24': f'repo:{POL["repository"]}:ref:{POL["ref"]}'}},
             'wrong owner id in immutable subject': {'ext': {f'{P}.24': SUBJECT.replace(POL['ownerId'], '1')}},
             'prefix-only subject': {'ext': {f'{P}.24': POL['oidcSubjectConfig']['sub_claim_prefix']}},
             'wrong issuer extension': {'ext': {f'{P}.8': 'https://accounts.google.com'}},
             'recreated repository (other repository id)': {'ext': {f'{P}.15': '42'}},
             'other workflow trigger': {'ext': {f'{P}.20': 'push'}},
             'deployment environment present': {'ext': {f'{P}.23': 'prod'}},
             'signer sha mismatch (1.10 / 1.13 / 1.19)': {'ext': {f'{P}.13': 'c' * 40}},
             'run uri of another repository': {'ext': {f'{P}.21': 'https://github.com/x/y/actions/runs/1/attempts/1'}},
             'statement subject is another digest': {'stmt_digest': other},
             'no transparency log entry': {'tlog': False},
             'bundle fails its own crypto check (forged copy)': {'crypto': False},
             'Phase 5 PoC identity': {'san': IDENTITY.replace('release-sign.yml', 'sigstore-keyless-poc.yml')}}
    for label, kw in cases.items():
        st = new_state(); attach(st, st['index'], **kw); attach(st, st['platforms']['linux/amd64']); attach(st, st['platforms']['linux/arm64'])
        e = Env(st); rc, o = e.require()
        expect(rc == 1 and state_line(o, 'index', 'INVALID'), f'only a signature with {label} -> INVALID (blocked)', o)
    for label, kw in {'other identity': {'san': 'https://github.com/x/y/.github/workflows/z.yml@refs/heads/main'},
                      'approved identity but policy violation': cases['recreated repository (other repository id)'],
                      'forged copy of an approved certificate': {'crypto': False}}.items():
        st = all_signed(new_state()); attach(st, st['index'], **kw); e = Env(st); rc, o = e.require()
        expect(rc == 0 and state_line(o, 'index', 'VALID'), f'D55: {label} beside an approved valid signature -> still VALID', o)

    # ---- D54 / R31: 서명 Run / 실행 코드 ----
    for label, fn in {'executed code differs (same workflow path)': lambda s: s['code'][SIGNER_SHA].update({'.github/release-sign/signature_gate.py': base64.b64encode(b'# changed\n').decode()}),
                      'workflow file differs': lambda s: s['code'][SIGNER_SHA].update({POL['workflow']: base64.b64encode(b'name: x\n').decode()}),
                      'approved file missing at that commit': lambda s: s['code'][SIGNER_SHA].pop('.github/release-sign/signature_gate.py'),
                      'extra file in the signing code folder (stdlib shadowing, e.g. json.py)': lambda s: s['code'][SIGNER_SHA].update({'.github/release-sign/json.py': base64.b64encode(b'x').decode()}),
                      'extra package folder in the signing code folder': lambda s: s['code'][SIGNER_SHA].update({'.github/release-sign/hashlib/__init__.py': base64.b64encode(b'x').decode()}),
                      'run of another workflow': lambda s: s['runs'][str(RUN_ID)].update({'path': '.github/workflows/other.yml'}),
                      'run of another commit': lambda s: s['runs'][str(RUN_ID)].update({'head_sha': 'd' * 40}),
                      'run on another branch': lambda s: s['runs'][str(RUN_ID)].update({'head_branch': 'probe/x'}),
                      'run of another event': lambda s: s['runs'][str(RUN_ID)].update({'event': 'push'}),
                      'run in another repository id': lambda s: s['runs'][str(RUN_ID)].update({'repository': {'id': 1}})}.items():
        st = all_signed(new_state()); fn(st); e = Env(st); rc, o = e.require()
        unknown = 'missing' in label
        expect(rc == 1 and o.count(': UNKNOWN' if unknown else ': INVALID') == 3,
               f'D54: {label} -> {"UNKNOWN" if unknown else "INVALID"} (signatures from unapproved code are not trusted)', o)
    st = all_signed(new_state()); st['runs'][str(RUN_ID)]['run_attempt'] = 1; all_signed(st, ext={f'{P}.21': f'https://github.com/{POL["repository"]}/actions/runs/{RUN_ID}/attempts/2'})
    e = Env(st); rc, o = e.require()
    expect(rc == 0, 'D54: a certificate claiming a later attempt than the run has is ignored while an approved one exists', o)
    st = all_signed(new_state()); st['code'][SIGNER_SHA]['.github/release-sign/signature_gate.py'] = base64.b64encode(b'# changed\n').decode()
    e = Env(st); rc, o = e.require(code=False)
    expect(rc == 0, 'D54: without --code-policy (infra-deploy post-sign check) only the identity policy applies', o)
    e = Env(all_signed(new_state())); rc, o = e.require(FAKE_GH_FAIL='1')
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'D54: GitHub API failure while checking signer code -> UNKNOWN', o)
    e = Env(new_state()); bad = os.path.join(e.d, 'bad.json'); json.dump({'schema': 'signer-code-policy/1', 'note': '', 'repository': POL['repository'],
                                                                         'workflow': '.github/workflows/other.yml', 'files': {}}, open(bad, 'w'))
    rc, o = e.run('require', POLICY, e.targets, '--code-policy', bad)
    expect(rc == 1 and 'code policy' in o, 'D54: code policy for another workflow -> rejected', o)

    # ---- R29: 조회 실패는 "없음"이 아니다 ----
    e = Env(all_signed(new_state())); rc, o = e.require(FAKE_COSIGN_NET='1')
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'R29: cosign network error -> UNKNOWN', o)
    st = new_state(); e = Env(st); rc, o = e.require(FAKE_CRANE_FAIL=':sha256-' + st['platforms']['linux/amd64'][7:])
    expect(rc == 1 and state_line(o, 'linux/amd64', 'UNKNOWN') and state_line(o, 'index', 'NONE'), 'R29: registry error on the referrers tag -> UNKNOWN, not NONE', o)
    e = Env(new_state()); rc, o = e.require(FAKE_DENIED=SIGREPO)
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'R29: signature package access denied (GHCR answers DENIED for missing or private) -> UNKNOWN', o)
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.require()
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'R29: signature package missing -> UNKNOWN, not NONE (even though cosign says no signatures)', o)
    e = Env(new_state()); rc, o = e.require(FAKE_COSIGN_ELSEWHERE='1')
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'R29: cosign finds signatures in a storage the gate does not read -> UNKNOWN', o)
    st = all_signed(new_state()); r = st['repos'][SIGREPO]; idx = json.loads(base64.b64decode(r['manifests'][r['tags']['sha256-' + st['index'][7:]]]))
    r['manifests'].pop(idx['manifests'][0]['digest']); e = Env(st); rc, o = e.require()
    expect(rc == 1 and state_line(o, 'index', 'UNKNOWN'), 'R29: listed signature manifest missing -> UNKNOWN', o)

    # ---- Registry Digest ----
    st = all_signed(new_state()); e = Env(st)
    t = json.load(open(e.targets)); t['platforms']['linux/amd64'] = 'sha256:' + 'd' * 64; json.dump(t, open(e.targets, 'w')); rc, o = e.require()
    expect(rc == 1 and 'registry index platforms differ' in o and not any(c.startswith('cosign[') for c in e.st()['calls']),
           'registry: evidence platform digest differs from the real OCI index -> fail before any signature check', o)
    e = Env(all_signed(new_state(extra_platform=True))); rc, o = e.require()
    expect(rc == 1 and 'unexpected or duplicate manifest' in o, 'registry: unexpected extra platform / attestation in the index -> fail', o)
    st = all_signed(new_state()); bad = json.dumps({'tampered': 1}).encode(); st['repos'][IMAGE]['manifests'][st['index']] = base64.b64encode(bad).decode()
    e = Env(st); rc, o = e.require()
    expect(rc == 1 and 'could not be read' in o, 'registry: bytes differ from the digest -> fail (not treated as missing)', o)
    e = Env(all_signed(new_state())); rc, o = e.require(FAKE_CRANE_FAIL='@sha256')
    expect(rc == 1 and 'could not be read' in o, 'registry: read error -> fail', o)

    # ---- targets 형식 ----
    for label, mut in {'duplicate digests': lambda t: t['platforms'].update({'linux/arm64': t['index']}),
                       'extra platform': lambda t: t['platforms'].update({'linux/s390x': 'sha256:' + '1' * 64}),
                       'bad digest': lambda t: t.update({'index': 'sha256:XYZ'}), 'bad version': lambda t: t.update({'version': '1.2'})}.items():
        e = Env(all_signed(new_state())); t = json.load(open(e.targets)); mut(t); json.dump(t, open(e.targets, 'w')); rc, o = e.require()
        expect(rc == 1 and 'targets:' in o and not e.st()['calls'], f'targets: {label} -> fail before any registry call', o)
    e = Env(new_state()); rc, o = e.run('targets', os.path.join(e.d, 't.json'), VERSION='1.2.3', INDEX_DIGEST='sha256:' + 'a' * 64,
                                        AMD64_DIGEST='sha256:' + 'b' * 64, ARM64_DIGEST='sha256:' + 'b' * 64)
    expect(rc == 1 and 'targets:' in o, 'targets from job outputs: re-validated (duplicate digest rejected)', o)

    # ---- sign: 재사용 / 승인 / 부분 복구 ----
    e = Env(all_signed(new_state())); rc, o = e.sign(approve=True)
    expect(rc == 0 and not e.signs() and 'nothing signed' in o, 'sign: all valid -> reuse, no new signature (no new permanent record)', o)
    e = Env(new_state()); rc, o = e.sign()
    expect(rc == 1 and not e.signs() and '3 required signature(s) missing' in o and 'cannot be deleted' in o,
           'sign: missing signatures without approval -> no signing, reports the record count', o)
    st = new_state(); attach(st, st['index']); e = Env(st); rc, o = e.sign(approve=True, COSIGN_REPOSITORY=IMAGE)
    want = [f'cosign[{SIGREPO}] sign --yes {IMAGE}@{st["platforms"][p]}' for p in ('linux/amd64', 'linux/arm64')]
    expect(rc == 0 and e.signs() == want and 'all 3 required signatures valid' in o,
           'sign: interrupted run (index signed) -> signs exactly the 2 missing platform digests into the signature package only', o)
    after = e.st()['repos']
    expect(sorted(after[IMAGE]['tags']) == ['1.2.3'] and len(after[SIGREPO]['tags']) == 3 + 1,    # Referrers Tag 3 + Marker
           'D51 / R27: signing never writes the image package (tags unchanged), signatures land in the signature package', o)
    st = new_state(); attach(st, st['index']); attach(st, st['platforms']['linux/amd64']); e = Env(st); rc, o = e.sign(approve=True)
    expect(rc == 0 and e.signs() == [f'cosign[{SIGREPO}] sign --yes {IMAGE}@{st["platforms"]["linux/arm64"]}'], 'sign: one platform missing -> signs only that one', o)
    st = new_state(); attach(st, st['index'], ext={f'{P}.24': f'repo:{POL["repository"]}:ref:{POL["ref"]}'}); e = Env(st); rc, o = e.sign(approve=True)
    expect(rc == 1 and not e.signs() and 'fail closed' in o, 'sign: an existing INVALID signature state -> no signing (not overwritten)', o)
    e = Env(new_state()); rc, o = e.sign(approve=True, FAKE_CRANE_FAIL=':sha256-')
    expect(rc == 1 and not e.signs(), 'sign: signature state unknown (registry error) -> no signing', o)
    e = Env(new_state()); rc, o = e.sign(approve=True, FAKE_SIGN_FAIL='1')
    expect(rc == 1 and len(e.signs()) == 1 and 'not retried' in o and 'Rekor entry may already exist' in o,
           'sign: signing fails (e.g. Rekor written, registry store failed) -> stop after one attempt, no retry', o)
    rc, o = e.sign(approve=False)
    expect(rc == 1 and len(e.signs()) == 1 and o.count(': NONE') == 3,
           'sign: rerun after a failed store sees NONE and needs approval again (a new signature = new record)', o)
    e = Env(new_state()); rc, o = e.sign(approve=True, FAKE_SIGN_KIND=json.dumps({'ext': {f'{P}.24': 'repo:x/y:ref:z'}}))
    expect(rc == 1 and len(e.signs()) == 1 and 'after signing' in o and 'INVALID' in o, 'sign: stored signature fails the policy after signing -> stop, no re-sign', o)
    st = new_state(); attach(st, st['index']); e = Env(st); e.sign(approve=True); rc, o = e.sign(approve=True)
    expect(rc == 0 and len(e.signs()) == 2 and 'nothing signed' in o, 'sign: duplicate / repeated run converges without new signatures', o)
    # ---- R33: 서명 저장소 준비(prepare)와 최초 서명 분리 - UNKNOWN을 NONE으로 바꾸는 입력은 없다 ----
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.sign(approve=True)
    expect(rc == 1 and not e.signs() and 'run prepare first' in o, 'R33: signature package missing -> no signing even with approval (prepare first)', o)
    rc, o = e.run('sign', POLICY, e.targets, '--approve-new', '--bootstrap-signature-repository')
    expect(rc == 2 and not e.signs(), 'R33: the old bootstrap input no longer exists (no UNKNOWN -> NONE override)', o)
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.require(FAKE_MISSING_REPO_AS_MANIFEST_UNKNOWN='1')
    expect(rc == 1 and o.count(': UNKNOWN') == 3, 'R33: registry that answers MANIFEST_UNKNOWN for a missing repository (registry:2) -> UNKNOWN, not NONE', o)
    e = Env(new_state(prepared=False)); rc, o = e.sign(approve=True)
    expect(rc == 1 and not e.signs() and o.count(': UNKNOWN') == 3 and 'run prepare first' in o,
           'R33: package exists without the marker (not prepared) -> UNKNOWN, no signing', o)
    e = Env(all_signed(new_state(prepared=False))); rc, o = e.require()
    expect(rc == 0, 'R33: the marker only qualifies NONE - existing valid signatures do not depend on it', o)
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.run('prepare', POLICY)
    after = e.st()
    expect(rc == 0 and 'prepared (marker tag only' in o and not any(c.startswith('cosign') for c in after['calls'])
           and sorted(after['repos'][SIGREPO]['tags']) == ['signature-repository'] and sorted(after['repos'][IMAGE]['tags']) == ['1.2.3']
           and [c.split()[-1] for c in after['calls'] if c.startswith('crane append')] == [f'{SIGREPO}:signature-repository'],
           'R33 prepare: creates only the marker in the signature package - no cosign / OIDC / signature, image package untouched', o)
    rc, o = e.sign(approve=False)
    expect(rc == 1 and o.count(': NONE') == 3 and not e.signs(), 'R33: after prepare the normal rule applies (NONE, still needs approval)', o)
    rc, o = e.sign(approve=True)
    expect(rc == 0 and len(e.signs()) == 3 and 'all 3 required signatures valid' in o, 'R33: approved first signing after prepare -> 3 signatures, all VALID', o)
    rc, o = e.run('prepare', POLICY)
    expect(rc == 0 and 'already prepared' in o and sum(c.startswith('crane append') for c in e.st()['calls']) == 1, 'R33 prepare: idempotent (no second push)', o)
    for label, env in {'write denied (no package permission)': {'FAKE_DENIED': SIGREPO, 'FAKE_PUSH_DENIED': SIGREPO},
                       'registry error while checking': {'FAKE_CRANE_FAIL': ':signature-repository'}}.items():
        e = Env(new_state(sigrepo_exists=False)); rc, o = e.run('prepare', POLICY, **env)
        expect(rc == 1 and SIGREPO not in e.st()['repos'] and not any(c.startswith('cosign') for c in e.st()['calls']),
               f'R33 prepare: {label} -> fail, nothing created or signed', o)
    # D64: Marker는 승인된 Tag + Digest가 Byte까지 같아야 한다 - 다르면 UNKNOWN, prepare는 덮어쓰지 않는다
    other = MARKER.replace(b'"size":39', b'"size":40')
    e = Env(new_state(marker=other)); rc, o = e.sign(approve=True)
    expect(rc == 1 and not e.signs() and o.count(': UNKNOWN') == 3, 'D64: marker with a different digest -> UNKNOWN, no signing', o)
    rc, o = e.run('prepare', POLICY)
    expect(rc == 1 and 'not overwriting' in o and not any(c.startswith('crane append') for c in e.st()['calls'])
           and e.st()['repos'][SIGREPO]['tags']['signature-repository'] == sha(other), 'D64 prepare: existing marker with a different digest -> fail, not overwritten', o)
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.run('prepare', POLICY, FAKE_MARKER_BYTES='{"schemaVersion":2}')
    expect(rc == 1 and 'differs from the approved marker' in o and not any(c.startswith('cosign') for c in e.st()['calls']),
           'D64 prepare: pushed marker does not match the approved digest -> fail (no signing)', o)
    e = Env(new_state(sigrepo_exists=False)); rc, o = e.run('prepare', POLICY, GITHUB_REF='refs/heads/dev')
    expect(rc == 1 and not e.st()['calls'], 'R33 prepare: run conditions differ from the policy -> no registry call', o)
    st = new_state(); e = Env(st); rc, o = e.sign(approve=True, FAKE_CRANE_FAIL='@' + st['platforms']['linux/arm64'])
    expect(rc == 1 and not e.signs(), 'sign: never bypasses the image registry check', o)
    for label, env in {'ref': {'GITHUB_REF': 'refs/heads/dev'}, 'event': {'GITHUB_EVENT_NAME': 'push'},
                       'workflow': {'GITHUB_WORKFLOW_REF': f'{POL["repository"]}/.github/workflows/other.yml@{POL["ref"]}'},
                       'repository id': {'GITHUB_REPOSITORY_ID': '1'}, 'runner': {'RUNNER_ENVIRONMENT': 'self-hosted'}}.items():
        e = Env(new_state()); rc, o = e.sign(approve=True, **env)
        expect(rc == 1 and not e.st()['calls'] and 'approved signing policy' in o, f'sign preflight: {label} differs -> no registry / OIDC / signing call', o)
    e = Env(new_state()); json.dump({'repository': {'visibility': 'private'}}, open(e.event, 'w')); rc, o = e.sign(approve=True)
    expect(rc == 1 and not e.st()['calls'] and 'visibility' in o, 'sign preflight: repository not public -> no signing', o)

    # ---- OIDC Subject 설정(D47 보완) ----
    e = Env(new_state()); rc, o = e.run('oidc-config', POLICY)
    expect(rc == 0 and 'matches the approved policy' in o, 'oidc-config: API value = approved policy -> pass', o)
    for label, mut in {'legacy subject setting': {'use_immutable_subject': False},
                       'other prefix': {'sub_claim_prefix': 'repo:InfraMeshLabs@1/infra-deploy@1399110749'}, 'extra key': {'include_claim_keys': ['repo']}}.items():
        st = new_state(); st['oidc'].update(mut); e = Env(st); rc, o = e.run('oidc-config', POLICY)
        expect(rc == 1 and 'differs from the approved policy' in o, f'oidc-config: {label} -> fail closed (never adopted automatically)', o)
    e = Env(new_state()); rc, o = e.run('oidc-config', POLICY, FAKE_GH_FAIL='1')
    expect(rc == 1 and 'could not be read' in o, 'oidc-config: API error -> fail closed', o)

    # ---- Trusted Root 기록 ----
    e = Env(all_signed(new_state())); tuf = os.path.join(e.home, '.sigstore', 'root', 'tuf-repo-cdn.sigstore.dev'); os.makedirs(tuf)
    json.dump({'signed': {'version': 16}}, open(os.path.join(tuf, 'root.json'), 'w'))
    json.dump({'signed': {'targets': {'trusted_root.json': {'hashes': {'sha256': '6' * 64}}}}}, open(os.path.join(tuf, 'targets.json'), 'w'))
    rc, o = e.require()
    expect(rc == 0 and f'Sigstore TUF root v16, trusted_root.json sha256 {"6" * 64}' in o, 'trusted root: TUF root version / trusted_root hash recorded', o)
    e = Env(all_signed(new_state())); rc, o = e.require()
    expect(rc == 0 and 'trusted root: not recorded' in o, 'trusted root: missing cache is reported, not a gate condition', o)

    # ---- 출력 허용 목록(R23 / R30) ----
    allowed = ('signature ', 'registry: ', 'trusted root: ', 'oidc subject configuration: ', 'v1.2.3: ', '::error::')
    expect(all(SECRET not in out for _, out in OUTPUTS), f'output: injected private stderr / API text never printed ({len(OUTPUTS)} runs)')
    bad = [l for rc, out in OUTPUTS if rc != 2 for l in out.splitlines() if l.strip() and not l.startswith(allowed)]    # rc 2 = 사용법(고정 문서)
    expect(not bad, 'output: every printed line is from the allow-list (success and failure paths)', '\n'.join(bad[:5]))
    print('all passed')


if __name__ == '__main__':
    tool = {'--fake-crane': fake_crane, '--fake-cosign': fake_cosign, '--fake-gh': fake_gh}.get(sys.argv[1] if len(sys.argv) > 1 else '')
    tool(sys.argv[2:]) if tool else main()
