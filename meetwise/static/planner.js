'use strict';
const $=id=>document.getElementById(id);
function el(tag,text,cls){const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;}
async function api(path,body){const r=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||'请求失败');return data;}
function dataURL(blob){return new Promise((resolve,reject)=>{const r=new FileReader();r.onerror=reject;r.onload=()=>resolve(r.result);r.readAsDataURL(blob);});}
const two=n=>String(n).padStart(2,'0');
const iso=d=>d.toISOString().slice(0,10);
let week=new Date('2026-12-07T12:00:00Z'),home,preview=[],current,choice=0,prefix='',recorder;
function grid(){const c=$('calendar');c.replaceChildren(el('div','','dayhead'));let days=[];for(let i=0;i<7;i++){const d=new Date(+week+i*86400000);days.push(iso(d));const h=el('div','周'+'一二三四五六日'[i],'dayhead');h.append(el('b',two(d.getUTCMonth()+1)+'/'+two(d.getUTCDate())));c.append(h);}
$('week').textContent=days[0].slice(5).replace('-',' / ')+' — '+days[6].slice(5).replace('-',' / ');const axis=el('div',null,'axis');for(let h=8;h<22;h+=2){const a=el('span',two(h)+':00');a.style.top=(h-8)/14*100+'%';axis.append(a);}c.append(axis);
const rows=home.events.filter(x=>x.participants.includes('jiang')).concat(preview.map(x=>({...x,kind:'预览',title:'待确认'})));
for(const day of days){const col=el('div',null,'track');for(const r of rows.filter(x=>x.start.startsWith(day))){const a=r.start.slice(11,16),b=r.end.slice(11,16);const hour=t=>Number(t.slice(0,2))+Number(t.slice(3))/60;const node=el('div',null,'event '+({考试:'examcell',预约:'saved',预览:'preview'}[r.kind]||''));node.title=r.title+' '+a+'–'+b+' '+r.room;node.style.top=(hour(a)-8)/14*100+'%';node.style.height=(hour(b)-hour(a))/14*100+'%';node.append(el('b',r.title),el('span',a+' · '+r.room));if(r.event_key)bindEvent(node,r);col.append(node);}c.append(col);}}
function navigate(day){const d=new Date(day+'T12:00:00Z');d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7);week=d;}
async function refresh(){home=await api('/api/planner/home');grid();renderExam();const out=$('bookings');out.replaceChildren();const bookings=home.events.filter(x=>x.kind==='预约');if(!bookings.length)out.append(el('div','确认方案后，预约会显示在这里。','entry'));for(const b of bookings){const row=el('div',b.title+' · '+b.room,'entry');row.append(el('small',b.start.slice(5,10)+'　'+b.start.slice(11,16)+'–'+b.end.slice(11,16)));out.append(row);}}
function renderExam(){
  const card=$('exam-card');
  const exam=home.events.filter(e=>e.kind==='考试' && e.participants.includes('jiang'))
    .sort((a,b)=>a.start.localeCompare(b.start))[0];
  card.hidden=!exam;
  if(exam)card.replaceChildren(el('small','UPCOMING EXAM'),el('h2',exam.title),
    el('p',exam.start.slice(0,10)),el('strong',exam.start.slice(11,16)+' — '+exam.end.slice(11,16)),el('p',exam.room));
}
let selectedEvent, eventAction;
function bindEvent(node,event){
  node.tabIndex=0;
  node.setAttribute('role','button');
  node.setAttribute('aria-haspopup','dialog');
  function open(x,y){
    selectedEvent=event;
    const menu=$('event-menu');
    menu.showModal();
    menu.style.left=Math.max(0,Math.min(x,innerWidth-menu.offsetWidth))+'px';
    menu.style.top=Math.max(0,Math.min(y,innerHeight-menu.offsetHeight))+'px';
  }
  node.oncontextmenu=e=>{e.preventDefault();open(e.clientX,e.clientY);};
  node.onclick=()=>{const rect=node.getBoundingClientRect();open(rect.left,rect.bottom);};
  node.onkeydown=e=>{
    if(['Enter',' ','ContextMenu'].includes(e.key)||(e.shiftKey&&e.key==='F10')){
      e.preventDefault();node.click();
    }
  };
}
function showEventForm(action){
  $('event-menu').close();
  eventAction=action;
  const r=selectedEvent,editing=action==='edit';
  $('event-heading').textContent=editing?'编辑日程':'删除这条日程？';
  $('event-summary').textContent=r.title+' · '+r.start.slice(0,10)+' '+r.start.slice(11,16)+'–'+r.end.slice(11,16);
  $('event-fields').hidden=!editing;
  $('event-fields').disabled=!editing;
  $('event-title').value=r.title;
  $('event-day').value=r.start.slice(0,10);
  $('event-start').value=r.start.slice(11,16);
  $('event-end').value=r.end.slice(11,16);
  $('event-room').replaceChildren(...home.rooms.map(room=>new Option(room,room)));
  $('event-room').value=r.room;
  $('event-error').textContent='';
  $('event-save').textContent=editing?'保存修改':'确认删除';
  $('event-dialog').showModal();
  $(editing?'event-title':'event-cancel').focus();
}
function setupEventControls(){
  $('event-menu').onclick=e=>{if(e.target===$('event-menu'))$('event-menu').close();};
  $('event-edit').onclick=()=>showEventForm('edit');
  $('event-delete').onclick=()=>showEventForm('delete');
  $('event-cancel').onclick=()=>$('event-dialog').close();
  $('event-form').onsubmit=async e=>{
    e.preventDefault();
    const payload={event_key:selectedEvent.event_key,revision:selectedEvent.revision,action:eventAction};
    if(eventAction==='edit'){
      for(const field of ['title','day','start','end','room'])payload[field]=$('event-'+field).value;
    }
    $('event-save').disabled=true;
    try{
      await api('/api/planner/event',payload);
      if(payload.day)navigate(payload.day);
      await refresh();
      if(current)clearDraft();
      $('event-dialog').close();
    }catch(err){$('event-error').textContent=err.message;}
    finally{$('event-save').disabled=false;}
  };
}
function openPlanner(){const a=$('assistant');a.hidden=false;a.scrollIntoView({behavior:'smooth'});$('text').focus();}
function clearDraft(){prefix='';current=null;preview=[];$('output').replaceChildren();grid();}
function attach(id,blob,name){const dt=new DataTransfer();dt.items.add(new File([blob],name,{type:blob.type}));$(id).files=dt.files;$(id).dispatchEvent(new Event("change"));}
function showPlan(result,payload){const out=$('output');out.replaceChildren();preview=[];current=result;choice=0;
const ev=result.evidence;
if(ev){
  const panel=el('details');panel.open=true;panel.append(el('summary','A · 字段证据'));
  for(const field of ev.fields||[]){
    const item=el('details');item.append(el('summary',field.field+' · '+field.value+'　'+field.source));
    item.append(el('mark',field.quote));
    const region=field.source==='截图' && (ev.layout||[]).find(x=>x.line===field.line);
    if(region && payload?.image){
      const layer=el('div',null,'source-image'),img=el('img'),box=el('span',null,'source-region');
      img.src=payload.image;img.alt='截图证据';const [left,top,right,bottom]=region.box;
      Object.assign(box.style,{left:left*100+'%',top:top*100+'%',width:(right-left)*100+'%',height:(bottom-top)*100+'%'});
      layer.append(img,box);item.append(layer);
    }
    panel.append(item);
  }
  if(ev.derived_days)panel.append(el('p','由考试日期 '+ev.derived_days.exam+' 推算：'+ev.derived_days.dates.join('、')));
  const raw=el('details');raw.append(el('summary','查看转写全文'),el('pre',[ev.image_text,ev.speech].filter(Boolean).join('\n')||'仅文字输入'));panel.append(raw);out.append(panel);
}
if(result.timing){const t=result.timing;out.append(el('small','C · 毫秒　'+Object.entries({截图:t.image_ms,语音:t.audio_ms,排队:t.queue_ms,意图:t.intent_ms,搜索:t.search_ms,总计:t.total_ms}).filter(([,v])=>v!=null).map(([k,v])=>k+' '+v).join('　')));}
if(result.status==='clarify'){
  out.append(el('strong',result.question));
  if(result.conflict)for(const value of result.conflict.values){
    const btn=el('button','采用 '+value,'option');btn.onclick=async()=>{
      const next={...payload,resolved:{...payload.resolved,[result.conflict.field]:value}};
      const siblings=out.querySelectorAll('button');siblings.forEach(x=>x.disabled=true);
      try{const answered=await api('/api/planner/plan',next);showPlan(answered,next);if(answered.status!=='clarify')prefix='';}
      catch(e){out.append(el('p',e.message));siblings.forEach(x=>x.disabled=false);}
    };out.append(btn);
  }
  grid();return;
}
if(result.notes.length)out.append(el('p','课表检查　'+result.notes.join('；')));
if(!result.options.length){out.append(el('b','指定条件下没有可用教室，请调整时间、设备或人数。'));grid();return;}
out.append(el('h3',result.status==='partial'?'只有部分日期可约，请核对后确认':'选择预约方案'));
const buttons=[];
function select(i){choice=i;preview=result.options[i];navigate(preview[0].day);buttons.forEach((b,k)=>b.classList.toggle('chosen',k===i));grid();}
result.options.forEach((bundle,i)=>{const b=el('button',bundle.map(v=>v.day.slice(5)+' '+v.start.slice(11,16)+'–'+v.end.slice(11,16)+' '+v.room).join('　＋　'),'option');const fix=result.repairs?.[i];if(fix)b.append(el('small',fix.preference+' · 改动 '+fix.changed+' 场　'+fix.changes.join('；')));b.onclick=()=>select(i);buttons.push(b);out.append(b);});select(0);
const send=el('button','确认并写入课表');send.onclick=async()=>{send.disabled=true;try{const r=await api('/api/planner/confirm',{id:result.id,choice});if(r.status!=='booked')throw Error(r.message);preview=[];await refresh();out.replaceChildren(el('h3','已写入个人课表'),el('p','预约编号 '+r.id.slice(0,10)));prefix='';}catch(e){out.append(el('p',e.message));send.disabled=false;}};out.append(send);}
async function start(){setupEventControls();await refresh();$('open').onclick=openPlanner;$('close').onclick=()=>{$('assistant').hidden=true;};for(const [id,delta] of [['prev',-7],['next',7]])$(id).onclick=()=>{week.setUTCDate(week.getUTCDate()+delta);grid();};
home.examples.forEach((s,i)=>{const b=el('button',['考前自习','小组讨论','答辩彩排','上机实验','两晚冲突修复'][i]+'　↗');b.onclick=()=>{clearDraft();$('form').reset();$('text').value=s;openPlanner();};$('examples').append(b);});
$('sample').onclick=async()=>{clearDraft();$('text').value='';for(const [id,n] of [['img','exam.png'],['audio','request.wav']]){const r=await fetch('/examples/'+n);attach(id,await r.blob(),n);}$('output').textContent='已载入考试截图与英语录音，点击生成即可识别。';};
$('mic').onclick=async()=>{if(recorder?.state==='recording'){recorder.stop();return;}try{const stream=await navigator.mediaDevices.getUserMedia({audio:true});recorder=new MediaRecorder(stream);const chunks=[];recorder.ondataavailable=e=>chunks.push(e.data);recorder.onstop=()=>{stream.getTracks().forEach(t=>t.stop());const type=recorder.mimeType.split(';')[0];attach('audio',new Blob(chunks,{type}),'voice.'+type.split('/')[1]);$('mic').textContent='重新录音';};recorder.start();$('mic').textContent='停止录音';}catch(e){$('output').textContent=e.message;}};
$('form').onsubmit=async e=>{e.preventDefault();$('send').disabled=true;preview=[];grid();const text=(prefix+' '+$('text').value).trim();$('output').textContent='正在读取附件、核对课表并查找教室…';try{const payload={text};for(const [id,key] of [['img','image'],['audio','audio']]){const f=$(id).files[0];if(f){if(f.size>6*1024*1024)throw Error('每个文件最多 6 MB');payload[key]=await dataURL(f);}}const r=await api('/api/planner/plan',payload);showPlan(r,payload);if(r.status==='clarify'){prefix=text;$('text').value='';}else prefix='';}catch(err){$('output').textContent=err.message;}finally{$('send').disabled=false;}};
}
async function monitor(){try{const m=await api('/api/operations');$('updated').textContent='最近更新 '+new Date().toLocaleTimeString()+' · 每 4 秒采样';const d=m.device;const list=[['近 5 分钟活跃账户',m.users],['当前应用操作',m.active],['vLLM 排队',d.waiting??'未接入'],['进程 CPU',d.process_cpu+'%'],['GPU 利用率',d.gpu==null?'未接入':d.gpu+'%'],['显存 MiB',d.vram==null?'未接入':d.vram+' / '+d.vram_total]];$('metrics').replaceChildren(...list.map(([l,v])=>{const x=el('div',null,'metric');x.append(el('small',l),el('strong',v));return x;}));$('logs').replaceChildren(...m.events.slice(0,25).map(e=>{const r=el('div',null,'log');[new Date(e.at*1000).toLocaleTimeString(),e.operation,e.backend,e.outcome+' · '+e.ms+' ms'].forEach(t=>r.append(el('span',t)));return r;}));if(!m.events.length)$('logs').textContent='等待第一条规划请求。';const plot=$('cpuChart').getContext('2d');plot.clearRect(0,0,280,70);plot.fillStyle='#e4ebe1';plot.fillRect(0,67,280,1);const max=Math.max(1,...m.history.map(x=>x.process_cpu));m.history.forEach((x,i)=>{plot.fillStyle='#357960';plot.fillRect(2+i*276/Math.max(1,m.history.length),67-62*x.process_cpu/max,Math.max(1,260/m.history.length),Math.max(1,62*x.process_cpu/max));});const peak=Math.max(...m.history.map(x=>x.process_cpu));$('health').replaceChildren(el('p','采样窗口进程 CPU 峰值 '+peak+'%'),el('p','系统 1 分钟负载 '+(d.load1??'未接入')),el('p','GPU 峰值 '+(d.gpu==null?'未接入':Math.max(...m.history.map(x=>x.gpu??0))+'%')),el('p','应用并发峰值 '+m.peak),el('p','当前并发上限 '+(Object.entries(m.limits).map(([k,v])=>k+' '+v).join(' · ')||'等待读数')),el('p','隔离的服务 '+(Object.keys(m.circuits).join('、')||'无')));}catch(e){$('updated').textContent=e.message;}}
if($('calendar'))start().catch(e=>{$('week').textContent=e.message;});else{monitor();setInterval(monitor,4000);$('drill').onclick=async()=>{await api('/api/operations/drill',{});await monitor();};}

if($('diagnose'))$('diagnose').onclick=async()=>{try{const r=await api('/api/operations/diagnose',{});$('diagnosis').replaceChildren(...r.facts.map((v,i)=>el('p',(i===r.priority?'★ ':'')+v)));await monitor();}catch(e){$('diagnosis').textContent=e.message;}};

if($('attachments')){const urls=[];function previews(){while(urls.length)URL.revokeObjectURL(urls.pop());const root=$('attachments');root.replaceChildren();for(const [key,tag] of [['img','img'],['audio','audio']]){const f=$(key).files[0];if(!f)continue;const node=document.createElement(tag);const url=URL.createObjectURL(f);urls.push(url);node.src=url;if(key==='img'){node.alt='考试截图预览';node.style.maxWidth='200px';node.style.maxHeight='95px';}else node.controls=true;root.append(node);}}for(const k of ['img','audio'])$(k).onchange=previews;$('form').addEventListener('reset',()=>setTimeout(previews,0));}
