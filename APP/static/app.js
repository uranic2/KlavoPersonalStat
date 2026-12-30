'use strict';
const $ = selector => document.querySelector(selector);
function applyTheme(theme){
  const selected=theme==='light'?'light':'dark';
  document.documentElement.dataset.theme=selected;
  return selected;
}
let initialTheme='dark';
try{initialTheme=localStorage.getItem('klavo-theme')||'dark';}catch(exc){}
applyTheme(initialTheme);
function setupTheme(){
  const control=$('#theme-select');control.value=document.documentElement.dataset.theme;
  control.onchange=()=>{const theme=applyTheme(control.value);try{localStorage.setItem('klavo-theme',theme);}catch(exc){}};
}

const state = {profileId:null,group:localStorage.getItem('klavo-group') || '1',goal:localStorage.getItem('klavo-goal'),section:'dashboard',settingsTab:'goals',catalog:null,goalData:null,data:null,token:null,sort:null,direction:1,page:0,pageSize:40,editing:null,deleteConfirm:false,jobVersion:null,jobRunning:false,polling:false,loading:0,viewLoading:false,committed:null};
const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtDate = value => value ? value.split('-').reverse().join('.') : '—';
const query = () => state.group === 'all' ? '' : '?group='+encodeURIComponent(state.group);
const displayName = row => row.short_name || row.name;
const matchesVocabulary = (row,search) => [row.name,row.short_name,String(row.id)].some(value=>String(value||'').toLocaleLowerCase('ru').includes(search));
function trainingUrl(id){const url=new URL('https://klavogonki.ru/create/');url.search=new URLSearchParams({gametype:'voc',voc:String(id),type:'practice',level_from:'1',level_to:'8',timeout:'5',submit:'Начать'}).toString();return url.href;}
function error(message){$('#error-box').textContent=message;$('#error-box').hidden=!message;}
let toastTimer;
function toast(message,duration=5000){clearTimeout(toastTimer);$('#toast').textContent=message;$('#toast').hidden=false;toastTimer=setTimeout(()=>$('#toast').hidden=true,duration);}
async function request(url,body){
  if(state.profileId){if(body===undefined)url+=(url.includes('?')?'&':'?')+'profile='+state.profileId;else body={...body,profile:state.profileId};}
  const options=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Klavo-Token':state.token},body:JSON.stringify(body)};
  // Retry interrupted reads once. A POST may already have changed the database.
  let response,data;
  for(let attempt=0;attempt<2;attempt++){
    if(body===undefined)options.signal=AbortSignal.timeout(8000);
    try{
      response=await fetch(url,options);
      data=await response.json();
      break;
    }catch(exc){
      if(body===undefined && attempt===0 && (exc.name==='TypeError'||options.signal.aborted))continue;
      if(options.signal?.aborted)throw new Error('Локальное приложение не ответило вовремя.');
      throw new Error('Нет связи с локальным приложением. Убедитесь, что оно запущено.');
    }
  }
  if(!response.ok)throw new Error(data.error || 'Не удалось выполнить запрос.');
  return data;
}
async function loadData(){
  const requestId=++state.loading;
  const selection={goal:state.goal,group:state.group};
  state.viewLoading=true;$('#refresh').disabled=$('#refresh-activity').disabled=true;$('#view-loading').hidden=false;$('#dashboard-view').setAttribute('aria-busy','true');
  try{
    const missingAsNull=(promise,message)=>promise.catch(exc=>{if(exc.message===message)return null;throw exc;});
    const [data,catalog,goalData]=await Promise.all([
      missingAsNull(request('/api/data'+(selection.group==='all'?'':'?group='+encodeURIComponent(selection.group))),'Группа не найдена.'),
      request('/api/catalog'),
      selection.goal?missingAsNull(request('/api/goal?id='+encodeURIComponent(selection.goal)),'Цель не найдена.'):Promise.resolve(null)
    ]);
    if(requestId!==state.loading)return;
    if(!data){state.group='all';localStorage.setItem('klavo-group','all');return loadData();}
    // Commit one complete snapshot. Stale responses never mutate displayed state.
    Object.assign(state,{profileId:data.profile?.id||data.user_id,data,catalog,goalData,token:data.token,goal:goalData?String(goalData.goal.id):null,group:selection.group});
    if(state.goal)localStorage.setItem('klavo-goal',state.goal);else localStorage.removeItem('klavo-goal');
    state.committed={goal:state.goal,group:state.group};
    configureTable();renderNavigation();renderHeader();renderTable();renderSettings();error('');
  }catch(exc){
    if(requestId!==state.loading)return;
    if(state.committed){Object.assign(state,state.committed);if(state.goal)localStorage.setItem('klavo-goal',state.goal);else localStorage.removeItem('klavo-goal');localStorage.setItem('klavo-group',state.group);renderNavigation();}
    error('Не удалось загрузить выбранный экран: '+exc.message);throw exc;
  }finally{
    if(requestId===state.loading){state.viewLoading=false;$('#view-loading').hidden=true;$('#dashboard-view').setAttribute('aria-busy','false');$('#refresh').disabled=$('#refresh-activity').disabled=state.jobRunning;$('#add-group').disabled=state.jobRunning;$('#edit-group').disabled=state.jobRunning;}
  }
}
function renderProfileLink(profile){
  const link=$('#profile-link');
  link.textContent=profile?.name?.trim()||'';
  link.hidden=!link.textContent;
  if(link.hidden)link.removeAttribute('href');
  else link.href='https://klavogonki.ru/u/#/'+profile.id+'/stats/';
}
function renderNavigation(){
  const profileField=$('#settings-profile-id');if(profileField&&document.activeElement!==profileField)profileField.value=state.profileId||'';
  renderProfileLink(state.data.profile);
  let html=state.catalog.goals.map(g=>{
    const active=state.goal===String(g.id);
    const percent=g.total?100*g.done/g.total:0;
    return `<button class="nav-group ${active?'active':''}" data-goal="${g.id}" ${active?'aria-current="page"':''}>
      <span class="nav-label">${esc(g.name)}</span>
      <span class="nav-count"><svg aria-hidden="true"><rect width="${percent}%" height="100%"/></svg>${g.done}/${g.total}</span>
    </button>`;
  }).join('');
  html+='<div class="nav-divider">СТАТИСТИКА</div>';
  html+=`<button class="nav-group ${!state.goal&&state.group==='all'?'active':''}" data-group="all" ${!state.goal&&state.group==='all'?'aria-current="page"':''}><span class="nav-icon">▦</span><span class="nav-label">Все словари</span></button>`;
  let custom=false;
  state.data.groups.forEach(g=>{if(!g.builtin&&!custom){html+='<div class="nav-divider">МОИ ГРУППЫ</div>';custom=true;}
    html+=`<button class="nav-group ${!state.goal&&state.group===String(g.id)?'active':''}" data-group="${g.id}" ${!state.goal&&state.group===String(g.id)?'aria-current="page"':''}><span class="nav-icon">${g.builtin?'▤':'◇'}</span><span class="nav-label">${esc(g.name)}</span><span class="nav-count">${g.total}</span></button>`;
  });
  $('#groups').innerHTML=html;
}
function currentGroup(){return state.data.groups.find(g=>String(g.id)===state.group);}
const activityMetrics={
  seconds:{label:'Время тренировок',title:'Время тренировок',note:'Время заездов за каждый день, чч:мм:сс.'},
  avg_speed:{label:'Средняя скорость',title:'Средняя скорость',digits:1,lineUnit:5,note:'Средняя скорость заездов за день в знаках в минуту. Прочерк означает, что нет заездов или данных.'},
  dictionaries:{label:'Словарей',title:'Количество словарей',note:'В каждом столбце — уникальные словари за день. В итоге за период повторы исключены.'},
  races:{label:'Заездов',title:'Количество заездов',note:'Каждый столбец показывает число завершённых заездов по всем словарям за день.'},
  errors:{label:'Ошибки',title:'Средний процент ошибок',digits:2,lineUnit:0.25,note:'Средний процент ошибок за заезд по дням. Разница указана в процентных пунктах. Прочерк означает, что нет заездов или данных.'}
};
const activityRanges={day:'Сегодня',week:'С начала недели',month:'С начала месяца'};
const activityMetric=(key,period)=>key==='errors'?period?.error_rate:period?.[key];
const metricNumber=(key,value)=>value.toFixed(activityMetrics[key].digits).replace('.',',');
function activityValue(key,value){
  if(value==null)return '—';
  if(key==='errors')return metricNumber(key,value)+'%';
  if(key==='avg_speed')return metricNumber(key,value)+' зн/мин';
  return key==='seconds'?trainingTime(value):String(value);
}
function activityDates({start,end}){
  return start===end?fmtDate(start):fmtDate(start)+' – '+fmtDate(end);
}
function activityChange(key,current,previous){
  if(current==null||previous==null)return null;
  // Compare the displayed averages so equal rounded values never show a change.
  const digits=activityMetrics[key].digits;
  const diff=digits==null?current-previous:Number(current.toFixed(digits))-Number(previous.toFixed(digits));
  const sign=diff>0?'+':diff<0?'−':'';
  const improvement=key==='errors'?-diff:diff;
  const color=improvement>0?'gain':improvement<0?'loss':'';
  const value=digits==null?activityValue(key,Math.abs(diff)).replace(/^00:/,''):
    metricNumber(key,Math.abs(diff))+(key==='errors'?' п.п.':'');
  return {color,text:sign+value};
}
function activityDelta(key,current,previous){
  const change=activityChange(key,current,previous);
  return change?`<span class="activity-delta ${change.color}">${change.text}</span>`:'';
}
function renderActivity(data){
  $('#activity').hidden=!data;
  if(!data)return;
  let incomplete=false;
  $('#activity-values').innerHTML=Object.entries(activityMetrics).map(([key,{label,digits}])=>{
    const buttons=Object.entries(activityRanges).map(([period,name])=>{
      const {current,previous}=data.periods[period];
      const now=activityMetric(key,current),before=activityMetric(key,previous);
      const value=activityValue(key,now),prior=activityValue(key,before);
      if([current,previous].some(p=>p.races!==0&&(p[key]==null||activityMetric(key,p)==null)))incomplete=true;
      const delta=activityDelta(key,now,before);
      const count=key==='errors'&&current.errors!=null?` (${current.errors} ош.)`:'';
      const info=`${label} · ${name} · ${activityDates(current)} — ${value}${count}\n${activityDates(previous)} — ${prior}`;
      const priorLabel=key==='avg_speed'&&before!=null?metricNumber(key,before):prior;
      const content=digits!=null
        ? `<span><strong>${value}</strong>${count}</span><span class="average-comparison">Было ${priorLabel} ${delta}</span>`
        : `<strong>${value}</strong>${delta}`;
      return `<button type="button" class="activity-value" data-period="${period}" data-metric="${key}" aria-haspopup="dialog"
        title="${esc(info)}&#10;Открыть график" aria-label="${esc(info)}. Открыть график">${content}</button>`;
    }).join('');
    return `<div class="activity-row"><span>${label}</span>${buttons}</div>`;
  }).join('');
  const stamp=data.synced_at?new Date(data.synced_at).toLocaleString('ru',{timeZone:'Europe/Moscow',hour:'2-digit',minute:'2-digit'}):'';
  $('#refresh-activity').title='Обновить сводку по всем словарям'+(stamp?' · Обновлено в '+stamp+' мск':'');
  $('#activity-note').hidden=!!stamp&&!incomplete;
  $('#activity-note').textContent=!stamp?'Показаны загруженные данные. Нажмите ↻ для обновления всего профиля.':'Данные о части заездов неполные. Недоступные показатели отмечены прочерком.';
}

