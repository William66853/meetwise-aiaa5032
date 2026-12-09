"""Exercise A's source checks and B's two repair objectives in an isolated calendar."""
import argparse
import base64
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from meetwise.planner import Planner, EXAMPLES

ROOT = Path(__file__).resolve().parents[1]


def run():
    planner = Planner(SimpleNamespace(mode="mock"))
    def fixture(name,mime):
        return "data:"+mime+";base64,"+base64.b64encode((ROOT/"examples/planner"/name).read_bytes()).decode()
    media = {"image":fixture("exam.png","image/png"),"audio":fixture("request.wav","audio/wav")}
    clean = planner.plan(media)
    assert clean["status"]=="ready" and clean["plan"]["minutes"]==120
    image_row = next(f for f in clean["evidence"]["fields"] if f["field"]=="考试日期" and f["source"]=="截图")
    assert "2026-12-11" in image_row["quote"] and any(box["line"]==image_row["line"] for box in clean["evidence"]["layout"])
    assert any(f["field"]=="每场分钟数" and f["source"]=="语音" for f in clean["evidence"]["fields"])
    ambiguous = planner.plan(dict(media,text="周四考试，帮我约考前两晚自习室"))
    assert ambiguous["status"]=="clarify" and set(ambiguous["conflict"]["values"])=={"2026-12-10","2026-12-11"}
    picked = planner.plan(dict(media,text="周四考试，帮我约考前两晚自习室",resolved={"考试日期":"2026-12-10"}))
    assert picked["plan"]["days"]==["2026-12-08","2026-12-09"]
    correction = planner.plan(dict(media,text="考试改到周四，帮我约考前两晚自习室"))
    assert correction["plan"]["days"] == picked["plan"]["days"]
    duration = planner.plan(dict(media,text="考前两晚，每次60分钟"))
    assert duration["conflict"]["field"]=="每场分钟数"
    def row_test(course):
        def reader(kind,*args,**kwargs):
            return "MATH 5010 | 2026-12-12\nAIAA 5032 | 2026-12-11" if kind=="image" else ""
        with patch("meetwise.planner.read_media",side_effect=reader):
            return planner.plan({"text":course+" 考前两晚自习，每晚60分钟"})
    assert row_test("")["status"]=="clarify"
    assert row_test("AIAA 5032")["plan"]["days"]==["2026-12-09","2026-12-10"]
    plan = planner.plan({"text":EXAMPLES[-1]})
    assert plan["status"]=="ready" and len(plan["options"])==2
    left,right=plan["options"]
    assert left[0]==right[0] and (left[0]["room"],left[0]["start"][11:16])==("S201","19:00")
    assert left[1]["room"]!="S201" and left[1]["start"][11:16]=="19:00"
    assert right[1]["room"]=="S201" and right[1]["start"][11:16]!="19:00"
    assert [r["changed"] for r in plan["repairs"]]==[1,1]
    hard = planner.plan({"text":EXAMPLES[-1].replace("首选 S201","只能 S201").replace("，时间可调","")})
    assert hard["status"]=="partial" and len(hard["options"][0])==1
    assert planner.confirm(plan["id"],0)["status"]=="booked"
    return dict(backend="Mac CPU, Tesseract/Whisper and local calendar rules",
                clean_evidence=clean["evidence"],sample_ms=clean["timing"],conflict=ambiguous["conflict"],
                chosen_days=picked["plan"]["days"],explicit_correction=correction["plan"]["days"],
                duration_conflict=duration["conflict"],two_row_fixture="ambiguous without course, resolved with course",
                options=plan["options"],repairs=plan["repairs"],hard_room_and_time=hard["status"],confirmed=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",required=True,type=Path)
    output=parser.parse_args().out
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,MEETWISE_DB=tmp+"/db",
            MEETWISE_MEDIA_PROVIDER="local",MEETWISE_TEXT_PROVIDER="rules"):
        report=run()
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(report["sample_ms"],report["repairs"])
