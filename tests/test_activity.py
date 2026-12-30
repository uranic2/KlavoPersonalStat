import datetime as dt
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
                c.execute('INSERT INTO daily_stats VALUES(?,?,?,?,?,?,?)',(user,voc,date,310,300,2,core.now()))
                c.execute('INSERT INTO app_training_days VALUES(?,?,?,?,?,?,?)',(user,voc,date,2,310,300,seconds))
            c.execute("INSERT INTO daily_stats VALUES(999,6,'2026-12-30',NULL,NULL,0,'')")
            periods=core.activity_summary(c,999,self.today)['periods']
            self.assertEqual(periods['day']['current']['seconds'],105)
            self.assertEqual(periods['day']['previous']['seconds'],19)
            self.assertEqual(periods['week']['current']['dictionaries'],2)
            self.assertEqual(periods['week']['current']['seconds'],124)
            self.assertEqual(periods['week']['previous']['seconds'],22)
            self.assertEqual(periods['month']['current']['dictionaries'],4)
            self.assertEqual(len(periods['month']['current']['days']),30)
            self.assertIsNone(periods['month']['previous']['dictionaries'])
            c.execute("UPDATE daily_stats SET races=3 WHERE voc_id=2")
            day=core.activity_summary(c,999,self.today)['periods']['day']['current']
            self.assertIsNone(day['seconds'])
            self.assertEqual(day['dictionaries'],2)

    def test_sync_includes_unlisted_vocabulary_and_reuses_verified_data(self):
        overview={'gametypes':{'normal':{},'voc-8':{'info':{'updated':'2026-10-25 16:00:00'}},
                              'voc-9':{'info':{'updated':'2026-12-29 16:00:00'}}}}
        date={'sec':int(dt.datetime(2026,12,29,16,tzinfo=core.MSK).timestamp())}
        daily={'list':[dict(date=date,cnt=1,max_speed=300,avg_speed=300)]}
        detail={'list':[dict(id=11,date=date,time=90)]}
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
            self.assertEqual(day['current']['seconds'],0)
            self.assertEqual(day['current']['dictionaries'],0)
            self.assertEqual(day['previous']['seconds'],90)
            self.assertEqual(day['previous']['dictionaries'],1)
