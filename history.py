"""Shared profile-scoped collection, daily charts and honest word analysis."""
from collections import Counter
from dataclasses import dataclass, field
import datetime as dt
from html import unescape
import json
import re
import unicodedata

import core
import goals
import profiles


def dates(start,end,today=None):
    try:a=dt.date.fromisoformat(start);b=dt.date.fromisoformat(end)
    except (ValueError,TypeError):raise ValueError('Укажите обе даты периода.')
    if a>b:raise ValueError('Дата начала не должна быть позже даты окончания.')
    return a.isoformat(),b.isoformat(),min(b,today or dt.datetime.now(core.MSK).date()).isoformat()


def vocabulary(voc,user_id,path=None):
    profiles.get(user_id,path)
    with core.connect(path) as c:
        row=c.execute("SELECT v.*,COALESCE(a.short_name,'') short_name FROM app_vocs v LEFT JOIN app_voc_aliases a ON a.voc_id=v.id AND a.user_id=? WHERE v.id=?",(user_id,voc)).fetchone()
        if not row:raise ValueError('Словарь не найден.')
        return dict(row)


def parse_day(races,user_id,voc,day,signature):
    """Validate identities and dates before accepting either time or errors."""
    count,maximum,_=signature
    if not isinstance(races,list) or len(races)!=count:return None,[]
    seen=set()
    seconds=0
    details=[]
    for race in races:
        if not isinstance(race,dict):return None,[]
        key=race.get('id')
        date=race.get('date')
        if type(key) is not int or key in seen or not isinstance(date,dict) or core.day(date)!=day:return None,[]
        seen.add(key)
        duration=race.get('time')
        if type(duration) is not int or duration<0:seconds=None
        elif seconds is not None:seconds+=duration
        speed,errors=race.get('speed'),race.get('errors')
        if type(speed) is not int or speed<0 or type(errors) is not int or errors<0:continue
        at=dt.datetime.fromtimestamp(date['sec'],core.MSK).isoformat()
        details.append((user_id,voc,str(key),at,speed,errors,'detail'))
    if len(details)==count and count and max(r[4] for r in details)!=maximum:
        return None,[]
    return seconds,details


def pending_details(collected,start,end,user_id,path,include_profile=False):
    # A cached duration from older versions does not imply known error counts.
    expected={}
    with core.connect(path) as c:
        if include_profile:
            for r in core.training_days(c,user_id,start,end):
                if r['voc_id'] not in collected:
                    expected[r['voc_id'],r['day']]=(r['races'],r['max_speed'],r['avg_speed'])
        for voc,(_,days) in collected.items():
            for d in days:
                date=core.day(d['date'])
                if start<=date<=end and d['cnt']>0:
                    expected[voc,date]=(d['cnt'],d['max_speed'],d['avg_speed'])
        if not expected:return {}
        timed={(r['voc_id'],r['day']):(r['races'],r['max_speed'],r['avg_speed']) for r in c.execute(
            'SELECT * FROM app_training_days WHERE user_id=? AND day BETWEEN ? AND ?',(user_id,start,end))}
        known=core.daily_error_totals(c,user_id,start,end)
    return {k:s for k,s in expected.items() if timed.get(k)!=s or (*k,*s[:2]) not in known}


@dataclass
class RaceBatch:
    times:list=field(default_factory=list)
    races:list=field(default_factory=list)
    incomplete:bool=False

    def add(self,races,user_id,voc,date,signature):
        seconds,details=parse_day(races,user_id,voc,date,signature)
        if seconds is not None:self.times.append((user_id,voc,date,*signature,seconds))
        self.races.extend(details)
        if seconds is None or len(details)!=signature[0]:self.incomplete=True

    def save(self,c):
        c.executemany('INSERT OR REPLACE INTO app_training_days VALUES(?,?,?,?,?,?,?)',self.times)
        c.executemany('INSERT OR REPLACE INTO app_races VALUES(?,?,?,?,?,?,?)',self.races)


def collect_details(collected,start,end,user_id,path,progress,include_profile=False):
    pending=pending_details(collected,start,end,user_id,path,include_profile)
    batch=RaceBatch()
    for i,((voc,date),signature) in enumerate(pending.items()):
        progress(message=f'Загрузка времени и ошибок · словарь №{voc} · {date}',done=i,total=len(pending))
        try:
            data=core.api('get-stats-details-data',userId=user_id,gametype=f'voc-{voc}',
                          fromDate=date,toDate=date,grouping='none')
            batch.add(data.get('list'),user_id,voc,date,signature)
        except (RuntimeError,OSError,ValueError,TypeError,KeyError,OverflowError) as exc:
            batch.incomplete=True
            if 'not pro' in str(exc) or isinstance(exc,OSError):break
    return batch


