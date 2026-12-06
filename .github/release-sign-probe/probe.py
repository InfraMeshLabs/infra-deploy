"""Phase 6F Probe(R40 ~ R44 / D67 ~ D72) - 합성 Image로 승인된 서명 Gate(signature_gate.py, 승인본과 Byte 동일)를 실제 GHCR / Sigstore에서 확인한다.

    python3 -I probe.py ops <snapshot>               운영 Image Package 읽기 전용 Snapshot(없으면 기록, 있으면 비교). 쓰기 없음
    python3 -I probe.py prepare                      PREP(R44 / D71): 합성 Image A / B Push + Probe Signature Package Marker. 서명 / OIDC 없음
    python3 -I probe.py sign <S1|S2|S3> [--approve-new]   사전 상태가 시나리오와 정확히 같을 때만 Gate sign(신규 서명 호출 예산 = 시나리오 값)

단계(Workflow 입력 step) / 신규 서명 호출 예산(D72 - 총 5회, 실패한 호출도 포함):
  PREP  0  합성 Image A / B + Marker 준비(Registry 쓰기만). 사용자 설정(Visibility / 저장소 연결 / Package 권한) 확인 전 단계
  S1    3  Image A: Index A / amd64 A / arm64 A 모두 NONE → 3회
  S2    0  Image A: 모두 VALID → 재사용
  S3    2  Image B: Index B NONE / amd64 A VALID(A와 같은 Manifest) / arm64 B NONE → 2회
실행 조건(R42 / R43, 모든 신규 서명 호출 전에 확인 - 하나라도 다르면 Registry 쓰기 / 서명 없이 멈춘다):
  - 정책 / Package 경로 / 실행 조건(Repository / main / workflow_dispatch / Workflow 경로) / attempt 1
  - 현재 Run(API): 이 Workflow 경로 + Workflow ID + main + workflow_dispatch + attempt 1 + 예상 실행 이름(step + 승인 여부)
  - 이 Workflow ID의 전체 실행 이력(모든 Page): 모든 실행 이름이 형식 안, 먼저 만들어진 실행 중 끝나지 않은 것 없음,
    S1 / S3 승인 실행은 이력에서 한 번만(이전 실행이 실패 / 취소였어도 - 서명이 Rekor에 기록된 뒤 저장이 실패하면 대상이 NONE으로 남는다)
  - OIDC Token 요청 수단(ACTIONS_ID_TOKEN_REQUEST_URL)은 S1 / S3 승인 실행에만 있어야 한다(PREP / S2 / 미승인 = id-token 권한 없음)
합성 Image는 이 파일에서 결정적으로 만들고 Digest를 고정한다(PINNED) - 다른 Byte는 Push / 서명하지 않는다. UNKNOWN을 NONE으로 보지 않는다(Gate).
출력은 Gate와 같은 허용 목록(상태 / 역할 / Digest / 고정 문장)뿐이다. 자동 재시도 없음.
"""
import io, json, os, re, sys, tarfile, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import signature_gate as gate    # noqa: E402 - 승인된 Gate(Byte 동일 복사본)

