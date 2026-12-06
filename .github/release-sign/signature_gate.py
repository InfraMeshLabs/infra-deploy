"""Image 서명 Gate - D51 / D54 / D55, R22 / R25~R29, docs/release-integrity-roadmap.md §11.10 / §11.12.

    python3 -I signature_gate.py registry    <policy> <targets.json>
    python3 -I signature_gate.py require     <policy> <targets.json> [--code-policy <signer-code-policy.json>]
    python3 -I signature_gate.py prepare     <policy>                서명 저장소 준비(R33 - Marker Tag만 쓴다, 서명 / OIDC 없음)
    python3 -I signature_gate.py sign        <policy> <targets.json> [--approve-new]
    python3 -I signature_gate.py oidc-config <policy>
    python3 -I signature_gate.py targets     <out>              Job 출력(env)에서 targets.json을 다시 만든다(형식 검사)
    python3 -I signature_gate.py outputs     <targets.json>     targets를 GITHUB_OUTPUT에 쓴다(형식 검사)

필수 서명 대상 = 검증된 Index Digest + 그 Index 안의 linux/amd64 / linux/arm64 Platform Manifest Digest(3개, 추가 대상 없음).

저장소(D51 / R27): Image는 정책의 image, 서명은 정책의 signatureRepository에만 있다(COSIGN_REPOSITORY - 입력으로 바꿀 수 없다).
서명은 저장소 이름이 아니라 Digest에 묶인다(로컬 실측: Statement subject = Digest만, cosign은 Image 저장소에 그 Digest가 있는지 보지 않는다)
- 그래서 Image 저장소 ↔ Digest 연결은 registry_check가 정책의 Image 저장소에서 그 Digest의 Byte를 직접 읽어 확인한다(서명 판정보다 먼저).

상태(D55 / R29):
  VALID    승인 Identity Bundle 중 하나 이상이 인증서 정책(§11.7 + Immutable Subject) + 개별 암호 검증(verify-blob-attestation, 대상 Digest)
           + (--code-policy가 있으면) 서명 Run / 실행 코드 Hash(D54)를 통과하고, cosign verify(Image)도 성공. 다른 Identity 서명 공존은 무관
  NONE     서명 저장소가 준비돼 있고(Marker Tag를 읽을 수 있음) 이 Digest의 Referrers Tag가 확인된 404(MANIFEST_UNKNOWN)
           + cosign "no signatures found"(exit 10)
  INVALID  서명은 있으나 위 조건을 통과하는 것이 없다
  UNKNOWN  저장소 없음 / 미준비(Marker 없음) / 접근 거부(NAME_UNKNOWN · DENIED - GHCR은 없는 Package와 비공개 Package를 익명에 똑같이
           DENIED로 답하고, registry:2는 없는 저장소의 Manifest를 MANIFEST_UNKNOWN으로 답한다 - 그래서 "없음"은 Marker로만 믿는다),
           Network / Registry 오류, Byte 불일치, 형식 불일치, cosign과 Gate 판단 불일치
VALID만 통과. INVALID / UNKNOWN은 Fail-closed. NONE만 sign --approve-new에서 새로 서명(각 서명 = 새 영구 기록, D45).
최초 서명(R33): Package 준비와 Keyless 서명을 나눈다. prepare가 서명 저장소에 Marker Tag(빈 Image, 고정 Byte)를 Push해 Package 생성
+ 쓰기 권한을 서명 없이 확인하고, 그 뒤의 sign은 일반 규칙(NONE만 서명)을 따른다. UNKNOWN을 NONE으로 바꾸는 우회 입력은 없다.
자동 재시도 / 자동 재서명 / 기존 서명 삭제 · 덮어쓰기 없음.

출력은 허용 목록뿐이다(R23 / R30): 상태 / 역할 / Digest / Version / 고정 오류 문장 / Trusted Root 버전. 자식 명령(crane / cosign / gh)의
stdout · stderr는 출력하지 않는다.
"""
import base64, hashlib, json, os, re, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_cert as cc    # noqa: E402 - Phase 5 PoC 검사기(DER 파서) 재사용