def save_days(c,user_id,voc,days,start,end,fetched):
    c.execute('DELETE FROM daily_stats WHERE user_id=? AND voc_id=? AND day BETWEEN ? AND ?',(user_id,voc,start,end))
    for d in days:
        date=core.day(d['date'])
        if start<=date<=end:
            c.execute('''INSERT OR REPLACE INTO daily_stats
                (user_id,voc_id,day,max_speed,avg_speed,races,fetched_at,avg_errors) VALUES(?,?,?,?,?,?,?,?)''',
                (user_id,voc,date,d['max_speed'],d['avg_speed'],d['cnt'],fetched,core.error_rate(d)))
    goals.cover(c,voc,'daily',start,end,fetched,user_id)


def sync_activity(progress=lambda **kw:None,path=None,user_id=core.USER_ID,today=None):
    """Refresh all vocabulary modes, including those outside the local catalog."""
    profiles.get(user_id,path)
    today=today or dt.datetime.now(core.MSK).date()
    start=core.activity_periods(today)['month'][1].isoformat()
    end=today.isoformat()
    fetched=core.now()
    overview=core.api('get-stats-overview',userId=user_id)['gametypes']
    refresh=[]
    with core.connect(path) as c:
        missing_rates={r[0] for r in c.execute('''SELECT DISTINCT voc_id FROM daily_stats
            WHERE user_id=? AND day BETWEEN ? AND ? AND races>0 AND avg_errors IS NULL''',(user_id,start,end))}
        for key,entry in overview.items():
            if not re.fullmatch(r'voc-\d+',key):continue
            voc=int(key[4:])
            updated=(entry.get('info') or {}).get('updated') or ''
            if updated and updated[:10]<start:continue
            # Combining older ranges can miss races run after a mid-day refresh.
            if voc not in missing_rates and updated and c.execute("""SELECT 1 FROM app_coverage WHERE user_id=? AND voc_id=?
                AND kind='daily' AND date_from<=? AND date_to>=? AND substr(fetched_at,1,19)>?""",
                (user_id,voc,start,updated[:10],updated.replace(' ','T'))).fetchone():continue
            refresh.append(voc)
    collected={}
    for i,voc in enumerate(refresh):
        progress(message=f'Сводка по профилю · словарь №{voc}',done=i,total=len(refresh))
        days=core.api('get-stats-details-data',userId=user_id,gametype=f'voc-{voc}',
                      fromDate=start,toDate=end,grouping='day')['list']
        collected[voc]=(None,days)
    batch=collect_details(collected,start,end,user_id,path,progress,include_profile=True)
    with core.connect(path) as c:
        for voc,(_,days) in collected.items():
            save_days(c,user_id,voc,days,start,end,fetched)
        batch.save(c)
        goals.cover(c,0,'activity',start,end,fetched,user_id)
    message='Сводка по профилю обновлена.'
    if batch.incomplete:message+=' Не для всех заездов получены время и число ошибок.'
    progress(message=message,done=1,total=1)


def probe(voc,start,end,user_id):
    # This is the site's verified detailed-statistics endpoint. No inferred
    # fields or pagination contracts are treated as word-error evidence.
    raw=json.loads(core.fetch(core.BASE+'/api/profile/get-stats-details-data?'+core.urlencode(dict(userId=user_id,gametype='voc-'+str(voc),fromDate=start,toDate=end,grouping='none'))))
    if raw.get('err')=='not pro':return 'Для подробной истории заездов сайт требует Premium. Анализ слов недоступен.'
    if raw.get('err'):return 'Клавогонки: '+str(raw['err'])
    return 'Доступный источник не предоставляет подтверждённых позиций ошибок в словах. Анализ всех заездов недоступен.'


def sync_message(items,start,end):
    labels=[]
    for item in items:
        name=(item.get('short_name') or item.get('name') or '').strip()
        identifier=item['id']
        unknown=not name or name in (f'Словарь {identifier}',f'Словарь №{identifier}')
        labels.append(f'Словарь №{identifier}' if unknown else f'«{name}» (№{identifier})')
    date=lambda value:dt.date.fromisoformat(value).strftime('%d.%m.%Y')
    period=f'за {date(start)}' if start==end else f'за период с {date(start)} по {date(end)} включительно'
    dictionaries='словаря '+labels[0] if len(labels)==1 else 'словарей: '+', '.join(labels)
    return f'Загружены данные о результатах заездов для {dictionaries} {period}.'


