"""release-sign.yml 정적 회귀 테스트(R17 / R23 / R26 / D49) - Workflow 텍스트와 복사본 동일성을 확인한다.

    python3 .github/release-sign/test_release_sign_workflow.py [<infra-console 작업 트리>]

infra-console 경로를 주면 이 폴더의 Script가 infra-console 원본과 Byte 단위로 같은지도 확인한다(복사 동기화).
GitHub / Registry / Sigstore에 아무것도 요청하지 않는다.
"""
import hashlib, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
WF = open(os.path.join(ROOT, '.github', 'workflows', 'release-sign.yml'), encoding='utf-8').read()
COPIES = {'docker_evidence.py': 'docker-publish', 'signature_gate.py': 'docker-publish', 'check_cert.py': 'docker-publish',
          'install-tools.sh': 'docker-publish', 'signing-policy.json': 'docker-publish', 'release_manifest.py': 'standalone',
          'test_signature_gate.py': 'docker-publish', 'test_docker_evidence.py': 'docker-publish', 'test_check_cert.py': 'docker-publish'}
PINS = {'actions/checkout': '11d5960a326750d5838078e36cf38b85af677262 # v4.4.0',
        'actions/create-github-app-token': 'fee1f7d63c2ff003460e3d139729b119787bc349 # v2.2.2',
        'docker/login-action': 'c94ce9fb468520275223c153574b00df6fe4bcc9 # v3.7.0'}


def expect(cond, label, detail=''):
    if not cond:
        print(f'FAIL {label}\n{detail}'); sys.exit(1)
    print(f'ok   {label}')


def job(name):
    return re.search(rf'^  {name}:\n(.*?)(?=^  [a-z_-]+:\n|\Z)', WF.split('\njobs:\n', 1)[1], re.M | re.S).group(1)