POLICY = os.path.join(HERE, 'probe-policy.json')
IMAGE = 'ghcr.io/inframeshlabs/release-sign-probe-image'
SIGREPO = 'ghcr.io/inframeshlabs/release-sign-probe-signatures'
OPS = 'ghcr.io/inframeshlabs/infra-console'    # 운영 Package - 읽기(ops Snapshot)만
INDEX_MT, MANIFEST_MT = 'application/vnd.oci.image.index.v1+json', 'application/vnd.oci.image.manifest.v1+json'
STEPS = ('PREP', 'S1', 'S2', 'S3')
BUDGET = {'PREP': 0, 'S1': 3, 'S2': 0, 'S3': 2}    # 신규 서명 호출 예산(D72)
TITLE = re.compile(r'release-sign-probe (PREP|S1|S2|S3) approve=(true|false)')
SCENARIOS = {    # 시나리오 → (Image, 사전 상태)
    'S1': ('a', {'index': 'NONE', 'linux/amd64': 'NONE', 'linux/arm64': 'NONE'}),
    'S2': ('a', {'index': 'VALID', 'linux/amd64': 'VALID', 'linux/arm64': 'VALID'}),
    'S3': ('b', {'index': 'NONE', 'linux/amd64': 'VALID', 'linux/arm64': 'NONE'}),
}
VERSIONS = {'a': '0.0.1', 'b': '0.0.2'}
PINNED = {
    'a': {'index': 'sha256:f567b6ed0b475f532887b5334447665c1e8d088686f2880327783dcd87d1897f', 'linux/amd64': 'sha256:709e682d4d5e20976fc6336e8a43df7961a793b0ad11eb750999c4bd31b1dd0e', 'linux/arm64': 'sha256:27d6c696f978eb59de2f42d61e1450be0df941f2a7d0384f73a3219adc5a531b'},
    'b': {'index': 'sha256:2b14ca8b27b3abb33cd45800683ded8b746cc76a3f10473b3d4377fb9fa4eca0', 'linux/amd64': 'sha256:709e682d4d5e20976fc6336e8a43df7961a793b0ad11eb750999c4bd31b1dd0e', 'linux/arm64': 'sha256:d56139533ddcc5cbb546d6a0e009f5819582d407bb2d3615ff3845c40ebf311d'},
}
MAX_TOTAL_NEW_SIGNATURES = 5


def js(o):
    return json.dumps(o, sort_keys=True, separators=(',', ':')).encode()


def layer(text):
    """결정적 Tar(USTAR, mtime / uid 0) - 제품과 무관한 Byte."""
    data = text.encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w', format=tarfile.USTAR_FORMAT) as t:
        info = tarfile.TarInfo('probe.txt'); info.size = len(data); info.mtime = 0; info.mode = 0o644
        t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def synth(name):
    """Image a / b: (blobs {digest: bytes}, index bytes, {role: digest}). amd64는 a / b 공통(S3), arm64 / Index는 다르다."""
    blobs, plats = {}, []
    for arch, mark in (('amd64', 'amd64-a'), ('arm64', f'arm64-{name}')):
        lay = layer(f'inframesh release-sign probe {mark} - synthetic, not a product image\n')
        cfg = js({'architecture': arch, 'os': 'linux', 'rootfs': {'type': 'layers', 'diff_ids': [gate.sha(lay)]},
                  'config': {'Labels': {'org.inframesh.release-sign-probe': mark}}})
        man = js({'schemaVersion': 2, 'mediaType': MANIFEST_MT,
                  'config': {'mediaType': 'application/vnd.oci.image.config.v1+json', 'digest': gate.sha(cfg), 'size': len(cfg)},
                  'layers': [{'mediaType': 'application/vnd.oci.image.layer.v1.tar', 'digest': gate.sha(lay), 'size': len(lay)}]})
        for b in (lay, cfg, man): blobs[gate.sha(b)] = b
        plats.append({'mediaType': MANIFEST_MT, 'digest': gate.sha(man), 'size': len(man), 'platform': {'architecture': arch, 'os': 'linux'}})
    idx = js({'schemaVersion': 2, 'mediaType': INDEX_MT, 'manifests': plats, 'annotations': {'org.inframesh.release-sign-probe': f'image-{name}'}})
    blobs[gate.sha(idx)] = idx
    return blobs, idx, {'index': gate.sha(idx), 'linux/amd64': plats[0]['digest'], 'linux/arm64': plats[1]['digest']}


def built(name):
    blobs, idx, roles = synth(name)
    if roles != PINNED[name]: raise gate.Fail(f'synthetic image {name} differs from the pinned digests - not pushing / signing')
    return blobs, idx, roles


def load_probe_policy():
    pol = gate.load_policy(POLICY)
    if (pol['image'], pol['signatureRepository']) != (IMAGE, SIGREPO) or OPS in (pol['image'], pol['signatureRepository']):
        raise gate.Fail('probe policy must name exactly the probe image / signature packages')
    return pol


