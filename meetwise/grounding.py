"""Attach exact source excerpts to booking fields before normalizing an exam request."""

from datetime import date, timedelta
import re

EXAM_RELATIVE = re.compile(r"考前|考试前|考试.*之前|before.*exam|prior to.*exam", re.I)
COURSE = re.compile(r"\b([A-Z]{2,6})\s*[- ]?(\d{3,4})\b", re.I | re.ASCII)
WEEKDAY = re.compile(r"(?:周|星期)([一二三四五六日天])")
AMOUNT = r"(\d+|[一二两三四五六七八九十]|one|two|three|four|six|eight)"
DURATION = re.compile(AMOUNT + r"\s*(?:个)?\s*(小时|分钟|hours?|minutes?)", re.I)
NUMBER = dict(zip("一二三四五六七八九十", range(1, 11)), 两=2, one=1, two=2, three=3, four=4, six=6, eight=8)


def number(word):
    return int(word) if word.isdecimal() else NUMBER[word.lower()]


def inspect(text, speech, image, calendar, week, find_dates, selected=None):
    fields, choices = [], {}
    selected = selected or {}
    if not isinstance(selected, dict):
        raise ValueError("无效的澄清选项")
    def cite(field, source, quote, value, line=None):
        fields.append(dict(field=field, source=source, quote=quote, value=value, line=line))

    inputs = [("文字", text), ("语音", speech)]
    relative = EXAM_RELATIVE.search(text + " " + speech)
    if relative:
        codes = {a.upper()+b for a,b in COURSE.findall(text + " " + speech)}
        for source, lines in [("截图", image.splitlines()),
                              ("课表", [e["title"]+" "+e["start"][:10] for e in calendar if e["kind"]=="考试"])]:
            for n, line in enumerate(lines, 1):
                identifiers = {a.upper()+b for a,b in COURSE.findall(line)}
                if codes and not codes.intersection(identifiers):
                    continue
                for day in find_dates(line):
                    cite("考试日期", source, line, str(day), n)
    for source, content in inputs:
        if relative:
            # Dates explicitly tied to the exam can anchor relative bookings; a date
            # attached to a separate booking request must not override the exam.
            for clause in re.split(r"[,，。;；]", content):
                if re.search(r"考试|exam|改到|改为|改成", clause, re.I):
                    for day in find_dates(clause):
                        cite("考试日期", source, clause.strip(), str(day))
                    for m in WEEKDAY.finditer(clause):
                        index = "一二三四五六日".index(m[1].replace("天","日"))
                        cite("考试日期", source, m[0], str(week+timedelta(days=index)))
        else:
            for day in find_dates(content):
                cite("预约日期", source, content, str(day))
        for m in re.finditer(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)", content):
            cite("时间", source, m[0], m[0])
        for field, pattern in (
            ("预约用途", r"自习|复习|答辩|彩排|讨论|上机|study room|rehearsal|computer lab"),
            ("设备", r"白板|投影|电脑|whiteboard|projector|computer"),
            ("人数", AMOUNT+r"\s*(?:个)?(?:人|名|students|people)"),
        ):
            for m in re.finditer(pattern, content, re.I):
                cite(field, source, m[0], m[0])
        for m in DURATION.finditer(content):
            unit = 60 if m[2] == "小时" or m[2].lower().startswith("hour") else 1
            cite("每场分钟数", source, m[0], str(number(m[1])*unit))
        for m in re.finditer(AMOUNT+r"\s*(?:个)?(?:晚上|晚|evenings?|nights?)", content, re.I):
            cite("晚数", source, m[0], str(number(m[1])))
    if relative and codes and not any(f["field"]=="考试日期" for f in fields):
        return fields, choices, dict(field="考试日期", values=[], question="没有找到指定课程的考试日期，请补充课程和考试日期。")
    for key in ("考试日期", "每场分钟数", "晚数"):
        entries = [e for e in fields if e["field"] == key]
        values = list(dict.fromkeys(e["value"] for e in entries))
        if not values:
            continue
        answer = selected.get(key)
        if answer is not None and answer not in values:
            raise ValueError("来源内容已变化，请重新选择")
        if answer is None and len(values)>1:
            corrected = {e["value"] for e in entries if e["source"] in ("文字","语音") and
                         any(re.search(r"改到|改为|改成|以.*为准|correction|changed to", c, re.I)
                             for src,c in inputs if src==e["source"] and e["quote"] in c)}
            if len(corrected)==1:
                answer = corrected.pop()
        if answer is None and len(values)>1:
            return fields, choices, dict(field=key, values=values, question=f"{key}有不同记录，请选择这次预约采用的值。")
        choices[key] = answer or values[0]
    return fields, choices, None


def apply_anchor(plan, choices, request):
    if plan.get("question"):
        return plan
    if "每场分钟数" in choices:
        plan["minutes"] = int(choices["每场分钟数"])
    if "考试日期" in choices:
        anchor = date.fromisoformat(choices["考试日期"])
        count = int(choices.get("晚数", plan.get("sessions", len(plan["days"]))))
        if not 1 <= count <= 2:
            raise ValueError("每次支持预约一至两个晚上")
        flex = re.search(r"任选|任意|any two|找两", request, re.I)
        plan["days"] = [str(anchor-timedelta(days=i)) for i in range(7 if flex else count,0,-1)]
        plan["sessions"] = count
    return plan
