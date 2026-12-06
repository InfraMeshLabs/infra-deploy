"""Standalone Release Manifest(Profile manifest-7) 생성 / 검증 / Build 출처 재검증 - docs/release-integrity-roadmap.md §4 / §7.

    python3 -I release_manifest.py builds-from-run <version> <out builds.json>        standalone-release.yml release Job
    python3 -I release_manifest.py create <tag> <commit> <dist> <builds.json> <out>  publish-private.sh
    python3 -I release_manifest.py validate <manifest> <tag> <commit> <dist>           publish-private.sh / fetch-private.sh
    python3 -I release_manifest.py verify-builds <manifest> <repo> <dist>              fetch-private.sh(Public 승격 전, actions: read)

Manifest는 Release Asset으로 Private에서 Public까지 Byte 그대로 간다. 결정적 출력(Key 정렬, Timestamp / Release Run 없음) -
같은 Build에서 다시 만들면 같은 Byte가 된다. 공개 정보는 허용 Key만: Version / Tag, Source Commit, Build 출처(Workflow 경로,
Run id / attempt, Job 이름, Artifact id / 이름 / Digest), Asset 이름 / Target / 크기 / SHA-256. 저장소 이름 / 작성자 / 이메일은 없다.
GITHUB_REPOSITORY / GH_TOKEN(gh)이 필요한 명령은 builds-from-run / verify-builds뿐이다.
"""
import datetime, hashlib, io, json, os, re, subprocess, sys, zipfile

PROFILE, SCHEMA, MAX_BYTES = 'manifest-7', 1, 64 * 1024
TARGETS = {'macos-arm64': 'tar.gz', 'macos-x64': 'tar.gz', 'windows-x64': 'zip'}
RELEASE_WORKFLOW = '.github/workflows/standalone-release.yml'
SMOKE_WORKFLOW = '.github/workflows/smoke-standalone-manual.yml'
TAG = re.compile(r'v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))')
SHA40, SHA64 = re.compile(r'[0-9a-f]{40}'), re.compile(r'[0-9a-f]{64}')
EMAIL = re.compile(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+')


class Fail(Exception):
    pass


def manifest_name(version):
    return f'inframesh-console-{version}-release-manifest.json'


def asset_names(version):
    return sorted(n for t, ext in TARGETS.items() for n in (f'inframesh-console-{version}-{t}.{ext}', f'inframesh-console-{version}-{t}.{ext}.sha256'))


def job_name(workflow, target):
    return f'Package ({target})' if workflow == RELEASE_WORKFLOW else f'Smoke ({target}, build)'


def artifact_name(workflow, target, version, run_id):
    return f'standalone-{target}' if workflow == RELEASE_WORKFLOW else f'smoke-manual-package-{target}-{version}-{run_id}'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''): h.update(block)
    return h.hexdigest()


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode()


# ---- 엄격한 JSON / 구조 검증 ----
def strict_load(data):
    if len(data) > MAX_BYTES: raise Fail('manifest is larger than 64 KiB')
    if data.startswith(b'\xef\xbb\xbf'): raise Fail('manifest has a BOM')

    def no_dup(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)): raise Fail('manifest has a duplicate key')
        return dict(pairs)

    def no_const(c): raise Fail(f'manifest has {c}')
    try:
        text = data.decode('utf-8')
        return json.loads(text, object_pairs_hook=no_dup, parse_constant=no_const), text
    except (UnicodeDecodeError, ValueError) as e:
        raise Fail(f'manifest is not valid UTF-8 JSON ({type(e).__name__})')


def keys(obj, allowed, what):
    if not isinstance(obj, dict) or set(obj) != set(allowed): raise Fail(f'{what}: keys must be exactly {sorted(allowed)}')


def integer(v, what, minimum=1):
    if not isinstance(v, int) or isinstance(v, bool) or v < minimum: raise Fail(f'{what} must be an integer >= {minimum}')


def string(v, rx, what):
    if not isinstance(v, str) or not rx.fullmatch(v): raise Fail(f'{what} is malformed')