def title(step, approve):
    return f'release-sign-probe {step} approve={"true" if approve else "false"}'


def api(path):
    try:
        return json.loads(gate.gh_bytes('api', path))
    except ValueError:
        raise gate.Fail('GitHub API returned an unexpected response - stopped')


def run_history(pol, step, approve):
    """R42: 현재 Run이 이 Workflow(경로 + ID)의 attempt 1 실행인지, 전체 이력이 형식 안인지, 승인 서명 시나리오가 처음인지."""
    run_id = os.environ.get('GITHUB_RUN_ID', '')
    if not run_id.isdigit(): raise gate.Fail('run id missing - stopped')
    repo = pol['repository']
    cur = api(f'repos/{repo}/actions/runs/{run_id}')
    wid = cur.get('workflow_id')
    if not (isinstance(wid, int) and cur.get('path') == pol['workflow'] and cur.get('head_branch') == pol['ref'].removeprefix('refs/heads/')
            and cur.get('event') == pol['trigger'] and cur.get('run_attempt') == 1 and cur.get('display_title') == title(step, approve)):
        raise gate.Fail('current run is not attempt 1 of the probe workflow on main with the expected run name - stopped')
    if api(f'repos/{repo}/actions/workflows/{wid}').get('path') != pol['workflow']: raise gate.Fail('workflow id does not belong to the probe workflow - stopped')
    runs, total = [], None
    for page in range(1, 11):
        r = api(f'repos/{repo}/actions/workflows/{wid}/runs?per_page=100&page={page}')
        if not isinstance(r.get('workflow_runs'), list) or not isinstance(r.get('total_count'), int): raise gate.Fail('run history has an unexpected format - stopped')
        total = r['total_count']; runs += r['workflow_runs']
        if len(runs) >= total or not r['workflow_runs']: break
    if len(runs) != total or total > 1000 or len({x.get('id') for x in runs}) != total: raise gate.Fail('run history could not be read completely - stopped')
    if not all(isinstance(x.get('display_title'), str) and TITLE.fullmatch(x['display_title']) for x in runs):
        raise gate.Fail('run history has an unexpected run name - stopped')
    if int(run_id) not in {x.get('id') for x in runs}: raise gate.Fail('current run is missing from the run history - stopped')
    prior = [x for x in runs if x.get('id') != int(run_id)]
    if any(x.get('status') != 'completed' and x.get('id', 0) < int(run_id) for x in prior):
        raise gate.Fail('an earlier probe run has not finished - stopped')
    if approve and BUDGET[step] and any(x['display_title'] == title(step, True) for x in prior):
        raise gate.Fail(f'{step} was already dispatched with approval (finished, failed or cancelled) - not signing again (needs a separate approval)')


