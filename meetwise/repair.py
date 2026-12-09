"""Find minimum changes from a requested room/time on feasible per-date grids."""

from datetime import datetime
import re


def preferences(text):
    room = re.search(r"(?<![A-Za-z0-9])(S201|S203|C305|Lab 2)(?![A-Za-z0-9])",text,re.I)
    if not room:
        return {}
    canonical = {"s201":"S201","s203":"S203","c305":"C305","lab 2":"Lab 2"}[room[1].lower()]
    strict = bool(re.search(r"(必须|只要|只能|仅限|only|must)\s*(?:教室|在|room)?\s*"+re.escape(room[0]),text,re.I))
    soft = bool(re.search(r"(?:优先|首选|最好|偏好|prefer(?:red)?)\s*"+re.escape(room[0]),text,re.I)
                or re.search(r"可换房|可换教室|允许换房",text))
    strict = strict or not soft
    flex = bool(re.search(r"可调整时间|时间可调|时间可调整|允许改时间|flexible time",text,re.I))
    match = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)",text)
    return dict(room=canonical, hard_room=strict, flexible_time=flex,
                minute=int(match[1])*60+int(match[2]) if match else None)


def repair_bundles(daily, pref, reference_minute):
    # All alternatives have already passed B's exact capacity, calendar and equipment checks.
    room = pref["room"]
    target = pref["minute"] if pref["minute"] is not None else reference_minute
    def delta(s):
        t = datetime.fromisoformat(s["start"])
        return int(s["room"]!=room), abs(t.hour*60+t.minute-target)
    def rank(s, priority):
        r,m = delta(s)
        return (int(bool(r or m)), (m,r) if priority=="time" else (r,m), s["start"],s["room"])
    options, details = [], []
    for priority in ("time","room"):
        bundle = [min(slots,key=lambda s:rank(s,priority)) for slots in daily if slots]
        if not bundle or bundle in options:
            continue
        changes=[]
        for s in bundle:
            r,m=delta(s)
            if r or m:
                changes.append(f"{s['day']} · {room} → {s['room']}" if r else s["day"])
                if m:
                    changes[-1] += f" · {target//60:02d}:{target%60:02d} → {s['start'][11:16]}"
        options.append(bundle)
        details.append(dict(changed=len(changes), changes=changes, preference="保留时间" if priority=="time" else "保留教室"))
    return options, details
