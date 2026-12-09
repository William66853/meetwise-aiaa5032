'use strict';
const byId = id => document.getElementById(id);
function node(tag,text,cls) {
  const e = document.createElement(tag);
  e.textContent = text;
  if(cls) e.className = cls;
  return e;
}
async function api(path,obj) {
  const options = obj === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)};
  const resp = await fetch(path,options);
  if(!resp.ok) {
    const detail = await resp.json().catch(()=>({}));
    throw new Error(detail.error || '无法联系本机服务');
  }
  return resp.json();
}
function choose() {
  for(const b of document.querySelectorAll('[data-mode]')) {
    b.onclick=async()=>{
      const buttons=Array.from(document.querySelectorAll('[data-mode]'));
      buttons.forEach(x=>x.disabled=true);
      byId('status').textContent='正在打开工作台…';
      try {
        const data=await api('/api/workspace',{mode:b.dataset.mode});
        location.assign(data.url);
      } catch(e) {
        byId('status').textContent=e.message;
      } finally { buttons.forEach(x=>x.disabled=false); }
    };
  }
}
function duration(v){return v==null?'—':v.toFixed(2)+' s';}
function draw(points){
  const canvas=byId('chart'),ctx=canvas.getContext('2d');
  const w=canvas.width,h=canvas.height,pad=32,maxQ=Math.max(10,...points.map(p=>p.queue));
  ctx.clearRect(0,0,w,h);
  ctx.font='14px sans-serif';ctx.fillStyle='#62766b';
  for(let i=0;i<=2;i++){
    const y=10+(h-24)*i/2;
    ctx.fillText(String(100-i*50),0,y+5);
    ctx.fillText(String(Math.round(maxQ*(1-i/2))),w-23,y+5);
    ctx.strokeStyle='#dce4db';ctx.beginPath();ctx.moveTo(pad,y);ctx.lineTo(w-pad,y);ctx.stroke();
  }
  for(const [key,color,max] of [['gpu','#20755b',100],['queue','#bd8234',maxQ]]){
    ctx.strokeStyle=color;ctx.lineWidth=3;ctx.beginPath();
    points.forEach((p,i)=>{const x=pad+(w-2*pad)*i/Math.max(30,points.length-1),y=h-14-(h-24)*p[key]/max;i?ctx.lineTo(x,y):ctx.moveTo(x,y);});
    ctx.stroke();
  }
}
let phase='idle',pending=false;
function render(m){
  phase=m.phase;
  const labels={idle:'等待开始',paused:'演示已暂停',done:'请求已全部完成',running:m.t<=6?'常规流量':m.t<=17?'突发流量':m.t<=27?'流量回落':'处理剩余队列'};
  const a=m.agent;
  if(byId('activity')){
    const last=m.events[0];
    byId('activity').textContent=last?labels[phase]+' · #'+last.id+' '+last.task+' · '+last.state:'打开监控演示并点击「开始监控」，这里会同步显示请求。';
    return;
  }
  byId('cpu').textContent=m.cpu==null?'采样中':m.cpu+'%';
  byId('gpu').textContent=phase==='idle'?'—':m.gpu+'%';
  byId('count').textContent=a.waiting+a.running;
  byId('split').textContent='等待 '+a.waiting+'　执行 '+a.running;
  byId('avg').textContent=duration(a.avg);
  byId('clock').textContent='第 '+m.t+' 秒';
  byId('phase').textContent=labels[phase];
  byId('start').textContent={idle:'▶　开始监控',paused:'▶　继续',running:'Ⅱ　暂停',done:'重新开始'}[phase];
  byId('restart').disabled=phase==='idle';
  byId('offered').textContent='累计 '+m.offered+' 个请求';
  const rows=[['Agent C',a],['固定高并发 FIFO',m.fixed]].map(([label,v])=>{
    const r=document.createElement('tr');
    [label,v.completed,duration(v.avg),duration(v.short_avg),duration(v.short_p95)+" / "+duration(v.long_p95)].forEach(x=>r.append(node('td',x)));
    return r;
  });
  byId('compare').replaceChildren(...rows);
  const decisionList=m.actions.map(x=>{
    const d=node('div','','entry');
    d.append(node('small','第 '+x.time+' 秒 · '+x.reason),node('b','#'+x.id+' '+x.task+' · '+x.size+' 字节 · 已等 '+x.wait+' 秒'));
    return d;
  });
  byId('decisions').replaceChildren(...(decisionList.length?decisionList:[node('p','出现排队时优先接入短输入。队首等满 8 秒后优先接入，正在执行的请求会继续运行。')]));
  byId('feed').replaceChildren(...m.events.slice(0,12).map(e=>{
    const r=node('div','','line');
    [e.time+' s','#'+e.id,e.task,e.state].forEach(x=>r.append(node('span',x)));
    return r;
  }));
  draw(m.chart);
}
async function refresh(){
  if(pending)return;
  pending=true;
  try{render(await api('/api/load'));if(byId('status'))byId('status').textContent='';}
  catch(e){(byId('status')||byId('activity')).textContent=e.message;}
  finally{pending=false;}
}
async function control(action){
  try{await api('/api/load',{action});await refresh();}catch(e){byId('status').textContent=e.message;}
}
if(document.querySelector('[data-mode]'))choose();
else{
  if(byId('start')){
    api('/api/spec-replay').then(record=>{
      byId('replay-count').textContent=record.identical+' / '+record.requests+' 条输出一致';
      for(const [policy,r] of Object.entries(record.summary)){
        const row=node('tr'),name=({off:'关闭',fixed2:'固定 K=2',fixed4:'固定 K=4',dynamic:'动态 K=1–4'})[policy];
        [name,r.rounds,r.scored_positions,r.accepted+' / '+r.drafted].forEach(v=>row.append(node('td',v)));
        byId('spec-results').append(row);
      }
    }).catch(e=>{byId('replay-count').textContent=e.message;});
    byId('start').onclick=()=>control(phase==='running'?'pause':'start');
    byId('restart').onclick=()=>control('restart');
  }
  refresh();setInterval(refresh,1000);
}