def check(step, approve):
    """모든 Registry 쓰기 / 신규 서명 호출 전의 실행 조건(R42 / R43)."""
    pol = load_probe_policy()
    if os.environ.get('GITHUB_RUN_ATTEMPT') != '1':
        raise gate.Fail('probe runs only as attempt 1 - a rerun could add signatures (start a new, separately approved dispatch instead)')
    if sum(BUDGET.values()) > MAX_TOTAL_NEW_SIGNATURES or any(BUDGET[s] != list(p.values()).count('NONE') for s, (_, p) in SCENARIOS.items()):
        raise gate.Fail('scenario plan exceeds the approved signature budget')
    oidc = bool(os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'))
    if oidc != (approve and BUDGET[step] > 0):
        raise gate.Fail('OIDC token access must exist only for an approved S1 / S3 run - stopped')
    gate.preflight(pol)
    run_history(pol, step, approve)
    for n in PINNED: built(n)
    gate.say(f'probe: {step} run conditions match the probe policy, new signature budget {BUDGET[step]}')
    return pol


def ops(path):
    """운영 Package Tag / Digest(읽기 전용) - 처음에는 기록, 다음에는 같아야 한다."""
    rc, out, _ = gate.run(['crane', 'ls', OPS])
    if rc: raise gate.Fail('production image tags could not be read')
    snap = {}
    for tag in sorted(out.decode().split()):
        rc, d, _ = gate.run(['crane', 'digest', f'{OPS}:{tag}'])
        if rc: raise gate.Fail('production image digest could not be read')
        snap[tag] = d.decode().strip()
    if not os.path.exists(path):
        json.dump(snap, open(path, 'w')); gate.say(f'production image: {len(snap)} tags recorded (read only)'); return
    if json.load(open(path)) != snap: raise gate.Fail('production image tags / digests changed during the probe - stop and report')
    gate.say(f'production image: {len(snap)} tags unchanged')


def seed(name):
    blobs, idx, roles = built(name)
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'blobs', 'sha256'))
        for dg, b in blobs.items():
            with open(os.path.join(d, 'blobs', 'sha256', dg[7:]), 'wb') as f: f.write(b)
        with open(os.path.join(d, 'oci-layout'), 'wb') as f: f.write(js({'imageLayoutVersion': '1.0.0'}))
        with open(os.path.join(d, 'index.json'), 'wb') as f:
            f.write(js({'schemaVersion': 2, 'manifests': [{'mediaType': INDEX_MT, 'digest': roles['index'], 'size': len(idx)}]}))
        if gate.run(['crane', 'push', d, f'{IMAGE}:{name}'])[0]: raise gate.Fail('synthetic image push failed - nothing signed')
    gate.registry_check(IMAGE, list(roles.items()))
    gate.say(f'probe: synthetic image {name} pushed to the probe image package')


def prepare():
    """PREP(R44): 합성 Image A / B + Probe Signature Package Marker. 서명 / OIDC 없음 - 같은 Byte라 반복해도 같은 결과(멱등)."""
    pol = check('PREP', False)
    for n in ('a', 'b'): seed(n)
    gate.prepare(pol)
    gate.say('probe: PREP done, 0 new signature calls')


def sign(scn, approve):
    pol = check(scn, approve)
    name, pre = SCENARIOS[scn]
    _, _, roles = built(name)
    cap = BUDGET[scn] if approve else 0
    with tempfile.TemporaryDirectory() as d:
        targets = os.path.join(d, 'targets.json')
        json.dump({'version': VERSIONS[name], 'index': roles['index'],
                   'platforms': {r: roles[r] for r in ('linux/amd64', 'linux/arm64')}}, open(targets, 'w'))
        gate.registry_check(IMAGE, list(roles.items()))    # PREP에서 Push한 고정 Digest - 이 단계는 Image를 쓰지 않는다
        got = {r: s for r, (s, _) in gate.states(pol, list(roles.items())).items()}
        if got != pre: raise gate.Fail(f'{scn}: signature states differ from the scenario precondition - not signing')
        calls = []
        real = gate.cosign

        def capped(p, *args):    # 신규 서명 호출 예산 - 호출 전에 센다(실패한 호출도 포함)
            if args and args[0] == 'sign':
                if len(calls) >= cap: raise gate.Fail(f'{scn}: signature call budget ({cap}) reached - stopped')
                calls.append(args[-1])
            return real(p, *args)
        gate.cosign = capped
        try:
            gate.sign(pol, targets, approve)
        finally:
            gate.cosign = real
        if len(calls) != cap: raise gate.Fail(f'{scn}: {len(calls)} signature calls, expected {cap}')
    gate.say(f'probe: {scn} done, {len(calls)} new signature call(s)')


def main(argv):
    try:
        cmd, args = (argv[0] if argv else ''), argv[1:]
        if cmd == 'ops' and len(args) == 1: ops(args[0])
        elif cmd == 'prepare' and not args: prepare()
        elif cmd == 'sign' and len(args) in (1, 2) and args[0] in SCENARIOS and args[1:] in ([], ['--approve-new']):
            sign(args[0], '--approve-new' in args)
        else:
            print(__doc__, file=sys.stderr); return 2
    except gate.Fail as e:
        print(f'::error::{e}'); return 1
    except gate.Unknown:
        print('::error::probe: external request failed'); return 1
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        print(f'::error::probe: {type(e).__name__}'); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
