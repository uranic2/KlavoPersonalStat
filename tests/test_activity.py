import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import goals
import history
import profiles


class ActivityTests(unittest.TestCase):
    today=dt.date(2026,12,30)

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db=Path(temp.name)/'stats.sqlite3'
        core.init_db(self.db)
        profiles.create(999,self.db)

    def test_calendar_boundaries(self):
        periods=core.activity_periods(dt.date(2024,3,31))
        self.assertEqual(periods['month'][1:],(dt.date(2024,2,1),dt.date(2024,2,29)))
        periods=core.activity_periods(dt.date(2026,1,1))
        self.assertEqual(periods['month'][1:],(dt.date(2025,12,1),dt.date(2025,12,1)))
        self.assertEqual(periods['week'],(dt.date(2025,12,29),dt.date(2025,12,22),dt.date(2025,12,25)))
        self.assertEqual(periods['day'][1:],(dt.date(2025,12,31),)*2)

    def test_profile_counts_distinct_dictionaries_and_checks_duration(self):
        with core.connect(self.db) as c:
            for user,voc,date,seconds in [(999,1,'2026-12-29',19),(999,1,'2026-12-30',60),
                                          (999,2,'2026-12-30',45),(999,3,'2026-12-24',40),
                                          (999,4,'2026-12-21',22),(888,5,'2026-12-30',70)]:
                c.execute('INSERT INTO daily_stats(user_id,voc_id,day,max_speed,avg_speed,races,fetched_at) VALUES(?,?,?,?,?,?,?)',(user,voc,date,310,300,2,core.now()))
                c.execute('INSERT INTO app_training_days VALUES(?,?,?,?,?,?,?)',(user,voc,date,2,310,300,seconds))
            c.execute("INSERT INTO daily_stats(user_id,voc_id,day,max_speed,avg_speed,races,fetched_at) VALUES(999,6,'2026-12-30',NULL,NULL,0,'')")
            periods=core.activity_summary(c,999,self.today)['periods']
            self.assertEqual(periods['day']['current']['seconds'],105)
            self.assertEqual(periods['day']['previous']['seconds'],19)
            self.assertEqual(periods['day']['current']['races'],4)
            self.assertEqual(periods['day']['previous']['races'],2)
            self.assertEqual(periods['week']['current']['races'],6)
            self.assertEqual(periods['week']['previous']['races'],2)
            self.assertEqual([d['races'] for d in periods['week']['current']['days']],[None,2,4])
            self.assertEqual(periods['month']['current']['races'],10)
            self.assertIsNone(periods['month']['previous']['races'])
            self.assertEqual(periods['week']['current']['dictionaries'],2)
            self.assertEqual(periods['week']['current']['seconds'],124)
            self.assertEqual(periods['week']['previous']['seconds'],22)
            self.assertEqual(periods['month']['current']['dictionaries'],4)
            self.assertEqual(len(periods['month']['current']['days']),30)
            self.assertIsNone(periods['month']['previous']['dictionaries'])
            c.execute("UPDATE daily_stats SET races=3 WHERE voc_id=2")
            day=core.activity_summary(c,999,self.today)['periods']['day']['current']
            self.assertIsNone(day['seconds'])
            self.assertEqual(day['races'],5)
            self.assertEqual(day['dictionaries'],2)

    def test_errors_sum_all_races_without_treating_missing_values_as_zero(self):
        with core.connect(self.db) as c:
            goals.cover(c,0,'activity','2026-11-01','2026-12-30',core.now(),999)
            for voc,day,errors in [(1,'2026-12-30',[2,0]),(2,'2026-12-30',[3]),
                                   (1,'2026-12-29',[1]),(1,'2026-12-23',[4]),
                                   (1,'2026-11-30',[7])]:
                c.execute('INSERT INTO daily_stats(user_id,voc_id,day,max_speed,avg_speed,races,fetched_at) VALUES(?,?,?,?,?,?,?)',(999,voc,day,320,320,len(errors),core.now()))
                for i,n in enumerate(errors):
                    c.execute('INSERT INTO app_races VALUES(?,?,?,?,?,?,?)',
                              (999,voc,f'{day}-{i}',day+'T12:00:00+03:00',320,n,'detail'))
            c.execute("INSERT INTO app_races VALUES(888,1,'other','2026-12-30T12:00:00+03:00',320,100,'detail')")
            periods=core.activity_summary(c,999,self.today)['periods']
            for name,current,previous in [('day',5,1),('week',6,4),('month',10,7)]:
                self.assertEqual(periods[name]['current']['errors'],current)
                self.assertEqual(periods[name]['previous']['errors'],previous)
            self.assertEqual([d['errors'] for d in periods['week']['current']['days']],[0,1,5])
            self.assertIsNone(periods['day']['current']['seconds'])
            c.execute("UPDATE app_races SET errors=NULL WHERE user_id=999 AND race_key='2026-12-30-1'")
            incomplete=core.activity_summary(c,999,self.today)['periods']
            for period in incomplete.values():
                self.assertIsNone(period['current']['errors'])
            self.assertEqual(incomplete['day']['current']['races'],3)
            self.assertEqual(incomplete['day']['previous']['errors'],1)

    def test_error_rates_weight_each_race_and_keep_missing_data_distinct_from_zero(self):
        with core.connect(self.db) as c:
            goals.cover(c,0,'activity','2026-11-01','2026-12-30',core.now(),999)
            for voc,day,count,rate in [(1,30,3,2),(2,30,1,6),(1,29,2,0),(1,10,1,None)]:
                date=dt.datetime(2026,12,day,tzinfo=core.MSK)
                item=dict(date={'sec':int(date.timestamp())},cnt=count,max_speed=310,avg_speed=290,avg_errors=rate)
                date_s=date.date().isoformat()
                history.save_days(c,999,voc,[item],date_s,date_s,core.now())
            periods=core.activity_summary(c,999,self.today)['periods']
            self.assertEqual(periods['day']['current']['error_rate'],3)
            self.assertEqual(periods['day']['previous']['error_rate'],0)
            self.assertEqual(periods['week']['current']['error_rate'],2)
            self.assertEqual([d['error_rate'] for d in periods['week']['current']['days']],[None,0,3])
            self.assertIsNone(periods['month']['current']['error_rate'])

    def test_average_speed_weights_each_race_and_skips_days_without_races(self):
        with core.connect(self.db) as c:
            goals.cover(c,0,'activity','2026-11-01','2026-12-30',core.now(),999)
            for voc,day,count,speed in [(1,'2026-12-30',3,300),(2,'2026-12-30',1,400),
                                        (1,'2026-12-29',2,280),(2,'2026-12-21',1,230),
                                        (3,'2026-11-10',1,250)]:
                c.execute('INSERT INTO daily_stats(user_id,voc_id,day,races,avg_speed) VALUES(999,?,?,?,?)',
                          (voc,day,count,speed))
            c.execute("INSERT INTO daily_stats(user_id,voc_id,day,races,avg_speed) VALUES(998,1,'2026-12-30',10,800)")
            periods=core.activity_summary(c,999,self.today)['periods']
            for key,now,previous in [('day',325,280),('week',310,230),('month',2090/7,250)]:
                self.assertAlmostEqual(periods[key]['current']['avg_speed'],now)
                self.assertEqual(periods[key]['previous']['avg_speed'],previous)
            self.assertEqual([d['avg_speed'] for d in periods['week']['current']['days']],[None,280,325])
            c.execute("UPDATE daily_stats SET avg_speed=NULL WHERE user_id=999 AND voc_id=2 AND day='2026-12-30'")
            self.assertIsNone(core.activity_summary(c,999,self.today)['periods']['day']['current']['avg_speed'])

    def test_existing_database_recovers_only_matching_daily_rates(self):
        with core.connect(self.db) as c:
            c.execute('ALTER TABLE daily_stats DROP COLUMN avg_errors')
            c.execute("INSERT INTO daily_stats VALUES(999,1,'2026-12-30',300,280,2,'')")
            stamp=int(dt.datetime(2026,12,30,tzinfo=core.MSK).timestamp())
            for count,rate in [(2,1.8),(1,4.2)]:
                run=c.execute("INSERT INTO app_runs(state,user_id) VALUES('done',999)").lastrowid
                data={'list':[dict(date={'sec':stamp},cnt=count,max_speed=300,avg_speed=280,avg_errors=rate)]}
                c.execute("INSERT INTO app_raw VALUES(?,1,'daily',?)",(run,json.dumps(data)))
        core.init_db(self.db)
        core.init_db(self.db)
        with core.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT avg_errors FROM daily_stats').fetchone()[0],1.8)

    def test_sync_includes_unlisted_vocabulary_and_reuses_verified_data(self):
        overview={'gametypes':{'normal':{},'voc-8':{'info':{'updated':'2026-10-25 16:00:00'}},
                              'voc-9':{'info':{'updated':'2026-12-29 16:00:00'}}}}
        date={'sec':int(dt.datetime(2026,12,29,16,tzinfo=core.MSK).timestamp())}
        daily={'list':[dict(date=date,cnt=1,max_speed=300,avg_speed=300,avg_errors=0)]}
        detail={'list':[dict(id=11,date=date,time=90,speed=300,errors=0)]}
        with core.connect(self.db) as c:
            goals.cover(c,9,'daily','2026-11-01','2026-12-29','2026-12-29T15:00:00+03:00',999)
        with patch('core.api',side_effect=[overview,daily,detail,overview]) as api, \
                patch('core.now',return_value='2026-12-30T10:00:00+03:00'):
            for _ in range(2):
                history.sync_activity(path=self.db,user_id=999,today=self.today)
            self.assertEqual(api.call_count,4)
            self.assertEqual(api.call_args_list[1].kwargs,dict(userId=999,gametype='voc-9',
                             fromDate='2026-11-01',toDate='2026-12-30',grouping='day'))
        with core.connect(self.db) as c:
            day=core.activity_summary(c,999,self.today)['periods']['day']
            self.assertEqual(c.execute("SELECT errors FROM app_races WHERE user_id=999 AND voc_id=9 AND race_key='11'").fetchone()[0],0)
            self.assertEqual(day['current']['seconds'],0)
            self.assertEqual(day['current']['races'],0)
            self.assertEqual(day['previous']['races'],1)
            self.assertEqual(day['current']['dictionaries'],0)
            self.assertEqual(day['previous']['seconds'],90)
            self.assertEqual(day['previous']['errors'],0)
            self.assertEqual(day['previous']['dictionaries'],1)
