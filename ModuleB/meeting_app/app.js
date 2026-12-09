const $ = id => document.getElementById(id);
let context;
let formVersion=0;
$('schedule-form').addEventListener('input',()=>formVersion++);
$('schedule-form').addEventListener('change',()=>formVersion++);
const labels={'prof-li':'Prof. Li','chen':'Ziyi Chen','wu':'Jingwen Wu','jiang':'Runqing Jiang'};
const ruleNames={capacity:'Insufficient room capacity',equipment:'Required equipment unavailable',working_hours:'Outside working hours',room_conflict:'Room is occupied',participant_conflict:'Participant is busy',permission_denied:'Scheduling permission denied',stale_snapshot:'Schedule snapshot is stale',invalid_input:'Invalid input',unknown_participants:'Unknown participant',missing_fields:'Missing required information'};
const escapeHtml = value => String(value).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const localTime = value => new Intl.DateTimeFormat('en',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value));
async function loadContext(){
 try { const response=await fetch('/api/context'); if(!response.ok)throw new Error(); context=await response.json();
 $('participants').innerHTML=context.participants.map((p,i)=>`<label class="chip"><input type="checkbox" name="participant" value="${escapeHtml(p)}" ${i===0?'checked':''}>${escapeHtml(labels[p]||p)}</label>`).join('');
 $('preferred-room').innerHTML+=[...context.rooms].map(r=>`<option value="${escapeHtml(r.id)}">${escapeHtml(r.id)}</option>`).join('');
 $('people-count').textContent=context.participants.length; $('room-count').textContent=context.rooms.length; $('event-count').textContent=context.events.length;
 $('resource-details').innerHTML=context.rooms.map(r=>`${escapeHtml(r.id)} · ${r.capacity} seats · ${r.equipment.map(escapeHtml).join(' / ')}`).join('<br>')+'<br><br>Confirmed: '+context.events.map(e=>`${localTime(e.start)}–${localTime(e.end)} ${escapeHtml(e.room)}`).join('; ');
 } catch(e){$('results').className='';$('results').innerHTML='<div class="error">Cannot connect to the local service. Run server.py and refresh this page.</div>';}
}
async function callAdapter(path,payload,target){
 target.replaceChildren(); const note=document.createElement('p'); note.textContent='Contacting service…'; target.appendChild(note);
 try {
   const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
   const data=await response.json();
   target.replaceChildren();
   const title=document.createElement('strong'); title.textContent=response.ok?'Service response':'Service unavailable'; target.appendChild(title);
   const message=document.createElement('p'); message.textContent=response.ok?'Review the response below. Automatic transfer to scheduling is not yet implemented.':(data.message||'Service is unavailable.'); target.appendChild(message);
   if(response.ok){const details=document.createElement('pre');details.textContent=JSON.stringify(data,null,2);target.appendChild(details)}
 } catch(error){target.replaceChildren();const note=document.createElement('p');note.textContent='Cannot reach the local service. Start the server and try again.';target.appendChild(note)}
}
$('parse-btn').addEventListener('click',async()=>{
 const text=$('natural').value.trim();
 if(!text){$('a-feedback').textContent='Enter a request before contacting Module A.';return}
 await callAdapter('/api/module-a',{text,reference_context:{timezone:'Asia/Shanghai'}},$('a-feedback'));
});
$('service-form').addEventListener('submit',async event=>{
 event.preventDefault(); const text=$('service-text').value.trim();
 if(!text){$('service-feedback').textContent='Enter synthetic test input before sending.';return}
 $('service-submit').disabled=true;
 try{await callAdapter('/api/module-c',{task_type:$('service-task').value,text,routing_policy:$('service-mode').value},$('service-feedback'))}finally{$('service-submit').disabled=false}
});
$('schedule-form').addEventListener('submit',async event=>{
 event.preventDefault(); const selected=[...document.querySelectorAll('input[name=participant]:checked')].map(e=>e.value); const area=$('results'); area.className='';
 if(!context){area.innerHTML='<div class="error">Local service unavailable. Start the service and refresh.</div>';return}
 if(!selected.length){area.innerHTML='<div class="error">Select at least one required participant.</div>';return}
 if($('date').value!==context.demo_date){area.innerHTML='<div class="error">The demo schedule covers December 1, 2026 only.</div>';return}
 const stamp=time=>`${$('date').value}T${time}:00+08:00`;
 const task={start:stamp($('start').value),end:stamp($('end').value),duration_minutes:Number($('duration').value),participants:selected,attendees:Number($('attendees').value),equipment:$('equipment').value?[$('equipment').value]:[],slot_minutes:30};
 if($('preferred-start').value)task.preferred_start=stamp($('preferred-start').value); if($('preferred-room').value)task.preferred_room=$('preferred-room').value;
 const submittedVersion=formVersion;
 $('submit-btn').disabled=true; $('result-tag').textContent='Searching'; area.innerHTML='<p class="diagnostics">Checking schedules and resources…</p>';
 try{const response=await fetch('/api/agent/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(task)});const data=await response.json();if(!response.ok || !data.response)throw new Error(data.message||data.session_status||'Request failed');render(data.response.scheduling,data.response.offers,data.session_id,submittedVersion)}catch(e){area.innerHTML=`<div class="error">Could not complete request: ${escapeHtml(e.message)}</div>`;$('result-tag').textContent='Service error'}finally{$('submit-btn').disabled=false}
});
function render(data, offers=[], sessionId=null, submittedVersion=formVersion){const area=$('results'); const names={feasible:'Options found',needs_information:'More information needed',infeasible_proven:'No feasible option',timeout:'Search timed out',system_error:'System error'}; $('result-tag').textContent=names[data.status]||data.status;
 const candidates=data.candidates.map((c,i)=>`<div class="result-item"><span class="rank">0${i+1}</span><div class="result-main"><strong>${localTime(c.start)} – ${localTime(c.end)}</strong><small>${escapeHtml(c.room)} · December 1, 2026</small></div><span class="score">${Math.round(c.score*100)} / 100</span></div>`).join('');
 const evidence=(data.evidence||[]).map(e=>`${ruleNames[e.rule]||e.rule}${e.resource?' · '+e.resource:''}${e.detail?' · '+e.detail:''}`);
 const message=data.status==='feasible'?'All displayed options satisfy the hard constraints.':data.status==='infeasible_proven'?'All candidate combinations in the selected range were checked.':data.status==='timeout'?'Search was interrupted; a timeout does not prove infeasibility.':data.status==='needs_information'?'Check the request details or contact the administrator.':'The scheduling service returned an error.';
 area.innerHTML=(candidates?`<div class="result-list">${candidates}</div>`:'')+`<div class="${candidates?'diagnostics':'error'}">${escapeHtml(message)}${evidence.length?'<br>Checks encountered: '+escapeHtml([...new Set(evidence)].slice(0,4).join('; ')):''}<br>Checked ${data.checked??0} candidates · ${data.elapsed_ms} ms · ${data.optimal?'Ranking proven':'Optimality not claimed'}${data.status==='timeout'?' · Partial results':''}</div>`;
 const suggestion=offers?.[0];
 if(suggestion){
   const item=suggestion.change.remove_required_equipment;
   const box=document.createElement('div'); box.className='recovery';
   box.innerHTML=`<strong>Possible adjustment</strong><p>Removing the requirement for ${escapeHtml(item)} produced a feasible option at ${localTime(suggestion.candidate.start)} in ${escapeHtml(suggestion.candidate.room)} in the same demo snapshot. This is a suggestion, not a booking.</p><button type="button" class="recovery-button">Accept change and search again ↗</button> <button type="button" class="recovery-button">Decline</button>`;
   const decide=async accepted=>{
     if(formVersion!==submittedVersion){box.querySelector('p').textContent='The form has changed. Submit it again to get an updated suggestion.';return}
     box.querySelectorAll('button').forEach(b=>b.disabled=true);
     try {
       const response=await fetch('/api/agent/decision',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:sessionId,offer_id:suggestion.offer_id,accepted})});
       const outcome=await response.json();
       if(!response.ok || !outcome.response) throw new Error('Suggestion expired or unavailable. Search again.');
       if(formVersion!==submittedVersion){box.querySelector('p').textContent='The form changed during the request. Search again using the current details.';return}
       if(!accepted){box.innerHTML='<strong>Adjustment declined</strong><p>Your original request remains unchanged.</p>';return}
       if(outcome.response.flow_status!=='rechecked') throw new Error('Could not recheck the adjustment.');
       $('equipment').value='';
       render(outcome.response.scheduling,outcome.response.offers,outcome.session_id,formVersion);
     } catch(e){box.querySelector('p').textContent=e.message;}
   };
   const buttons=box.querySelectorAll('button');
   buttons[0].addEventListener('click',()=>decide(true));
   buttons[1].addEventListener('click',()=>decide(false));
   area.appendChild(box);
 }
}
loadContext();