P = '1.3.6.1.4.1.57264.1'
ROLES = ('index', 'linux/amd64', 'linux/arm64')
BUNDLE = 'application/vnd.dev.sigstore.bundle.v0.3+json'
PREDICATE = 'https://sigstore.dev/cosign/sign/v1'
INDEX_TYPES = ('application/vnd.oci.image.index.v1+json', 'application/vnd.docker.distribution.manifest.list.v2+json')
DIGEST, SHA40 = re.compile(r'sha256:[0-9a-f]{64}'), re.compile(r'[0-9a-f]{40}')
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)')
REPO_REF = re.compile(r'ghcr\.io/[a-z0-9-]+/[a-z0-9._-]+')
UNAVAILABLE = re.compile(rb'NAME_UNKNOWN|DENIED|UNAUTHORIZED|status code 40[13]')
ABSENT = re.compile(rb'MANIFEST_UNKNOWN|status code 404|404 Not Found')
MARKER = 'signature-repository'    # R33: 서명 저장소 준비 표시(서명 아님). crane v0.22.1 append --oci-empty-base + 1024 Byte 0 Tar
MARKER_DIGEST = 'sha256:3cbe5d5aae5d06559586ed809f5a81d3d533da4cf1fb9a3c0db58fa4fee6f21d'    # D64: 승인된 Marker(로컬 registry:2 실측, 두 번 Push해도 같음)
COSIGN_NO_SIGNATURES = 10    # cosign v3.1.6: "no signatures found"(로컬 실측 - 서명 저장소가 없을 때도 10). 다른 오류는 1


class Fail(Exception):
    pass


class Unknown(Exception):
    pass


class Unavailable(Unknown):
    pass


def say(line):
    print(line)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f: f.write(f'- {line}\n')


def sha(data):
    return 'sha256:' + hashlib.sha256(data).hexdigest()


# ---- 정책 ----
def load_policy(path):
    p = json.load(open(path, encoding='utf-8'))
    need = {'schema', 'note', 'image', 'signatureRepository', 'issuer', 'owner', 'ownerId', 'repository', 'repositoryId', 'workflow', 'ref',
            'trigger', 'visibility', 'runnerEnvironment', 'environment', 'oidcSubjectConfig'}
    if set(p) != need or p['schema'] != 'signing-policy/2': raise Fail('signing policy: unexpected keys')
    if not REPO_REF.fullmatch(p['image']) or not REPO_REF.fullmatch(p['signatureRepository']) or p['image'] == p['signatureRepository']:
        raise Fail('signing policy: image and signature repository must be two different ghcr.io repositories (D51)')
    owner, name = p['repository'].split('/')
    if owner != p['owner'] or not p['ownerId'].isdigit() or not p['repositoryId'].isdigit(): raise Fail('signing policy: bad repository / ids')
    p['identity'] = f'https://github.com/{p["repository"]}/{p["workflow"]}@{p["ref"]}'
    prefix = f'repo:{owner}@{p["ownerId"]}/{name}@{p["repositoryId"]}'
    if p['oidcSubjectConfig'].get('sub_claim_prefix') != prefix or p['oidcSubjectConfig'].get('use_immutable_subject') is not True:
        raise Fail('signing policy: OIDC subject config is not the immutable subject of the signing repository')
    env = p['environment']
    p['subject'] = f'{prefix}:environment:{env}' if env else f'{prefix}:ref:{p["ref"]}'
    ext = {f'{P}.8': p['issuer'], f'{P}.9': p['identity'], f'{P}.11': p['runnerEnvironment'], f'{P}.12': f'https://github.com/{p["repository"]}',
           f'{P}.14': p['ref'], f'{P}.15': p['repositoryId'], f'{P}.16': f'https://github.com/{owner}', f'{P}.17': p['ownerId'],
           f'{P}.18': p['identity'], f'{P}.20': p['trigger'], f'{P}.22': p['visibility'], f'{P}.24': p['subject']}
    if env: ext[f'{P}.23'] = env
    p['expected'] = {'san_uri': p['identity'], 'ext': ext, 'absent': [] if env else [f'{P}.23']}
    p['code'] = None
    return p


