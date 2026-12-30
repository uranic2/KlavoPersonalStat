// Exercise the actual application loader with controlled, out-of-order responses.
// Uses only Node's standard library; no browser globals are modified during UI QA.
const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');

function fixture(render=false){
  const nodes=new Map(),storage=new Map();
  const node=key=>{if(!nodes.has(key))nodes.set(key,{hidden:false,value:'',textContent:'',handlers:{},classList:{toggle(){}},setAttribute(){},removeAttribute(){},parentElement:{setAttribute(){}},addEventListener(name,fn){this.handlers[name]=fn;}});return nodes.get(key);};
  const ctx=vm.createContext({URL,URLSearchParams,Intl,Date,AbortSignal,setTimeout,clearTimeout,document:{documentElement:{dataset:{}},querySelector:node,querySelectorAll:()=>[]},localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},window:{}});
  const run=s=>vm.runInContext(s,ctx);
  for(const file of ['goals-ui.js','details-ui.js','app.js']){
    let code=fs.readFileSync(path.join(__dirname,'../static',file),'utf8');
    if(file==='app.js')code=code.replace(/\ninit\(\);\s*$/,'\n');
    run(code);
  }
  if(!render)run(`configureTable=()=>{};renderTable=()=>{};renderNavigation=()=>{};`);
  const request=run('request');
  run(`renderSettings=()=>{};renderHeader=()=>{window.displayed=state.goalData?.goal.name||'group';};request=url=>mockRequest(url);`);
  const snapshot=()=>JSON.parse(run(`JSON.stringify({goal:state.goal,group:state.group,goalData:state.goalData,token:state.token,displayed:window.displayed,loading:state.viewLoading})`));
  return {ctx,run,node,storage,snapshot,request};
}
function payload(url,id){
  if(url.startsWith('/api/data'))return {token:'token-'+id,groups:[],rows:[]};
  if(url==='/api/catalog')return {goals:[],vocs:[],members:[]};
  return {goal:{id,name:'goal-'+id},rows:[{id}]};
}
function defer(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};}

test('goal counters fill in proportion to done/total while group counters stay plain',()=>{
  const f=fixture(true);
  f.run(`state.goal='1';
    state.catalog={goals:[{id:1,name:'First',done:28,total:32},{id:2,name:'Second',done:0,total:5}]};
    state.data={groups:[{id:3,name:'Group',builtin:true,total:68}],rows:[]};
    renderNavigation();`);
  const [goals,groups]=f.node('#groups').innerHTML.split('<div class="nav-divider">СТАТИСТИКА</div>');
  assert.doesNotMatch(goals,/nav-icon/);
  assert.match(groups,/nav-icon/);
  const counts=()=>[...f.node('#groups').innerHTML.matchAll(/<span class="nav-count">(.*?)<\/span>/g)].map(m=>m[1]);
  assert.match(counts()[0],/width="87\.5%".*<\/svg>28\/32$/);
  assert.match(counts()[1],/width="0%".*<\/svg>0\/5$/);
  assert.equal(counts()[2],'68');
  f.run('state.catalog.goals[0].done=32;renderNavigation();');
  assert.match(counts()[0],/width="100%".*<\/svg>32\/32$/);
  f.run('state.catalog.goals[1].total=0;renderNavigation();');
  assert.match(counts()[1],/width="0%".*<\/svg>0\/0$/);
});

test('profile link shows only the current login and opens its Klavogonki page separately',()=>{
  const f=fixture(),link=f.node('#profile-link');
  f.run("setupProfiles();renderProfileLink({id:42,name:'Player'})");
  assert.equal(link.textContent,'Player');
  assert.equal(link.hidden,false);
  assert.equal(link.href,'https://klavogonki.ru/u/#/42/stats/');
  let opened;
  f.ctx.window.open=(...args)=>{opened=args;};
  link.onclick({currentTarget:link,preventDefault(){}});
  assert.deepEqual(opened,[link.href,'_blank','popup,noopener']);
  f.run('renderProfileLink({id:43,name:null})');
  assert.equal(link.hidden,true);
  assert.equal(link.textContent,'');
});

test('startup: retry an interrupted response body with a fresh timeout',async()=>{
  const f=fixture(),signals=[];
  f.ctx.fetch=async (url,options)=>{
    signals.push(options.signal);
    return {ok:true,json:async()=>{if(signals.length===1)throw new TypeError('connection reset');return {profile:null};}};
  };
  assert.deepEqual(await f.request('/api/bootstrap'),{profile:null});
  assert.equal(signals.length,2);
  assert.ok(signals[0] instanceof AbortSignal);
  assert.notEqual(signals[0],signals[1]);
});

