from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError

import core
import goals
import profiles
import server


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/'data'/'stats.sqlite3'

    def test_bundled_templates_contain_only_periods_and_dictionary_requirements(self):
        core.init_db(self.db)
        profiles.create(999,self.db)
        data=goals.catalog(self.db,999)
        self.assertEqual((data['goals'],data['templates']),([],[]))
        builtins=data['builtin_templates']
        self.assertEqual(len(builtins),19)
        self.assertEqual([t['rolling'] for t in builtins],['month','week']+[None]*17)
        known={v['id'] for v in data['vocs']}
        ids=[]
        for t in builtins:
            self.assertLess(t['id'],0)
            source=goals.definition(t['id'],self.db,999,True)
            self.assertEqual(set(source),{'id','name','period_type','rolling','items'})
            self.assertEqual(t['total'],len(source['items']))
            self.assertEqual(t['total'],len({i['id'] for i in source['items']}))
            for item in source['items']:
                self.assertEqual(set(item),{'id','mode','speed','max_errors'})
                self.assertIn(item['id'],known)
                ids.append(item['id'])
        self.assertEqual((len(ids),len(set(ids))),(885,884))
        with core.connect(self.db) as c:
            for table in ('app_goals','app_templates','app_races','daily_stats'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)

    def test_bundled_templates_are_read_only_and_copies_are_independent(self):
        core.init_db(self.db)
        for user in (111,222):profiles.create(user,self.db)
        source=goals.definition(-1,self.db,111,True)
        self.assertIn(dict(id=16762,mode='errors',speed=370,max_errors=1),source['items'])
        with self.assertRaises(ValueError):goals.save(source,self.db,111,True)
        with self.assertRaises(ValueError):goals.delete(-1,self.db,111,True)
        source.pop('id')
        source['items'][0]['speed']=100
        goals.save(source,self.db,111,True)
        goal=goals.save(source,self.db,111)
        core.init_db(self.db)
        self.assertEqual(goals.definition(goal,self.db,111)['items'][0]['speed'],100)
        self.assertEqual(goals.definition(-1,self.db,222,True)['items'][0]['speed'],360)
        self.assertEqual(len(goals.catalog(self.db,111)['templates']),1)
        self.assertEqual(goals.catalog(self.db,222)['templates'],[])
        fixed=goals.definition(-6,self.db,111,True)
        self.assertEqual(len(fixed['items']),364)
        fixed.pop('id')
        with self.assertRaises(ValueError):goals.save(fixed,self.db,111)
        fixed.update(date_from='2027-01-01',date_to='2027-01-31')
        self.assertGreater(goals.save(fixed,self.db,111),0)

    def test_fresh_install_has_no_personal_data_or_automatic_legacy_import(self):
        root=Path(self.temp.name)/'source';(root/'config').mkdir(parents=True);(root/'legacy').mkdir()
        seed=[dict(name='Public catalog',source_url='',vocs=[dict(id=812,name='Dictionary')])]
        (root/'config'/'builtin_groups.json').write_text(json.dumps(seed),encoding='utf-8')
        (root/'legacy'/'stats.json').write_text(json.dumps({'rows':[dict(id=812,record=999,record_date='2026-01-01',races=123)],'fetched_at':core.now()}),encoding='utf-8')
        with patch('core.ROOT',root):core.init_db(self.db)
        for _ in range(2):
            with core.connect(self.db) as c:
                for table in ('app_profiles','app_goals','app_templates','app_current','daily_stats','app_coverage','app_races','app_raw','app_voc_aliases','app_runs'):
                    self.assertEqual(c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0,table)
                self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertIsNone(profiles.active(self.db));core.init_db(self.db)

    def test_profile_can_be_selected_by_id_or_url_and_persists_without_network(self):
        core.init_db(self.db)
        with patch('core.fetch') as fetch:
            selected=profiles.select('https://klavogonki.ru/u/#/123456/stats/',self.db);fetch.assert_not_called()
        self.assertEqual(selected['id'],123456);self.assertEqual(profiles.active(self.db),123456)
        self.assertEqual(json.loads((self.db.parent/'settings.json').read_text())['profile_id'],123456)
        profiles.select('999',self.db);self.assertEqual(profiles.active(self.db),999)
        for invalid in ('','0','-1','1.5','https://evil.example/u/#/123/stats/','https://klavogonki.ru.evil.example/u/#/123/stats/'):
            with self.assertRaises(ValueError):profiles.select(invalid,self.db)
        self.assertEqual(profiles.active(self.db),999)

    def test_cli_sync_updates_groups_and_profile_durations(self):
        with patch('core.DB',self.db),patch('server.ACTIVE_USER',None), \
                patch('sys.argv',['server.py','--profile','999','--sync']), \
                patch('core.sync') as groups,patch('history.sync_activity') as profile:
            server.main()
        for sync in (groups,profile):
            sync.assert_called_once()
            self.assertEqual(sync.call_args.kwargs['user_id'],999)

    def test_empty_install_serves_welcome_page_and_profile_setup_api(self):
        core.init_db(self.db)
        with patch('core.DB',self.db),patch('server.ACTIVE_USER',None):
            http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{http.server_port}'
            try:
                html=urlopen(base+'/').read().decode();self.assertIn('setup-profile-form',html)
                self.assertIn(f'<small id="app-version">v{core.app_version()}</small>',html)
                data=json.load(urlopen(base+'/api/bootstrap'));self.assertIsNone(data['profile'])
                req=Request(base+'/api/profile/select',data=json.dumps({'value':'123456'}).encode(),headers={'X-Klavo-Token':data['token'],'Content-Type':'application/json'})
                self.assertEqual(json.load(urlopen(req))['profile']['id'],123456)
                dashboard=json.load(urlopen(base+'/api/data'))
                self.assertEqual(dashboard['profile']['id'],123456)
                self.assertTrue(all(r['record'] is None and r['month_races']==0 for r in dashboard['rows']))
                self.assertEqual(json.load(urlopen(base+'/api/catalog'))['goals'],[])
            finally:http.shutdown();http.server_close();thread.join()

    def test_startup_reuses_connection_and_closes_it_on_unread_post(self):
        core.init_db(self.db)
        with patch('core.DB',self.db),patch('server.ACTIVE_USER',None):
            http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            client=HTTPConnection(*http.server_address,timeout=3)
            try:
                client.connect()
                socket=client.sock
                for path,mime in [('/','text/html'),('/style.css','text/css'),('/goals-ui.js','text/javascript'),
                                  ('/details-ui.js','text/javascript'),('/app.js','text/javascript'),('/api/bootstrap','application/json')]:
                    with self.subTest(path=path):
                        client.request('GET',path)
                        response=client.getresponse()
                        self.assertEqual(response.status,200)
                        self.assertEqual(response.headers.get_content_type(),mime)
                        self.assertTrue(response.read())
                        self.assertIs(client.sock,socket)
                client.request('POST','/api/profile/select',body=b'{}')
                response=client.getresponse()
                self.assertEqual(response.status,403)
                self.assertTrue(response.will_close)
                response.read()
            finally:client.close();http.shutdown();http.server_close();thread.join()

    def test_application_update_requires_local_token_and_idle_server(self):
        http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True)
        thread.start()
        endpoint=f'http://127.0.0.1:{http.server_port}/api/update/install'
        try:
            with patch('server.updates.install') as install,server.LOCK:
                req=Request(endpoint,data=b'{"version":"9.9.9"}')
                with self.assertRaises(HTTPError) as forbidden:urlopen(req)
                self.assertEqual(forbidden.exception.code,403)
                req.add_header('X-Klavo-Token',server.TOKEN)
                with self.assertRaises(HTTPError) as busy:urlopen(req)
                self.assertEqual(busy.exception.code,409)
                install.assert_not_called()
        finally:
            http.shutdown();http.server_close();thread.join()


if __name__=='__main__':unittest.main()