def load_code_policy(pol, path):
    """D54: 승인된 서명 실행 코드(Workflow + 실행 Script + 정책 복사본)의 SHA-256. infra-console에만 있다(서명 저장소에 두지 않는다 - 순환 없음)."""
    c = json.load(open(path, encoding='utf-8'))
    if set(c) != {'schema', 'note', 'repository', 'workflow', 'files'} or c['schema'] != 'signer-code-policy/1': raise Fail('code policy: unexpected keys')
    if c['repository'] != pol['repository'] or c['workflow'] != pol['workflow'] or pol['workflow'] not in c['files']:
        raise Fail('code policy: does not describe the approved signing workflow')
    if not all(re.fullmatch(r'\.github/[A-Za-z0-9_./-]+', f) and '..' not in f and re.fullmatch(r'[0-9a-f]{64}', h) for f, h in c['files'].items()):
        raise Fail('code policy: bad file entries')
    pol['code'] = c


def load_targets(path):
    t = json.load(open(path, encoding='utf-8'))
    if not isinstance(t, dict) or not {'version', 'index', 'platforms'} <= set(t) <= {'version', 'commit', 'index', 'platforms'}:
        raise Fail('targets: unexpected keys')
    if not isinstance(t['platforms'], dict) or set(t['platforms']) != set(ROLES[1:]): raise Fail('targets: platforms must be exactly linux/amd64 and linux/arm64')
    out = [('index', t['index'])] + [(r, t['platforms'][r]) for r in ROLES[1:]]
    if not VERSION.fullmatch(str(t['version'])) or not all(isinstance(d, str) and DIGEST.fullmatch(d) for _, d in out) or len({d for _, d in out}) != 3:
        raise Fail('targets: bad version or digests')
    return t['version'], out


# ---- 외부 명령 ----
def run(cmd, env=None):
    p = subprocess.run(cmd, capture_output=True, env=env)
    return p.returncode, p.stdout, p.stderr


def cosign(pol, *args):
    """서명 저장소는 정책 값만 쓴다(상속된 COSIGN_REPOSITORY를 덮어쓴다)."""
    return run(['cosign', *args], env={**os.environ, 'COSIGN_REPOSITORY': pol['signatureRepository']})[0]


def fetch(ref, digest=None, blob=False):
    """있음 = bytes(digest를 주면 Byte Hash 확인), 확인된 없음 = None, 저장소 없음 / 거부 = Unavailable, 그 밖 = Unknown."""
    rc, out, err = run(['crane', 'blob' if blob else 'manifest', ref])
    if rc == 0:
        if digest and sha(out) != digest: raise Unknown('registry bytes differ from the digest')
        return out
    if UNAVAILABLE.search(err): raise Unavailable('repository missing or access denied')
    if not blob and ABSENT.search(err): return None
    raise Unknown('registry request failed')


def gh_bytes(*args):
    rc, out, _ = run(['gh', *args])
    if rc: raise Unknown('GitHub API request failed')
    return out


def registry_check(image, targets):
    """정책의 Image 저장소에 Index Byte = Digest, Index 안 Platform 정확히 둘(추가 / Attestation 없음), Platform Byte = Digest."""
    want = dict(targets)
    try:
        data = fetch(f'{image}@{want["index"]}', want['index'])
        if data is None: raise Fail('index digest is not in the image repository')
        idx = json.loads(data)
        if idx.get('mediaType') not in INDEX_TYPES or not isinstance(idx.get('manifests'), list): raise Fail('registry index is not an image index')
        seen = {}
        for m in idx['manifests']:
            plat = f'{m.get("platform", {}).get("os")}/{m.get("platform", {}).get("architecture")}'
            if plat in seen or plat not in ROLES[1:]: raise Fail('registry index has an unexpected or duplicate manifest')
            seen[plat] = m.get('digest')
        if seen != {r: want[r] for r in ROLES[1:]}: raise Fail('registry index platforms differ from the verified build')
        for r in ROLES[1:]:
            if fetch(f'{image}@{want[r]}', want[r]) is None: raise Fail(f'{r} manifest is not in the image repository')
    except Unknown:
        raise Fail('image repository could not be read (not treated as missing)')
    except ValueError:
        raise Fail('registry index is not valid JSON')
    say('registry: index and 2 platform manifests match the verified digests')