def main():
    head = WF.split('\njobs:\n', 1)[0]
    verify, sign = job('verify'), job('sign')
    expect(re.search(r'^on:\n  workflow_dispatch:\n', WF, re.M) is not None and 'push:' not in head and 'pull_request' not in WF
           and 'schedule' not in head, 'trigger: workflow_dispatch only (no push / pull_request_target / schedule)')
    expect(re.search(r'^permissions: \{\}$', WF, re.M) is not None, 'no workflow-level permissions')
    expect("if: github.repository == 'InfraMeshLabs/infra-deploy' && github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch'" in verify
           and 'needs: verify' in sign, 'guard: this repository, main, workflow_dispatch - sign runs only after verify')
    expect('group: release-sign' in head and 'cancel-in-progress: false' in head, 'one signing run at a time (no cancel)')
    perm = lambda j: re.search(r'permissions:\n((?:\s+[a-z-]+: \w+.*\n)+)', j).group(1)
    expect(re.findall(r'([a-z-]+): (\w+)', perm(verify)) == [('contents', 'read'), ('actions', 'read')],
           'verify job: contents / actions read only - no id-token, no registry write', perm(verify))
    expect(re.findall(r'([a-z-]+): (\w+)', perm(sign)) == [('contents', 'read'), ('id-token', 'write'), ('packages', 'write')],
           'sign job: id-token + registry write only', perm(sign))
    expect(WF.count('id-token') == 1 + head.count('id-token') and 'id-token' not in verify, 'id-token appears only in the sign job')
    expect('create-github-app-token' in verify and 'create-github-app-token' not in sign and 'RELEASE_VERIFY_APP' not in sign
           and 'environment:' not in sign and 'environment: release-verify' in verify,
           'private read App Token only in verify (environment-scoped secrets); sign job has no App token / environment')
    app = verify.split('create-github-app-token', 1)[1].split('- name:', 1)[0]
    expect(re.findall(r'permission-([a-z-]+): (\w+)', app) == [('contents', 'read'), ('actions', 'read')]
           and 'repositories: ${{ secrets.RELEASE_VERIFY_SOURCE_REPO_NAME }}' in app and 'owner: InfraMeshLabs' in app,
           'App token: one private source repository (from an environment secret), Contents / Actions read only', app)
    expect('infra-console' not in WF and 'SOURCE_REPO: ${{ secrets.RELEASE_VERIFY_SOURCE_REPO }}' in verify,
           'R30 / D26: the private repository identifier is not written in the public workflow (masked environment secret only)')
    pol = json.load(open(os.path.join(HERE, 'signing-policy.json')))
    expect(pol['signatureRepository'] != pol['image'] and 'packages: write' in sign and 'signer-code-policy.json' not in os.listdir(HERE),
           'D51 / D54: separate signature package; the signer code policy lives only in the verifier repository (no self-reference)')
    expect('bootstrap' not in WF and 'if: inputs.prepare_signature_repository' in sign
           and sign.index('Log in to GitHub Container Registry') < sign.index('Prepare signature repository') < sign.index('Sign missing signatures')
           and 'signature_gate.py prepare "$POLICY"' in sign, 'R33: package preparation is a separate step (marker only); no bootstrap override of UNKNOWN')
    expect(WF.count('persist-credentials: false') == WF.count('actions/checkout@') == 2 and not re.search(r'^\s+ref:', WF, re.M)
           and WF.count('sparse-checkout: |\n            .github/release-sign\n') == 2,
           'R35: checkout = the workflow commit (no ref override), only .github/release-sign, no persisted credentials')
    expect(re.findall(r'secrets\.([A-Z_]+)', sign) == ['GITHUB_TOKEN'], 'sign job: no secrets except GITHUB_TOKEN for the registry login')
    uses = re.findall(r'uses:\s*(\S+)(?: (# v[\d.]+))?', WF)
    expect(all('/' in u and not u.startswith('./') and '.github/workflows' not in u for u, _ in uses), 'no reusable workflow calls (D49)', f'{uses}')
    for line in re.findall(r'uses:\s*(.*)', WF):
        a, _, ref = line.partition('@')
        expect(PINS.get(a) == ref.strip(), f'{a}: pinned to the approved full SHA', line)
    expect(all('.github/release-sign/' in r for r in re.findall(r'python3 -I (\S+)', WF)) and all('.github/release-sign/' in r for r in re.findall(r'bash (\S+)', WF)),
           'only this repository\'s .github/release-sign code runs (no private code executed)')
    expect('set -x' not in WF and 'cat ' not in WF and 'echo "$' not in WF and '::add-mask::' not in WF and 'upload-artifact' not in WF,
           'no debug tracing / raw echo / public artifact upload of private data')
    expect('${{ inputs.version }}' in verify and '${{ inputs.version }}' not in sign.split('APPROVE')[0] and 'run: |' in sign
           and not re.search(r'run:.*\$\{\{', WF), 'inputs reach scripts through env only (no expression injection in run:)')
    expect(sign.index('Rebuild targets from verified outputs') < sign.index('Log in to GitHub Container Registry') < sign.index('Sign missing signatures')
           and 'needs.verify.outputs.index' in sign and 'signature_gate.py targets' in sign,
           'sign job re-validates the verify outputs before registry login / signing')
    expect('--recursive' not in WF and ' -a ' not in WF and '--annotations' not in WF and 'insecure' not in WF and 'regexp' not in WF,
           'no --recursive / annotations / insecure / regexp flags')
    expect(verify.index('Check OIDC subject configuration') < verify.index('Generate read-only GitHub App Token'), 'OIDC subject config checked first')
    p = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'signature_gate.py')], capture_output=True, text=True)
    q = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'docker_evidence.py')], capture_output=True, text=True)
    expect(p.returncode == 2 and q.returncode == 2 and 'Error' not in p.stderr + q.stderr, 'copied scripts import each other from this folder under python -I')
    if len(sys.argv) > 1:
        for f, sub in COPIES.items():
            same = open(os.path.join(HERE, f), 'rb').read() == open(os.path.join(sys.argv[1], '.github', sub, f), 'rb').read()
            expect(same, f'{f} is byte-identical to infra-console .github/{sub}/{f}')
        code = json.load(open(os.path.join(sys.argv[1], '.github', 'docker-publish', 'signer-code-policy.json')))
        expect(sorted(f'.github/release-sign/{n}' for n in os.listdir(HERE) if n != '__pycache__') == sorted(f for f in code['files'] if f != '.github/workflows/release-sign.yml'),
               'R35: every file in .github/release-sign is in the approved list (the verifier rejects extra files)')
        for f, h in code['files'].items():
            got = hashlib.sha256(open(os.path.join(ROOT, f), 'rb').read()).hexdigest()
            expect(got == h, f'{f} matches the approved hash in infra-console signer-code-policy.json (D54)')
    print('all passed')


if __name__ == '__main__':
    main()
