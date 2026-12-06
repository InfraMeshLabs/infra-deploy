"""Phase 6F Probe 로컬 테스트(R40 ~ R44) - 실제 Registry / Sigstore / GitHub 요청 없음. 승인된 test_signature_gate.py의 가짜 crane / cosign / gh를 재사용한다.

    python3 .github/release-sign-probe/test_probe.py [승인된 .github/release-sign 경로(기본: 같은 저장소)]
"""
import json, os, re, subprocess, sys, tempfile
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
APPROVED = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith('--fake-') else os.path.join(ROOT, '.github', 'release-sign')
if len(sys.argv) > 1 and sys.argv[1].startswith('--fake-'): APPROVED = os.environ['PROBE_APPROVED']
sys.path.insert(0, APPROVED)
import test_signature_gate as T    # noqa: E402 - 승인된 가짜 도구 / 합성 인증서
sys.path.insert(0, HERE)
import probe    # noqa: E402

WF = os.path.join(ROOT, '.github', 'workflows', 'release-sign-probe.yml')
PROD_WF = os.path.join(os.path.dirname(os.path.dirname(APPROVED)), '.github', 'workflows', 'release-sign.yml')
PP = json.load(open(os.path.join(HERE, 'probe-policy.json')))
PROBE_ID = f'https://github.com/{PP["repository"]}/{PP["workflow"]}@{PP["ref"]}'
P = T.P
PROBE_EXT = {f'{P}.9': PROBE_ID, f'{P}.18': PROBE_ID, f'{P}.23': PP['environment'],
             f'{P}.24': f'{PP["oidcSubjectConfig"]["sub_claim_prefix"]}:environment:{PP["environment"]}'}
WID = 77
REPO_API = f'repos/{PP["repository"]}/actions'


def expect(cond, label, out=''):
    T.expect(cond, label, out)


# ---- 가짜 crane / gh 확장 - 나머지는 승인된 가짜 도구 ----
def fake_crane(argv):
    if argv[0] not in ('push', 'ls', 'digest'): return T.fake_crane(argv)
    st = T.load(); st['calls'].append('crane ' + ' '.join(argv)); T.save(st)
    if argv[0] == 'push':
        layout, ref = argv[1], argv[2]
        name, _, tag = ref.rpartition(':')
        r = st['repos'].setdefault(name, {'tags': {}, 'manifests': {}, 'blobs': {}})
        top = json.load(open(os.path.join(layout, 'index.json')))['manifests']
        assert len(top) == 1, top
        mans = {top[0]['digest']} | {m['digest'] for m in json.load(open(os.path.join(layout, 'blobs', 'sha256', top[0]['digest'][7:])))['manifests']}
        for f in os.listdir(os.path.join(layout, 'blobs', 'sha256')):
            T.put(r, 'manifests' if 'sha256:' + f in mans else 'blobs', open(os.path.join(layout, 'blobs', 'sha256', f), 'rb').read())
        r['tags'][tag] = top[0]['digest']; T.save(st); sys.exit(0)
    name, _, tag = argv[1].rpartition(':') if argv[0] == 'digest' else (argv[1], '', '')
    r = st['repos'].get(name)
    if r is None: sys.stderr.write('NAME_UNKNOWN\n'); sys.exit(1)
    print('\n'.join(sorted(r['tags'])) if argv[0] == 'ls' else r['tags'][tag]); sys.exit(0)


def fake_gh(argv):
    path = argv[-1]
    if not path.startswith(f'{REPO_API}/runs/') and not path.startswith(f'{REPO_API}/workflows/'): return T.fake_gh(argv)
    st = T.load(); st['calls'].append('gh ' + ' '.join(argv)); T.save(st)
    if os.environ.get('FAKE_GH_FAIL'): sys.stderr.write(f'HTTP 403: {T.SECRET}\n'); sys.exit(1)
    runs, u = st['probe_runs'], urlsplit(path)
    if u.path.startswith(f'{REPO_API}/runs/'):
        r = [x for x in runs if str(x['id']) == u.path.rsplit('/', 1)[1]]
        if not r: sys.stderr.write('HTTP 404\n'); sys.exit(1)
        print(json.dumps(r[0])); sys.exit(0)
    parts = u.path[len(f'{REPO_API}/workflows/'):].split('/')
    if parts[0] != str(WID): sys.stderr.write('HTTP 404\n'); sys.exit(1)
    if len(parts) == 1: print(json.dumps({'id': WID, 'path': os.environ.get('FAKE_WF_PATH', PP['workflow'])})); sys.exit(0)
    q = parse_qs(u.query); n = int(os.environ.get('FAKE_PAGE_SIZE') or q['per_page'][0]); page = int(q['page'][0])
    newest = sorted(runs, key=lambda x: -x['id'])
    total = len(runs) + int(os.environ.get('FAKE_TOTAL_EXTRA', '0'))
    print(json.dumps({'total_count': total, 'workflow_runs': newest[(page - 1) * n:page * n]})); sys.exit(0)