# ---- 서명 판정 ----
def identity_flags(pol):
    return ['--certificate-identity', pol['identity'], '--certificate-oidc-issuer', pol['issuer'],
            '--certificate-github-workflow-repository', pol['repository'], '--certificate-github-workflow-ref', pol['ref'],
            '--certificate-github-workflow-trigger', pol['trigger']]


def cert_claims(bundle, digest, pol):
    """승인 Identity + 인증서 정책 통과 시 (source sha, run id, attempt), 아니면 None. 다른 Identity · Key · 형식이면 None."""
    if bundle.get('mediaType') != BUNDLE: return None
    vm = bundle['verificationMaterial']
    raw = vm['certificate']['rawBytes'] if 'certificate' in vm else (vm.get('x509CertificateChain') or {}).get('certificates', [{}])[0].get('rawBytes')
    if not raw: return None
    der = base64.b64decode(raw, validate=True)
    ext = cc.extensions(der)
    if cc.check(der, pol['expected']): return None
    try:
        shas = {cc.der_string(ext[f'{P}.{o}']) for o in ('10', '13', '19')}
        run_uri = cc.der_string(ext[f'{P}.21'])
    except (KeyError, ValueError):
        return None
    m = re.fullmatch(rf'https://github\.com/{re.escape(pol["repository"])}/actions/runs/([1-9]\d*)/attempts/([1-9]\d*)', run_uri)
    if len(shas) != 1 or not m: return None
    source = shas.pop()
    if not SHA40.fullmatch(source): return None
    env = bundle.get('dsseEnvelope') or {}
    if env.get('payloadType') != 'application/vnd.in-toto+json': return None
    st = json.loads(base64.b64decode(env['payload'], validate=True))
    subj = st.get('subject')
    if (st.get('_type') != 'https://in-toto.io/Statement/v1' or st.get('predicateType') != PREDICATE
            or not isinstance(subj, list) or len(subj) != 1 or subj[0].get('digest') != {'sha256': digest[7:]}): return None
    tl = vm.get('tlogEntries')
    if not isinstance(tl, list) or len(tl) < 1 or not all(e.get('inclusionProof') for e in tl): return None
    return source, int(m.group(1)), int(m.group(2))


def bundle_crypto_ok(bundle_bytes, digest, pol):
    """이 Bundle 하나를 대상 Digest로 암호 검증(복사 · 위조 Bundle이 다른 유효 서명에 기대 통과하지 못하게)."""
    with tempfile.NamedTemporaryFile(suffix='.sigstore.json') as f:
        f.write(bundle_bytes); f.flush()
        return cosign(pol, 'verify-blob-attestation', '--bundle', f.name, '--type', PREDICATE, '--digest', digest[7:],
                      '--digestAlg', 'sha256', *identity_flags(pol)) == 0


CODE_CACHE = {}