def validate_doc(doc, text, tag, commit):
    m = TAG.fullmatch(tag)
    if not m: raise Fail(f'invalid tag {tag}')
    version = m.group(1)
    if EMAIL.search(text): raise Fail('manifest contains an e-mail address')
    keys(doc, {'schemaVersion', 'profile', 'release', 'source', 'builds', 'assets', 'requiredAssets'}, 'manifest')
    if doc['schemaVersion'] != SCHEMA or isinstance(doc['schemaVersion'], bool): raise Fail('unsupported schemaVersion')
    if doc['profile'] != PROFILE: raise Fail(f'profile must be {PROFILE}')
    keys(doc['release'], {'version', 'tag'}, 'release')
    if doc['release'] != {'version': version, 'tag': tag}: raise Fail('release version / tag differ from the tag')
    keys(doc['source'], {'commit'}, 'source')
    string(doc['source']['commit'], SHA40, 'source.commit')
    if doc['source']['commit'] != commit: raise Fail('source.commit is not the tag commit')

    if not isinstance(doc['builds'], list) or len(doc['builds']) != len(TARGETS): raise Fail('builds must have one entry per target')
    seen = set()
    for b in doc['builds']:
        keys(b, {'target', 'workflow', 'run', 'job', 'artifact'}, 'build')
        t = b['target']
        if t not in TARGETS or t in seen: raise Fail(f'build target {t!r} is unknown or duplicated')
        seen.add(t)
        if b['workflow'] not in (RELEASE_WORKFLOW, SMOKE_WORKFLOW): raise Fail(f'build {t}: workflow is not allowed')
        keys(b['run'], {'id', 'attempt'}, f'build {t} run')
        integer(b['run']['id'], f'build {t} run.id'); integer(b['run']['attempt'], f'build {t} run.attempt')
        if b['job'] != job_name(b['workflow'], t): raise Fail(f'build {t}: job name differs from the workflow rule')
        keys(b['artifact'], {'id', 'name', 'digest'}, f'build {t} artifact')
        integer(b['artifact']['id'], f'build {t} artifact.id')
        if b['artifact']['name'] != artifact_name(b['workflow'], t, version, b['run']['id']): raise Fail(f'build {t}: artifact name differs')
        string(b['artifact']['digest'], re.compile(r'sha256:[0-9a-f]{64}'), f'build {t} artifact.digest')
    if [b['target'] for b in doc['builds']] != sorted(TARGETS): raise Fail('builds must be sorted by target')

    names = asset_names(version)
    if doc['requiredAssets'] != names: raise Fail('requiredAssets differ from the manifest-7 profile')
    if not isinstance(doc['assets'], list) or [a.get('name') if isinstance(a, dict) else None for a in doc['assets']] != names:
        raise Fail('assets must be exactly the profile assets, sorted by name, without duplicates')
    by_name = {}
    for a in doc['assets']:
        keys(a, {'name', 'target', 'type', 'size', 'sha256'}, 'asset')
        mm = re.fullmatch(rf'inframesh-console-{re.escape(version)}-(macos-arm64|macos-x64|windows-x64)\.(tar\.gz|zip)(\.sha256)?', a['name'])
        if not mm or mm.group(1) != a['target'] or mm.group(2) != TARGETS[a['target']]: raise Fail(f'asset {a["name"]}: target / extension mismatch')
        if a['type'] != ('checksum' if mm.group(3) else 'archive'): raise Fail(f'asset {a["name"]}: wrong type')
        integer(a['size'], f'asset {a["name"]} size'); string(a['sha256'], SHA64, f'asset {a["name"]} sha256')
        by_name[a['name']] = a
    return version, by_name


def validate(manifest_path, tag, commit, dist):
    """Manifest 자체 + <dist>의 실제 파일(6개 + Manifest)과의 일치."""
    data = open(manifest_path, 'rb').read()
    doc, text = strict_load(data)
    version, by_name = validate_doc(doc, text, tag, commit)
    if data != canonical(doc): raise Fail('manifest is not in canonical form')
    present = sorted(os.listdir(dist))
    if present != sorted(asset_names(version) + [manifest_name(version)]): raise Fail(f'{dist} must contain exactly the manifest-7 assets')
    for name, a in by_name.items():
        p = os.path.join(dist, name)
        if os.path.getsize(p) != a['size'] or file_sha(p) != a['sha256']: raise Fail(f'{name}: size / SHA-256 differ from the manifest')
        if a['type'] == 'checksum':
            archive = name[:-len('.sha256')]
            if open(p, 'rb').read() != f'{by_name[archive]["sha256"]}  {archive}\n'.encode(): raise Fail(f'{name}: content does not match the archive')
    return doc


