import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import core
import profiles
import updates


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'APP'
        self.root.mkdir()
        self.db = self.base / 'data' / 'stats.sqlite3'
        core.init_db(self.db)
        profiles.select(123, self.db)
        self.settings = self.db.parent / 'settings.json'
        with core.connect(self.db) as db:
            db.execute("INSERT INTO daily_stats(user_id,voc_id,day,races) VALUES(123,99,'2026-01-01',42)")
        buf = io.BytesIO()
        with ZipFile(buf, 'w') as archive:
            for name in updates.REQUIRED:
                data = b'0.1.10' if name == 'VERSION' else (core.ROOT / name).read_bytes()
                archive.writestr(updates.PREFIX + name, data)
        self.content = buf.getvalue()
        self.hash = hashlib.sha256(self.content).hexdigest()
        self.release = dict(tag_name='v0.1.10',assets=[dict(name=updates.ZIP,digest='sha256:'+self.hash)])
        (self.root / 'VERSION').write_text('0.1.9')
        (self.root / 'server.py').write_text('old')
        for key, value in [('ROOT',self.root),('DB',self.db)]:
            mock = patch.object(core,key,value)
            mock.start()
            self.addCleanup(mock.stop)
        def download(url, limit):
            if url == updates.API:
                return json.dumps(self.release).encode()
            if url.endswith('.sha256'):
                return (self.hash+'  KlavoPersonalStat.zip\n').encode()
            return self.content
        mocked = patch('updates.download',side_effect=download)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_update_preserves_database_and_settings_and_backs_up_prior_version(self):
        saved = self.settings.read_bytes()
        self.assertTrue(updates.check()['available'])
        result = updates.install('0.1.10')
        backup = self.db.parent / 'backups' / result['backup']
        self.assertEqual((backup/'APP/server.py').read_text(),'old')
        self.assertEqual((backup/'settings.json').read_bytes(),saved)
        self.assertEqual(self.settings.read_bytes(),saved)
        for path in (self.db,backup/self.db.name):
            with core.connect(path) as db:
                self.assertEqual(db.execute('SELECT races FROM daily_stats').fetchone()[0],42)
        self.assertEqual(core.app_version(),'0.1.10')
        self.assertFalse(updates.check()['available'])
        with self.assertRaises(ValueError):updates.install('0.1.10')

    def test_rejects_mismatched_download_or_stale_selection(self):
        with self.assertRaises(ValueError):updates.install('0.1.11')
        self.content += b'changed'
        with self.assertRaisesRegex(ValueError,'сумма'):updates.install('0.1.10')
        self.assertEqual(core.app_version(),'0.1.9')

    def test_rejects_data_paths_and_unsafe_archives(self):
        for name in ('../data/stats.sqlite3','static/../../data/settings.json','data/settings.json',
                     'config/stats.sqlite3','/server.py',r'..\settings.json'):
            buf = io.BytesIO()
            with ZipFile(buf,'w') as archive:
                archive.writestr(updates.PREFIX+name,b'invalid')
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'Неожиданный файл'):
                updates.unpack(buf.getvalue(),self.root,'0.1.10')
        self.assertEqual(profiles.active(),123)

    def test_failed_install_restores_already_replaced_files(self):
        staging = self.base / 'new'
        staging.mkdir()
        (staging/'server.py').write_text('new')
        (staging/'VERSION').write_text('0.1.10')
        replace = os.replace
        def fail_final(source,dest):
            if dest.name == 'VERSION':raise PermissionError('locked file')
            replace(source,dest)
        with patch('updates.os.replace',side_effect=fail_final),self.assertRaises(PermissionError):
            updates.replace_files(staging,self.base/'backup')
        self.assertEqual((self.root/'server.py').read_text(),'old')
        self.assertEqual(core.app_version(),'0.1.9')