def sync_vocs(identifiers,start,end,progress=lambda **kw:None,path=None,user_id=core.USER_ID,today=None,errors=False,training=True):
    profiles.get(user_id,path)
    start,end,effective=dates(start,end,today)
    ids=list(dict.fromkeys(identifiers))
    items={voc:vocabulary(voc,user_id,path) for voc in ids}
    if not ids:
        progress(message='Нет словарей для загрузки.',done=0,total=0);return
    if start>effective:
        progress(message='Период ещё не начался. Будущие заезды не запрашиваются.',done=0,total=0);return
    with core.connect(path) as c:run=c.execute("INSERT INTO app_runs(started_at,state,user_id) VALUES(?,'running',?)",(core.now(),user_id)).lastrowid
    try:
        overview=core.api('get-stats-overview',userId=user_id);collected={}
        for i,voc in enumerate(ids):
            progress(message=f'Словарь №{voc}: загрузка результатов…',done=i,total=len(ids))
            key='voc-'+str(voc)
            if key not in overview['gametypes']:collected[voc]=(None,[]);continue
            details=core.api('get-stats-details',userId=user_id,gametype=key);days=[]
            for a,b in goals.chunks(start,effective):
                days.extend(core.api('get-stats-details-data',userId=user_id,gametype=key,fromDate=a,toDate=b,grouping='day')['list'])
            collected[voc]=(details,days)
        names={}
        for voc,(details,_) in collected.items():
            if details is None and items[voc]['name'].startswith('Словарь '):
                page=core.fetch(core.BASE+f'/vocs/{voc}/')
                title=re.search(r'<title>(.*?)</title>',page,re.S|re.I)
                if title:names[voc]=unescape(title[1]).split(' - ')[0].strip()
        for voc,(details,_) in collected.items():
            if details:items[voc]['name']=details['gametype']['name']
            elif voc in names:items[voc]['name']=names[voc]
        message=sync_message(list(items.values()),start,effective)
        batch=collect_details(collected,start,effective,user_id,path,progress) if training or errors else RaceBatch()
        if batch.incomplete:message+=' Не для всех заездов получены время и число ошибок.'
        fetched=core.now()
        with core.connect(path) as c:
            c.execute('INSERT INTO app_raw VALUES(?,?,?,?)',(run,0,'overview',json.dumps(overview,ensure_ascii=False)))
            for voc,(details,days) in collected.items():
                save_days(c,user_id,voc,days,start,effective,fetched)
                if details:
                    c.execute('UPDATE app_vocs SET name=? WHERE id=?',(details['gametype']['name'],voc));goals.evidence(c,voc,details,user_id)
                    info=details.get('info',{});post=details.get('best_speed_post');record=info.get('best_speed')
                    record_date=core.day(post.get('date')) if record is not None and post and post.get('message',{}).get('speed')==record else None
                    if 'best_speed' in info:
                        c.execute('INSERT OR REPLACE INTO app_current VALUES(?,?,?,?,?,?,?,?)',(user_id,voc,record,record_date,info.get('num_races'),info.get('avg_speed'),info.get('updated'),fetched))
                    for kind,payload in [('details',details),('daily',{'list':days})]:c.execute('INSERT INTO app_raw VALUES(?,?,?,?)',(run,voc,kind,json.dumps(payload,ensure_ascii=False)))
                else:c.execute('INSERT OR REPLACE INTO app_current VALUES(?,?,?,?,?,?,?,?)',(user_id,voc,None,None,0,None,None,fetched))
            batch.save(c)
            for voc,name in names.items():c.execute('UPDATE app_vocs SET name=? WHERE id=?',(name,voc))
            c.execute("UPDATE app_runs SET state='done',finished_at=?,dictionaries=? WHERE id=?",(fetched,len(ids),run))
        profiles.refresh_optional(user_id,path)
        progress(message=message,done=len(ids),total=len(ids))
    except Exception as exc:
        with core.connect(path) as c:c.execute("UPDATE app_runs SET state='error',finished_at=?,error=? WHERE id=?",(core.now(),str(exc),run))
        raise