class Env:
    def __init__(self):
        self.d = tempfile.mkdtemp(); self.state = os.path.join(self.d, 'state.json'); self.next = 1000
        ops = {'tags': {}, 'manifests': {}, 'blobs': {}}
        for tag in ('0.3.0', 'latest'): ops['tags'][tag] = T.put(ops, 'manifests', f'ops {tag}'.encode())
        json.dump({'repos': {probe.OPS: ops}, 'calls': [], 'crypto_ok': [], 'oidc': PP['oidcSubjectConfig'], 'runs': {}, 'code': {},
                   'probe_runs': []}, open(self.state, 'w'))
        bindir = os.path.join(self.d, 'bin'); os.makedirs(bindir)
        for tool in ('crane', 'cosign', 'gh'):
            p = os.path.join(bindir, tool)
            open(p, 'w').write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.abspath(__file__)}" --fake-{tool} "$@"\n'); os.chmod(p, 0o755)
        ev = os.path.join(self.d, 'event.json'); json.dump({'repository': {'visibility': 'public'}}, open(ev, 'w'))
        home = os.path.join(self.d, 'home'); os.makedirs(home)
        self.env = {'PATH': f'{bindir}:{os.environ["PATH"]}', 'FAKE_STATE': self.state, 'HOME': home, 'PROBE_APPROVED': APPROVED,
                    'GITHUB_EVENT_PATH': ev, 'GITHUB_REPOSITORY': PP['repository'], 'GITHUB_REPOSITORY_ID': PP['repositoryId'],
                    'GITHUB_REPOSITORY_OWNER_ID': PP['ownerId'], 'GITHUB_REF': PP['ref'], 'GITHUB_EVENT_NAME': PP['trigger'],
                    'GITHUB_WORKFLOW_REF': f'{PP["repository"]}/{PP["workflow"]}@{PP["ref"]}', 'RUNNER_ENVIRONMENT': 'github-hosted',
                    'GITHUB_RUN_ATTEMPT': '1', 'FAKE_SIGN_KIND': json.dumps({'san': PROBE_ID, 'ext': PROBE_EXT})}

    def st(self):
        return json.load(open(self.state))

    def edit(self, f):
        st = self.st(); f(st); json.dump(st, open(self.state, 'w'))

    def add_run(self, title, status='completed', conclusion='success', **kw):
        self.next += 1
        r = {'id': self.next, 'workflow_id': WID, 'path': PP['workflow'], 'head_branch': 'main', 'event': 'workflow_dispatch', 'run_attempt': 1,
             'display_title': title, 'status': status, 'conclusion': conclusion, **kw}
        self.edit(lambda st: st['probe_runs'].append(r))
        return r['id']

    def go(self, step, approve=False, oidc=None, run=None, **env):
        """Workflow 1회 Dispatch를 흉내 낸다: 실행 이력에 현재 Run을 넣고 해당 Job의 probe 명령을 실행한 뒤 완료로 바꾼다."""
        rid = self.add_run(probe.title(step, approve), status='in_progress', conclusion=None, **(run or {}))
        if oidc is None: oidc = approve and step in ('S1', 'S3')
        args = ['prepare'] if step == 'PREP' else ['sign', step] + (['--approve-new'] if approve else [])
        env = {'GITHUB_RUN_ID': str(rid), **({'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://oidc.invalid/token'} if oidc else {}), **env}
        rc, out = self.run(os.path.join(HERE, 'probe.py'), *args, **env)

        def done(st):
            for x in st['probe_runs']:
                if x['id'] == rid: x.update(status='completed', conclusion='success' if rc == 0 else 'failure')
        self.edit(done)
        return rc, out

    def run(self, script, *args, **env):
        p = subprocess.run([sys.executable, '-I', script, *args], capture_output=True, text=True, env={**self.env, **env})
        T.OUTPUTS.append((p.returncode, p.stdout + p.stderr))
        return p.returncode, p.stdout + p.stderr

    def ops(self, path):
        return self.run(os.path.join(HERE, 'probe.py'), 'ops', path)

    def signs(self):
        return [c for c in self.st()['calls'] if c.startswith('cosign[') and '] sign ' in c]

    def writes(self):
        return [c for c in self.st()['calls'] if c.split(' ', 2)[:2] in (['crane', 'push'], ['crane', 'append'])] + self.signs()


