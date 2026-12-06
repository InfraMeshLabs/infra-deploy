"""docker_evidence.py 로컬 시나리오 테스트(R21 / D41). gh는 이 파일의 가짜(JSON State)로 바꿔 끼운다.

    python3 .github/docker-publish/test_docker_evidence.py

GitHub에 아무것도 요청하지 않는다. create로 만든 실제 증거 파일을 가짜 API의 Artifact zip으로 돌려준다.
"""
import base64, copy, hashlib, io, json, os, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'docker_evidence.py')
REPO, VER, RUN = 'ExampleOrg/example', '1.2.3', 4242
COMMIT, SECRET = 'c' * 40, 'PRIVATE-MARKER-beef'
IDX, AMD, ARM = 'sha256:' + '1' * 64, 'sha256:' + '2' * 64, 'sha256:' + '3' * 64
T0 = '2026-12-05T10:00:00Z'


def fake_gh(argv):
    st = json.load(open(os.environ['FAKE_STATE']))
    if os.environ.get('FAKE_GH_FAIL') and os.environ['FAKE_GH_FAIL'] in ' '.join(argv):
        sys.stderr.write(f'HTTP 404: Not Found (https://api.github.com/repos/{SECRET})\n'); sys.exit(1)
    path = argv[-1]; jq = argv[argv.index('--jq') + 1] if '--jq' in argv else None
    if path not in st['api']: sys.stderr.write(f'HTTP 404 {SECRET}\n'); sys.exit(1)
    body = st['api'][path]
    if isinstance(body, str): sys.stdout.buffer.write(base64.b64decode(body)); sys.exit(0)
    if jq: print('\n'.join(json.dumps(x) for x in body[jq[1:-2]])); sys.exit(0)
    print(json.dumps(body)); sys.exit(0)