def create(tag, commit, dist, builds_path, out):
    m = TAG.fullmatch(tag)
    if not m: raise Fail(f'invalid tag {tag}')
    version = m.group(1)
    if sorted(os.listdir(dist)) != asset_names(version): raise Fail(f'{dist} must contain exactly the 6 release assets')
    builds = json.load(open(builds_path, encoding='utf-8'))
    assets = [{'name': n, 'target': re.search(r'(macos-arm64|macos-x64|windows-x64)', n).group(1),
               'type': 'checksum' if n.endswith('.sha256') else 'archive', 'size': os.path.getsize(os.path.join(dist, n)),
               'sha256': file_sha(os.path.join(dist, n))} for n in asset_names(version)]
    doc = {'schemaVersion': SCHEMA, 'profile': PROFILE, 'release': {'version': version, 'tag': tag}, 'source': {'commit': commit},
           'builds': sorted(builds, key=lambda b: b.get('target', '')), 'assets': assets, 'requiredAssets': asset_names(version)}
    data = canonical(doc)
    validate_doc(*strict_load(data), tag, commit)
    with open(out, 'wb') as f: f.write(data)


# ---- GitHub ----
def gh_bytes(*args):
    p = subprocess.run(['gh', *args], capture_output=True)
    if p.returncode: raise Fail(f'gh {" ".join(args)}: {p.stderr.decode(errors="replace").strip()[:300]}')
    return p.stdout


def api(path):
    return json.loads(gh_bytes('api', path))


def items(path, key):
    return [json.loads(l) for l in gh_bytes('api', '--paginate', '--jq', f'.{key}[]', path).decode().splitlines() if l]


def ts(value):
    """GitHub API 시각(ISO 8601) -> datetime. 없거나 형식이 다르면 실패."""
    if not isinstance(value, str) or not value: raise Fail('missing timestamp in the GitHub API response')
    try:
        return datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise Fail('unexpected timestamp format in the GitHub API response')


def build_attempt(jobs, name, artifact_created):
    """Artifact를 만든 실행의 attempt(R15). Run 47469094164 실측: "Re-run failed jobs"로 이어받은 Job은 새 attempt 목록에 새 id와
    새 run_attempt로 다시 나오지만 started_at / completed_at은 원본 그대로다(그리고 재실행 직후에는 아직 안 나올 수 있다).
    그래서 같은 이름의 성공한 Job 중 [started_at, completed_at]에 Artifact created_at이 들어가는 실행을 찾고(정확히 하나),
    그 실행이 처음 나온 attempt를 쓴다. Run의 최신 attempt나 Job 하나의 run_attempt만으로 정하지 않는다. 판단할 수 없으면 실패."""
    created = ts(artifact_created)
    hits = []
    for j in jobs:
        if j.get('name') != name or j.get('conclusion') != 'success': continue
        a = j.get('run_attempt')
        if not isinstance(a, int) or isinstance(a, bool) or a < 1: raise Fail(f'job "{name}" has no usable run_attempt')
        start, end = ts(j.get('started_at')), ts(j.get('completed_at'))
        if start <= created <= end: hits.append((a, start, end))
    executions = {(s, e) for _, s, e in hits}
    if len(executions) != 1:
        raise Fail(f'cannot tie the artifact to exactly one successful "{name}" execution ({len(executions)} found)')
    return min(a for a, _, _ in hits)


def all_attempt_jobs(repo, run_id, latest):
    """attempts/1..latest의 Job 목록(각 attempt 목록에서 run_attempt가 그 attempt인 것)."""
    out = []
    for a in range(1, latest + 1):
        out += [j for j in items(f'repos/{repo}/actions/runs/{run_id}/attempts/{a}/jobs?per_page=100', 'jobs') if j.get('run_attempt') == a]
    return out


def builds_from_run(version):
    """standalone-release.yml release Job: 이 Run의 Package Job / standalone-<target> Artifact에서 Build 출처를 만든다."""
    repo, run_id, attempt = os.environ['GITHUB_REPOSITORY'], int(os.environ['GITHUB_RUN_ID']), int(os.environ['GITHUB_RUN_ATTEMPT'])
    jobs = all_attempt_jobs(repo, run_id, attempt)
    arts = items(f'repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100', 'artifacts')
    out = []
    for t in sorted(TARGETS):
        art = [a for a in arts if a['name'] == artifact_name(RELEASE_WORKFLOW, t, version, run_id) and not a['expired']]
        if len(art) != 1 or not art[0].get('digest'): raise Fail(f'run {run_id}: no single package artifact for {t}')
        job_attempt = build_attempt(jobs, job_name(RELEASE_WORKFLOW, t), art[0].get('created_at'))
        out.append({'target': t, 'workflow': RELEASE_WORKFLOW, 'run': {'id': run_id, 'attempt': job_attempt},
                    'job': job_name(RELEASE_WORKFLOW, t), 'artifact': {'id': art[0]['id'], 'name': art[0]['name'], 'digest': art[0]['digest']}})
    return out