def job_blocks(wf):
    body = wf.split('\njobs:\n', 1)[1]
    names = re.findall(r'^  ([\w-]+):$', body, re.M)
    parts = re.split(r'^  [\w-]+:$', body, flags=re.M)[1:]
    return dict(zip(names, parts))


def main():
    # ---- 정적: Workflow ----
    wf = open(WF).read()
    code = '\n'.join(l for l in wf.splitlines() if not l.lstrip().startswith('#'))    # 주석 제외
    on = re.search(r'^on:\n((?:  .*\n|\n)+?)^\S', wf, re.M).group(1)
    expect(re.findall(r'^  (\w+):', on, re.M) == ['workflow_dispatch'] and not re.search(r'^\s*(push|pull_request\w*|schedule|workflow_run|repository_dispatch):', code, re.M),
           'workflow: workflow_dispatch only (no push / PR / schedule / workflow_run trigger)', on)
    jobs = job_blocks(wf)
    perms = {j: dict(re.findall(r'^      ([\w-]+): (\w+)', re.search(r'^    permissions:\n((?:      .*\n)+)', b, re.M).group(1), re.M)) for j, b in jobs.items()}
    expect(re.search(r'^permissions: \{\}$', wf, re.M) and perms == {
        'prepare': {'contents': 'read', 'actions': 'read', 'packages': 'write'},
        'check': {'contents': 'read', 'actions': 'read', 'packages': 'read'},
        'sign': {'contents': 'read', 'actions': 'read', 'id-token': 'write', 'packages': 'write'}} and code.count('id-token') == 1,
           'workflow: permissions {} at top, id-token: write only in the sign job (PREP / S2 / unapproved jobs cannot request OIDC)', str(perms))
    base = "github.repository == 'InfraMeshLabs/infra-deploy' && github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch' && github.run_attempt == '1' && "
    conds = {}
    for j, b in jobs.items():
        m = re.search(r'^    if: (.*)$', b, re.M)
        expect(m and m.group(1).startswith(base) and '    environment: release-sign-probe\n' in b, f'workflow: {j} job gated on repository / main / dispatch / attempt 1 + approval environment')
        conds[j] = m.group(1)[len(base):].replace('&&', ' and ').replace('||', ' or ').replace('!inputs.approve_new_signatures', '(not approve)') \
            .replace('inputs.approve_new_signatures', 'approve').replace('inputs.step', 'step')
    table = {(s, a): [j for j, c in conds.items() if eval(c, {}, {'step': s, 'approve': a})] for s in probe.STEPS for a in (False, True)}
    expect(table == {('PREP', False): ['prepare'], ('PREP', True): [], ('S1', False): ['check'], ('S1', True): ['sign'], ('S2', False): ['check'],
                     ('S2', True): ['check'], ('S3', False): ['check'], ('S3', True): ['sign']},
           'workflow: exactly one job per input; only approved S1 / S3 reach the OIDC job, PREP never signs', str(table))
    expect('concurrency:\n  group: release-sign-probe\n  cancel-in-progress: false\n' in wf and 'concurrency' not in ''.join(jobs.values())
           and 'run-name: release-sign-probe ${{ inputs.step }} approve=${{ inputs.approve_new_signatures }}\n' in wf,
           'workflow: one fixed workflow-wide concurrency group without cancellation, run-name = step + approval')
    expect('secrets.' not in code and 'create-github-app-token' not in code and 'artifact' not in code.lower() and 'continue-on-error' not in code
           and 'infra-console' not in code and 'push' not in jobs['sign'].replace('if: always()', '') and 'prepare' not in jobs['sign'],
           'workflow: no secrets / private app / artifacts / continue-on-error / production image; sign job neither pushes images nor prepares')
    uses = re.findall(r'uses: (\S+)@(\S+)', wf)
    prod_uses = set(re.findall(r'uses: (\S+)@(\S+)', open(PROD_WF).read())) if os.path.exists(PROD_WF) else None
    expect(uses and all(re.fullmatch(r'[0-9a-f]{40}', s) for _, s in uses) and (prod_uses is None or set(uses) <= prod_uses),
           'workflow: every action pinned to a full commit SHA, same SHAs as the approved release-sign.yml', str(uses))
    expect(wf.count('persist-credentials: false') == wf.count('actions/checkout@') == 3, 'workflow: every checkout without persisted credentials')
    # ---- 정적: 실행 코드 / Tool Hash / Shadowing ----
    for f in ('signature_gate.py', 'check_cert.py', 'install-tools.sh'):
        expect(open(os.path.join(HERE, f), 'rb').read() == open(os.path.join(APPROVED, f), 'rb').read(), f'code: {f} is byte-identical to the approved copy (tool hashes included)')
    names = [n for n in sorted(os.listdir(HERE)) if n != '__pycache__']
    expect(names == ['check_cert.py', 'install-tools.sh', 'probe-policy.json', 'probe.py', 'signature_gate.py', 'test_probe.py']
           and not ({n[:-3] for n in names if n.endswith('.py')} & set(sys.stdlib_module_names)) and not any(os.path.islink(os.path.join(HERE, n)) for n in names),
           'code: probe folder holds only the 6 expected files, no symlink, no standard-module shadowing', str(names))
    # ---- 정적: 정책 / Identity / 합성 Image / 예산 ----
    import signature_gate as gate, check_cert as cc
    ppol, prod = gate.load_policy(os.path.join(HERE, 'probe-policy.json')), gate.load_policy(os.path.join(APPROVED, 'signing-policy.json'))
    expect((ppol['image'], ppol['signatureRepository']) == (probe.IMAGE, probe.SIGREPO) == ('ghcr.io/inframeshlabs/release-sign-probe-image', 'ghcr.io/inframeshlabs/release-sign-probe-signatures')
           and probe.OPS not in (ppol['image'], ppol['signatureRepository']) and probe.SIGREPO != prod['signatureRepository']
           and ppol['identity'] != prod['identity'] and ppol['subject'] != prod['subject'],
           'policy: exact D69 probe packages, separate from the production image / signature package and identity')
    probe_cert, prod_cert = T.cert_der(PROBE_ID, {**T.good_ext(), **PROBE_EXT}), T.cert_der(T.IDENTITY, T.good_ext())
    expect(cc.check(probe_cert, prod['expected']) and not cc.check(probe_cert, ppol['expected']) and cc.check(prod_cert, ppol['expected']),
           'identity: probe certificate rejected by the production policy, production certificate rejected by the probe policy')
    a, b = probe.synth('a')[2], probe.synth('b')[2]
    expect(a == probe.PINNED['a'] and b == probe.PINNED['b'] and a['linux/amd64'] == b['linux/amd64'] and len({a['index'], b['index'], a['linux/arm64'], b['linux/arm64'], a['linux/amd64']}) == 5
           and probe.synth('a')[0] == probe.synth('a')[0], 'synthetic: deterministic, pinned, amd64 shared by A and B, everything else distinct')
    expect(probe.BUDGET == {'PREP': 0, 'S1': 3, 'S2': 0, 'S3': 2} and sum(probe.BUDGET.values()) == probe.MAX_TOTAL_NEW_SIGNATURES == 5,
           'plan: new signature budget PREP 0 + S1 3 + S2 0 + S3 2 = 5 (D72)')

    # ---- 실행 조건(R42 / R43) - 모두 Registry 쓰기 / 서명 전에 멈춘다 ----
    e = Env()
    for label, kw in (('attempt 2 (rerun)', {'GITHUB_RUN_ATTEMPT': '2'}),
                      ('production workflow ref', {'GITHUB_WORKFLOW_REF': f'{PP["repository"]}/.github/workflows/release-sign.yml@{PP["ref"]}'}),
                      ('non-main ref', {'GITHUB_REF': 'refs/heads/probe/x'}), ('push event', {'GITHUB_EVENT_NAME': 'push'}),
                      ('OIDC available in PREP', {'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://oidc.invalid/token'}),
                      ('run history unreadable', {'FAKE_GH_FAIL': '1'}), ('workflow id of another workflow', {'FAKE_WF_PATH': '.github/workflows/release-sign.yml'}),
                      ('run history incomplete', {'FAKE_TOTAL_EXTRA': '1'})):
        rc, out = e.go('PREP', **kw)
        expect(rc == 1 and not e.writes(), f'conditions: {label} - stopped before any registry write / signature', out)
    for label, run in (('current run is attempt 2 in the API', {'run_attempt': 2}), ('current run from another workflow path', {'path': '.github/workflows/x.yml'}),
                       ('current run on another branch', {'head_branch': 'dev'}), ('run name renders the boolean differently', {'display_title': 'release-sign-probe PREP approve=False'}),
                       ('run name of another step (input / job mismatch)', {'display_title': probe.title('S2', False)})):
        x = Env(); rc, out = x.go('PREP', run=run)    # 새 이력 - 형식 밖 실행 이름은 이후 모든 실행을 멈추게 한다
        expect(rc == 1 and not x.writes(), f'history: {label} - stopped', out)
    rc, out = e.go('S2', oidc=True)
    expect(rc == 1 and not e.writes(), 'oidc: S2 with OIDC token access - stopped (S2 must run without id-token)', out)
    rc, out = e.go('S1', approve=True, oidc=False)
    expect(rc == 1 and not e.signs(), 'oidc: approved S1 without OIDC job - stopped', out)

    # 이력 형식 / 동시 실행
    h = Env(); h.add_run('Release Sign Probe')
    rc, out = h.go('PREP')
    expect(rc == 1 and not h.writes(), 'history: an unexpected run name anywhere in the history - stopped', out)
    h = Env(); h.add_run(probe.title('S2', False), status='queued', conclusion=None)
    rc, out = h.go('PREP')
    expect(rc == 1 and not h.writes(), 'history: an earlier run not finished (queued / in progress) - stopped', out)
    h = Env()
    for _ in range(5): h.add_run(probe.title('S2', False))
    rc, out = h.go('PREP', FAKE_PAGE_SIZE='2')
    calls = [c for c in h.st()['calls'] if '/runs?per_page=100&page=' in c]
    expect(rc == 0 and len(calls) == 3, 'history: every page read (6 runs, page size 2 = 3 pages)', out + str(calls))

    # ---- 운영 Package: 읽기만 ----
    snap = os.path.join(e.d, 'ops.json')
    rc, out = e.ops(snap); rc2, out2 = e.ops(snap)
    expect(rc == rc2 == 0 and 'unchanged' in out2, 'ops: production tags recorded then compared (read only)', out + out2)

    # ---- PREP(R44) → S1 → S2 → S3 ----
    rc, out = e.go('S1', approve=True)
    expect(rc == 1 and not e.signs(), 'S1 before PREP: synthetic image missing - nothing signed', out)
    rc, out = e.go('PREP')
    st = e.st()
    expect(rc == 0 and st['repos'][probe.IMAGE]['tags'] == {'a': probe.PINNED['a']['index'], 'b': probe.PINNED['b']['index']}
           and 'signature-repository' in st['repos'][probe.SIGREPO]['tags'] and not e.signs() and 'probe: PREP done, 0 new signature calls' in out,
           'PREP: images A / B + marker in the probe packages only, 0 signature calls, no OIDC', out)
    rc, out = e.go('PREP')
    expect(rc == 0 and not e.signs(), 'PREP repeated: idempotent (same bytes, marker kept), 0 signature calls', out)
    pushes = len([c for c in e.st()['calls'] if c.startswith('crane push')])
    rc, out = e.go('S1')
    expect(rc == 1 and not e.signs() and '3 required signature(s) missing' in out, 'S1 without approval (no-OIDC job): reports 3 missing, nothing signed', out)
    rc, out = e.go('S2', approve=True)
    expect(rc == 1 and not e.signs(), 'S2 before S1: precondition (all VALID) fails, nothing signed', out)
    rc, out = e.go('S3', approve=True)
    expect(rc == 1 and not e.signs(), 'S3 before S1: precondition (amd64 A VALID) fails, nothing signed - not even the 2 budgeted calls', out)
    rc, out = e.go('S1', approve=True)
    expect(rc == 1 and not e.signs(), 'S1 after an earlier approved S1 dispatch that signed nothing (failed before PREP): refused - one approved dispatch per scenario', out)
    f = Env(); f.go('PREP')
    rc, out = f.go('S1', approve=True)
    expect(rc == 0 and len(f.signs()) == 3 and 'probe: S1 done, 3 new signature call(s)' in out, 'S1: exactly 3 new signature calls, all VALID', out)
    rc, out = f.go('S1', approve=True)
    expect(rc == 1 and len(f.signs()) == 3, 'S1 dispatched again: refused by run history, still 3', out)
    rc, out = f.go('S2')
    rc2, out2 = f.go('S2', approve=True)
    expect(rc == rc2 == 0 and len(f.signs()) == 3 and 'already valid - nothing signed' in out, 'S2 (with or without approval): existing signatures reused, 0 new calls', out + out2)
    rc, out = f.go('S3', approve=True)
    expect(rc == 0 and len(f.signs()) == 5 and 'probe: S3 done, 2 new signature call(s)' in out
           and not any(probe.PINNED['a']['linux/amd64'][7:] in c for c in f.signs()[3:]), 'S3: 2 new calls (index B / arm64 B), amd64 A reused - total 5', out)
    for scn in ('S1', 'S3'):
        rc, out = f.go(scn, approve=True)
        expect(rc == 1 and len(f.signs()) == 5, f'{scn} after completion: refused, total stays 5', out)
    expect(len([c for c in f.st()['calls'] if c.startswith('crane push')]) == 2 and pushes == 4,
           'images: pushed only by PREP (S1 / S2 / S3 never write the image package)')
    expect(all(probe.OPS + ':' not in c and probe.OPS + '@' not in c for c in e.writes() + f.writes()), 'ops: no write ever targets the production image')
    rc, out = e.ops(snap)
    expect(rc == 0 and 'unchanged' in out, 'ops: production tags / digests unchanged', out)

    # ---- 중단 조건 ----
    g = Env(); g.go('PREP')
    rc, out = g.go('S1', approve=True, FAKE_SIGN_KIND='{}')
    expect(rc == 1 and len(g.signs()) == 1, 'wrong identity: first signature is not VALID for the probe policy - stops after 1 call, no retry', out)
    g = Env(); g.go('PREP')
    rc, out = g.go('S1', approve=True, FAKE_SIGN_FAIL='1')
    expect(rc == 1 and len(g.signs()) == 1, 'signing failure: the failed call counts, stops, no retry', out)
    rc, out = g.go('S1', approve=True)
    expect(rc == 1 and len(g.signs()) == 1, 'after a failed approved S1 (targets still NONE - Rekor may hold an entry): new dispatch refused, no extra signature', out)
    g = Env(); g.go('PREP'); g.add_run(probe.title('S1', True), conclusion='cancelled')
    rc, out = g.go('S1', approve=True)
    expect(rc == 1 and not g.signs(), 'after a cancelled approved S1: new dispatch refused (conservative)', out)
    g = Env(); g.go('PREP'); g.add_run(probe.title('S3', False), status='queued', conclusion=None, id=99999)
    rc, out = g.go('S1', approve=True)
    expect(rc == 0 and len(g.signs()) == 3, 'history: a later queued run does not block the current one (it checks itself when it starts)', out)
    i = Env(); i.ops(os.path.join(i.d, 'o.json')); i.edit(lambda st: st['repos'][probe.OPS]['tags'].update({'0.3.0': 'sha256:' + 'e' * 64}))
    rc, out = i.ops(os.path.join(i.d, 'o.json'))
    expect(rc == 1, 'ops: a production tag change is reported as failure', out)
    src = open(os.path.join(HERE, 'probe.py')).read()
    expect("if roles != PINNED[name]" in src and probe.built('a')[2] == probe.PINNED['a'], 'synthetic: push / sign only after the built digests equal the pinned digests')

    allowed = ('signature ', 'registry: ', 'trusted root: ', 'probe: ', 'production image: ', 'v0.0.1: ', 'v0.0.2: ', '::error::')
    expect(all(T.SECRET not in out for _, out in T.OUTPUTS), f'output: injected private stderr / API text never printed ({len(T.OUTPUTS)} runs)')
    bad = [l for _, out in T.OUTPUTS for l in out.splitlines() if l.strip() and not l.startswith(allowed)]
    expect(not bad, 'output: every printed line is from the allow-list', '\n'.join(bad[:5]))
    print('all passed')


if __name__ == '__main__':
    tool = {'--fake-crane': fake_crane, '--fake-cosign': T.fake_cosign, '--fake-gh': fake_gh}.get(sys.argv[1] if len(sys.argv) > 1 else '')
    tool(sys.argv[2:]) if tool else main()