def signer_code_ok(pol, source, run_id, attempt):
    """D54 / R31 / R35: 서명 Run이 승인된 Workflow의 그 Commit 실행이고, 그 Commit의 실행 코드 Hash = 승인 목록(Workflow 경로가 같아도 코드가
    다르면 거부), 실행 폴더에 승인 목록 밖의 파일 / 하위 폴더가 없다."""
    if pol['code'] is None: return True
    key = (source, run_id, attempt)
    if key not in CODE_CACHE:
        repo = pol['repository']
        try:
            r = json.loads(gh_bytes('api', f'repos/{repo}/actions/runs/{run_id}'))
            ok = (r.get('path') == pol['workflow'] and r.get('head_sha') == source and r.get('event') == pol['trigger']
                  and r.get('head_branch') == pol['ref'].removeprefix('refs/heads/') and str(r.get('repository', {}).get('id')) == pol['repositoryId']
                  and isinstance(r.get('run_attempt'), int) and r['run_attempt'] >= attempt)
            for f, h in sorted(pol['code']['files'].items()):
                if not ok: break
                ok = hashlib.sha256(gh_bytes('api', '-H', 'Accept: application/vnd.github.raw', f'repos/{repo}/contents/{f}?ref={source}')).hexdigest() == h
            # R35: 실행 폴더에는 승인된 파일만 있어야 한다 - 추가 파일(예: json.py)은 sys.path 앞쪽이라 표준 Module 대신 Import될 수 있다
            for d in sorted({os.path.dirname(f) for f in pol['code']['files'] if f != pol['workflow']}):
                if not ok: break
                listing = json.loads(gh_bytes('api', f'repos/{repo}/contents/{d}?ref={source}'))
                ok = isinstance(listing, list) and sorted((e.get('type'), e.get('path')) for e in listing) == \
                    sorted(('file', f) for f in pol['code']['files'] if os.path.dirname(f) == d)
            CODE_CACHE[key] = ok
        except ValueError:
            raise Unknown('GitHub API returned an unexpected response')
    return CODE_CACHE[key]


def classify(pol, digest):
    """(상태, 사유). 사유는 실패 안내에만 쓴다."""
    sigrepo = pol['signatureRepository']
    try:
        listing = fetch(f'{sigrepo}:sha256-{digest[7:]}')
        if listing is None:    # D64: 승인된 Marker가 Byte까지 같아야 '저장소 있음 + 서명 없음'(NONE)을 믿는다
            marker = fetch(f'{sigrepo}:{MARKER}')
            if marker is None: return 'UNKNOWN', 'signature-repository-not-prepared'
            if sha(marker) != MARKER_DIGEST: return 'UNKNOWN', 'signature-repository-marker-mismatch'
    except Unavailable:
        return 'UNKNOWN', 'signature-repository-unavailable'
    except Unknown:
        return 'UNKNOWN', 'lookup-failed'
    rc = cosign(pol, 'verify', *identity_flags(pol), f'{pol["image"]}@{digest}')
    if listing is None:
        return ('NONE', 'absent') if rc == COSIGN_NO_SIGNATURES else ('UNKNOWN', 'storage-mismatch')
    try:
        entries, valid = json.loads(listing)['manifests'], 0
        for e in entries:
            if e.get('artifactType') != BUNDLE: continue
            m = fetch(f'{sigrepo}@{e["digest"]}', e['digest'])
            if m is None: return 'UNKNOWN', 'listed-manifest-missing'
            m = json.loads(m)
            layers = m.get('layers') or []
            if (m.get('subject') or {}).get('digest') != digest or len(layers) != 1 or layers[0].get('mediaType') != BUNDLE: continue
            raw = fetch(f'{sigrepo}@{layers[0]["digest"]}', layers[0]['digest'], blob=True)
            claims = cert_claims(json.loads(raw), digest, pol)
            if claims and bundle_crypto_ok(raw, digest, pol) and signer_code_ok(pol, *claims): valid += 1
    except Unknown:
        return 'UNKNOWN', 'lookup-failed'
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return 'UNKNOWN', 'format'
    if valid: return ('VALID', 'ok') if rc == 0 else ('UNKNOWN', 'cosign-disagrees')
    return 'INVALID', 'no-approved-valid-signature'


