"""Personal calendar, bounded natural-language plans and transactional reservations."""

import itertools
import json
import os
import re
import sqlite3
import uuid
from time import perf_counter
from . import grounding, repair
from contextlib import closing
from heapq import nsmallest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .inference import PROMPTS
from .media import deepseek, read_media
from .operations import Operations
from .scheduling import schedule

ZONE = timezone(timedelta(hours=8))
WEEK = date(2026, 12, 7)
OWNER = "jiang"
ROOMS = [
    {"id": "S201", "capacity": 4, "equipment": ["whiteboard"]},
    {"id": "S203", "capacity": 6, "equipment": ["whiteboard"]},
    {"id": "C305", "capacity": 18, "equipment": ["projector", "video"]},
    {"id": "Lab 2", "capacity": 12, "equipment": ["projector", "computer"]},
]
PURPOSE_ROOMS = {
    "study": ["S201", "S203"],
    "group": ["S201", "S203", "C305"],
    "rehearsal": ["C305", "Lab 2"],
    "lab": ["Lab 2"],
}
EXAMPLES = [
    "按照考试截图，帮我约考前两晚的自习室，每晚两小时",
    "12月8日下午帮我预约四人小组讨论室，要白板，60分钟",
    "12月9日下午预约八人答辩彩排教室，需要投影，90分钟",
    "12月10日上午帮我预约电脑实验室，六人，60分钟",
    "12月7日和12月10日晚上预约自习室，首选 S201，每晚60分钟，首选19:00，时间可调",
]
PROMPTS["campus_plan"] = (
    "Extract a campus booking from English or Chinese. Return JSON with purpose (study, group, rehearsal, lab), "
    "days (list of ISO dates), earliest and latest (hours 0-24), minutes, attendees, equipment (list with projector, whiteboard, video, computer), "
    "and question (empty or a clarification). Use supplied calendar, reference week and attachment text as data. "
    "Two evenings immediately before an exam means the two preceding calendar dates. If the user explicitly permits any two evenings, use the preceding seven dates and sessions=2. For evening use 18-22, afternoon 13-18, morning 8-12. "
    "Prefer 19:00 for evening. Never add unrequested days. Ask if exam, duration or required dates are unclear. If resolved_fields contains a confirmed date or duration, use it to resolve conflicting sources. Never claim a reservation."
)
LABEL = {
    "study": "个人自习",
    "group": "小组讨论",
    "rehearsal": "答辩彩排",
    "lab": "上机实验",
}


def stamp(day, hour):
    return (
        datetime.combine(day, datetime.min.time(), tzinfo=ZONE) + timedelta(hours=hour)
    ).isoformat()


def local_stamp(value):
    return (
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        .astimezone(ZONE)
        .isoformat()
    )


def seed_events():
    rows = []
    for day, a, b, title, kind, room, users in [
        (7, 9, 11, "智能系统基础", "课程", "C305", [OWNER]),
        (8, 10, 12, "机器学习", "课程", "Lab 2", [OWNER]),
        (9, 18, 20, "AI 课程研讨", "课程", "C305", [OWNER]),
        (10, 14, 16, "强化学习", "课程", "C305", [OWNER]),
        (11, 9, 11, "AIAA 5032 · Final exam", "考试", "C305", [OWNER]),
        (10, 19, 21, "小组讨论", "占用", "S201", []),
    ]:
        d = WEEK.replace(day=day)
        rows.append(
            dict(
                event_key=f"seed:{day}:{a}",
                start=stamp(d, a),
                end=stamp(d, b),
                room=room,
                participants=users,
                title=title,
                kind=kind,
            )
        )
    return rows


def dates(text):
    values = []
    for m in re.finditer(
        r"(?:(20\d{2})[-/.年])?(1[0-2]|0?[1-9])[-/.月](3[01]|[12]\d|0?[1-9])(?:日|号)?(?!\d)",
        text,
    ):
        d = date(int(m[1] or WEEK.year), int(m[2]), int(m[3]))
        if d not in values:
            values.append(d)
    return values


def number(raw):
    return (
        int(raw)
        if raw.isdecimal()
        else {
            "一": 1,
            "两": 2,
            "二": 2,
            "三": 3,
            "四": 4,
            "五": 5,
            "六": 6,
            "七": 7,
            "八": 8,
            "九": 9,
            "十": 10,
            "one": 1,
            "two": 2,
            "four": 4,
            "six": 6,
            "eight": 8,
        }[raw]
    )


