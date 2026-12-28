'use strict';
const $=id=>document.getElementById(id);
const runs=JSON.parse($('data').textContent);
const paths={
  full:'M8 4H4v4m12-4h4v4M4 16v4h4m8 0h4v-4',prev:'M6 5v14M18 5L9 12l9 7z',
  next:'M18 5v14M6 5l9 7-9 7z',reset:'M3 5v6h6M3.5 10a9 9 0 1 1 2 8',
  play:'M6 4l13 8-13 8z',pause:'M6 5h4v14H6zM14 5h4v14h-4z',
  skip:'M4 6l7 6-7 6zM13 6l7 6-7 6z',arrow:'M5 12h14m-6-6 6 6-6 6',
  close:'M6 6l12 12M18 6L6 18',check:'M5 12l4 4 10-10',minus:'M5 12h14',
  spark:'M10 3q0 9 8 10-8 1-8 9-1-8-9-9 8-1 9-10zM19 2v6m-3-3h6',
  up:'M4 18 18 4M6 4h12v12',down:'M4 5l14 14M6 19h12V7',plus:'M12 4v16M4 12h16'
};
function icon(name){
  const fill=['play','pause','prev','next'].includes(name)?'currentColor':'none';
  return '<svg viewBox="0 0 24 24" aria-hidden="true" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="'+fill+'"><path d="'+paths[name]+'"/></svg>';
}
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const money=n=>n.toLocaleString('en-US',{style:'currency',currency:'USD'});
const pct=n=>(n>0?'+':'')+n.toFixed(2)+'%';
const format=(s,long=false)=>new Date(s+'T12:00:00Z').toLocaleDateString('en-US',
  {timeZone:'UTC',month:'short',day:'numeric',...(long?{weekday:'short',year:'numeric'}:{})});