def trusted_root_info():
    """검증에 쓴 Sigstore TUF 메타데이터(공식 TUF Cache - cosign 구현 세부라 없으면 기록만 못 한다, Gate 조건 아님)."""
    d = os.path.join(os.path.expanduser('~'), '.sigstore', 'root', 'tuf-repo-cdn.sigstore.dev')
    try:
        root = json.load(open(os.path.join(d, 'root.json')))['signed']['version']
        tr = json.load(open(os.path.join(d, 'targets.json')))['signed']['targets']['trusted_root.json']['hashes']['sha256']
        if not isinstance(root, int) or not re.fullmatch(r'[0-9a-f]{64}', tr): raise ValueError
        say(f'trusted root: Sigstore TUF root v{root}, trusted_root.json sha256 {tr}')
    except (OSError, KeyError, TypeError, ValueError):
        say('trusted root: not recorded (TUF cache not found)')


def states(pol, targets):
    out = {}
    for role, d in targets:
        out[role] = classify(pol, d)
        say(f'signature {role} {d}: {out[role][0]}')
    return out


def require(pol, targets_path):
    version, targets = load_targets(targets_path)
    registry_check(pol['image'], targets)
    st = states(pol, targets)
    trusted_root_info()
    if {s for s, _ in st.values()} != {'VALID'}: raise Fail(f'v{version}: not every required signature is valid - promotion blocked')
    say(f'v{version}: all 3 required signatures valid')


# ---- 서명(infra-deploy sign Job) ----
def preflight(pol):
    """OIDC Token 요청 전에 실행 조건 = 승인 정책(R26). 다르면 서명하지 않는다(인증서 발급 = 영구 공개)."""
    e = os.environ
    ev = json.load(open(e['GITHUB_EVENT_PATH'], encoding='utf-8'))
    repo = ev.get('repository') or {}
    checks = {'repository': e.get('GITHUB_REPOSITORY') == pol['repository'], 'repository id': e.get('GITHUB_REPOSITORY_ID') == pol['repositoryId'],
              'owner id': e.get('GITHUB_REPOSITORY_OWNER_ID') == pol['ownerId'], 'ref': e.get('GITHUB_REF') == pol['ref'],
              'event': e.get('GITHUB_EVENT_NAME') == pol['trigger'],
              'workflow': e.get('GITHUB_WORKFLOW_REF') == f'{pol["repository"]}/{pol["workflow"]}@{pol["ref"]}',
              'visibility': repo.get('visibility') == pol['visibility'], 'runner': e.get('RUNNER_ENVIRONMENT') == pol['runnerEnvironment']}
    bad = [k for k, ok in checks.items() if not ok]
    if bad: raise Fail(f'run conditions differ from the approved signing policy ({", ".join(bad)}) - not signing')


def prepare(pol):
    """R33: 서명 저장소(Package) 생성 + 쓰기 권한 확인을 Keyless 서명과 분리한다. Marker Tag만 쓴다(Rekor / CT / OIDC 없음, Image 저장소 안 씀).
    이미 있으면 쓰지 않는다(D64: 승인된 Digest와 다르면 덮어쓰지 않고 실패). 쓰기 실패 = 권한 / 저장소 문제 - 그대로 실패. 상태 판정을 바꾸지 않는다(서명 여부는 sign이 일반 규칙으로 정한다)."""
    preflight(pol)
    ref = f'{pol["signatureRepository"]}:{MARKER}'
    try:
        marker = fetch(ref)
        if marker is not None and sha(marker) != MARKER_DIGEST: raise Fail('existing signature repository marker differs from the approved marker - not overwriting')
        if marker is not None: say('signature repository: already prepared'); return
    except Unavailable:
        pass    # 없음 또는 읽기 거부 - 쓰기로 확인한다
    with tempfile.TemporaryDirectory() as d:
        tar = os.path.join(d, 'empty.tar')
        with open(tar, 'wb') as f: f.write(bytes(1024))
        if run(['crane', 'append', '--oci-empty-base', '-f', tar, '-t', ref])[0]:
            raise Fail('signature repository could not be prepared (no write access or registry error) - nothing signed')
    marker = fetch(ref)
    if marker is None or sha(marker) != MARKER_DIGEST: raise Fail('signature repository marker not readable or differs from the approved marker after preparing')
    say('signature repository: prepared (marker tag only, no signature created)')


