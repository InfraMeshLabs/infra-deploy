"""Docker Build 증거(profile docker-evidence-1) 생성 / 재검증 - R21, docs/release-integrity-roadmap.md §11.10.

    python3 -I docker_evidence.py create <inspect.json> <out>      docker-publish.yml build Job(검사 통과 + Layout Upload 뒤)
    python3 -I docker_evidence.py verify <repo> <version> <out>    docker-promote.yml / publish-public-release.yml / infra-deploy 서명 전

Standalone Release Manifest(manifest-7)는 Docker를 다루지 않는다 - 그 검증 성공을 Docker Digest의 근거로 쓰지 않는다.
verify는 증거 파일만 믿지 않는다: Tag → Commit, docker-publish.yml의 성공한 push Run(정확히 하나), 증거 / Layout Artifact가 같은
build Job 실행에서 만들어졌는지(D41 - created_at), Artifact Digest, 증거 내용(Version / Tag / Commit / Run / attempt / Job / Layout
Artifact / Image / Digest 형식)을 GitHub API로 다시 맞춘다. 사용자 입력 Version은 형식만 받고 나머지는 모두 API에서 다시 구한다.
출력(<out>)은 version / commit / index / platforms만. 오류 메시지는 고정 문장 - API 응답 / gh stderr를 출력하지 않는다(R23, Public Log).
Registry Byte 확인은 signature_gate.py registry가 한다.
"""
import io, json, os, re, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'standalone')]    # infra-console: ../standalone, infra-deploy 복사본: 같은 폴더
import release_manifest as rm    # noqa: E402 - build_attempt(D41) / ts / strict_load / canonical 재사용

PROFILE, SCHEMA = 'docker-evidence-1', 1
IMAGE = 'ghcr.io/inframeshlabs/infra-console'
WORKFLOW, BUILD_JOB, PUSH_JOB = '.github/workflows/docker-publish.yml', 'Build and inspect', 'Push by digest'
PLATFORMS = ('linux/amd64', 'linux/arm64')
FILE = 'docker-evidence.json'
VERSION = re.compile(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)')
DIGEST, SHA40, SHA64 = re.compile(r'sha256:[0-9a-f]{64}'), re.compile(r'[0-9a-f]{40}'), re.compile(r'[0-9a-f]{64}')
Fail = rm.Fail


def evidence_name(version, run_id, attempt):
    return f'docker-evidence-v{version}-{run_id}-{attempt}'


def layout_name(version, run_id, attempt):
    return f'docker-oci-v{version}-{run_id}-{attempt}'