def chart(voc,start,end,path=None,user_id=core.USER_ID,today=None):
    item=vocabulary(voc,user_id,path);start,end,effective=dates(start,end,today)
    with core.connect(path) as c:
        intervals=[dict(r) for r in c.execute("SELECT * FROM app_coverage WHERE user_id=? AND voc_id=? AND kind='daily' AND date_to>=? AND date_from<=?",(user_id,voc,start,effective))]
        stats={r['day']:r for r in core.training_days(c,user_id,start,effective,voc)}
    complete,fetched=goals.coverage(intervals,start,effective) if start<=effective else (False,None)
    # Bound chart payload size without limiting the existing goal history.
    if (dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days>3660:raise ValueError('Для графика выберите не более десяти лет.')
    rows=[];cursor=dt.date.fromisoformat(start)
    while cursor.isoformat()<=end:
        day=cursor.isoformat();known=day<=effective and any(x['date_from']<=day<=x['date_to'] for x in intervals)
        row=stats.get(day)
        rows.append(dict(day=day,max_speed=row['max_speed'] if row else None,avg_speed=row['avg_speed'] if row else None,
                         races=row['races'] if row else 0 if known else None,known=known or row is not None,
                         training_seconds=row['seconds'] if row else 0 if known else None))
        cursor+=dt.timedelta(days=1)
    return dict(vocabulary=item,period_from=start,period_to=end,complete=complete,fetched_at=fetched,rows=rows,
                time_complete=all(r['seconds'] is not None for r in stats.values()),future=start>effective)


def word_tokens(text):
    def letter(char):return char.isalnum() or unicodedata.category(char).startswith('M')
    i=0
    while i<len(text):
        if not text[i].isalnum():i+=1;continue
        start=i;i+=1
        while i<len(text):
            if letter(text[i]):i+=1
            elif text[i] in "-'’" and i+1<len(text) and text[i+1].isalnum():i+=1
            else:break
        yield start,i,unicodedata.normalize('NFC',text[start:i]).casefold()


def word_counts(races):
    """Internal verified evidence: Unicode codepoint positions in original text.

    Hyphens and apostrophes inside a word stay part of the word; outer
    punctuation is excluded. One token occurrence counts at most once.
    """
    counts=Counter();seen=set();processed=skipped=0
    for race in races:
        if race['race_key'] in seen:continue
        seen.add(race['race_key']);text=race.get('text');positions=race.get('positions')
        if not isinstance(text,str) or not isinstance(positions,list) or any(type(p) is not int or p<0 or p>=len(text) for p in positions):skipped+=1;continue
        tokens=list(word_tokens(text));hit=set()
        for pos in positions:
            token=next((t for t in tokens if t[0]<=pos<t[1]),None)
            if token is not None:hit.add((token[0],token[2]))
        counts.update(word for _,word in hit);processed+=1
    alphabet='абвгдеёжзийклмнопрстуфхцчшщъыьэюя'
    def word_order(word):return tuple((1,alphabet.index(c)) if c in alphabet else (0,ord(c)) for c in word)
    return sorted(counts.items(),key=lambda x:(-x[1],word_order(x[0]))),processed,skipped


def analyze(voc,start,end,limit=10,path=None,user_id=core.USER_ID,today=None,progress=lambda **kw:None):
    if type(limit) is not int or not 1<=limit<=100:raise ValueError('Количество слов должно быть целым числом от 1 до 100.')
    data=chart(voc,start,end,path,user_id,today);start,end,effective=dates(start,end,today)
    data.update(words=[],processed=0,skipped=0,total=None,analysis_complete=False)
    if data['future']:return data|{'message':'Период ещё не начался.','state':'future'}
    progress(message='Проверяем доступность подробной истории…',done=0,total=0)
    with core.connect(path) as c:
        races=[dict(r) for r in c.execute('SELECT * FROM app_word_evidence WHERE user_id=? AND voc_id=? AND substr(at,1,10)>=? AND substr(at,1,10)<=? ORDER BY at,race_key',(user_id,voc,start,effective))]
        spans=[dict(r) for r in c.execute("SELECT * FROM app_coverage WHERE user_id=? AND voc_id=? AND kind='words'",(user_id,voc))]
    if data['complete']:data['total']=sum(r['races'] or 0 for r in data['rows'])
    if data['total']==0:return data|{'message':'Заездов не было.','state':'empty','analysis_complete':True}
    full,_=goals.coverage(spans,start,effective)
    for race in races:
        try:race['positions']=json.loads(race['positions'])
        except (ValueError,TypeError):race['positions']=None
    ranked,processed,skipped=word_counts(races)
    complete=full and not skipped and (data['total'] is None or processed==data['total'])
    limitation='' if complete else probe(voc,start,min(effective,start),user_id)
    with core.connect(path) as c:c.execute('INSERT OR REPLACE INTO app_capabilities VALUES(?,?,?,?)',(user_id,voc,limitation,core.now()))
    message=('В проанализированных заездах ошибок не найдено.' if not ranked else 'Анализ завершён.') if complete else 'По доступным данным. '+limitation
    return data|dict(words=[{'word':w,'count':n} for w,n in ranked[:limit]],processed=processed,skipped=max(skipped,(data['total']-processed) if data['total'] is not None else skipped),analysis_complete=complete,message=message,state='done' if complete else 'partial' if processed else 'unavailable')