function monthlyLinePlot(key,points){
  const values=points.map(pair=>pair.map(d=>activityMetric(key,d)));
  const samples=values.flat().filter(n=>n!=null);
  if(!samples.length)return {scale:'',lines:'<span class="activity-empty">Нет данных за выбранные периоды</span>'};
  // Four grid intervals, with room for the markers at both extremes.
  const unit=activityMetrics[key].lineUnit;
  const min=Math.min(...samples),max=Math.max(...samples);
  const center=Math.round((min+max)/(2*unit))*unit;
  const step=Math.ceil((Math.max(center-min,max-center)+unit)/(2*unit))*unit;
  const low=Math.max(0,center-2*step);
  const high=low+4*step;
  const tick=n=>key==='errors'?activityValue(key,n):String(n);
  const scale=Array.from({length:5},(_,i)=>`<span>${tick(high-i*step)}</span>`).join('');
  const x=i=>(i+0.5)*100/points.length+'%';
  const y=value=>(high-value)*100/(high-low)+'%';
  const series=[1,0].map(j=>{
    const marks=values.map((pair,i)=>{
      const value=pair[j];
      if(value==null)return '';
      const before=values[i-1]?.[j];
      const segment=before==null?'':`<line x1="${x(i-1)}" y1="${y(before)}" x2="${x(i)}" y2="${y(value)}"/>`;
      return segment+`<circle cx="${x(i)}" cy="${y(value)}" r="3"/>`;
    }).join('');
    return `<g class="series-${j}">${marks}</g>`;
  }).join('');
  return {scale,lines:`<svg class="activity-lines" aria-hidden="true">${series}</svg>`};
}

