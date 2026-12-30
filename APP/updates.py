"""Install a verified KlavoPersonalStat release without replacing the data directory."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile, BadZipFile

import core


REPO = 'uranic2/KlavoPersonalStat'
API = f'https://api.github.com/repos/{REPO}/releases/latest'
WEB = f'https://github.com/{REPO}/releases'
ZIP = 'KlavoPersonalStat.zip'
LIMIT = 16 * 1024 * 1024
PREFIX = 'KlavoPersonalStat/APP/'
REQUIRED = {'VERSION', 'server.py', 'core.py', 'profiles.py', 'goals.py', 'history.py',
            'vocabulary.py', 'updates.py', 'start.cmd', 'config/builtin_groups.json',
            'config/builtin_templates.json', 'static/index.html', 'static/app.js',
            'static/style.css', 'static/details-ui.js', 'static/goals-ui.js'}


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlparse(newurl)
        if url.scheme != 'https' or url.netloc not in {
                'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}:
            raise ValueError('Неожиданный адрес загрузки обновления.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, limit):
    request = Request(url, headers={'User-Agent': 'KlavoPersonalStat-updater'})
    try:
        with build_opener(ReleaseRedirect()).open(request, timeout=20) as response:
            data = response.read(limit + 1)
    except (URLError, OSError) as exc:
        raise ValueError('Не удалось загрузить данные с GitHub. Повторите попытку позже.') from exc
    if len(data) > limit:
        raise ValueError('Превышен допустимый размер обновления.')
    return data


def check():
    release = json.loads(download(API, 1024 * 1024))
    tag = release.get('tag_name', '')
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag) or release.get('draft') or release.get('prerelease'):
        raise ValueError('На GitHub не найден стабильный выпуск.')
    current = core.app_version()
    latest = tag[1:]
    available = tuple(map(int, latest.split('.'))) > tuple(map(int, current.split('.')))
    digest = next((a.get('digest') for a in release.get('assets', []) if a.get('name') == ZIP), None)
    if available and not re.fullmatch('sha256:[0-9a-f]{64}', digest or ''):
        raise ValueError('В релизе отсутствует архив или его контрольная сумма.')
    return dict(current=current, latest=latest, available=available, digest=digest)


def unpack(content, folder, version):
    seen = set()
    size = 0
    with ZipFile(io.BytesIO(content)) as archive:
        for item in archive.infolist():
            path = item.filename.removeprefix(PREFIX)
            size += item.file_size
            if (not item.filename.startswith(PREFIX) or size > LIMIT or
                    stat.S_ISLNK(item.external_attr >> 16) or path.lower() in seen or
                    not re.fullmatch(r'VERSION|start\.cmd|[a-z_][a-z_0-9]*\.py|'
                                     r'config/[a-z_0-9-]+\.json|static/[a-z_0-9-]+\.(js|css|html|svg)', path)):
                raise ValueError('Неожиданный файл в архиве обновления.')
            seen.add(path.lower())
            dest = folder / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(archive.read(item))
    if not all((folder / f).is_file() for f in REQUIRED) or (folder / 'VERSION').read_text().strip() != version:
        raise ValueError('Архив неполный или версия не совпадает с тегом.')


def backup_data(backup):
    backup.mkdir(parents=True)
    with core.connect() as source, core.connect(backup / core.DB.name) as snapshot:
        source.backup(snapshot)
        if snapshot.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Не удалось проверить резервную копию базы.')
    settings = core.DB.parent / 'settings.json'
    if settings.exists():
        shutil.copy2(settings, backup / settings.name)


def replace_files(staged, previous):
    files = sorted((p.relative_to(staged) for p in staged.rglob('*') if p.is_file()),
                   key=lambda p: p.name == 'VERSION')
    for path in files:
        dest = core.ROOT / path
        if dest.is_symlink() or dest.parent.resolve() != dest.parent:
            raise ValueError('Нельзя обновлять файлы через ссылки.')
        if dest.exists():
            (previous / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, previous / path)
    changed = []
    try:
        for path in files:
            dest = core.ROOT / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged / path, dest)
            changed.append(path)
    except OSError:
        for path in reversed(changed):
            dest = core.ROOT / path
            if (previous / path).exists():
                shutil.copy2(previous / path, dest)
            else:
                dest.unlink()
        raise


def install(version):
    info = check()
    if not info['available'] or version != info['latest']:
        raise ValueError('Список версий изменился. Проверьте обновления ещё раз.')
    base = f'{WEB}/download/v{version}/{ZIP}'
    content = download(base, LIMIT)
    digest = hashlib.sha256(content).hexdigest()
    if info['digest'] != 'sha256:' + digest or download(base + '.sha256', 512).split() != [digest.encode(), ZIP.encode()]:
        raise ValueError('Контрольная сумма архива не совпадает. Установка отменена.')
    with tempfile.TemporaryDirectory(dir=core.ROOT.parent, prefix='.klavo-') as tmp:
        staged = Path(tmp) / 'APP'
        try:
            unpack(content, staged, version)
        except BadZipFile as exc:
            raise ValueError('Архив повреждён. Установка отменена.') from exc
        backup = core.DB.parent / 'backups' / ('before-update-' + info['current'] + '-' + Path(tmp).name.removeprefix('.klavo-'))
        backup_data(backup)
        # Try the new schema against a disposable copy. The backup stays pristine.
        sandbox = Path(tmp) / 'data'
        sandbox.mkdir()
        shutil.copy2(backup / core.DB.name, sandbox / core.DB.name)
        result = subprocess.run([sys.executable, '-B', '-c',
            'import server,core; core.init_db(); print(core.app_version())'],
            cwd=staged, capture_output=True, timeout=60)
        if result.returncode or result.stdout.strip() != version.encode():
            raise ValueError('Проверка новой версии на копии базы не прошла. Установка отменена.')
        replace_files(staged, backup / 'APP')
    return {'version': version, 'backup': backup.name}
