"""Deterministic, suggestion-only scheduling module. All intervals are half-open.

Input timestamps are ISO 8601 with explicit offsets; candidate starts use UTC.
Trusted context is a separate caller-provided object, never request text.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
from time import monotonic

def instant(value):
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('timestamps require an explicit UTC offset')
    return t.astimezone(timezone.utc)

def iso(t):
    return t.isoformat().replace('+00:00', 'Z')

def overlap(a, b, c, d):
    return a < d and c < b

def strings(value, name):
    if not isinstance(value, list) or any(not isinstance(x, str) or not x for x in value):
        raise ValueError(name + ' must be a list of nonempty strings')
    if len(set(value)) != len(value):
        raise ValueError(name + ' contains duplicates')

def schedule(task, context, strategy='ranked', limit_ms=1000, max_checks=100000, max_results=1):
    started = monotonic()
    request_id = task.get('request_id') if isinstance(task, dict) else None
    snapshot = context.get('snapshot_version') if isinstance(context, dict) else None
    result = {'request_id': request_id if isinstance(request_id,str) else None, 'snapshot_version': snapshot if isinstance(snapshot,str) else None,
              'status': 'needs_information', 'candidates': [], 'evidence': [], 'optimal': False}
    def finish(status):
        result.update(status=status, elapsed_ms=round((monotonic()-started)*1000, 3))
        return result
    try:
        if not isinstance(task,dict) or not isinstance(context,dict): raise ValueError('task and context must be objects')
        if type(max_results) is not int or not 1 <= max_results <= 100:
            raise ValueError('max_results must be an integer from 1 to 100')
        if type(max_checks) is not int or max_checks < 0:
            raise ValueError('max_checks must be a nonnegative integer')
        if type(limit_ms) not in (int,float) or not isfinite(limit_ms) or limit_ms < 0:
            raise ValueError('limit_ms must be a finite nonnegative number')
        required = ['request_id','start','end','duration_minutes','participants','attendees','equipment']
        missing = [k for k in required if k not in task]
        missing += ['context.'+k for k in ['identity','snapshot_version','rooms','events','participants'] if k not in context]
        if missing:
            result['evidence'].append({'rule':'missing_fields','fields':missing}); return finish('needs_information')
        identity = context['identity']
        if not isinstance(identity, dict) or identity.get('verified') is not True or not isinstance(identity.get('id'), str) or not identity.get('id'):
            result['evidence'].append({'rule':'unverified_identity'}); return finish('needs_information')
        strings(identity.get('permissions'), 'identity permissions')
        if 'schedule' not in identity.get('permissions', []):
            result['evidence'].append({'rule':'permission_denied','identity':identity['id']}); return finish('needs_information')
        if type(context.get('stale', False)) is not bool: raise ValueError('stale must be a boolean')
        if context.get('stale', False):
            result['evidence'].append({'rule':'stale_snapshot'}); return finish('needs_information')
        start,end=instant(task['start']),instant(task['end'])
        duration=task['duration_minutes']; step=task.get('slot_minutes',30)
        if type(duration) is not int or type(step) is not int or duration<=0 or step<=0 or end<=start or type(task['attendees']) is not int or task['attendees']<0:
            raise ValueError('invalid range, duration, slot or attendance')
        for obj,name in [(task['participants'],'task participants'),(task['equipment'],'task equipment'),(context['participants'],'context participants')]: strings(obj,name)
        if not task['participants'] or task['attendees'] < len(task['participants']):
            raise ValueError('attendance must cover at least one required participant')
        if not isinstance(context['snapshot_version'],str) or not context['snapshot_version'] or not isinstance(task['request_id'],str) or not task['request_id']:
            raise ValueError('request ID and snapshot version must be nonempty strings')
        unknown=sorted(set(task['participants'])-set(context['participants']))
        if unknown:
            result['evidence'].append({'rule':'unknown_participants','resources':unknown}); return finish('needs_information')
        rooms=context['rooms']; events=context['events']
        if not isinstance(rooms,list) or not isinstance(events,list): raise ValueError('rooms and events must be lists')
        ids=[]
        for room in rooms:
            if not isinstance(room['id'],str) or not room['id'] or type(room['capacity']) is not int or room['capacity']<0: raise ValueError('invalid room')
            strings(room['equipment'],'room equipment'); ids.append(room['id'])
        if len(ids)!=len(set(ids)): raise ValueError('duplicate room ID')
        # Whole interval must fall within one allowed UTC window, supplied by trusted context.
        windows=[(instant(w['start']),instant(w['end'])) for w in context.get('working_windows',[])]
        if not windows:
            result['evidence'].append({'rule':'missing_working_windows'}); return finish('needs_information')
        if any(a>=b for a,b in windows): raise ValueError('invalid working window')
        events=[(instant(e['start']),instant(e['end']),e) for e in events]
        for a,b,e in events:
            if a>=b or 'room' not in e or 'participants' not in e: raise ValueError('invalid event')
            strings(e['participants'],'event participants')
            if e['room'] not in ids or not set(e['participants']).issubset(context['participants']): raise ValueError('event references unknown resources')
        preferred=task.get('preferred_start'); preferred=instant(preferred) if preferred else None
        preferred_room=task.get('preferred_room')
        def score(t,room):
            # Two equally weighted, explicitly defined binary preferences.
            return 0.5*int(preferred is not None and t==preferred)+0.5*int(preferred_room is not None and room['id']==preferred_room)
        possibilities=[]; t=start
        while t+timedelta(minutes=duration)<=end:
            if (monotonic()-started)*1000>=limit_ms or len(possibilities)+len(rooms)>100000:
                result.update(checked=0, search_complete=False, evidence=[{'rule':'candidate_generation_limit'}]); return finish('timeout')
            for room in rooms:
                if (monotonic()-started)*1000>=limit_ms:
                    result.update(checked=0, search_complete=False, evidence=[{'rule':'candidate_generation_limit'}]); return finish('timeout')
                possibilities.append((t,room,score(t,room)))
            if not rooms: break
            t+=timedelta(minutes=step)
        if strategy=='ranked': possibilities.sort(key=lambda x:(-x[2],x[0],x[1]['id']))
        elif strategy!='first': raise ValueError('unknown strategy')
        checks=0; failures={}; candidates=[]
        def interrupted():
            result.update(candidates=candidates, checked=checks, evidence=list(failures.values()), search_complete=False)
            return finish('timeout')
        if (monotonic()-started)*1000>=limit_ms:
            return interrupted()
        for t,room,s in possibilities:
            if checks>=max_checks or (monotonic()-started)*1000>=limit_ms:
                return interrupted()
            checks+=1; stop=t+timedelta(minutes=duration); reasons=[]
            if not any(a<=t and stop<=b for a,b in windows): reasons.append(('working_hours','window'))
            if room['capacity']<task['attendees']: reasons.append(('capacity',room['id']))
            if not set(task['equipment']).issubset(room['equipment']): reasons.append(('equipment',room['id']))
            for a,b,e in events:
                if (monotonic()-started)*1000>=limit_ms:
                    return interrupted()
                if overlap(t,stop,a,b):
                    if e.get('room')==room['id']: reasons.append(('room_conflict',room['id']))
                    for p in sorted(set(task['participants']) & set(e.get('participants',[]))): reasons.append(('participant_conflict',p))
            if (monotonic()-started)*1000>=limit_ms:
                return interrupted()
            if reasons:
                for rule,resource in reasons:
                    key=(rule,resource)
                    if key not in failures: failures[key]={'rule':rule,'resource':resource,'example_start':iso(t),'room':room['id']}
                continue
            candidates.append({'start':iso(t),'end':iso(stop),'room':room['id'],'score':s})
            if len(candidates)>=max_results:
                result.update(candidates=candidates, checked=checks, evidence=list(failures.values()), search_complete=False, optimal=(strategy=='ranked'))
                return finish('feasible')
        result.update(candidates=candidates, checked=checks, evidence=list(failures.values()), search_complete=True, optimal=bool(candidates) and strategy=='ranked')
        return finish('feasible' if candidates else 'infeasible_proven')
    except (KeyError,TypeError,ValueError,OverflowError) as exc:
        result['evidence'].append({'rule':'invalid_input','detail':str(exc)})
        return finish('needs_information')
    except Exception as exc:
        result['evidence'].append({'rule':'internal_error','detail':type(exc).__name__})
        return finish('system_error')