function showActivityChart(period,key){
  const {current,previous}=state.data.activity.periods[period];
  const value=n=>activityValue(key,n);
  const {title,note}=activityMetrics[key];
  $('#activity-title').textContent=title+' · '+activityRanges[period];
  const points=current.days.map((d,i)=>[d,previous.days[i]]);
  const metric=p=>activityMetric(key,p);
  const max=Math.max(...points.flat().map(d=>metric(d)??0))||1;
  const lineChart=period==='month'&&activityMetrics[key].lineUnit!=null;
  const {scale,lines}=lineChart?monthlyLinePlot(key,points):{
    scale:`<span>${value(max)}</span><span>${value(0)}</span>`,lines:''
  };
  const pointValue=p=>value(metric(p));
  const marker=lineChart?'<span class="line-key" aria-hidden="true"></span>':'●';
  const legend=[current,previous].map((p,i)=>`<span class="series-${i}">${marker} ${activityDates(p)} <b>${pointValue(p)}</b></span>`).join('');
  const details=points.map(pair=>{
    const dates=pair.map(d=>d?fmtDate(d.day)+' · '+pointValue(d):'Нет такой даты').join('   /   ');
    const change=activityMetrics[key].digits!=null&&activityChange(key,metric(pair[0]),metric(pair[1]));
    return change?dates+'   ·   '+change.text+(key==='avg_speed'?' зн/мин':''):dates;
  });
  const bars=points.map((pair,i)=>{
    const columns=lineChart?'':pair.map((d,j)=>{
      const amount=metric(d);
      if(amount==null)return '<span class="bar-missing">–</span>';
      const height=amount/max*100;
      return `<svg class="series-${j}" aria-hidden="true"><rect width="100%" y="${100-height}%" height="${height}%" rx="2"/></svg>`;
    }).join('');
    const label=points.length===1?'':fmtDate(pair[0].day).slice(0,2);
    const extra=points.length>7&&i%5!==0&&!(lineChart&&i===points.length-1&&i%5>=3);
    return `<button type="button" data-index="${i}" aria-label="${esc(details[i])}">${columns}<small class="${extra?'extra-day':''}">${label}</small></button>`;
  }).join('');
  $('#activity-chart').innerHTML=`<div class="activity-legend">${legend}</div>
    <div class="activity-plot${lineChart?' line-plot':''}">
      <div class="activity-scale">${scale}</div>
      <div class="activity-bars">${lines}${bars}</div>
    </div>
    <output id="activity-point"></output><div class="hint">${note} Время московское.</div>`;
  const highlight=i=>{
    $('#activity-point').textContent=details[i];
    document.querySelectorAll('.activity-bars button').forEach((el,j)=>el.classList.toggle('selected',i===j));
  };
  const select=e=>{
    const button=e.target.closest('[data-index]');
    if(button)highlight(Number(button.dataset.index));
  };
  const plot=$('.activity-bars');
  for(const event of ['pointerover','focusin','click'])plot.addEventListener(event,select);
  highlight(points.length-1);
  $('#activity-dialog').showModal();
}
$('#activity-values').onclick=e=>{
  const button=e.target.closest('button[data-metric]');
  if(button)showActivityChart(button.dataset.period,button.dataset.metric);
};
$('#activity-close').onclick=()=>$('#activity-dialog').close();