const tone=n=>n>0?'pos':n<0?'neg':'';
const pending=r=>['BUY','ADD','SELL'].includes(r.decision);
const filled=r=>r.units>0 && r.fill_at_open;
let run,rows,cfg,i=0,timer=null,mode='close',fills=[],review,weekStart;
function set(id,value,color=''){
  $(id).textContent=value;
  $(id).className=color;
}
function choose(n){
  stop();
  run=runs[n]; rows=run.rows;cfg=run.cfg;
  $('seek').max=rows.length-1;
  set('start',format(rows[0].date,true));set('end',format(rows.at(-1).date,true));
  const preview=rows.findIndex(pending);
  go(preview>=0?preview:run.reviews.length?rows.findIndex(r=>r.date===run.reviews[0].through):0);
}
function go(day){
  i=Math.min(Math.max(0,day),rows.length-1);
  const r=rows[i], history=rows.slice(0,i+1);
  fills=history.filter(filled);
  review=run.reviews.filter(w=>w.through<=r.date).at(-1);
  const dayOfWeek=(new Date(r.date+'T12:00:00Z').getUTCDay()+6)%7;
  const monday=new Date(Date.parse(r.date)-dayOfWeek*86400000).toISOString().slice(0,10);
  weekStart=history.findIndex(v=>v.date>=monday);
  set('date',format(r.date,true));set('session','Session '+(i+1)+' of '+rows.length+(run.synthetic?'  ·  Synthetic data':'  ·  Market close'));
  set('equity',money(r.equity));set('cash',money(r.cash));set('shares',r.shares);
  const ret=100*(r.equity/cfg.initial_cash-1);
  set('ret',pct(ret),tone(ret));set('dd',pct(r.drawdown_pct),tone(r.drawdown_pct));
  $('seek').value=i;
  $('seek').style.setProperty('--progress',100*i/(rows.length-1)+'%');
  $('prev').disabled=!i;$('next').disabled=i===rows.length-1;
  $('jump').disabled=!rows.slice(i+1).some(pending);
  set('time',format(r.date)+' · '+r.date.slice(0,4));
  const [symbol,color]=({BUY:['up','#64ebc4'],SELL:['down','#ff879d'],ADD:['plus','#82dbff'],
    HOLD:['pause','#ffdb88'],STAY_OUT:['minus','#c0c8ff']})[r.decision];
  $('signal').style.setProperty('--accent',color);
  $('symbol').innerHTML=icon(symbol);
  set('action',r.decision.replace('_',' '));
  set('liveAction','At close · '+r.decision.replace('_',' '));
  set('status',pending(r)?'Queued for next open':r.shares?'Position open':'In cash');
  const z=r.dip_z??cfg.dip_z, floor=r.news_floor??cfg.news_floor;
  const reasons={
    'Quality and market checks passed on a relative decline':'AMZN’s return gap vs. SPY was '+Math.abs(r.relative_return_z).toFixed(2)+' standard deviations below its mean. Other checks passed.',
    'Satisfaction below example floor':'Customer satisfaction is below '+cfg.min_acsi+'. The company screen failed.',
    'Execution below example floor':'Revenue delivery fell below the '+cfg.min_execution+'% minimum.',
    'No unusual relative decline':'Relative return Z is '+r.relative_return_z?.toFixed(2)+'. A purchase needs a reading of '+z.toFixed(2)+' or lower.',
    'One addition already used':'This holding already used its one permitted addition. Keep the current position.',
    'Persistent weakness in SPY':'SPY has closed below its 200-day average for '+r.weak_days+' consecutive sessions.',
    'Holding loss limit reached':'The holding breached the '+cfg.per_trade_stop_pct+'% loss limit. Sell all shares at the next open.',
    'Adverse news pauses entries':'The Fed score fell below '+floor.toFixed(2)+'. Pause new purchases for this session.'
  };
  set('reason',reasons[r.reason]||r.reason);
  const q=r.quarters_used||0;
  const factors=[
    ['Customer satisfaction','ACSI ≥ '+cfg.min_acsi,r.acsi==null?'Missing':r.acsi+' / 100',r.acsi!=null&&r.acsi>=cfg.min_acsi],
    ['Financial execution','≥ '+cfg.min_execution+'% · '+q+' quarters',r.execution_pct==null?'Missing':+r.execution_pct.toFixed(1)+'%',q>=cfg.min_quarters&&r.execution_pct>=cfg.min_execution],
    ['News impact','Fed score ≥ '+floor.toFixed(2),r.news_impact?.toFixed(2)??(r.news_event?'Unscored':'No event'),r.news_impact==null&&!r.news_event?null:r.news_impact!=null&&r.news_impact>=floor],
    ['Relative return','Z ≤ '+z.toFixed(2)+' · 60 sessions',r.relative_return_z?.toFixed(2)??'Missing',r.relative_return_z!=null&&r.relative_return_z<=z],
    ['Market trend','SPY ≥ 200-day average',pct(r.market_trend_pct),r.market_trend_pct>=0]
  ];
  $('factors').innerHTML=factors.map(([name,rule,value,pass])=>{
    const state=pass===null?'none':pass?'pass':'fail';
    return '<div class="factor"><span class="mark '+state+'" aria-label="'+state+'">'+icon(pass===null?'minus':pass?'check':'close')+'</span><div><b>'+name+'</b><small>'+rule+'</small></div><strong>'+value+'</strong></div>';
  }).join('');
  set('count',fills.length);
  const tape=$('tape');tape.replaceChildren();
  if(pending(r)) tape.append(record(r,true));
  else if(r.fill_at_open==='SKIP_SIZE') tape.append(record(r,false));
  for(const fill of fills.slice().reverse()){
    if(tape.children.length>=2)break;
    tape.append(record(fill,false));
  }
  if(!tape.children.length)tape.innerHTML='<p class="empty">No fills yet. The portfolio is in cash.</p>';
  renderWeek();draw();
  if(i===rows.length-1)stop();
}
function record(r,queued,clickable=false){
  const el=document.createElement(clickable?'button':'div');
  const a=queued?r.decision:r.fill_at_open;
  const skip=a==='SKIP_SIZE';
  el.className='record';
  const label=queued?'Queued for next open':skip?'No room for a whole share':r.units+' shares at '+money(r.open);
  const detail=queued?'Close signal':skip?'Order skipped':'Filled at open';
  const value=queued?'Pending':skip?'No fee':money(r.units*r.open);
  const cost=queued||skip?format(r.date,true):money(r.fee)+' fee';
  el.innerHTML='<span class="tag '+(skip?'pending':a.toLowerCase())+'">'+(skip?'SKIP':a)+'</span><div><b>'+label+'</b><small>'+detail+(queued?'':' · '+format(r.date,true))+'</small></div><div><b>'+value+'</b><small>'+cost+'</small></div>';
  if(clickable)el.onclick=()=>{$('details').close();go(rows.indexOf(r))};
  return el;
}
function renderWeek(){
  const r=rows[i], stock=100*(r.close/rows[weekStart].open-1);
  const account=100*(r.equity/(rows[weekStart-1]?.equity??cfg.initial_cash)-1);
  $('week').innerHTML='<div class="weekstats"><span>AMZN <b class="'+tone(stock)+'">'+pct(stock)+'</b></span><span>Portfolio <b class="'+tone(account)+'">'+pct(account)+'</b></span><span>Week to date</span></div>';
  const p=document.createElement('p');p.className='clip';
  const week=rows.slice(weekStart,i+1),orders=week.filter(filled);
  const fees=orders.reduce((total,d)=>total+d.fee,0);
  const exposure=100*r.shares*r.close/r.equity;
  const changes=week.filter(d=>d.relative_return_z!=null&&d.relative_return_z<=cfg.dip_z).length;
  const latestSale=orders.filter(d=>d.fill_at_open==='SELL').at(-1);
  const activity=orders.length?orders.length+' opening fill'+(orders.length===1?'':'s')+' · '+money(fees)+' in fees. ':
    changes+' qualifying dip'+(changes===1?'':'s')+' this week. ';
  const risk=latestSale?'Closed holding P&L '+money(latestSale.realized_pnl)+'.':
    r.shares?exposure.toFixed(1)+'% invested. Open P&L '+money(r.shares*r.close-r.cost_basis)+'.':
    pending(r)?'Cash is reserved for the next open.':'Portfolio remains in cash.';
  p.textContent=review?'AI · '+format(review.through)+' — '+review.response.observation:
    run.reviews.length?'The first AI review will appear after the week closes.':
    'Fixed rules · '+(r.news_summary||activity+risk);
  $('week').append(p);
}
function draw(){
  const graph=$('graph'),w=graph.clientWidth,h=graph.clientHeight;
  if(!w||!h)return;
  const r=rows[i],previous=rows[i-1]?.[mode]??(mode==='close'?r.open:cfg.initial_cash);
  const change=100*(r[mode]/previous-1);
  set('quote',money(r[mode]));set('move',pct(change)+(i?' today':' from open'),tone(change));
  set('open','AMZN open '+money(r.open)+'  ·  Close '+money(r.close));
  const span=+$('range').value||rows.length,first=Math.max(0,i-span+1),slice=rows.slice(first,i+1);
  let values=slice.map(s=>s[mode]);
  if(mode==='close')values=values.concat(slice.filter(filled).map(s=>s.open));
  const floor=Math.min(...values),ceiling=Math.max(...values);
  const padding=Math.max((ceiling-floor)*.12,ceiling*.002);
  const low=floor-padding, high=ceiling+padding;
  const left=12, right=w-(mode==='close'?63:80), base=h-27;
  const x=k=>left+(right-left)*k/Math.max(1,slice.length-1);
  const y=v=>base-(base-10)*(v-low)/(high-low);
  const label=(a,b,t,anchor)=>'<text x="'+a+'" y="'+b+'" text-anchor="'+anchor+'" fill="#7a8399" font-size="11">'+t+'</text>';
  let svg='<defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#6557ed" stop-opacity=".22"/><stop offset="1" stop-color="#6557ed" stop-opacity=".01"/></linearGradient></defs>';
  for(let k=0;k<5;k++){
    const v=low+(high-low)*k/4;
    svg+='<path d="M'+left+' '+y(v)+' H'+right+'" stroke="#e2e6ef" stroke-dasharray="4 4"/>';
    svg+=label(w-3,y(v)+4,'$'+v.toFixed(mode==='close'?2:0),'end');
  }
  const ticks=Math.min(slice.length,Math.max(2,Math.floor(w/95)));
  for(let k=0;k<ticks;k++){
    const j=Math.round((slice.length-1)*k/Math.max(1,ticks-1));
    svg+=label(x(j),h-5,slice.length>250?slice[j].date.slice(0,7):format(slice[j].date),k===0?'start':k===ticks-1?'end':'middle');
  }
  const trace=slice.map((s,j)=>(j?'L':'M')+x(j).toFixed(2)+' '+y(s[mode]).toFixed(2)).join('');
  const last=x(slice.length-1),top=y(r[mode]);
  svg+='<path d="'+trace+'V'+base+'H'+left+'Z" fill="url(#area)"/><path d="'+trace+'" fill="none" stroke="#5646e8" stroke-width="2.6" stroke-linejoin="round"/>';
  svg+='<circle cx="'+last+'" cy="'+top+'" r="9" fill="#5a4de526"/><circle cx="'+last+'" cy="'+top+'" r="5" fill="#5747ea" stroke="white" stroke-width="2"/>';
  const markers=[];
  slice.forEach((s,k)=>{
    if(!filled(s))return;
    const a=s.fill_at_open,c=({BUY:'#048465',ADD:'#6556df',SELL:'#cd3c54'})[a];
    const anchor=y(mode==='close'?s.open:s.equity);
    let yy=anchor;
    for(const shift of [0,-23,23,-46,46,-69,69]){
      const test=anchor+shift;
      if(test>=10 && test<=base && !markers.some(([px,py])=>Math.hypot(x(k)-px,test-py)<21)){
        yy=test;break;
      }
    }
    markers.push([x(k),yy]);
    if(yy!==anchor)svg+='<path d="M'+x(k)+' '+anchor+'V'+yy+'" stroke="'+c+'"/>';
    svg+='<g transform="translate('+x(k)+' '+yy+')"><title>'+a+' · '+format(s.date,true)+' · '+money(s.open)+'</title><circle r="10" stroke="white" stroke-width="2" fill="'+c+'"/><text y="3.5" text-anchor="middle" font-size="10" font-weight="bold" fill="white">'+a[0]+'</text></g>';
  });
  graph.innerHTML=svg;
  const index=e=>Math.max(0,Math.min(slice.length-1,Math.round((e.clientX-graph.getBoundingClientRect().left-left)/(right-left)*(slice.length-1))));
  const tip=$('tip');tip.hidden=true;
  graph.onpointermove=e=>{
    const k=index(e);tip.hidden=false;
    tip.textContent=format(slice[k].date,true)+' · '+money(slice[k][mode]);
    tip.style.left=Math.min(w-tip.offsetWidth,Math.max(0,x(k)-tip.offsetWidth/2))+'px';
  };
  graph.onpointerleave=()=>tip.hidden=true;
  graph.onclick=e=>{stop();go(first+index(e))};
}
function stop(){
  clearInterval(timer);timer=null;
  $('play').innerHTML=icon('play');$('play').setAttribute('aria-label','Play');
}
function play(){
  if(timer){stop();return}
  if(i===rows.length-1)go(0);
  timer=setInterval(()=>go(i+1),1000/+$('speed').value);
  $('play').innerHTML=icon('pause');$('play').setAttribute('aria-label','Pause');
}
function modal(title){
  stop();set('modalTitle',title);$('body').replaceChildren();$('details').showModal();
}
function note(title,text){
  const b=document.createElement('b'),p=document.createElement('p');
  b.textContent=title;p.textContent=text;$('body').append(b,p);
}
$('history').onclick=()=>{
  modal('Opening fills · '+fills.length);
  if(!fills.length)note('No fills yet','Buy, add and sell instructions first execute at the following open.');
  for(const fill of fills.slice().reverse())$('body').append(record(fill,false,true));
};
$('rules').onclick=()=>{
  const r=rows[i];modal('Decision rules');
  note('Company evidence','ACSI must reach '+cfg.min_acsi+' and execution must reach '+cfg.min_execution+'% over at least '+cfg.min_quarters+' quarters. Execution counts revenue meeting a rising guidance midpoint. Latest releases: '+(r.acsi_released||'missing')+' and '+(r.execution_released||'missing')+'.');
  note('Relative decline','Compare today’s AMZN return minus SPY with the previous 60 differences. Enter only when Z ≤ '+(r.dip_z??cfg.dip_z).toFixed(2)+' and SPY is at or above its 200-session average.');
  note('Fed news','Scores below '+(r.news_floor??cfg.news_floor).toFixed(2)+' pause buying. The score blends the saved text rating with completed historical reactions where available. '+(r.news_summary||'No scheduled release today.'));
  note('Next open','The first order uses up to 20% of equity. One addition of up to 10% is allowed. Cash, the 30% exposure cap and the 2% risk budget at an 8% stop constrain purchases. Each fill costs 0.10%.');
  note('Risk and exits','Sell on confirmed company weakness, five weak market sessions, an 8% holding loss, a 4% monthly loss or a 12% portfolio drawdown. Overnight fills can exceed these limits. New purchases pause while monthly gains are at least 2%.');
  note('Current month',pct(r.month_return_pct)+' · '+r.weak_days+' consecutive sessions below market trend.');
};
$('more').onclick=()=>{
  modal('Weekly review');
  if(review){
    note(review.week+' · '+review.model,review.response.observation);
    note('Evidence from '+review.response.evidence_date,review.response.reason);
    note('Effective at the '+review.effective_close+' close','Dip Z '+review.before.dip_z+' → '+review.after.dip_z+'  ·  News floor '+review.before.news_floor+' → '+review.after.news_floor);
  }else note('Review status',run.reviews.length?'Waiting for the first completed review.':'This replay uses fixed thresholds. Weekly changes appear in the Weekly AI dataset after a successful API run.');
  for(const r of rows.slice(weekStart,i+1))note(format(r.date)+' · '+r.decision.replace('_',' '),r.reason+' · '+money(r.equity));
};
$('close').onclick=()=>$('details').close();
$('seek').oninput=()=>{stop();go(+$('seek').value)};
$('play').onclick=play;
$('speed').onchange=()=>{$('speed').blur();if(timer){stop();play()}};
$('range').onchange=()=>{$('range').blur();draw()};
$('prev').onclick=()=>{stop();go(i-1)};
$('next').onclick=()=>{stop();go(i+1)};
$('restart').onclick=()=>{stop();go(0)};
$('jump').onclick=()=>{stop();const n=rows.findIndex((r,j)=>j>i&&pending(r));if(n>=0)go(n)};
$('full').onclick=()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen();
for(const id of ['stock','portfolio'])$(id).onclick=()=>{
  mode=id==='stock'?'close':'equity';$('stock').classList.toggle('on',mode==='close');$('portfolio').classList.toggle('on',mode==='equity');draw();
};
function toggleDesign(show){
  $('design').hidden=!show;
  document.body.classList.toggle('presenting',show);
  $('showDesign').setAttribute('aria-pressed',String(show));
}
function chapter(button){
  for(const tab of $('chapters').children){
    tab.setAttribute('aria-pressed',String(tab===button));
    $(tab.getAttribute('aria-controls')).classList.toggle('active',tab===button);
  }
  $('design').querySelector('.paper').scrollTop=0;
}
$('showDesign').onclick=()=>toggleDesign($('design').hidden);
$('hideDesign').onclick=()=>toggleDesign(false);
$('printDesign').onclick=()=>window.print();
for(const tab of $('chapters').children)tab.onclick=()=>chapter(tab);
window.addEventListener('keydown',e=>{
  if($('details').open||e.altKey||e.ctrlKey||e.metaKey||e.target.tagName==='SELECT')return;
  if(e.key.toLowerCase()==='d')return toggleDesign($('design').hidden);
  if(e.key==='Escape')return toggleDesign(false);
  if(/^[123]$/.test(e.key)){
    toggleDesign(true);
    return chapter($('chapters').children[Number(e.key)-1]);
  }
  const id=({' ':'play',ArrowLeft:'prev',ArrowRight:'next',Home:'restart',t:'jump',f:'full'})[e.key];
  if(id){e.preventDefault();$(id).click()}
});
runs.forEach((data,n)=>$('run').add(new Option(data.label,n)));
$('run').onchange=()=>{$('run').blur();choose(+$('run').value)};
choose(0);new ResizeObserver(draw).observe($('plot'));
