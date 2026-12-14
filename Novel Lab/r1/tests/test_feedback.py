from test_milestones import book
from test_r1 import get, post, setup


def test_feedback_is_local_scoped_idempotent_and_compares_matched_periods(setup):
    _,client=setup
    one,two=book(client,"一号"),book(client,"二号")
    path=f"/projects/{one}/reader-feedback"
    base={"source":"授权试读组 · 阅读人数","permission":"已获授权",
          "period_start":"2026-10-01","period_end":"2026-10-07","starts":20,"completes":9}
    old=post(client,path,**base)
    assert old.status_code==201
    assert post(client,path,**base).json()==old.json()
    assert post(client,path,**dict(base,completes=10)).status_code==409
    assert post(client,path,**dict(base,completes=21)).status_code==422
    assert post(client,path,**dict(base,period_start="2026-10-14")).status_code==422
    assert post(client,path,**dict(base,period_end="2099-10-14")).status_code==422
    comment={"kind":"弃读","summary":"中段场景较长"}
    assert post(client,path,**dict(base,period_start="2026-10-08",period_end="2026-10-14",completes=12,
        comments=[comment])).status_code==201
    assert post(client,path,**dict(base,source="不同来源",period_start="2026-10-09",period_end="2026-10-15",
        comments=[{"kind":"期待","summary":"希望后续解释旧钟"}])).status_code==201
    assert post(client,path,**dict(base,source="评论摘要",starts=None,completes=None,comments=[comment])).status_code==201
    assert post(client,path,**dict(base,period_start="2026-10-15",period_end="2026-10-21",starts=None,
        completes=None,comments=[comment])).status_code==201
    overview=get(client,path)
    sources={row["source"]:row for row in overview["sources"]}
    main=sources[base["source"]]
    assert main["comment_snapshot_id"]!=main["metric_snapshot_id"]
    assert main["change"]["previous_id"]==old.json()["id"]
    assert round(main["change"]["value"],2)==0.15
    assert main["counts"]["弃读"]==1 and len(main["suggestions"])==1
    assert sources["不同来源"]["change"] is None
    assert sources["评论摘要"]["change"] is None
    assert get(client,f"/projects/{two}/reader-feedback")=={"snapshots":[],"sources":[]}