function renderHeader(){
  renderActivity(state.data.activity);
  if(state.goalData){renderGoalHeader();return;}
  const d=state.data,g=currentGroup();
  $('#group-title').textContent=g?g.name:'Все словари';
  document.title=(g?g.name:'Все словари')+' · KlavoPersonalStat';
  const source=g&&g.source_url?` · <a href="${esc(g.source_url)}" target="_blank" rel="noopener">Источник ↗</a>`:'';
  $('#group-subtitle').innerHTML=`${fmtDate(d.period_from)} — ${fmtDate(d.period_to)} <span>· Москва</span>${source}`;
  $('#edit-group').hidden=true;
  $('#goal-progress').hidden=true;$('#edit-current-goal').hidden=true;
  $('#refresh').title='Обновить результаты с Клавогонок';
  $('#export').href=profileUrl('/api/export'+query());
  $('#count-total').textContent=d.rows.length;
  $('#count-played').textContent=d.rows.filter(r=>r.record!==null).length;
  $('#count-active').textContent=d.rows.filter(r=>r.month_max!==null).length;
  $('#count-races').textContent=d.rows.reduce((sum,r)=>sum+r.month_races,0).toLocaleString('ru');
  const dates=d.rows.map(r=>r.fetched_at).filter(Boolean).sort();
  const missing=d.rows.filter(r=>!r.fetched_at).length;
  $('#freshness').textContent=dates.length?'Данные на '+new Date(dates[0]).toLocaleString('ru',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'})+(missing?` · Ещё не загружено: ${missing}`:''):'Нажмите «Обновить», чтобы загрузить статистику.';
}
function renderTable(){
  if(!state.data)return;
  if(state.goalData){renderGoalTable();return;}
  const search=$('#search').value.trim().toLocaleLowerCase('ru'),filter=$('#filter').value;
  const rows=state.data.rows.filter(r=>matchesVocabulary(r,search)&&(filter==='all'||filter==='played'&&r.record!==null||filter==='active'&&r.month_max!==null||filter==='unplayed'&&r.record===null));
  if(state.sort)rows.sort((a,b)=>{const x=state.sort==='name'?displayName(a):a[state.sort],y=state.sort==='name'?displayName(b):b[state.sort];if(x==null)return y==null?0:1;if(y==null)return -1;return state.direction*(typeof x==='number'?x-y:String(x).localeCompare(String(y),'ru'));});
  state.page=Math.min(state.page,Math.max(0,Math.ceil(rows.length/state.pageSize)-1));
  const from=state.page*state.pageSize;
  $('#rows').innerHTML=rows.slice(from,from+state.pageSize).map(r=>{
    const newRecord=r.record_date&&r.record_date>=state.data.period_from&&r.record_date<=state.data.period_to;
    const pending=!r.fetched_at;
    const number=r.record===null?'<span class="no-value">—</span>':r.record;
    const month=r.month_max===null?(pending?'<span class="pending">Не загружено</span>':'<span class="no-value">—</span>'):r.month_max;
    return `<tr><td><a href="${trainingUrl(r.id)}" title="${esc(r.name)}" target="_blank" rel="noopener">${esc(displayName(r))}</a><small>№${r.id}</small></td><td class="number">${number}</td><td>${fmtDate(r.record_date)}</td><td class="number month-number">${month}${newRecord?'<span class="record-badge">Рекорд</span>':''}</td><td>${fmtDate(r.month_date)}</td><td>${rowActions(r)}</td></tr>`;
  }).join('');
  $('#empty').hidden=!!rows.length;
  $('#shown-count').textContent=rows.length;
  $('#page-info').textContent=rows.length?`${from+1}–${Math.min(from+state.pageSize,rows.length)} из ${rows.length} словарей`:'0 словарей';
  $('#prev').disabled=state.page===0;$('#next').disabled=from+state.pageSize>=rows.length;
  document.querySelectorAll('th').forEach(th=>th.removeAttribute('aria-sort'));
  if(state.sort)document.querySelector(`[data-sort="${state.sort}"]`).parentElement.setAttribute('aria-sort',state.direction===1?'ascending':'descending');
}
let installing=false;
function setupUpdates(){
  const check=$('#update-check'),install=$('#update-install'),notes=$('#update-notes'),status=$('#update-status');
  let version;
  check.onclick=async()=>{
    check.disabled=true;install.hidden=true;notes.hidden=true;
    status.textContent='Проверяем последний выпуск на GitHub…';
    try{
      const release=await request('/api/update/check',{});
      if(!release.available){
        status.textContent=release.current===release.latest?'Установлена последняя версия.':
          'Установленная версия новее последнего выпуска на GitHub.';
        return;
      }
      version=release.latest;
      notes.href='https://github.com/uranic2/KlavoPersonalStat/releases/tag/v'+version;
      notes.hidden=false;install.hidden=false;
      install.textContent='Установить v'+version;
      status.textContent='Доступна версия '+version+'. Перед установкой сохраним копию базы и настроек. Приложение перезапустится.';
    }catch(exc){status.textContent=exc.message;}
    finally{check.disabled=false;}
  };
  install.onclick=async()=>{
    if(!version||installing)return;
    installing=check.disabled=install.disabled=true;
    status.textContent='Проверяем архив и создаём резервную копию. Дождитесь перезапуска…';
    try{
      const result=await request('/api/update/install',{version});
      status.textContent='Версия '+result.version+' установлена. Перезапускаем приложение…';
      for(let i=0;i<30;i++){
        await new Promise(resolve=>setTimeout(resolve,500));
        try{
          const res=await fetch('/api/bootstrap',{signal:AbortSignal.timeout(1200)});
          if(res.ok&&(await res.json()).token!==state.token){location.reload();return;}
        }catch{}
      }
      status.textContent='Сервер пока не отвечает. Запустите APP/start.cmd и обновите страницу.';
    }catch(exc){status.textContent=exc.message;}
    finally{installing=check.disabled=install.disabled=false;}
  };
}
async function poll(){
  if(state.polling||installing)return;state.polling=true;
  try{
    const job=await request('/api/status');
    const wasRunning=state.jobRunning;state.jobRunning=job.running;
    $('#refresh').disabled=job.running||state.viewLoading;$('#refresh-activity').disabled=job.running||state.viewLoading;
    $('#add-group').disabled=job.running;$('#edit-group').disabled=job.running;
    $('#refresh').classList.toggle('refreshing',job.running);
    updateRefreshButtons(job.running||refreshPending);
    if(!job.running&&wasRunning&&detailsContext?.type==='chart'){const ctx=detailsContext;loadChart(ctx).catch(e=>{if(currentDetails(ctx))detailMessage(e.message);});}
    $('#sync-box').hidden=!job.running&&(!job.message||Boolean(job.error));
    $('#sync-message').textContent=job.message;
    $('#sync-count').textContent=job.total?`${job.done} / ${job.total}`:'';
    $('#sync-count').hidden=!job.running;
    const p=$('#sync-progress');p.hidden=!job.running;p.max=job.total||1;if(job.total)p.value=job.done;else p.removeAttribute('value');
    if(!job.running&&state.jobVersion!==null&&job.version!==state.jobVersion){
      await loadData();
      if(job.error)error(job.message+'\n'+job.error);else{error('');toast(job.message,10000);}
    }else if(!job.running&&state.jobVersion===null&&job.error)error(job.message+'\n'+job.error);
    state.jobVersion=job.version;
  }catch(exc){error('Нет связи с локальным приложением. Запустите start.cmd и перезагрузите страницу.');}
  finally{state.polling=false;}
}
async function navigateGoal(id){state.goal=String(id);state.page=0;state.sort=null;$('#search').value='';showSection('dashboard');try{await loadData();}catch(exc){error('Не удалось открыть цель: '+exc.message);}}
$('#groups').addEventListener('click',async event=>{
  const goal=event.target.closest('[data-goal]');
  if(goal){await navigateGoal(goal.dataset.goal);return;}
  const button=event.target.closest('[data-group]');if(!button)return;
  state.goal=null;localStorage.removeItem('klavo-goal');showSection('dashboard');
  state.group=button.dataset.group;state.page=0;state.sort=null;$('#search').value='';localStorage.setItem('klavo-group',state.group);
  try{await loadData();}catch(exc){error(exc.message);}
});
$('#search').addEventListener('input',()=>{state.page=0;renderTable();});
$('#filter').addEventListener('change',()=>{state.page=0;renderTable();});
$('#prev').onclick=()=>{state.page--;renderTable();};$('#next').onclick=()=>{state.page++;renderTable();};
$('#table-head').onclick=event=>{const button=event.target.closest('[data-sort]');if(!button)return;if(state.sort===button.dataset.sort)state.direction*=-1;else{state.sort=button.dataset.sort;state.direction=state.sort==='name'?1:-1;}state.page=0;renderTable();};
async function refreshDashboard(body){
  $('#refresh').disabled=$('#refresh-activity').disabled=true;error('');
  try{await request('/api/sync',body);await poll();}
  catch(exc){error(exc.message);$('#refresh').disabled=$('#refresh-activity').disabled=false;}
}
$('#refresh').onclick=()=>refreshDashboard(state.goal?{goal_id:Number(state.goal)}:{group_id:state.group==='all'?null:Number(state.group)});
$('#refresh-activity').onclick=()=>refreshDashboard({activity:true});
function openGroup(edit){
  state.editing=edit?currentGroup():null;state.deleteConfirm=false;
  $('#group-form').reset();$('#form-error').hidden=true;$('#delete-hint').hidden=true;$('#import-details').open=false;
  $('#dialog-title').textContent=edit?'Изменить группу':'Новая группа';
  $('#save-group').textContent=edit?'Сохранить':'Создать группу';$('#delete-group').hidden=!edit;
  if(edit){$('#group-name').value=state.editing.name;$('#group-source').value=state.editing.source_url;$('#group-vocs').value=state.data.rows.map(r=>String(r.id)).join('\n');}
  $('#group-dialog').showModal();$('#group-name').focus();
}
$('#add-group').onclick=()=>openGroup(false);$('#edit-group').onclick=()=>openGroup(true);
$('#close-dialog').onclick=$('#cancel-dialog').onclick=()=>$('#group-dialog').close();
$('#group-source').addEventListener('input',()=>{if(!state.editing)$('#import-source').checked=!!$('#group-source').value.trim();});
$('#group-form').addEventListener('submit',async event=>{
  event.preventDefault();$('#save-group').disabled=true;$('#delete-group').disabled=true;$('#form-error').hidden=true;
  const original=$('#save-group').textContent;$('#save-group').textContent='Сохраняем…';
  try{
    const result=await request('/api/groups/save',{id:state.editing?.id,name:$('#group-name').value,dictionaries:$('#group-vocs').value,source_url:$('#group-source').value,import_source:$('#import-source').checked});
    state.group=String(result.id);state.page=0;state.sort=null;localStorage.setItem('klavo-group',state.group);
    await loadData();$('#group-dialog').close();toast('Группа сохранена. Нажмите «Обновить», чтобы загрузить её статистику.');
  }catch(exc){$('#form-error').textContent=exc.message;$('#form-error').hidden=false;}
  finally{$('#save-group').disabled=false;$('#delete-group').disabled=false;$('#save-group').textContent=original;}
});
$('#delete-group').onclick=async()=>{
  if(!state.deleteConfirm){state.deleteConfirm=true;$('#delete-hint').hidden=false;return;}
  $('#delete-group').disabled=true;
  try{await request('/api/groups/delete',{id:state.editing.id});state.group='1';state.page=0;localStorage.setItem('klavo-group',state.group);await loadData();$('#group-dialog').close();toast('Группа удалена. Статистика словарей сохранена.');}
  catch(exc){$('#form-error').textContent=exc.message;$('#form-error').hidden=false;}
  finally{$('#delete-group').disabled=false;}
};
let pollTimer=null;
function startPolling(){if(pollTimer===null)pollTimer=setInterval(poll,1500);}
function showProfileSetup(){
  $('#profile-setup').hidden=false;$('#dashboard-view').hidden=true;$('#settings-view').hidden=true;
  $('#nav-dashboard').disabled=true;$('#nav-settings').disabled=true;
}
function setupProfiles(){
  $('#profile-link').onclick=e=>{
    if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    e.preventDefault();
    window.open(e.currentTarget.href,'_blank','popup,noopener');
  };
  for(const prefix of ['setup','settings']){
    const form=$('#'+prefix+'-profile-form');
    form.onsubmit=async e=>{
      e.preventDefault();const button=form.querySelector('button');button.disabled=true;error('');
      try{
        const result=await request('/api/profile/select',{value:$('#'+prefix+'-profile-id').value});
        state.profileId=result.profile.id;state.goal=null;state.goalData=null;state.group='all';state.committed=null;state.page=0;state.sort=null;state.jobVersion=null;
        localStorage.removeItem('klavo-goal');localStorage.setItem('klavo-group','all');$('#search').value='';
        await loadData();$('#profile-setup').hidden=true;$('#nav-dashboard').disabled=false;$('#nav-settings').disabled=false;showSection('dashboard');startPolling();toast('Профиль выбран. Нажмите «Обновить», чтобы загрузить свои результаты.');
      }catch(exc){error(exc.message);}
      finally{button.disabled=false;}
    };
  }
}
async function init(){
  try{
    if(typeof setupGoals!=='function'||typeof setupDetails!=='function')throw new Error('Не удалось загрузить файлы интерфейса.');
    setupTheme();setupGoals();setupDetails();setupProfiles();setupUpdates();
    const bootstrap=await request('/api/bootstrap');
    state.token=bootstrap.token;
    if(!bootstrap.profile){showProfileSetup();return;}
    state.profileId=bootstrap.profile.id;
    await loadData();await poll();startPolling();
    setInterval(()=>{
      const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Moscow'}).format(new Date());
      if(day!==window.klavoDay){const was=window.klavoDay;window.klavoDay=day;if(was)loadData().catch(e=>error(e.message));}
    },30000);
  }catch(exc){
    $('#group-subtitle').textContent='Не удалось открыть статистику. Перезагрузите страницу.';
    $('#refresh').disabled=true;
    error(exc.message);
  }
}
init();
