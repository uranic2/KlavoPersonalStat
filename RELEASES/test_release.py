import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import release


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.archive = self.folder / 'RELEASES' / 'dist' / release.ASSET
        self.archive.parent.mkdir(parents=True)
        self.archive.write_bytes(b'checked package')
        self.calls = []
        self.published = False
        self.corrupt = False

    def gh(self, *args):
        self.calls.append(args)
        if args[0] == 'api' and '--paginate' in args:
            count = 4 if self.published else 3
            return json.dumps([[dict(id=i, tag_name=f'v1.0.{i}', draft=False,
                                     published_at=f'2026-01-0{i}T00:00:00Z')
                                for i in range(1, count+1)]])
        if args[:2] == ('release', 'create'):
            self.published = True
        if args[:2] == ('release', 'download'):
            folder = Path(args[args.index('--dir')+1])
            folder.mkdir()
            data = self.archive.read_bytes()
            (folder/release.ASSET).write_bytes(b'bad' if self.corrupt else data)
            (folder/(release.ASSET+'.sha256')).write_text(
                hashlib.sha256(data).hexdigest()+'  '+release.ASSET)

    def test_new_release_pushes_atomically_and_checks_assets_before_removal(self):
        with patch('release.git', return_value='') as git:
            release.publish(self.gh, self.folder, 'v1.0.4', 'abc', False)
            git.assert_any_call('tag', '-a', 'v1.0.4', 'abc', '-m', 'KlavoPersonalStat v1.0.4')
            git.assert_any_call('push', '--atomic', 'origin', 'abc:refs/heads/main', 'refs/tags/v1.0.4')
        self.assertEqual(self.calls[1][:3], ('release', 'create', 'v1.0.4'))
        self.assertEqual(self.calls[2][:3], ('release', 'download', 'v1.0.4'))
        self.assertEqual(self.calls[-1], ('api', '--method', 'DELETE', release.ENDPOINT+'/1'))

    def test_retry_does_not_replace_release_or_move_tag(self):
        self.published = True
        with patch('release.git') as git:
            release.publish(self.gh, self.folder, 'v1.0.4', 'abc', True)
            git.assert_not_called()
        self.assertFalse(any(c[:2] == ('release', 'create') for c in self.calls))

    def test_mismatch_prevents_retention(self):
        self.corrupt = True
        with self.assertRaisesRegex(SystemExit, 'Downloaded files differ'):
            release.publish(self.gh, self.folder, 'v1.0.4', 'abc', True)
        self.assertFalse(any('DELETE' in c for c in self.calls))
