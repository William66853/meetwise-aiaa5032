"""Local, read-only prototype coordinator. Run: python meeting_app/server.py"""
import json, sys, uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'module_b'))
from scheduler import schedule
from recovery import equipment_relaxation_suggestions
from agent_policy import next_action
from agent_sessions import AgentSessions

AGENT_SESSIONS=AgentSessions()

FIXTURE={
    'identity':{'id':'demo-staff','verified':True,'permissions':['schedule']},
    'snapshot_version':'campus-demo-v1', 'participants':['prof-li','chen','wu','jiang'],
    'rooms':[{'id':'R201','capacity':24,'equipment':['projector','whiteboard']},
             {'id':'R305','capacity':48,'equipment':['projector','video']},
             {'id':'Seminar','capacity':12,'equipment':['whiteboard']}],
    'working_windows':[{'start':'2026-12-01T00:00:00Z','end':'2026-12-01T10:00:00Z'}],
    'events':[{'start':'2026-12-01T02:00:00Z','end':'2026-12-01T03:00:00Z','room':'R201','participants':['prof-li']},
              {'start':'2026-12-01T06:00:00Z','end':'2026-12-01T07:00:00Z','room':'R305','participants':['chen','wu']}]
}

class Handler(BaseHTTPRequestHandler):
    def respond(self, code, obj):
        data=json.dumps(obj,ensure_ascii=False).encode('utf-8')
        self.send_response(code); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        path=urlparse(self.path).path
        if path=='/api/context':
            return self.respond(200,{'snapshot_version':FIXTURE['snapshot_version'],'participants':FIXTURE['participants'],'rooms':FIXTURE['rooms'],'working_windows':FIXTURE['working_windows'],'events':FIXTURE['events'],'timezone':'Asia/Shanghai','demo_date':'2026-12-01'})
        if path in ('/','/index.html','/style.css','/app.js'):
            filename='index.html' if path=='/' else path[1:]
            data=(ROOT/filename).read_bytes(); mime={'html':'text/html','css':'text/css','js':'text/javascript'}[filename.rsplit('.',1)[1]]
            self.send_response(200); self.send_header('Content-Type',mime+'; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(data); return
        self.respond(404,{'error':'not_found'})
    def do_POST(self):
        path=urlparse(self.path).path
        if path in ('/api/module-a','/api/module-c'):
            return self.respond(501,{'status':'not_connected','module':path[-1].upper(),'message':'Module adapter has not been connected.'})
        if path not in ('/api/schedule','/api/agent/start','/api/agent/decision'): return self.respond(404,{'error':'not_found'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<=0 or length>16384: return self.respond(400,{'error':'invalid_request_size'})
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict): raise ValueError('Expected a JSON object')
            if path=='/api/agent/decision':
                return self.respond(200,AGENT_SESSIONS.decide(body.get('session_id'),body.get('offer_id'),body.get('accepted'),FIXTURE))
            task={k:body[k] for k in ('start','end','duration_minutes','participants','attendees','equipment')}
            for k in ('slot_minutes','preferred_start','preferred_room'):
                if k in body and body[k] not in ('',None): task[k]=body[k]
            task['request_id']=str(uuid.uuid4())
            if path=='/api/agent/start':
                return self.respond(200,AGENT_SESSIONS.start(task,FIXTURE))
            result=schedule(task,FIXTURE,limit_ms=1000,max_checks=100000,max_results=3)
            if result['status']=='infeasible_proven' and task['equipment']:
                recovery=equipment_relaxation_suggestions(task,FIXTURE,limit_ms=1000,max_checks=100000)
                result['recovery']=recovery
            result['next_action']=next_action(result,result.get('recovery'))
            return self.respond(200,result)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as exc:
            return self.respond(400,{'error':'invalid_request','message':str(exc)})

if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    print('Open http://127.0.0.1:8765  (Ctrl+C to stop)',flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