test('startup: repeated timeout replaces the loading message with a recovery hint',async()=>{
  const f=fixture();let calls=0;
  f.ctx.AbortSignal={timeout:()=>AbortSignal.abort()};
  f.ctx.fetch=async (url,options)=>{calls++;options.signal.throwIfAborted();};
  f.ctx.request=f.request;
  f.run('setupGoals=setupDetails=setupProfiles=()=>{}');
  await f.run('init()');
  assert.equal(calls,2);
  assert.match(f.node('#error-box').textContent,/не ответило вовремя/);
  assert.match(f.node('#group-subtitle').textContent,/Перезагрузите/);
});

test('startup: a missing UI script reports the error before requesting data',async()=>{
  const f=fixture();
  await f.run('setupDetails=undefined;init()');
  assert.match(f.node('#error-box').textContent,/файлы интерфейса/);
  assert.match(f.node('#group-subtitle').textContent,/Перезагрузите/);
});

test('failed writes and application errors are never retried',async()=>{
  const f=fixture();let calls=0;
  f.ctx.fetch=async()=>{calls++;throw new TypeError('connection reset');};
  await assert.rejects(f.request('/api/sync',{}),/Нет связи/);
  assert.equal(calls,1);
  f.ctx.fetch=async()=>{calls++;return {ok:false,json:async()=>({error:'Группа не найдена.'})};};
  await assert.rejects(f.request('/api/data?group=99'),/Группа не найдена/);
  assert.equal(calls,2);
});

test('navigation: late responses cannot overwrite a newer goal or token',async()=>{
  const f=fixture(),calls=[];f.ctx.mockRequest=url=>{const d=defer();calls.push({url,...d});return d.promise;};
  f.run("state.goal='1'");const old=f.run('loadData()');
  f.run("state.goal='3'");const current=f.run('loadData()');
  calls.slice(3).forEach(c=>c.resolve(payload(c.url,3)));await current;
  calls.slice(0,3).forEach(c=>c.resolve(payload(c.url,1)));await old;
  assert.equal(f.snapshot().goalData.goal.id,3);assert.equal(f.snapshot().displayed,'goal-3');assert.equal(f.snapshot().token,'token-3');assert.equal(f.snapshot().loading,false);
});

test('navigation: late failure does not replace the latest successful screen',async()=>{
  const f=fixture(),calls=[];f.ctx.mockRequest=url=>{const d=defer();calls.push({url,...d});return d.promise;};
  f.run("state.goal='1'");const old=f.run('loadData()');
  f.run("state.goal='3'");const current=f.run('loadData()');
  calls.slice(3).forEach(c=>c.resolve(payload(c.url,3)));await current;
  calls[0].reject(new Error('old request failed'));calls.slice(1,3).forEach(c=>c.resolve(payload(c.url,1)));await old;
  assert.equal(f.snapshot().displayed,'goal-3');assert.equal(f.node('#error-box').hidden,true);
});

test('navigation: loading failure keeps the previous coherent selection and shows an error',async()=>{
  const f=fixture();f.ctx.mockRequest=async url=>payload(url,1);f.run("state.goal='1'");await f.run('loadData()');
  f.ctx.mockRequest=async()=>{throw new Error('offline');};f.run("state.goal='3'");await assert.rejects(f.run('loadData()'),/offline/);
  assert.equal(f.snapshot().goal,'1');assert.equal(f.snapshot().goalData.goal.id,1);assert.match(f.node('#error-box').textContent,/offline/);assert.equal(f.snapshot().loading,false);
});

test('navigation: real sidebar handler selects a goal from settings and stores it',async()=>{
  const f=fixture();f.ctx.mockRequest=async url=>payload(url,3);f.run("state.section='settings'");
  await f.node('#groups').handlers.click({target:{closest:selector=>selector==='[data-goal]'?{dataset:{goal:'3'}}:null}});
  assert.equal(f.run('state.section'),'dashboard');assert.equal(f.snapshot().displayed,'goal-3');assert.equal(f.storage.get('klavo-goal'),'3');
});