def zip_of(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for n, d in entries: z.writestr(n, d)
    return b.getvalue()


def job(name, attempt, start, end, conclusion='success'):
    return {'name': name, 'conclusion': conclusion, 'run_attempt': attempt, 'started_at': start, 'completed_at': end}


def make_evidence(d, **over):
    """docker_evidence.py create로 진짜 증거 파일을 만든다(build Job 환경 흉내)."""
    insp = os.path.join(d, 'inspect.json')
    json.dump({'schema': 'oci-inspect/1', 'status': 'PASS', 'findings': [], 'attestations': 0, 'index_digest': IDX,
               'platforms': {'linux/amd64': {'manifest_digest': AMD}, 'linux/arm64': {'manifest_digest': ARM}}}, open(insp, 'w'))
    env = {**os.environ, 'VERSION': VER, 'REVISION': COMMIT, 'GITHUB_RUN_ID': str(RUN), 'GITHUB_RUN_ATTEMPT': '1', 'LAYOUT_SHA256': '4' * 64,
           'LAYOUT_ARTIFACT_ID': '501', 'LAYOUT_ARTIFACT_NAME': f'docker-oci-v{VER}-{RUN}-1', 'LAYOUT_ARTIFACT_DIGEST': '5' * 64, **over}
    out = os.path.join(d, 'ev', 'docker-evidence.json')
    p = subprocess.run([sys.executable, '-I', TOOL, 'create', insp, out], capture_output=True, text=True, env=env)
    return p.returncode, (open(out, 'rb').read() if p.returncode == 0 else p.stdout + p.stderr)


def state(evidence, zdata=None, tag='lightweight', runs=None, jobs=None, ev_created='2026-12-05T10:20:00Z', lay_created='2026-12-05T10:10:00Z',
          ev_name=None, expired=False, on_main='behind', attempt=1, extra_arts=()):
    zdata = zdata if zdata is not None else zip_of([('docker-evidence.json', evidence)])
    zd = 'sha256:' + hashlib.sha256(zdata).hexdigest()
    api = {}
    if tag == 'annotated':
        api[f'repos/{REPO}/git/ref/tags/v{VER}'] = {'object': {'type': 'tag', 'sha': 'f' * 40}}
        api[f'repos/{REPO}/git/tags/{"f" * 40}'] = {'object': {'type': 'commit', 'sha': COMMIT}}
    else:
        api[f'repos/{REPO}/git/ref/tags/v{VER}'] = {'object': {'type': 'commit', 'sha': COMMIT}}
    api[f'repos/{REPO}'] = {'default_branch': 'main'}
    api[f'repos/{REPO}/compare/main...{COMMIT}'] = {'status': on_main}
    run = {'id': RUN, 'run_attempt': 1, 'path': '.github/workflows/docker-publish.yml', 'head_branch': f'v{VER}', 'head_sha': COMMIT,
           'event': 'push', 'conclusion': 'success', 'repository': {'full_name': REPO}}
    api[f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100'] = {'workflow_runs': runs if runs is not None else [run]}
    for a, js in (jobs or {1: [job('Build and inspect', 1, '2026-12-05T10:00:00Z', '2026-12-05T10:30:00Z'),
                               job('Push by digest', 1, '2026-12-05T10:31:00Z', '2026-12-05T10:40:00Z')]}).items():
        api[f'repos/{REPO}/actions/runs/{RUN}/attempts/{a}/jobs?per_page=100'] = {'jobs': js}
    api[f'repos/{REPO}/actions/runs/{RUN}/artifacts?per_page=100'] = {'artifacts': [
        *extra_arts,
        {'id': 501, 'name': f'docker-oci-v{VER}-{RUN}-{attempt}', 'digest': 'sha256:' + '5' * 64, 'expired': True, 'created_at': lay_created,
         'workflow_run': {'id': RUN}},
        {'id': 502, 'name': ev_name or f'docker-evidence-v{VER}-{RUN}-{attempt}', 'digest': zd, 'expired': expired, 'created_at': ev_created,
         'workflow_run': {'id': RUN}}]}
    api[f'repos/{REPO}/actions/artifacts/502/zip'] = base64.b64encode(zdata).decode()
    return {'api': api}


def verify(st, version=VER, **env):
    d = tempfile.mkdtemp(); sp = os.path.join(d, 'state.json'); json.dump(st, open(sp, 'w'))
    b = os.path.join(d, 'bin'); os.makedirs(b)
    open(os.path.join(b, 'gh'), 'w').write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.abspath(__file__)}" --fake-gh "$@"\n')
    os.chmod(os.path.join(b, 'gh'), 0o755)
    out = os.path.join(d, 'targets.json')
    p = subprocess.run([sys.executable, '-I', TOOL, 'verify', REPO, version, out], capture_output=True, text=True,
                       env={**os.environ, 'PATH': f'{b}:{os.environ["PATH"]}', 'FAKE_STATE': sp, **env})
    o = p.stdout + p.stderr
    OUTPUTS.append(o)
    return p.returncode, o, (json.load(open(out)) if p.returncode == 0 else None)


OUTPUTS = []


def expect(cond, label, out=''):
    if not cond:
        print(f'FAIL {label}\n{out}'); sys.exit(1)
    print(f'ok   {label}')


def edit(evidence, fn):
    doc = json.loads(evidence); fn(doc)
    return (json.dumps(doc, sort_keys=True, indent=2) + '\n').encode()


def main():
    d = tempfile.mkdtemp()
    rc, ev = make_evidence(d)
    expect(rc == 0, 'create: evidence from a passed inspection', ev)
    doc = json.loads(ev)
    expect(doc['build']['layout']['artifact']['digest'] == 'sha256:' + '5' * 64 and doc['oci'] == {'index': IDX, 'platforms': {'linux/amd64': AMD, 'linux/arm64': ARM}}
           and 'repository' not in json.dumps(doc) and REPO not in json.dumps(doc), 'create: digests recorded, no private repository name', ev)
    rc2, ev2 = make_evidence(tempfile.mkdtemp(), LAYOUT_ARTIFACT_DIGEST='sha256:' + '5' * 64)
    expect(rc2 == 0 and ev2 == ev, 'create: upload-artifact digest with or without sha256: prefix gives the same bytes (deterministic)')
    insp_fail = tempfile.mkdtemp(); json.dump({'status': 'FAIL', 'findings': [{'x': 1}]}, open(os.path.join(insp_fail, 'inspect.json'), 'w'))
    p = subprocess.run([sys.executable, '-I', TOOL, 'create', os.path.join(insp_fail, 'inspect.json'), os.path.join(insp_fail, 'o.json')],
                       capture_output=True, text=True, env={**os.environ, 'VERSION': VER})
    expect(p.returncode == 1 and not os.path.exists(os.path.join(insp_fail, 'o.json')), 'create: failed inspection -> no evidence', p.stdout)

    rc, o, t = verify(state(ev))
    expect(rc == 0 and t == {'version': VER, 'commit': COMMIT, 'index': IDX, 'platforms': {'linux/amd64': AMD, 'linux/arm64': ARM}},
           'verify: build run / attempt / artifacts / evidence agree -> targets (version, commit, digests only)', o)
    rc, o, t = verify(state(ev, tag='annotated'))
    expect(rc == 0 and t['commit'] == COMMIT, 'verify: annotated tag is dereferenced to its commit', o)

    run = state(ev)['api'][f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100']['workflow_runs'][0]
    for label, runs in {'two successful runs of the same commit (ambiguous, no latest pick)': [run, {**run, 'id': RUN + 1}],
                        'tag deleted and re-created (old failed run + new successful run)': [{**run, 'id': RUN - 1, 'head_sha': 'e' * 40, 'conclusion': 'failure'}, run],
                        'tag re-pushed after a failed build (failed + successful run)': [{**run, 'id': RUN - 1, 'conclusion': 'failure'}, run],
                        'no run of the docker workflow': [{**run, 'path': '.github/workflows/smoke-standalone-manual.yml'}],
                        'run of another tag only': [{**run, 'head_branch': 'v9.9.9'}]}.items():
        rc, o, _ = verify(state(ev, runs=runs))
        expect(rc == 1 and 'exactly one docker build run' in o, f'verify: {label} -> fail (D53 / R28)', o)
    for label, runs in {'only run failed': [{**run, 'conclusion': 'failure'}], 'run of another commit (tag moved)': [{**run, 'head_sha': 'd' * 40}],
                        'workflow_dispatch run': [{**run, 'event': 'workflow_dispatch'}]}.items():
        rc, o, _ = verify(state(ev, runs=runs))
        expect(rc == 1 and 'not a successful push build of the tag commit' in o, f'verify: {label} -> fail', o)
    for status in ('ahead', 'diverged'):
        rc, o, _ = verify(state(ev, on_main=status))
        expect(rc == 1 and 'not on the default branch' in o, f'verify: tag commit {status} of the default branch -> fail (trusted tag, R28)', o)
    nopush = {1: [job('Build and inspect', 1, '2026-12-05T10:00:00Z', '2026-12-05T10:30:00Z'),
                  job('Push by digest', 1, '2026-12-05T10:31:00Z', '2026-12-05T10:40:00Z', 'failure')]}
    rc, o, _ = verify(state(ev, jobs=nopush))
    expect(rc == 1 and 'digest push job did not succeed' in o, 'verify: digest push job not successful -> fail', o)

    # D41: Artifact를 만든 실행 / attempt
    rerun = {1: [job('Build and inspect', 1, '2026-12-05T10:00:00Z', '2026-12-05T10:30:00Z', 'failure')],
             2: [job('Build and inspect', 2, '2026-12-05T11:00:00Z', '2026-12-05T11:30:00Z'), job('Push by digest', 2, '2026-12-05T11:31:00Z', '2026-12-05T11:40:00Z')]}
    st = state(ev, jobs=rerun, ev_created='2026-12-05T11:20:00Z', lay_created='2026-12-05T11:10:00Z')
    for r in st['api'][f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100']['workflow_runs']: r['run_attempt'] = 2
    rc, o, _ = verify(st)
    expect(rc == 1 and 'artifact names do not match the build attempt' in o, 'verify: evidence named attempt 1 but built in attempt 2 -> fail (D41)', o)
    rc, o, _ = verify(state(ev, lay_created='2026-12-05T09:00:00Z'))
    expect(rc == 1 and 'exactly one layout artifact from the successful build' in o, 'verify: layout artifact outside the build job execution -> fail', o)
    two = {1: [job('Build and inspect', 1, '2026-12-05T10:00:00Z', '2026-12-05T10:15:00Z')],
           2: [job('Build and inspect', 2, '2026-12-05T10:16:00Z', '2026-12-05T10:30:00Z'),
               job('Push by digest', 2, '2026-12-05T10:31:00Z', '2026-12-05T10:40:00Z')]}    # 전체 재실행: 두 실행 모두 성공
    st = state(ev, jobs=two)
    for r in st['api'][f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100']['workflow_runs']: r['run_attempt'] = 2
    rc, o, _ = verify(st)
    expect(rc == 1 and 'exactly one successful build job execution' in o and 'release a new version' in o,
           'verify: re-run all jobs after a successful build (two successful builds = rebuild) -> fail (R36 / D53)', o)
    # R36: "Re-run failed jobs" - attempt 1의 build가 Layout Upload 뒤 실패, attempt 2에서 다시 성공. 남은 attempt 1 Layout은 쓰지 않는다
    rc2, ev2 = make_evidence(tempfile.mkdtemp(), GITHUB_RUN_ATTEMPT='2', LAYOUT_ARTIFACT_NAME=f'docker-oci-v{VER}-{RUN}-2')
    stale = {'id': 499, 'name': f'docker-oci-v{VER}-{RUN}-1', 'digest': 'sha256:' + '8' * 64, 'expired': True, 'created_at': '2026-12-05T10:10:00Z'}
    st = state(ev2, jobs=rerun, attempt=2, ev_created='2026-12-05T11:20:00Z', lay_created='2026-12-05T11:10:00Z', extra_arts=[stale])
    for r in st['api'][f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100']['workflow_runs']: r['run_attempt'] = 2
    rc, o, t = verify(st)
    expect(rc2 == 0 and rc == 0 and t['index'] == IDX, 'verify: re-run failed jobs after a failed build that left a layout artifact -> pass with the attempt 2 build (R36)', o)
    st['api'][f'repos/{REPO}/actions/runs/{RUN}/artifacts?per_page=100']['artifacts'].append({**stale, 'id': 498, 'name': f'docker-evidence-v{VER}-{RUN}-1'})
    rc, o, t = verify(st)
    expect(rc == 0, 'verify: leftover evidence of the failed build execution is ignored too (never selected)', o)
    st = state(ev, extra_arts=[{**stale, 'name': f'docker-evidence-v{VER}-{RUN}-1', 'id': 498, 'created_at': '2026-12-05T10:25:00Z'}])
    rc, o, _ = verify(st)
    expect(rc == 1 and 'exactly one evidence artifact' in o, 'verify: two evidence artifacts from the same successful build execution -> fail (ambiguous)', o)
    copied = {1: [job('Build and inspect', 1, '2026-12-05T10:00:00Z', '2026-12-05T10:30:00Z'), job('Push by digest', 1, '2026-12-05T10:31:00Z', '2026-12-05T10:40:00Z', 'failure')],
              2: [job('Build and inspect', 2, '2026-12-05T10:00:00Z', '2026-12-05T10:30:00Z'), job('Push by digest', 2, '2026-12-05T11:31:00Z', '2026-12-05T11:40:00Z')]}
    st = state(ev, jobs=copied)
    for r in st['api'][f'repos/{REPO}/actions/workflows/docker-publish.yml/runs?branch=v{VER}&event=push&per_page=100']['workflow_runs']: r['run_attempt'] = 2
    rc, o, t = verify(st)
    expect(rc == 0 and t['index'] == IDX, 'verify: push failed (e.g. after the digest push) and re-run failed jobs -> pass, build attempt 1 kept (D41)', o)
    rc, o, _ = verify(state(ev, ev_name=f'docker-evidence-v{VER}-{RUN}-2'))
    expect(rc == 1 and 'do not match the build attempt' in o, 'verify: evidence artifact name / attempt mismatch -> fail', o)
    rc, o, _ = verify(state(ev, expired=True))
    expect(rc == 1 and 'expired' in o, 'verify: expired evidence -> fail (no bypass, R14)', o)

    # 내용 / Byte
    st = state(ev); st['api'][f'repos/{REPO}/actions/artifacts/502/zip'] = base64.b64encode(zip_of([('docker-evidence.json', ev + b' ')])).decode()
    rc, o, _ = verify(st)
    expect(rc == 1 and 'differs from its artifact digest' in o, 'verify: downloaded evidence differs from the artifact digest -> fail', o)
    rc, o, _ = verify(state(ev, zdata=zip_of([('docker-evidence.json', ev), ('extra', b'x')])))
    expect(rc == 1 and 'only docker-evidence.json' in o, 'verify: extra file in the evidence artifact -> fail', o)
    for label, fn in {'commit': lambda x: x['source'].update({'commit': 'd' * 40}),
                      'run id': lambda x: x['build']['run'].update({'id': RUN + 1}) or x['build']['layout']['artifact'].update({'name': f'docker-oci-v{VER}-{RUN + 1}-1'}),
                      'layout artifact': lambda x: x['build']['layout']['artifact'].update({'id': 999}),
                      'layout artifact digest': lambda x: x['build']['layout']['artifact'].update({'digest': 'sha256:' + '6' * 64}),
                      'version': lambda x: x['release'].update({'version': '1.2.4', 'tag': 'v1.2.4'}) or x['build']['layout']['artifact'].update({'name': f'docker-oci-v1.2.4-{RUN}-1'})}.items():
        rc, o, _ = verify(state(edit(ev, fn)))
        expect(rc == 1 and 'does not match the build run' in o, f'verify: evidence {label} differs from the API -> fail', o)
    for label, fn in {'inspection not passed': lambda x: x['inspection'].update({'result': 'FAIL'}),
                      'attestation present': lambda x: x['inspection'].update({'attestations': 1}),
                      'extra platform': lambda x: x['oci']['platforms'].update({'linux/s390x': 'sha256:' + '7' * 64}),
                      'same digest twice': lambda x: x['oci']['platforms'].update({'linux/arm64': AMD}),
                      'other image': lambda x: x.update({'image': 'ghcr.io/x/y'}), 'extra key': lambda x: x.update({'note': 'x'}),
                      'other build job': lambda x: x['build'].update({'job': 'Smoke'})}.items():
        rc, o, _ = verify(state(edit(ev, fn)))
        expect(rc == 1 and 'evidence:' in o, f'verify: {label} -> fail', o)
    dup = ev.replace(b'"profile":', b'"profile": "x", "profile":', 1)
    rc, o, _ = verify(state(dup))
    expect(rc == 1, 'verify: duplicate JSON key -> fail', o)

    # 입력 / API 오류 / 출력
    rc, o, _ = verify(state(ev), version='1.2.3; echo pwned')
    expect(rc == 1 and 'invalid version' in o, 'verify: user version is format-checked only', o)
    rc, o, _ = verify(state(ev), version='1.2.4')
    expect(rc == 1 and 'GitHub API request failed' in o, 'verify: version without a tag -> fail', o)
    for part in ('git/ref', 'compare/', 'runs?', 'attempts/1/jobs', 'artifacts?', '/zip'):
        rc, o, _ = verify(state(ev), FAKE_GH_FAIL=part)
        expect(rc == 1 and 'GitHub API request failed' in o, f'verify: API error at {part} -> fail with a fixed message', o)
    expect(all(SECRET not in o for o in OUTPUTS), f'output: API error text / private names never printed ({len(OUTPUTS)} runs)')
    allowed = ('::error::', 'docker build evidence verified: ')
    lines = [l for o in OUTPUTS for l in o.splitlines() if l.strip()]
    expect(all(l.startswith(allowed) for l in lines), 'output: only fixed error / success lines', '\n'.join(l for l in lines if not l.startswith(allowed)))
    print('all passed')


if __name__ == '__main__':
    fake_gh(sys.argv[2:]) if sys.argv[1:2] == ['--fake-gh'] else main()