def verify_builds(manifest_path, repo, dist):
    """Public 승격 전: Manifest의 Build 선언을 GitHub API 조회와 대조하고, Artifact zip을 받아 Digest / Archive SHA-256을 확인한다."""
    doc, _ = strict_load(open(manifest_path, 'rb').read())
    tag, commit = doc['release']['tag'], doc['source']['commit']
    validate(manifest_path, tag, commit, dist)
    assets = {a['name']: a for a in doc['assets']}
    for b in doc['builds']:
        t, rid, att = b['target'], b['run']['id'], b['run']['attempt']
        if b['workflow'] != RELEASE_WORKFLOW: raise Fail(f'{t}: built by {b["workflow"]} - only {RELEASE_WORKFLOW} builds are promoted (D18)')
        run = api(f'repos/{repo}/actions/runs/{rid}')
        checks = {'repository': run['repository']['full_name'] == repo, 'workflow path': run['path'] == RELEASE_WORKFLOW,
                  'head_sha': run['head_sha'] == commit, 'head_branch': run['head_branch'] == tag,
                  'event': run['event'] in ('push', 'workflow_dispatch'), 'conclusion': run['conclusion'] == 'success',
                  'attempt': isinstance(run.get('run_attempt'), int) and run['run_attempt'] >= att}
        bad = [k for k, ok in checks.items() if not ok]
        if bad: raise Fail(f'{t}: run {rid} does not match the manifest ({", ".join(bad)})')
        art = api(f'repos/{repo}/actions/artifacts/{b["artifact"]["id"]}')
        if art['name'] != b['artifact']['name'] or art['workflow_run']['id'] != rid or art['digest'] != b['artifact']['digest']:
            raise Fail(f'{t}: artifact {b["artifact"]["id"]} does not match the manifest')
        # 이 Artifact를 만든 실행의 attempt를 API에서 다시 구해 Manifest와 비교한다(R15)
        try:
            built = build_attempt(all_attempt_jobs(repo, rid, run['run_attempt']), b['job'], art.get('created_at'))
        except Fail as e:
            raise Fail(f'{t}: job "{b["job"]}" did not succeed in attempt {att} ({e})')
        if built != att: raise Fail(f'{t}: job "{b["job"]}" did not succeed in attempt {att} (the artifact was built in attempt {built})')
        if art['expired']: raise Fail(f'{t}: artifact {b["artifact"]["id"]} has expired - the build cannot be re-verified')
        zdata = gh_bytes('api', f'repos/{repo}/actions/artifacts/{b["artifact"]["id"]}/zip')
        if 'sha256:' + sha256(zdata) != b['artifact']['digest']: raise Fail(f'{t}: downloaded artifact differs from its digest')
        archive = f'inframesh-console-{doc["release"]["version"]}-{t}.{TARGETS[t]}'
        z = zipfile.ZipFile(io.BytesIO(zdata))
        if sorted(z.namelist()) != [archive, archive + '.sha256']: raise Fail(f'{t}: artifact must contain only {archive} and its .sha256')
        if sha256(z.read(archive)) != assets[archive]['sha256'] or z.read(archive + '.sha256') != open(os.path.join(dist, archive + '.sha256'), 'rb').read():
            raise Fail(f'{t}: artifact content differs from the release asset')
        print(f'verified build {t}: run {rid} attempt {att}, artifact {b["artifact"]["id"]}')


def main(argv):
    try:
        cmd = argv[0] if argv else ''
        if cmd == 'builds-from-run' and len(argv) == 3:
            json.dump(builds_from_run(argv[1]), open(argv[2], 'w'), indent=2)
        elif cmd == 'create' and len(argv) == 6:
            create(*argv[1:])
        elif cmd == 'validate' and len(argv) == 5:
            validate(*argv[1:])
        elif cmd == 'verify-builds' and len(argv) == 4:
            verify_builds(*argv[1:])
        else:
            print(__doc__, file=sys.stderr); return 2
    except Fail as e:
        print(f'::error::{e}'); return 1
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as e:
        print(f'::error::release manifest: {type(e).__name__}'); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