def sign(pol, targets_path, approve):
    version, targets = load_targets(targets_path)
    preflight(pol)
    registry_check(pol['image'], targets)
    st = states(pol, targets)
    if {r for _, r in st.values()} & {'signature-repository-not-prepared', 'signature-repository-unavailable'}:
        raise Fail('signature repository is not prepared or not readable - run prepare first (no signature created)')
    if {s for s, _ in st.values()} - {'VALID', 'NONE'}: raise Fail('an existing signature is invalid or its state is unknown - not signing (fail closed)')
    todo = [(r, d) for r, d in targets if st[r][0] == 'NONE']
    if not todo:
        trusted_root_info(); say(f'v{version}: all 3 required signatures already valid - nothing signed'); return
    if not approve:
        raise Fail(f'{len(todo)} required signature(s) missing - rerun with approve_new_signatures to create {len(todo)} new signature(s) '
                   '(each adds a Fulcio certificate (CT) and a Rekor entry that cannot be deleted)')
    for role, d in todo:
        if cosign(pol, 'sign', '--yes', f'{pol["image"]}@{d}'):
            raise Fail(f'signing {role} failed - not retried; a Rekor entry may already exist - check the registry state before any rerun')
        after = classify(pol, d)[0]
        say(f'signature {role} {d}: {after} (after signing)')
        if after != 'VALID': raise Fail(f'{role}: signature state after signing is {after} - stopped (no retry, no re-sign)')
    require(pol, targets_path)


def oidc_config(pol):
    rc, out, _ = run(['gh', 'api', f'repos/{pol["repository"]}/actions/oidc/customization/sub'])
    if rc: raise Fail('OIDC subject configuration could not be read - not signing')
    try: got = json.loads(out)
    except ValueError: raise Fail('OIDC subject configuration response is not JSON - not signing')
    if got != pol['oidcSubjectConfig']:
        raise Fail('OIDC subject configuration differs from the approved policy - not signing (approve a policy change first)')
    say('oidc subject configuration: matches the approved policy')


def targets_from_env(out):
    e = os.environ
    t = {'version': e.get('VERSION', ''), 'index': e.get('INDEX_DIGEST', ''),
         'platforms': {'linux/amd64': e.get('AMD64_DIGEST', ''), 'linux/arm64': e.get('ARM64_DIGEST', '')}}
    with open(out, 'w', encoding='utf-8') as f: json.dump(t, f)
    load_targets(out)


def outputs(targets_path):
    version, targets = load_targets(targets_path)
    d = dict(targets)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
        f.write(f'version={version}\nindex={d["index"]}\namd64={d["linux/amd64"]}\narm64={d["linux/arm64"]}\n')


def main(argv):
    try:
        cmd, args = (argv[0] if argv else ''), argv[1:]
        if cmd == 'registry' and len(args) == 2:
            registry_check(load_policy(args[0])['image'], load_targets(args[1])[1])
        elif cmd == 'require' and len(args) in (2, 4) and (len(args) == 2 or args[2] == '--code-policy'):
            pol = load_policy(args[0])
            if len(args) == 4: load_code_policy(pol, args[3])
            require(pol, args[1])
        elif cmd == 'sign' and len(args) >= 2 and args[2:] in ([], ['--approve-new']):
            sign(load_policy(args[0]), args[1], '--approve-new' in args)
        elif cmd == 'prepare' and len(args) == 1: prepare(load_policy(args[0]))
        elif cmd == 'oidc-config' and len(args) == 1: oidc_config(load_policy(args[0]))
        elif cmd == 'targets' and len(args) == 1: targets_from_env(args[0])
        elif cmd == 'outputs' and len(args) == 1: outputs(args[0])
        else:
            print(__doc__, file=sys.stderr); return 2
    except Fail as e:
        print(f'::error::{e}'); return 1
    except Unknown:
        print('::error::signature gate: external request failed'); return 1
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        print(f'::error::signature gate: {type(e).__name__}'); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
