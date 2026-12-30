"""Publish a tested, committed KlavoPersonalStat version from this clone."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from retention import expired_releases


ROOT = Path(__file__).resolve().parents[1]
REPO = 'uranic2/KlavoPersonalStat'
ASSET = 'KlavoPersonalStat.zip'
TAG = re.compile(r'v[0-9]+\.[0-9]+\.[0-9]+')
ENDPOINT = f'repos/{REPO}/releases'


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, encoding='utf-8').strip()


def github():
    """Keep authentication confined to gh. Never pass it to builds or tests."""
    cli = git('config', '--local', '--default', 'gh', '--get', 'klavo.ghPath')
    env = dict(os.environ, GH_HOST='github.com', GH_REPO=REPO,
               GH_NO_UPDATE_NOTIFIER='1', GH_PROMPT_DISABLED='1')
    if not (env.get('GH_TOKEN') or env.get('GITHUB_TOKEN')) and subprocess.run(
            [cli, 'auth', 'status', '--hostname', 'github.com'], env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        if git('config', '--local', '--default', 'false', '--get', 'klavo.useGitCredential') != 'true':
            raise SystemExit('Sign in with gh auth login before publishing.')
        result = subprocess.run(['git', 'credential', 'fill'], cwd=ROOT, check=True,
                                input=f'url=https://github.com/{REPO}.git\n\n',
                                capture_output=True, text=True)
        password = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line).get('password')
        if not password:
            raise SystemExit('Sign in to GitHub before publishing.')
        env['GH_TOKEN'] = password

    def gh(*args):
        return subprocess.check_output([cli, *args], cwd=ROOT, env=env, encoding='utf-8').strip()
    return gh


def target(requested):
    if git('branch', '--show-current') != 'main' or git('status', '--porcelain'):
        raise SystemExit('Release requires a clean working tree on main.')
    for opts in ((), ('--push',)):
        if git('remote', 'get-url', '--all', *opts, 'origin') not in {
                f'https://github.com/{REPO}.git', f'https://github.com/{REPO}',
                f'git@github.com:{REPO}.git'}:
            raise SystemExit(f'Expected a single origin for {REPO}.')
    tag = requested or 'v' + git('show', 'HEAD:APP/VERSION')
    if not TAG.fullmatch(tag):
        raise SystemExit('Expected a tag such as v0.1.8.')
    ref = 'refs/tags/' + tag
    refs = {name: sha for sha, name in (line.split() for line in
            git('ls-remote', 'origin', ref, ref+'^{}', 'refs/heads/main').splitlines())}
    remote = refs.get(ref+'^{}', refs.get(ref))
    if requested and not remote:
        raise SystemExit('An explicit tag must already exist on GitHub.')
    commit = git('rev-parse', ref+'^{commit}' if requested else 'HEAD')
    if remote and remote != commit:
        raise SystemExit('The published tag points to another commit.')
    if git('show', commit+':APP/VERSION') != tag[1:]:
        raise SystemExit('Tag and APP/VERSION differ.')
    if git('tag', '--list', tag) and git('rev-parse', ref+'^{commit}') != commit:
        raise SystemExit('Local tag points to another commit.')
    subprocess.run(['git', 'merge-base', '--is-ancestor', commit, 'HEAD'], cwd=ROOT, check=True)
    if not requested:
        subprocess.run(['git', 'merge-base', '--is-ancestor', refs['refs/heads/main'], commit],
                       cwd=ROOT, check=True)
    return tag, commit, bool(remote)


def build(folder, tag, commit):
    # Export only committed files. No ignored databases, caches or work files.
    source = subprocess.check_output(['git', 'archive', '--format=zip', commit, 'APP', 'RELEASES'], cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(source)) as files:
        files.extractall(folder)
    env = {k: v for k, v in os.environ.items() if k not in ('GH_TOKEN', 'GITHUB_TOKEN')}
    for directory, command in [
        ('APP', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']),
        ('APP', ['node', '--test', 'tests/frontend.test.cjs']),
        ('RELEASES', [sys.executable, '-m', 'unittest', 'discover']),
        ('RELEASES', [sys.executable, 'build.py', '--tag', tag]),
    ]:
        subprocess.run(command, cwd=folder / directory, env=env, check=True)
    dist = folder / 'RELEASES' / 'dist'
    with zipfile.ZipFile(dist / ASSET) as package:
        if package.testzip() or package.read('KlavoPersonalStat/APP/VERSION').decode().strip() != tag[1:]:
            raise SystemExit('Invalid application archive.')
    return dist


def verify(gh, folder, tag, archive):
    destination = folder / 'download'
    gh('release', 'download', tag, '--dir', str(destination), '--pattern', ASSET,
       '--pattern', ASSET+'.sha256')
    downloaded = (destination / ASSET).read_bytes()
    digest = hashlib.sha256(downloaded).hexdigest()
    checksum = (destination / (ASSET+'.sha256')).read_text(encoding='ascii').split()
    if downloaded != archive.read_bytes() or checksum != [digest, ASSET]:
        raise SystemExit('Downloaded files differ. No releases were removed.')
    print('Verified SHA-256:', digest)


def releases(gh):
    return json.loads(gh('api', '--paginate', '--slurp', ENDPOINT+'?per_page=100'))


def publish(gh, folder, tag, commit, pushed):
    dist = folder / 'RELEASES' / 'dist'
    archive = dist / ASSET
    existing = next((r for page in releases(gh) for r in page if r['tag_name'] == tag), None)
    if existing and existing['draft']:
        raise SystemExit('A draft already exists. Review it in GitHub Releases.')
    if not pushed:
        if existing:
            raise SystemExit('Release exists without the matching tag.')
        if not git('tag', '--list', tag):
            git('tag', '-a', tag, commit, '-m', 'KlavoPersonalStat '+tag)
        git('push', '--atomic', 'origin', commit+':refs/heads/main', 'refs/tags/'+tag)
    if not existing:
        notes = folder / 'RELEASES' / (tag+'.md')
        args = ['--notes-file', str(notes)] if notes.exists() else ['--generate-notes']
        gh('release', 'create', tag, '--verify-tag', '--title', 'KlavoPersonalStat '+tag,
           *args, str(archive), str(archive)+'.sha256')
    verify(gh, folder, tag, archive)
    pages = releases(gh)
    if not any(r['tag_name'] == tag and r['published_at'] and not r['draft'] for page in pages for r in page):
        raise SystemExit('Publication not confirmed. No releases were removed.')
    old = expired_releases(pages)
    if any(r['tag_name'] == tag for r in old):
        raise SystemExit('Requested release is outside the three most recent releases. Cleanup skipped.')
    for release in old:
        print('Removing older release:', release['tag_name'])
        gh('api', '--method', 'DELETE', f"{ENDPOINT}/{release['id']}")
    print(f'https://github.com/{REPO}/releases/tag/{tag}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag', nargs='?', help='Retry an existing tag, for example v0.1.8')
    parser.add_argument('--dry-run', action='store_true', help='Test and build without pushing or publishing')
    args = parser.parse_args()
    tag, commit, pushed = target(args.tag)
    print(f'Building {tag} from {commit}', flush=True)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        dist = build(folder, tag, commit)
        shutil.copytree(dist, ROOT/'RELEASES'/'dist', dirs_exist_ok=True)
        if not args.dry_run:
            gh = github()
            if not json.loads(gh('api', 'repos/'+REPO))['permissions']['push']:
                raise SystemExit('No permission to publish to '+REPO)
            publish(gh, folder, tag, commit, pushed)


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