def positive(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


# ---- create (build Job) ----
def create(inspect_path, out):
    e = os.environ
    insp = json.load(open(inspect_path, encoding='utf-8'))
    if insp.get('status') != 'PASS' or insp.get('findings'): raise Fail('inspection did not pass')
    doc = {'schemaVersion': SCHEMA, 'profile': PROFILE,
           'release': {'version': e['VERSION'], 'tag': 'v' + e['VERSION']}, 'source': {'commit': e['REVISION']}, 'image': IMAGE,
           'build': {'workflow': WORKFLOW, 'job': BUILD_JOB, 'run': {'id': int(e['GITHUB_RUN_ID']), 'attempt': int(e['GITHUB_RUN_ATTEMPT'])},
                     'layout': {'sha256': e['LAYOUT_SHA256'],
                                'artifact': {'id': int(e['LAYOUT_ARTIFACT_ID']), 'name': e['LAYOUT_ARTIFACT_NAME'],
                                             'digest': 'sha256:' + e['LAYOUT_ARTIFACT_DIGEST'].removeprefix('sha256:')}}},
           'oci': {'index': insp['index_digest'], 'platforms': {p: insp['platforms'][p]['manifest_digest'] for p in PLATFORMS}},
           'inspection': {'schema': insp.get('schema'), 'result': 'PASS', 'attestations': insp.get('attestations')}}
    data = rm.canonical(doc)
    validate(rm.strict_load(data)[0])
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    with open(out, 'wb') as f: f.write(data)


def keys(obj, allowed, what):
    if not isinstance(obj, dict) or set(obj) != set(allowed): raise Fail(f'evidence: unexpected keys in {what}')


def validate(doc):
    """구조 / 형식(값의 출처 대조는 verify)."""
    keys(doc, {'schemaVersion', 'profile', 'release', 'source', 'image', 'build', 'oci', 'inspection'}, 'document')
    if doc['schemaVersion'] != SCHEMA or doc['profile'] != PROFILE or doc['image'] != IMAGE: raise Fail('evidence: unsupported profile or image')
    keys(doc['release'], {'version', 'tag'}, 'release'); keys(doc['source'], {'commit'}, 'source')
    v = doc['release']['version']
    if not isinstance(v, str) or not VERSION.fullmatch(v) or doc['release']['tag'] != 'v' + v: raise Fail('evidence: bad version / tag')
    if not isinstance(doc['source']['commit'], str) or not SHA40.fullmatch(doc['source']['commit']): raise Fail('evidence: bad commit')
    b = doc['build']
    keys(b, {'workflow', 'job', 'run', 'layout'}, 'build'); keys(b['run'], {'id', 'attempt'}, 'build.run')
    keys(b['layout'], {'sha256', 'artifact'}, 'build.layout'); keys(b['layout']['artifact'], {'id', 'name', 'digest'}, 'build.layout.artifact')
    if b['workflow'] != WORKFLOW or b['job'] != BUILD_JOB: raise Fail('evidence: not built by the docker build job')
    if not positive(b['run']['id']) or not positive(b['run']['attempt']) or not positive(b['layout']['artifact']['id']): raise Fail('evidence: bad run / artifact id')
    if b['layout']['artifact']['name'] != layout_name(v, b['run']['id'], b['run']['attempt']): raise Fail('evidence: bad layout artifact name')
    if not isinstance(b['layout']['sha256'], str) or not SHA64.fullmatch(b['layout']['sha256']): raise Fail('evidence: bad layout sha256')
    if not isinstance(b['layout']['artifact']['digest'], str) or not DIGEST.fullmatch(b['layout']['artifact']['digest']): raise Fail('evidence: bad layout artifact digest')
    keys(doc['oci'], {'index', 'platforms'}, 'oci'); keys(doc['oci']['platforms'], set(PLATFORMS), 'oci.platforms')
    digests = [doc['oci']['index'], *doc['oci']['platforms'].values()]
    if not all(isinstance(d, str) and DIGEST.fullmatch(d) for d in digests) or len(set(digests)) != 3: raise Fail('evidence: bad image digests')
    keys(doc['inspection'], {'schema', 'result', 'attestations'}, 'inspection')
    if doc['inspection'] != {'schema': 'oci-inspect/1', 'result': 'PASS', 'attestations': 0}: raise Fail('evidence: inspection did not pass')


# ---- verify (GitHub API, actions: read / contents: read) ----
def gh(*args):
    """gh 실패 시 stderr(API 응답 / Private 저장소 정보 가능)를 버리고 고정 문장만 남긴다."""
    p = subprocess.run(['gh', *args], capture_output=True)
    if p.returncode: raise Fail('GitHub API request failed')
    return p.stdout


def api(path):
    try:
        return json.loads(gh('api', path))
    except ValueError:
        raise Fail('GitHub API returned an unexpected response')


def items(path, key):
    try:
        return [json.loads(l) for l in gh('api', '--paginate', '--jq', f'.{key}[]', path).decode().splitlines() if l]
    except ValueError:
        raise Fail('GitHub API returned an unexpected response')


def tag_commit(repo, tag):
    obj = api(f'repos/{repo}/git/ref/tags/{tag}')['object']
    if obj['type'] == 'tag': obj = api(f'repos/{repo}/git/tags/{obj["sha"]}')['object']
    if obj['type'] != 'commit' or not SHA40.fullmatch(obj['sha']): raise Fail(f'tag {tag} does not point to a commit')
    return obj['sha']


def all_attempt_jobs(repo, run_id, latest):
    out = []
    for a in range(1, latest + 1):
        out += [j for j in items(f'repos/{repo}/actions/runs/{run_id}/attempts/{a}/jobs?per_page=100', 'jobs') if j.get('run_attempt') == a]
    return out


def built(jobs, arts, prefix, what):
    """그 이름의 Artifact 중 성공한 build 실행이 만든 것(정확히 하나)과 그 attempt(D41). 실패한 build 실행이 남긴 Artifact
    ("Re-run failed jobs" 전의 부분 Upload)는 쓰지 않는다 - 그 실행의 Image는 push Job으로 가지 않는다(needs: build)."""
    hit = []
    for a in arts:
        if not str(a.get('name', '')).startswith(prefix): continue
        try: hit.append((a, rm.build_attempt(jobs, BUILD_JOB, a.get('created_at'))))
        except Fail: continue
    if len(hit) != 1: raise Fail(f'expected exactly one {what} artifact from the successful build job execution, found {len(hit)}')
    return hit[0]


def trusted_commit(repo, commit):
    """Trusted Tag(R28): Tag Commit이 Default Branch에 포함돼야 한다(기존 v0.1.1~v0.3.0 Tag 모두 main에 포함 - 2026-12-05 확인)."""
    default = api(f'repos/{repo}')['default_branch']
    if api(f'repos/{repo}/compare/{default}...{commit}').get('status') not in ('identical', 'behind'):
        raise Fail('tag commit is not on the default branch')


def verify(repo, version, out):
    if not VERSION.fullmatch(version or ''): raise Fail('invalid version (X.Y.Z)')
    tag = 'v' + version
    commit = tag_commit(repo, tag)
    trusted_commit(repo, commit)
    # 이 Tag 이름의 docker-publish Push Run 전부(어느 Commit이든, 어떤 결과든). 정확히 하나여야 한다 - Tag 삭제 후 재생성 / 재 Push로 생긴
    # 다른 Run이 있으면 최신을 고르지 않고 실패(D53: 같은 Version 재빌드로 증거를 대체하지 않는다 - 새 Version으로 릴리스).
    runs = [r for r in items(f'repos/{repo}/actions/workflows/docker-publish.yml/runs?branch={tag}&event=push&per_page=100', 'workflow_runs')
            if r.get('path') == WORKFLOW and r.get('head_branch') == tag]
    if len(runs) != 1: raise Fail(f'expected exactly one docker build run for {tag}, found {len(runs)} (rebuilt or re-tagged versions are not promoted)')
    run = runs[0]
    if not (run.get('head_sha') == commit and run.get('event') == 'push' and run.get('conclusion') == 'success'
            and run.get('repository', {}).get('full_name') == repo):
        raise Fail(f'the docker build run for {tag} is not a successful push build of the tag commit')
    rid, latest = run['id'], run.get('run_attempt')
    if not positive(rid) or not positive(latest): raise Fail('docker build run has no usable id / attempt')
    arts = items(f'repos/{repo}/actions/runs/{rid}/artifacts?per_page=100', 'artifacts')
    jobs = all_attempt_jobs(repo, rid, latest)
    if not any(j.get('name') == PUSH_JOB and j.get('conclusion') == 'success' for j in jobs if j.get('run_attempt') == latest):
        raise Fail('the digest push job did not succeed in the latest attempt')
    # R36: 한 Run 안의 성공한 build 실행은 하나뿐이어야 한다. "Re-run failed jobs"는 성공한 build를 복사(같은 실행 구간)할 뿐이라 통과하고,
    # 성공한 build 뒤의 "Re-run all jobs"는 다시 빌드한다(다른 Digest가 Registry에 갈 수 있다) - 같은 Version 재빌드로 보고 실패(D53).
    executions = {(j.get('started_at'), j.get('completed_at')) for j in jobs if j.get('name') == BUILD_JOB and j.get('conclusion') == 'success'}
    if len(executions) != 1:
        raise Fail(f'expected exactly one successful build job execution in the docker build run, found {len(executions)} '
                   '(re-running all jobs rebuilds the image - release a new version)')
    # D41: 증거와 Layout은 그 build 실행이 만든 것이고, 그 실행이 처음 나온 attempt = 이름의 attempt
    (ev, att), (lay, _) = built(jobs, arts, 'docker-evidence-', 'evidence'), built(jobs, arts, 'docker-oci-', 'layout')
    if ev.get('name') != evidence_name(version, rid, att) or lay.get('name') != layout_name(version, rid, att):
        raise Fail('artifact names do not match the build attempt')
    if ev.get('expired') is not False: raise Fail('docker build evidence has expired - the build cannot be re-verified')
    if not isinstance(ev.get('digest'), str) or not DIGEST.fullmatch(ev['digest']): raise Fail('evidence artifact has no digest')
    zdata = gh('api', f'repos/{repo}/actions/artifacts/{ev["id"]}/zip')
    if 'sha256:' + rm.sha256(zdata) != ev['digest']: raise Fail('downloaded evidence differs from its artifact digest')
    try:
        z = zipfile.ZipFile(io.BytesIO(zdata))
        if [i.filename for i in z.infolist()] != [FILE]: raise Fail(f'evidence artifact must contain only {FILE}')
        data = z.read(FILE)
    except zipfile.BadZipFile:
        raise Fail('evidence artifact is not a zip')
    doc, _ = rm.strict_load(data)
    validate(doc)
    b = doc['build']
    expect = {'version': (doc['release']['version'], version), 'commit': (doc['source']['commit'], commit),
              'run id': (b['run']['id'], rid), 'run attempt': (b['run']['attempt'], att),
              'layout artifact': (b['layout']['artifact'], {'id': lay.get('id'), 'name': lay.get('name'), 'digest': lay.get('digest')})}
    bad = [k for k, (got, want) in expect.items() if got != want]
    if bad: raise Fail(f'evidence does not match the build run ({", ".join(bad)})')
    res = {'version': version, 'commit': commit, 'index': doc['oci']['index'], 'platforms': doc['oci']['platforms']}
    with open(out, 'w', encoding='utf-8') as f: json.dump(res, f, indent=2, sort_keys=True)
    print(f'docker build evidence verified: {tag}')


def main(argv):
    try:
        if argv[:1] == ['create'] and len(argv) == 3: create(*argv[1:])
        elif argv[:1] == ['verify'] and len(argv) == 4: verify(*argv[1:])
        else:
            print(__doc__, file=sys.stderr); return 2
    except Fail as e:
        print(f'::error::{e}'); return 1
    except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        print(f'::error::docker evidence: {type(e).__name__}'); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