def interpret(text, ocr, events):
    s = text.lower()
    kinds = [
        ("lab", r"实验室|上机|computer lab"),
        ("rehearsal", r"答辩|彩排|rehears"),
        ("group", r"讨论|小组|group|team"),
        ("study", r"自习|复习|study|studying|exam|考试"),
    ]
    purpose = next((k for k, rx in kinds if re.search(rx, s)), None)
    if not purpose:
        return {"question": "你想预约自习室、讨论室、彩排教室，还是电脑实验室？"}
    before = bool(re.search(r"考前|考试前|考试.*之前|before.*exam|prior to.*exam", s))
    ds = dates(s)
    if before:
        exams = (
            dates(ocr)
            if ocr
            else [
                date.fromisoformat(e["start"][:10])
                for e in events
                if e["kind"] == "考试"
            ]
        )
        if ds:
            exams = ds
        if len(exams) != 1:
            return {"question": "请补充选中的考试日期，例如“考试是12月11日”。"}
        n = (
            2
            if re.search(r"(两|二|两个|2|two)\s*(个|天)?(晚|晚上|evenings?|nights?)", s)
            else 1
        )
        flexible = n == 2 and bool(re.search(r"任选|任意|找两|找两个|any two", s))
        ds = [exams[0] - timedelta(days=x) for x in range(7 if flexible else n, 0, -1)]
    if not ds:
        return {"question": "请补充预约日期，例如 12月8日。"}
    digits = r"(\d+|[一两二三四五六七八九十]|one|two|four|six|eight)"
    dur = re.search(digits + r"\s*(?:个)?\s*(小时|分钟|hours?|minutes?)", s)
    if not dur:
        return {"question": "每次需要多久？例如“每次两小时”。"}
    minutes = number(dur[1]) * (60 if dur[2] in ["小时", "hour", "hours"] else 1)
    people = re.search(digits + r"\s*(?:个)?(?:人|名| people| students)", s)
    period = next(
        (
            (a, b)
            for rx, a, b in [
                (r"晚|evening|night", 18, 22),
                (r"下午|afternoon", 13, 18),
                (r"上午|早上|morning", 8, 12),
            ]
            if re.search(rx, s)
        ),
        None,
    )
    times = re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", s)
    if times:
        hs = [int(h) + int(m) / 60 for h, m in times]
        period = (hs[0], hs[1] if len(hs) > 1 else hs[0] + minutes / 60)
    if not period:
        return {"question": "请指定上午、下午、晚上或具体起止时间。"}
    equip = [
        k
        for k, rx in [
            ("projector", r"投影|projector"),
            ("whiteboard", r"白板|whiteboard"),
            ("computer", r"电脑|computer"),
            ("video", r"视频|video"),
        ]
        if re.search(rx, s)
    ]
    return dict(
        purpose=purpose,
        days=[d.isoformat() for d in ds],
        minutes=minutes,
        earliest=period[0],
        latest=period[1],
        attendees=number(people[1]) if people else 1,
        equipment=equip,
        sessions=2 if before and flexible else len(ds),
        question="",
    )


def validate(p):
    if not isinstance(p, dict):
        raise ValueError("无效计划")
    if p.get("question"):
        return {"question": str(p["question"])[:300]}
    if (
        p.get("purpose") not in LABEL
        or type(p.get("minutes")) is not int
        or not 1 <= p["minutes"] <= 840
        or type(p.get("attendees")) is not int
        or not 1 <= p["attendees"] <= 999
    ):
        raise ValueError("预约人数、类型或时长无效")
    if (
        not isinstance(p["days"], list)
        or not 1 <= len(p["days"]) <= 7
        or len(set(p["days"])) != len(p["days"])
    ):
        raise ValueError("支持每次预约 1–2 个不同日期")
    count = p.setdefault("sessions", len(p["days"]))
    if type(count) is not int or not 1 <= count <= min(2, len(p["days"])):
        raise ValueError("每次支持 1–2 场预约")
    for d in p["days"]:
        date.fromisoformat(d)
    if (
        not 0 <= p["earliest"] < p["latest"] <= 24
        or not isinstance(p["equipment"], list)
        or not set(p["equipment"])
        <= set(itertools.chain.from_iterable(r["equipment"] for r in ROOMS))
    ):
        raise ValueError("时间或设备字段无效")
    return p