test('training link carries the exact requested parameters and encoded submit value',()=>{
  const f=fixture(),href=f.run('trainingUrl(853)'),url=new URL(href);
  assert.equal(url.origin,'https://klavogonki.ru');assert.equal(url.pathname,'/create/');
  assert.deepEqual(Object.fromEntries(url.searchParams),{gametype:'voc',voc:'853',type:'practice',level_from:'1',level_to:'8',timeout:'5',submit:'Начать'});
  assert.ok(!href.includes('Начать'));assert.ok(!url.searchParams.get('submit').endsWith('/'));
});

test('short names fall back to the original and remain searchable and escaped',()=>{
  const f=fixture();assert.equal(f.run(`displayName({id:1,name:'Original',short_name:'Краткое'})`),'Краткое');assert.equal(f.run(`displayName({name:'Original',short_name:''})`),'Original');
  for(const q of ['original','краткое','853'])assert.equal(f.run(`matchesVocabulary({id:853,name:'Original',short_name:'Краткое'},${JSON.stringify(q)})`),true);
  assert.equal(f.run(`esc('<img src=x onerror="test">')`),'&lt;img src=x onerror=&quot;test&quot;&gt;');
});

test('the goal table filters achieved rows and paginates them',()=>{
  const f=fixture(true);
  f.run(`state.data={rows:[]};state.goal='1';state.goalData={rows:[
    {id:1,name:'Full',short_name:'<Alias>',mode:'speed',speed:400,status:'done',status_label:'Достигнуто',record:900,record_date:'2026-10-01',achievement_speed:450,achievement_at:'2026-11-02',achievement_errors:null,achievement_source:'daily',complete:false},
    {id:2,name:'Pending',mode:'speed',speed:500,status:'pending',status_label:'Не достигнуто',record:null,achievement_speed:null},
    {id:3,name:'Second',mode:'errors',speed:400,max_errors:0,status:'done',status_label:'Достигнуто',record:500,achievement_speed:400,achievement_at:'2026-11-02T23:30:00Z',achievement_errors:0,achievement_source:'race',complete:true}
  ]};configureTable();state.pageSize=1;`);
  f.node('#filter').value='all';f.run('renderTable()');
  const main=f.node('#rows').innerHTML;
  assert.equal((f.node('#table-head').innerHTML.match(/<th /g)||[]).length,8);
  assert.match(f.node('#table-head').innerHTML,/data-sort="training_seconds">Время/);
  assert.equal(f.node('#training-card').hidden,false);
  assert.doesNotMatch(f.node('#table-head').innerHTML,/month_max|best_speed|best_at/);
  assert.equal(f.node('#shown-count').textContent,3);
  assert.match(main,/900 зн\/мин/);assert.doesNotMatch(main,/01\.10\.2026/);assert.match(main,/Ошибки неизвестны/);assert.match(main,/Дневной максимум/);assert.match(main,/Лучший среди загруженных данных/);
  assert.match(main,/&lt;Alias&gt;/);assert.match(main,/title="Full"/);assert.match(main,/target="_blank" rel="noopener"/);
  f.node('#filter').value='done';f.run('renderTable()');
  assert.equal(f.node('#shown-count').textContent,2);
  assert.equal(f.node('#rows').innerHTML,main);
  f.run('state.page=1;renderTable()');
  assert.match(f.node('#rows').innerHTML,/03\.11\.2026 · 0 ош\./); // Moscow date crosses midnight.
  f.node('#search').value='Pending';f.node('#filter').value='pending';f.run('renderTable()');
  assert.match(f.node('#rows').innerHTML,/Pending/);
  f.run(`state.goal='2';state.goalData={rows:[]};configureTable();renderTable();`);
  assert.equal(f.node('#shown-count').textContent,0);assert.equal(f.node('#empty').hidden,false);
});

test('goal numeric sorting keeps missing records and achievements last in both directions',()=>{
  const f=fixture(true);f.node('#filter').value='all';
  f.run(`state.data={};state.goalData={rows:[
    {id:1,name:'Missing',mode:'speed',record:null,achievement_speed:null},
    {id:2,name:'Low',mode:'speed',record:99,achievement_speed:99},
    {id:3,name:'High',mode:'speed',record:1000,achievement_speed:1000}
  ]};`);
  for(const key of ['record','achievement_speed'])for(const direction of [1,-1]){
    f.run(`state.sort='${key}';state.direction=${direction};renderTable();`);
    const ids=[...f.node('#rows').innerHTML.matchAll(/<small>№(\d+)<\/small>/g)].map(m=>Number(m[1]));
    assert.deepEqual(ids,direction===1?[2,3,1]:[3,2,1]);
  }
});

