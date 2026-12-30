"""Build the portable KlavoPersonalStat archive from the runtime files only."""
import argparse
import hashlib
from pathlib import Path
import re
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'RELEASES' / 'dist'
FILES = (
    'VERSION', 'start.cmd', 'server.py', 'core.py', 'goals.py', 'history.py',
    'profiles.py', 'vocabulary.py', 'updates.py', 'config/builtin_groups.json', 'config/builtin_templates.json',
    'static/index.html', 'static/favicon.svg', 'static/style.css',
    'static/app.js', 'static/details-ui.js', 'static/goals-ui.js',
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', help='Require this tag to match APP/VERSION')
    args = parser.parse_args()
    version = (ROOT / 'APP' / 'VERSION').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        parser.error('Invalid APP/VERSION')
    if args.tag is not None and args.tag != f'v{version}':
        parser.error(f'Tag does not match APP/VERSION (expected v{version})')

    DIST.mkdir(parents=True, exist_ok=True)
    archive = DIST / 'KlavoPersonalStat.zip'
    with zipfile.ZipFile(archive, 'w') as package:
        for name in FILES:
            path = ROOT / 'APP' / name
            if not path.resolve().is_relative_to((ROOT / 'APP').resolve()) or path.is_symlink():
                raise ValueError(f'Unexpected file path: {name}')
            content = path.read_bytes().replace(b'\r\n', b'\n')
            if name.endswith('.cmd'):
                content = content.replace(b'\n', b'\r\n')
            entry = zipfile.ZipInfo(f'KlavoPersonalStat/APP/{name}')
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix('.zip.sha256').write_text(
        f'{digest}  {archive.name}\n', encoding='ascii', newline='\n')
    print(f'KlavoPersonalStat v{version}: {archive}')


if __name__ == '__main__':
    main()