class Planner:
    def __init__(self, router):
        self.router = router
        self.ops = Operations()
        self.path = Path(
            os.getenv("MEETWISE_DB", Path.home() / ".meetwise" / "planner.sqlite3")
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.db()) as db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, data TEXT NOT NULL, choice INTEGER); CREATE TABLE IF NOT EXISTS bookings(plan TEXT, slot INTEGER, event TEXT, PRIMARY KEY(plan,slot));"
                "CREATE TABLE IF NOT EXISTS calendar_changes(event_key TEXT PRIMARY KEY, revision INTEGER NOT NULL, data TEXT);"
            )

    def db(self):
        return sqlite3.connect(self.path, timeout=5)

    def events(self, db):
        events = seed_events()
        for plan, slot, raw in db.execute("SELECT plan, slot, event FROM bookings"):
            events.append(dict(json.loads(raw), event_key=f"booking:{plan}:{slot}"))
        changes = {key: (rev, raw) for key, rev, raw in
                   db.execute("SELECT event_key, revision, data FROM calendar_changes")}
        visible = []
        for event in events:
            rev, raw = changes.get(event["event_key"], (0, None))
            if rev and raw is None:
                continue
            if raw:
                event.update(json.loads(raw))
            visible.append(dict(event, revision=rev))
        return visible

    def change_event(self, body):
        key = body.get("event_key")
        action = body.get("action")
        if action not in ("edit", "delete"):
            raise ValueError("请选择编辑或删除")
        with closing(self.db()) as db:
            db.execute("BEGIN IMMEDIATE")
            events = self.events(db)
            event = next((e for e in events if e["event_key"] == key and OWNER in e["participants"]), None)
            if not event or body.get("revision") != event["revision"]:
                raise ValueError("日程已经变更，请刷新课表后重试")
            raw = None
            if action == "edit":
                title = body.get("title")
                if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
                    raise ValueError("请输入 1 至 100 字的日程名称")
                room = next((r for r in ROOMS if r["id"] == body.get("room")), None)
                if not room:
                    raise ValueError("请选择课表中的教室")
                try:
                    day = date.fromisoformat(body["day"])
                    times = [datetime.strptime(body[k], "%H:%M").time() for k in ("start", "end")]
                except (ValueError, TypeError, KeyError):
                    raise ValueError("请检查日期和时间") from None
                start, end = [datetime.combine(day, t, tzinfo=ZONE).isoformat() for t in times]
                if not stamp(day, 8) <= start < end <= stamp(day, 22):
                    raise ValueError("日程须在同一天的 08:00 至 22:00 内，且结束晚于开始")
                if event["kind"] == "预约":
                    row = db.execute("SELECT data FROM plans WHERE id=?", (event["id"],)).fetchone()
                    spec = json.loads(row[0])["plan"]
                    if (room["id"] not in PURPOSE_ROOMS[spec["purpose"]]
                        or room["capacity"] < spec["attendees"]
                        or not set(spec["equipment"]).issubset(room["equipment"])):
                        raise ValueError("教室与原预约的用途、人数或设备要求不符")
                for other in events:
                    if (other["event_key"] != key and start < other["end"] and other["start"] < end
                        and (OWNER in other["participants"] or room["id"] == other["room"])):
                        raise ValueError(f"时段冲突：{other['title']} · {other['room']} · {other['start'][11:16]}–{other['end'][11:16]}")
                raw = json.dumps(dict(title=title.strip(), start=start, end=end, room=room["id"]))
            db.execute("INSERT OR REPLACE INTO calendar_changes VALUES(?,?,?)",
                       (key, event["revision"] + 1, raw))
            db.commit()
        return {"status": "saved"}

    def home(self):
        self.ops.visit(OWNER)
        with closing(self.db()) as db:
            return dict(
                name="Demo Student",
                student="DEMO-001",
                week=str(WEEK),
                events=self.events(db),
                examples=EXAMPLES,
                rooms=[r["id"] for r in ROOMS],
            )

    def options(self, p, events, repair_info=None):
        daily = []
        notes = []
        ids = PURPOSE_ROOMS[p["purpose"]]
        pref_spec = p.get("preference", {})
        if pref_spec.get("hard_room"):
            ids = [room for room in ids if room == pref_spec["room"]]
        for day in p["days"]:
            d = date.fromisoformat(day)
            context = dict(
                identity={"id": OWNER, "verified": True, "permissions": ["schedule"]},
                snapshot_version="campus-planner",
                participants=[OWNER],
                rooms=ROOMS,
                events=events,
                working_windows=[dict(start=stamp(d, 8), end=stamp(d, 22))],
            )
            task = dict(
                request_id=uuid.uuid4().hex,
                start=stamp(d, p["earliest"]),
                end=stamp(d, p["latest"]),
                duration_minutes=p["minutes"],
                participants=[OWNER],
                attendees=p["attendees"],
                equipment=p["equipment"],
                preferred_start=stamp(d, pref_spec["minute"]/60 if pref_spec.get("minute") is not None else (19 if p["earliest"] == 18 else p["earliest"])),
            )
            valid = []
            # Rank one room first so the solver's top-100 cap covers its full daily grid.
            for room in ids if pref_spec else [None]:
                query = dict(task, preferred_room=room, preferred_start=None) if room else task
                result = schedule(query, context, max_results=100)
                if result["status"] not in ["feasible", "infeasible_proven"]:
                    raise ValueError("查询未完成：" + result["status"])
                for c in result["candidates"]:
                    if (room and room == c["room"]) or (not room and c["room"] in ids):
                        valid.append(dict(day=day, room=c["room"], start=local_stamp(c["start"]), end=local_stamp(c["end"])))
            pref = datetime.fromisoformat(task["preferred_start"])
            for e in events:
                if (
                    datetime.fromisoformat(local_stamp(e["start"]))
                    < pref + timedelta(minutes=p["minutes"])
                    and pref < datetime.fromisoformat(local_stamp(e["end"]))
                    and (OWNER in e["participants"] or e["room"] in ids)
                ):
                    notes.append(
                        day
                        + " "
                        + e["start"][11:16]
                        + "–"
                        + e["end"][11:16]
                        + " "
                        + e["title"]
                        + " · "
                        + e["room"]
                    )
            if not valid:
                notes.append(day + " 在指定时段、人数和设备条件下没有可用教室")
            daily.append(valid)

        def cost(bundle):
            return (
                sum(
                    abs(
                        datetime.fromisoformat(s["start"]).timestamp()
                        - datetime.fromisoformat(
                            stamp(
                                date.fromisoformat(s["day"]),
                                19 if p["earliest"] == 18 else p["earliest"],
                            )
                        ).timestamp()
                    )
                    for s in bundle
                ),
                len(set(s["room"] for s in bundle)),
                tuple(s["room"] for s in bundle),
            )

        feasible_days = [values for values in daily if values]
        count = min(len(feasible_days), p["sessions"])
        if not count:
            return [], notes
        if pref_spec and len(p["days"]) == p["sessions"]:
            baseline = 19 if p["earliest"] == 18 else p["earliest"]
            bundles, details = repair.repair_bundles(daily, pref_spec, int(baseline*60))
            if repair_info is not None:
                repair_info.extend(details)
            return bundles, notes
        pairs = (
            bundle
            for group in itertools.combinations(feasible_days, count)
            for bundle in itertools.product(*group)
        )
        options = nsmallest(
            3,
            pairs,
            key=lambda bundle: (
                cost(bundle)[:2],
                tuple(-date.fromisoformat(v["day"]).toordinal() for v in bundle),
                cost(bundle)[2],
            ),
        )
        return options, notes

    def plan(self, body):
        self.ops.visit(OWNER)
        text = body.get("text", "")
        if not isinstance(text, str) or len(text) > 4000:
            raise ValueError("文字最多 4000 字")
        start = perf_counter()
        layout = []
        ocr = read_media("image", body.get("image"), self.ops, layout=layout)
        after_image = perf_counter()
        speech = read_media("audio", body.get("audio"), self.ops)
        after_audio = perf_counter()
        timings = dict(image_ms=round((after_image-start)*1000,2), audio_ms=round((after_audio-after_image)*1000,2))
        combined = text + " " + speech
        with closing(self.db()) as db:
            events = self.events(db)
            personal = [e for e in events if OWNER in e["participants"]]
            backend = "local-vllm" if self.router.mode == "local" else "calendar-rules"
            if os.getenv("MEETWISE_TEXT_PROVIDER") == "deepseek":
                backend = "model-api"
            fields, anchors, conflict = grounding.inspect(text, speech, ocr, personal, WEEK, dates, body.get("resolved"))
            proof = dict(speech=speech, image_text=ocr, backend=backend, fields=fields, layout=layout)
            if conflict:
                timings["total_ms"] = round((perf_counter()-start)*1000,2)
                return dict(status="clarify", question=conflict["question"], conflict=conflict, evidence=proof, timing=timings)
            payload = dict(request=combined, exam_text=ocr, calendar=personal, week=str(WEEK), resolved_fields=anchors)
            serialized = json.dumps(payload, ensure_ascii=False)
            with self.ops.intent_call(backend, len(serialized.encode("utf-8"))) as wait_ms:
                timings["queue_ms"] = round(wait_ms, 2)
                model_start = perf_counter()
                if backend == "model-api":
                    if not os.getenv("DEEPSEEK_API_KEY"):
                        raise ValueError("服务端缺少 DEEPSEEK_API_KEY")
                    value = deepseek(
                        PROMPTS["campus_plan"] + " Return one JSON object only.",
                        serialized,
                    )
                    p = validate(
                        json.loads(
                            value.strip()
                            .removeprefix("```json")
                            .removesuffix("```")
                            .strip()
                        )
                    )
                elif backend == "local-vllm":
                    p, _ = self.router.call(
                        "campus_plan",
                        payload,
                        validate,
                        tokens=480,
                    )
                else:
                    normalized = combined
                    if "考试日期" in anchors:
                        # Use only the confirmed exam date in the deterministic extractor.
                        normalized = re.sub(r"(?:(?:20\d{2})[-/.年])?(?:1[0-2]|0?[1-9])[-/.月](?:3[01]|[12]\d|0?[1-9])(?:日|号)?", "", combined)
                    p = validate(interpret(normalized, anchors.get("考试日期", ocr), personal))
            timings["intent_ms"] = round((perf_counter()-model_start)*1000,2)
            p = validate(grounding.apply_anchor(p, anchors, combined))
            if "考试日期" in anchors and "days" in p:
                proof["derived_days"] = dict(exam=anchors["考试日期"], dates=p["days"])
            timings["total_ms"] = round((perf_counter()-start)*1000,2)
            if p.get("question"):
                return dict(status="clarify", evidence=proof, timing=timings, **p)
            pref = repair.preferences(combined)
            if pref:
                p["preference"] = pref
                if pref["flexible_time"] and pref["minute"] is not None and len(re.findall(r"\d{1,2}:\d{2}", combined)) == 1:
                    p["earliest"], p["latest"] = (18,22) if re.search("晚|evening",combined,re.I) else (8,22)
                elif pref["minute"] is not None and len(re.findall(r"\d{1,2}:\d{2}", combined)) == 1 and not re.search(r"首选\s*\d|优先\s*\d|prefer", combined, re.I):
                    p["earliest"] = pref["minute"]/60
                    p["latest"] = p["earliest"]+p["minutes"]/60
            repair_info = []
            search_start = perf_counter()
            with self.ops.call("B · 联合排程", "scheduler"):
                opts, notes = self.options(p, events, repair_info)
            timings["search_ms"] = round((perf_counter()-search_start)*1000,2)
            key = uuid.uuid4().hex
            status = (
                "unavailable"
                if not opts
                else ("partial" if len(opts[0]) < p["sessions"] else "ready")
            )
            result = dict(
                id=key, status=status, plan=p, options=opts, notes=notes, evidence=proof, repairs=repair_info, timing=timings
            )
            if opts:
                db.execute(
                    "INSERT INTO plans VALUES(?,?,NULL)", (key, json.dumps(result))
                )
                db.commit()
            timings["total_ms"] = round((perf_counter()-start)*1000,2)
            return result

    def confirm(self, key, choice):
        if not isinstance(key, str) or type(choice) is not int:
            raise ValueError("请选择方案")
        with self.ops.call("B · 确认并写入课表", "sqlite"), closing(self.db()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT data,choice FROM plans WHERE id=?", (key,)
            ).fetchone()
            if not row:
                raise ValueError("未找到待确认预约")
            plan = json.loads(row[0])
            p = plan["plan"]
            if not 0 <= choice < len(plan["options"]):
                raise ValueError("方案编号无效")
            if row[1] is not None:
                if row[1] != choice:
                    raise ValueError("这个计划已经确认了其他方案")
                changed = db.execute("SELECT 1 FROM calendar_changes WHERE event_key GLOB ? LIMIT 1",
                                     (f"booking:{key}:*",)).fetchone()
                if changed:
                    return {"status": "changed", "message": "该预约已手动修改，请查看个人课表中的最新日程。"}
                return {"status": "booked", "id": key}
            events = self.events(db)
            for i, s in enumerate(plan["options"][choice]):
                for e in events:
                    if (
                        (e["room"] == s["room"] or OWNER in e["participants"])
                        and local_stamp(e["start"]) < s["end"]
                        and s["start"] < local_stamp(e["end"])
                    ):
                        return {
                            "status": "changed",
                            "message": "该时段刚被占用，请重新生成方案。",
                        }
                event = dict(
                    start=s["start"],
                    end=s["end"],
                    room=s["room"],
                    participants=[OWNER],
                    title=LABEL[p["purpose"]],
                    kind="预约",
                    id=key,
                )
                db.execute(
                    "INSERT INTO bookings VALUES(?,?,?)", (key, i, json.dumps(event))
                )
            db.execute("UPDATE plans SET choice=? WHERE id=?", (choice, key))
            db.commit()
            return {"status": "booked", "id": key}