test('closed dictionary dialog ignores late chart responses',async()=>{
  const f=fixture(),d=defer();f.ctx.mockRequest=()=>d.promise;
  f.node('#details-dialog').open=true;f.node('#details-content').innerHTML='unchanged';
  f.run(`detailsContext={id:812,type:'chart',profile:null,generation:0,request:0};`);
  const pending=f.run('loadChart(detailsContext)');f.run('detailsContext=null;++detailsGeneration;');
  d.resolve({rows:[]});await pending;assert.equal(f.node('#details-content').innerHTML,'unchanged');
});

test('chart gaps stay disconnected and single points remain visible',()=>{
  const f=fixture();const svg=f.run(`chartSVG([{day:'2026-11-01',max_speed:400},{day:'2026-11-02',max_speed:null},{day:'2026-11-03',max_speed:500}],['max_speed'],450)`);
  assert.match(svg,/d="M[^L]*M/);assert.equal((svg.match(/<circle /g)||[]).length,2);assert.match(svg,/Требование: 450/);
});

test('expanded charts restore on Escape or close without resetting the content',()=>{
  const f=fixture(),dialog=f.node('#details-dialog'),button=f.node('.chart-size');
  let expanded=false;
  dialog.classList={toggle:(name,on)=>{expanded=on;},contains:()=>expanded};
  dialog.querySelector=()=>({before(){}});
  f.ctx.document.createElement=()=>button;
  f.run("setupChartSize($('#details-dialog'))");
  assert.equal(button.title,'На всю страницу');
  button.onclick();
  assert.equal(expanded,true);
  assert.equal(button.title,'Свернуть');
  let intercepted=0;
  const event={preventDefault(){intercepted++;}};
  dialog.handlers.cancel(event);
  assert.equal(expanded,false);
  dialog.handlers.cancel(event);
  assert.equal(intercepted,1);
  button.onclick();dialog.handlers.close();
  assert.equal(expanded,false);
});

test('daily chart offers to fetch missing race times even when speeds are complete',()=>{
  const f=fixture();
  f.run("renderChart({rows:[{day:'2026-12-29',known:true,races:2}],complete:true,time_complete:false},{})");
  assert.equal(f.node('#details-load').hidden,false);
  f.run("renderChart({rows:[{day:'2026-12-29',known:true,races:2,training_seconds:98}],complete:true,time_complete:true},{})");
  assert.equal(f.node('#details-load').hidden,true);
  assert.match(f.node('#details-content').innerHTML,/00:01:38/);
});

test('built-in templates support new goals and copies alongside editable personal templates',()=>{
  const f=fixture();
  f.run(`state.catalog={templates:[{id:1,name:'Мой шаблон',total:1,period_type:'rolling',rolling:'week'}],
    builtin_templates:[{id:-6,name:'Кащей-320. УК',total:364,period_type:'fixed'}]};renderTemplates()`);
  const html=f.node('#settings-content').innerHTML;
  assert.match(html,/Мои шаблоны · 1/);
  assert.match(html,/1 словарь · Неделя/);
  assert.match(html,/data-edit-template="1"/);
  assert.match(html,/Встроенные шаблоны · 1/);
  assert.match(html,/364 словаря/);
  assert.match(html,/data-use-template="-6"/);
  assert.match(html,/data-copy-template="-6"/);
  assert.doesNotMatch(html,/data-edit-template="-6"/);
});

test('fixed template hides mandatory dates until an independent goal is created',()=>{
  const f=fixture();f.node('#period-type').value='fixed';
  f.run(`editorKind='template';updatePeriodFields();`);assert.equal(f.node('#goal-from').required,false);assert.equal(f.node('#from-field').hidden,true);
  f.run(`editorKind='goal';updatePeriodFields();`);assert.equal(f.node('#goal-from').required,true);assert.equal(f.node('#from-field').hidden,false);
});

test('theme selection applies immediately and saves a supported preference',()=>{
  const f=fixture();assert.equal(f.run('document.documentElement.dataset.theme'),'dark');
  f.run('setupTheme()');f.node('#theme-select').value='light';f.node('#theme-select').onchange();
  assert.equal(f.run('document.documentElement.dataset.theme'),'light');assert.equal(f.storage.get('klavo-theme'),'light');
  f.node('#theme-select').value='dark';f.node('#theme-select').onchange();
  assert.equal(f.run('document.documentElement.dataset.theme'),'dark');assert.equal(f.storage.get('klavo-theme'),'dark');
});

test('race column distinguishes confirmed zero, partial counts and missing history',()=>{
  const f=fixture();
  assert.equal(f.run('goalRaceCount({month_races:0,complete:true})'),0);
  assert.equal(f.run('goalRaceCount({month_races:0,complete:false})'),null);
  assert.equal(f.run('goalRaceCount({month_races:26,complete:false})'),26);
  const row=f.run(`goalRow({id:1,name:'Test',status:'partial',status_label:'Данные неполные',mode:'speed',month_races:26,complete:false})`);
  assert.match(row,/<td class="number race-count">26<\/td>/);
  assert.equal((row.match(/<td[ >]/g)||[]).length,8);
});

test('training time keeps hours over 24, distinguishes missing days and sorts by seconds',()=>{
  const f=fixture(true);
  assert.equal(f.run('trainingTime(90061)'),'25:01:01');
  assert.equal(f.run('trainingTime(0)'),'00:00:00');
  assert.equal(f.run('trainingTime(null)'),'—');
  f.run(`state.data={};state.goalData={rows:[{id:1,name:'Unknown',training_seconds:null},{id:2,name:'Long',training_seconds:3601,time_complete:false},{id:3,name:'Short',training_seconds:65,time_complete:true}]};configureTable();state.sort='training_seconds';`);
  f.node('#filter').value='all';f.run('renderTable()');
  assert.match(f.node('#rows').innerHTML,/00:01:05.*01:00:01<small>Неполные данные<\/small>.*Unknown/);
  f.run('state.goalData=null;configureTable()');
  assert.equal(f.node('#training-card').hidden,true);
});

test('column preferences apply to the goal table and reset hidden sorting',()=>{
  const f=fixture(true);f.run(`state.goalData={rows:[{id:1,name:'Test',status:'done',status_label:'Достигнуто',record_date:'2026-10-01'}]};state.data={};`);f.node('#filter').value='all';
  f.run(`setGoalColumn('record_date',true)`);
  assert.match(f.node('#rows').innerHTML,/01\.10\.2026/);
  assert.equal((f.node('#table-head').innerHTML.match(/<th /g)||[]).length,9);
  f.run(`state.sort='record_date';setGoalColumn('record_date',false);setGoalColumn('name',false)`);
  assert.equal(f.run('state.sort'),null);assert.equal(f.storage.get('klavo-goal-hidden-columns'),'["record_date"]');
  assert.equal(f.run(`visibleGoalColumns().some(([key])=>key==='name')`),true);
  assert.doesNotMatch(f.node('#rows').innerHTML,/01\.10\.2026/);
  f.run(`setGoalColumn('actions',false)`);assert.doesNotMatch(f.node('#rows').innerHTML,/row-actions/);
});
test('status counts decline correctly and aggregate-only evidence has no invented count',()=>{
  const f=fixture();for(const [n,label] of [[1,'1 раз'],[2,'2 раза'],[5,'5 раз'],[11,'11 раз'],[12,'12 раз'],[21,'21 раз'],[22,'22 раза'],[111,'111 раз']])assert.equal(f.run(`achievementStatus({status:'done',achievement_count:${n}})`),'Достигнуто '+label);
  const html=f.run(`goalRow({id:1,name:'Test',status:'done',status_label:'Достигнуто',record_in_period:true,achievement_count:2,achievement_count_complete:false,reason:'История неполна'})`);
  assert.match(html,/Количество по доступной истории/);assert.match(html,/data-tooltip="Личный рекорд в периоде"/);assert.doesNotMatch(html,/История неполна/);
  assert.equal(f.run(`achievementStatus({status:'done',status_label:'Достигнуто',achievement_count:null})`),'Достигнуто');
});
test('record star shares the achievement line with speed, before the details',()=>{
  const f=fixture();
  const row=flag=>f.run(`goalRow({id:1,name:'Test',status:'done',achievement_speed:421,achievement_at:'2026-12-30',achievement_errors:1,complete:true,record_in_period:${flag}})`);
  assert.match(row(true),/<span class="achievement-line"><b>421 зн\/мин<\/b><span class="goal-record-badge tooltip"[^>]*>★<\/span><\/span><small>30\.12\.2026 · 1 ош\.<\/small>/);
  assert.doesNotMatch(row(false),/goal-record-badge|★/);
});
test('record dates sort chronologically with unknown dates last',()=>{
  const f=fixture(true);f.node('#filter').value='all';f.run(`state.data={};state.goalData={rows:[{id:1,name:'Missing'},{id:2,name:'Earlier',record_date:'2025-12-31'},{id:3,name:'Later',record_date:'2026-01-01'}]};state.sort='record_date';`);
  for(const direction of [1,-1]){f.run(`state.direction=${direction};renderTable()`);assert.deepEqual([...f.node('#rows').innerHTML.matchAll(/<small>№(\d+)<\/small>/g)].map(m=>Number(m[1])),direction===1?[2,3,1]:[3,2,1]);}
});
test('sync requests cannot be started twice while the first request is pending',async()=>{
  const f=fixture(),d=defer();let calls=0;f.ctx.mockRequest=()=>{calls++;return d.promise;};f.run('poll=async()=>{state.jobRunning=false;}');
  const first=f.run('refreshVocabulary(1)');await f.run('refreshVocabulary(1)');assert.equal(calls,1);d.resolve({});await first;assert.equal(f.run('refreshPending'),false);
});

test('failed sync releases the pending guard and allows retry',async()=>{
  const f=fixture();f.ctx.mockRequest=async()=>{throw new Error('offline');};
  await assert.rejects(f.run('refreshVocabulary(1)'),/offline/);assert.equal(f.run('refreshPending'),false);
  f.run(`state.goal='3';request=async(url,data)=>{window.syncBody=data;};poll=async()=>{state.jobRunning=false;}`);
  await f.run('refreshVocabulary(853)');assert.deepEqual(JSON.parse(f.run('JSON.stringify(window.syncBody)')),{voc_id:853,goal_id:3});
});

test('period maximum remains visible for unmet goals without record qualification text',()=>{
  const f=fixture();
  const html=f.run(`goalRow({id:1,name:'Test',mode:'errors',speed:600,max_errors:0,status:'pending',status_label:'Не достигнуто',achievement_speed:550,achievement_at:'2026-11-02',achievement_errors:5,achievement_source:'race',record_in_period:true,period_complete:true,achievement_complete:false})`);
  assert.match(html,/<b>550 зн\/мин<\/b>/);assert.match(html,/5 ош\./);
  assert.match(html,/Не достигнуто/);assert.match(html,/Личный рекорд в периоде/);
  assert.doesNotMatch(html,/Требования цели этим рекордом не подтверждены|Лучший среди загруженных данных/);
});

test('completed sync keeps the original operation message visible as plain text after navigation',async()=>{
  const f=fixture();
  const message='Загружены данные для «<img src=x>» (№812) за 01.11.2026.';
  f.run(`state.jobVersion=0;state.jobRunning=true;state.goal='another-goal';loadData=async()=>{};`);
  f.ctx.mockRequest=async()=>({running:false,message,done:1,total:1,error:null,version:1});
  await f.run('poll()');
  assert.equal(f.node('#sync-box').hidden,false);
  assert.equal(f.node('#sync-message').textContent,message);
  assert.equal(f.node('#sync-message').innerHTML,undefined);
  assert.equal(f.node('#toast').hidden,false);assert.equal(f.node('#toast').textContent,message);
  assert.equal(f.node('#sync-progress').hidden,true);assert.equal(f.node('#sync-count').hidden,true);
  assert.equal(f.node('#refresh').disabled,false);
  await f.run('poll()');assert.equal(f.node('#sync-message').textContent,message);
  f.run('clearTimeout(toastTimer)');
});

test('sync progress retains its counter and failures never show the success panel',async()=>{
  const f=fixture();f.run('state.jobVersion=0;loadData=async()=>{};');
  f.ctx.mockRequest=async()=>({running:true,message:'Загрузка…',done:2,total:3,error:null,version:0});
  await f.run('poll()');
  assert.equal(f.node('#sync-progress').hidden,false);assert.equal(f.node('#sync-progress').value,2);
  assert.equal(f.node('#sync-count').hidden,false);assert.equal(f.node('#sync-count').textContent,'2 / 3');
  f.ctx.mockRequest=async()=>({running:false,message:'Обновление не завершено. Предыдущие данные сохранены.',error:'offline',version:1});
  await f.run('poll()');
  assert.equal(f.node('#sync-box').hidden,true);
  assert.match(f.node('#error-box').textContent,/Предыдущие данные сохранены/);
});

test('profile metrics show signed comparisons and open the selected daily graph',()=>{
  const f=fixture();
  const sample=(day,seconds,dictionaries,races,errors,error_rate)=>({start:day,end:day,seconds,dictionaries,races,errors,error_rate,days:[{day,seconds,dictionaries,races,errors,error_rate}]});
  const period={current:sample('2026-12-30',100,2,15,20,1.37),previous:sample('2026-12-29',10,4,8,12,2.74)};
  f.ctx.activity={periods:{day:period,week:period,month:period},synced_at:'2026-12-30T12:00:00+03:00'};
  f.run('state.data={activity};renderActivity(activity)');
  const html=f.node('#activity-values').innerHTML;
  assert.equal((html.match(/data-metric=/g)||[]).length,15);
  assert.equal((html.match(/data-metric="errors"/g)||[]).length,3);
  assert.match(html,/1,37%<\/strong> \(20 ош\.\)/);
  assert.match(html,/Было 2,74% .*?gain">−1,37 п\.п\.</);
  assert.match(f.run("activityDelta('errors',2.92,2.32)"),/loss">\+0,60 п\.п\.</);
  assert.doesNotMatch(f.run("activityDelta('errors',3,3)"),/gain|loss/);
  assert.doesNotMatch(f.run("activityDelta('errors',2.3201,2.3202)"),/gain|loss/);
  assert.equal(f.run("activityValue('errors',0)"),'0,00%');
  assert.equal(f.run("activityValue('errors',null)"),'—');
  assert.equal(f.run("activityDelta('errors',null,9)"),'');
  assert.equal((html.match(/data-metric="races"/g)||[]).length,3);
  assert.match(html,/gain">\+7</);
  assert.match(html,/gain">\+01:30/);
  assert.match(html,/loss">−2/);
  assert.equal(f.run("activityDelta('seconds',null,10)"),'');
  assert.doesNotMatch(f.run("activityDelta('dictionaries',0,0)"),/gain|loss/);
  f.node('#activity-dialog').showModal=()=>{f.node('#activity-dialog').open=true;};
  f.node('#activity-values').onclick({target:{closest:()=>({dataset:{period:'day',metric:'seconds'}})}});
  assert.equal(f.node('#activity-dialog').open,true);
  assert.match(f.node('#activity-title').textContent,/Время тренировок/);
  assert.match(f.node('#activity-point').textContent,/30.12.2026 · 00:01:40.*29.12.2026 · 00:00:10/);
  assert.equal((f.node('#activity-chart').innerHTML.match(/<rect /g)||[]).length,2);
  f.node('#activity-values').onclick({target:{closest:()=>({dataset:{period:'day',metric:'races'}})}});
  assert.equal(f.node('#activity-title').textContent,'Количество заездов · Сегодня');
  assert.match(f.node('#activity-point').textContent,/30.12.2026 · 15.*29.12.2026 · 8/);
  assert.match(f.node('#activity-chart').innerHTML,/завершённых заездов/);
  f.node('#activity-values').onclick({target:{closest:()=>({dataset:{period:'day',metric:'errors'}})}});
  assert.equal(f.node('#activity-title').textContent,'Средний процент ошибок · Сегодня');
  assert.match(f.node('#activity-point').textContent,/30.12.2026 · 1,37%.*29.12.2026 · 2,74%.*−1,37 п\.п\./);
  const chart=f.node('#activity-chart').innerHTML;
  assert.match(chart,/<b>2,74%<\/b>/);
  assert.match(chart,/class="activity-scale"><span>2,74%<\/span><span>0,00%/);
  assert.match(chart,/height="50%".*height="100%"/);
  period.previous.error_rate=null;
  period.previous.days[0].error_rate=null;
  f.run("renderActivity(activity);showActivityChart('day','errors')");
  assert.match(f.node('#activity-values').innerHTML,/Было —\s*<\/span>/);
  assert.match(f.node('#activity-chart').innerHTML,/bar-missing/);
  assert.doesNotMatch(f.node('#activity-point').textContent,/п\.п\./);
});

test('average speed uses per-day values and compares displayed speeds in characters per minute',()=>{
  const f=fixture();
  const sample=(day,avg_speed)=>({start:day,end:day,avg_speed,days:[{day,avg_speed}]});
  const period={current:sample('2026-12-30',320.14),previous:sample('2026-12-29',280.16)};
  f.ctx.activity={periods:{day:period,week:period,month:period}};
  f.node('#activity-dialog').showModal=()=>{};
  f.run("state.data={activity};renderActivity(activity);showActivityChart('week','avg_speed')");
  const html=f.node('#activity-values').innerHTML;
  assert.equal((html.match(/data-metric="avg_speed"/g)||[]).length,3);
  assert.match(html,/320,1 зн\/мин/);
  assert.match(html,/Было 280,2 .*?gain">\+39,9</);
  assert.match(f.run("activityDelta('avg_speed',310,320.3)"),/loss">−10,3</);
  assert.doesNotMatch(f.run("activityDelta('avg_speed',310.11,310.12)"),/gain|loss/);
  assert.equal(f.run("activityDelta('avg_speed',310,null)"),'');
  assert.equal(f.node('#activity-title').textContent,'Средняя скорость · С начала недели');
  assert.match(f.node('#activity-point').textContent,/320,1 зн\/мин.*280,2 зн\/мин.*\+39,9 зн\/мин/);
  assert.match(f.node('#activity-chart').innerHTML,/class="activity-scale"><span>320,1 зн\/мин/);
  assert.match(f.node('#activity-chart').innerHTML,/<rect /);
});

test('monthly speed lines stop at gaps and at the end of the shorter month',()=>{
  const f=fixture();
  const month=(prefix,speeds)=>{
    const days=speeds.map((avg_speed,i)=>({day:prefix+(28+i),avg_speed,races:1}));
    return {start:days[0].day,end:days.at(-1).day,days,avg_speed:320,races:days.length};
  };
  const period={current:month('2026-12-',[300,310,null,350]),previous:month('2026-11-',[320,320,320])};
  f.ctx.activity={periods:{month:period}};
  f.node('#activity-dialog').showModal=()=>{};
  f.run("state.data={activity};showActivityChart('month','avg_speed')");
  const html=f.node('#activity-chart').innerHTML;
  assert.match(html,/class="activity-lines"/);
  assert.doesNotMatch(html,/<rect |NaN|Infinity/);
  assert.equal((html.match(/<circle /g)||[]).length,6);
  assert.equal((html.match(/<line /g)||[]).length,3);
  assert.equal((html.match(/data-index=/g)||[]).length,4);
  assert.match(f.node('#activity-point').textContent,/350,0 зн\/мин.*Нет такой даты/);
  f.run("showActivityChart('month','races')");
  assert.match(f.node('#activity-chart').innerHTML,/<rect /);
  assert.doesNotMatch(f.node('#activity-chart').innerHTML,/activity-lines/);
  assert.match(f.run("monthlyLinePlot('avg_speed',[[null,undefined]]).lines"),/Нет данных/);
  assert.match(f.run("monthlyLinePlot('avg_speed',[[{avg_speed:320},null]]).lines"),/<circle cx="50%" cy="50%"/);
});

test('monthly error lines use rates, keep zero and break at missing days',()=>{
  const f=fixture();
  const sample=(month,rates)=>({
    start:month+'01',end:month+'04',error_rate:rates.at(-1),
    days:rates.map((error_rate,i)=>({day:month+'0'+(i+1),errors:22,error_rate}))
  });
  const period={current:sample('2026-12-',[0,1.5,null,2.31]),previous:sample('2026-11-',[null,2,2.5,2.99])};
  f.ctx.activity={periods:{week:period,month:period}};
  f.node('#activity-dialog').showModal=()=>{};
  f.run("state.data={activity};showActivityChart('month','errors')");
  const html=f.node('#activity-chart').innerHTML;
  assert.match(html,/class="activity-lines"/);
  assert.doesNotMatch(html,/<rect |NaN|Infinity|Столбцы/);
  assert.match(html,/0,00%<\/span>/);
  assert.match(html,/<circle [^>]*cy="100%"/);
  assert.equal((html.match(/<circle /g)||[]).length,6);
  assert.equal((html.match(/<line /g)||[]).length,3);
  assert.match(f.node('#activity-point').textContent,/2,31%.*2,99%.*−0,68 п\.п\./);
  f.run("showActivityChart('week','errors')");
  assert.match(f.node('#activity-chart').innerHTML,/<rect /);
  assert.doesNotMatch(f.node('#activity-chart').innerHTML,/activity-lines/);
});
