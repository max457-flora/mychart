"""가짜 Notion(메모리)으로 전체 동기화를 검증: 최초 실행 생성 → 재실행 멱등 → 새 매매 반영."""
import itertools

import pytest

from mytrade import sync
from mytrade.notion_client import Notion

_ids = itertools.count(1)


def nid():
    return f"id{next(_ids):04d}"


def rt(s):
    return [{"plain_text": s, "type": "text", "text": {"content": s}}] if s else []


class Fake(Notion):
    def __init__(self):
        super().__init__("x")
        self.blocks = {}      # id -> block
        self.kids = {}        # id -> [child ids]
        self.dbs = {}         # id -> {"props": {name: {"type":...}}, "rows": [page...]}
        self.writes = []

    # --- 구성 도우미 ---
    def add_block(self, parent, b, after=None, bid=None):
        b = dict(b); b["id"] = bid or nid()
        self.blocks[b["id"]] = b
        lst = self.kids.setdefault(parent, [])
        if after:
            lst.insert(lst.index(after) + 1, b["id"])
        else:
            lst.append(b["id"])
        for c in b.get(b["type"], {}).get("children", []) if isinstance(b.get(b["type"]), dict) else []:
            self.add_block(b["id"], self._norm(c))
        return b

    @staticmethod
    def _norm(c):
        c = dict(c)
        inner = dict(c[c["type"]])
        if "rich_text" in inner:
            inner["rich_text"] = [{"plain_text": t["text"]["content"], **t} for t in inner["rich_text"]]
        if c["type"] == "table_row":
            inner["cells"] = [[{"plain_text": t["text"]["content"], **t} for t in cell] for cell in inner["cells"]]
        inner.pop("children", None) if c["type"] != "table" else None
        c[c["type"]] = inner
        return c

    # --- Notion 인터페이스 ---
    def list_children(self, bid):
        return [self.blocks[i] for i in self.kids.get(bid, [])]

    def query_database(self, db):
        return list(self.dbs[db]["rows"])

    def retrieve_database(self, db):
        return {"id": db, "properties": self.dbs[db]["props"]}

    def create_database(self, parent, title, props):
        db = nid()
        self.dbs[db] = {"props": {k: {"type": next(iter(v))} for k, v in props.items()}, "rows": []}
        self.add_block(parent, {"type": "child_database", "child_database": {"title": title}}, bid=db)
        self.writes.append("create_database")
        return {"id": db}

    def update_database(self, db, props):
        for k, v in props.items():
            if "name" in v:
                self.dbs[db]["props"][v["name"]] = self.dbs[db]["props"].pop(k)
            else:
                self.dbs[db]["props"][k] = {"type": next(iter(v))}
        self.writes.append("update_database")

    def _page_from(self, props):
        out = {}
        for k, v in props.items():
            if "title" in v:
                out[k] = {"title": [{"plain_text": t["text"]["content"]} for t in v["title"]]}
            elif "rich_text" in v:
                out[k] = {"rich_text": [{"plain_text": t["text"]["content"]} for t in v["rich_text"]]}
            else:
                out[k] = v
        return out

    def create_row(self, db, props):
        self.dbs[db]["rows"].append({"id": nid(), "url": "u", "created_time": "t", "properties": self._page_from(props)})
        self.writes.append("create_row")

    def update_row(self, pid, props):
        for db in self.dbs.values():
            for r in db["rows"]:
                if r["id"] == pid:
                    r["properties"].update(self._page_from(props))
        self.writes.append("update_row")

    def archive_row(self, pid):
        for db in self.dbs.values():
            db["rows"] = [r for r in db["rows"] if r["id"] != pid]
        self.writes.append("archive_row")

    def update_block(self, bid, payload):
        b = self.blocks[bid]
        t = b["type"]
        if t == "table_row":
            b[t]["cells"] = [[{"plain_text": x["text"]["content"]} for x in c] for c in payload["table_row"]["cells"]]
        else:
            b[t]["rich_text"] = [{"plain_text": x["text"]["content"]} for x in payload[t]["rich_text"]]
        self.writes.append("update_block")

    def delete_block(self, bid):
        for lst in self.kids.values():
            if bid in lst:
                lst.remove(bid)
        self.writes.append("delete_block")

    def append_children(self, parent, children, after=None):
        out = []
        for c in children:
            b = self.add_block(parent, self._norm(c), after=after)
            after = b["id"] if after else None
            out.append(b)
        self.writes.append("append_children")
        return out


def jpage(date, name, tk, side, qty, price, cat, diary, created):
    return {"id": nid(), "url": "u", "created_time": created, "properties": {
        "종목이름": {"title": [{"plain_text": name}]}, "날짜": {"date": {"start": date}},
        "티커": {"rich_text": [{"plain_text": tk}]}, "매수/매도": {"select": {"name": side}},
        "수량": {"number": qty}, "단가": {"number": price}, "분류": {"select": {"name": cat}},
        "사유": {"rich_text": [{"plain_text": "월 정기 적립식 매수"}]}, "매매일기": {"relation": [{"id": diary}]}}}


def dpage(title, date, text, created):
    return {"id": nid(), "url": "u", "created_time": created, "properties": {
        "제목": {"title": [{"plain_text": title}]}, "작성일": {"date": {"start": date}},
        "내용": {"rich_text": [{"plain_text": text}]}}}


def build():
    f = Fake()
    page = "PAGE"
    f.add_block(page, {"type": "paragraph", "paragraph": {"rich_text": rt("📅 작성일자 : old")}})
    f.add_block(page, {"type": "paragraph", "paragraph": {"rich_text": rt("💰 총평가금액 : old")}})
    f.add_block(page, {"type": "heading_2", "heading_2": {"rich_text": rt("📝 매매일기 (2026-09-15)")}})
    f.add_block(page, {"type": "paragraph", "paragraph": {"rich_text": rt("9월 글")}})
    f.add_block(page, {"type": "heading_3", "heading_3": {"rich_text": rt("📒 매매일지")}})
    f.add_block(page, f._norm({"type": "table", "table": {"table_width": 8, "has_column_header": True, "children": [
        {"type": "table_row", "table_row": {"cells": [[{"type": "text", "text": {"content": "x"}}]] * 8}}]}}))
    more = f.add_block(page, {"type": "child_page", "child_page": {"title": "more"}})
    d_old, d_new = nid(), nid()
    ddb, jdb = nid(), nid()
    f.dbs[ddb] = {"props": {}, "rows": []}
    f.dbs[jdb] = {"props": {}, "rows": []}
    for dbid, title in ((ddb, "매매일기"), (jdb, "매매일지")):
        f.add_block(page, {"type": "child_database", "child_database": {"title": title}}, bid=dbid)
    f.more_id = more["id"]
    d1 = dpage("매매일기 (2026-09-15)", "2026-09-15", "9월 글", "2026-09-15T01:00:00Z"); d1["id"] = d_old
    d2 = dpage("매매일기 (2026-10-06)", "2026-10-06", "10월 글", "2026-10-06T01:00:00Z"); d2["id"] = d_new
    f.dbs[ddb]["rows"] = [d1, d2]
    f.dbs[jdb]["rows"] = [
        jpage("2026-09-01", "TIGER 200", "102110", "매수", 5, 113089, "국내ETF", d_old, "2026-09-01T00:00:01Z"),
        jpage("2026-09-01", "ACE 나스닥", "367380", "매수", 15, 33640, "국내ETF-해외", d_old, "2026-09-01T00:00:02Z"),
        jpage("2026-10-06", "TIGER 200", "102110", "매수", 2, 111885, "국내ETF", d_new, "2026-10-06T00:00:01Z"),
    ]
    f.diary_db, f.journal_db, f.d_new = ddb, jdb, d_new
    return f


def texts(f, bid):
    return [sync.block_text(b) if b["type"] != "table" else [sync.row_texts(r) for r in f.list_children(b["id"])]
            for b in f.list_children(bid)]


def test_full_flow(monkeypatch):
    monkeypatch.setattr(sync, "fetch_prices", lambda tks: {"102110": 120000.0, "367380": None})
    f = build()
    before_diary = [dict(r) for r in f.dbs[f.diary_db]["rows"]]
    before_journal = [dict(r) for r in f.dbs[f.journal_db]["rows"]]

    sync.run(f, "PAGE")

    # 보유주식 DB 생성: 제목 열 이름 변경 + 모든 열 존재
    hdb = sync.find_child_db(f.list_children("PAGE"), "보유주식")
    assert hdb and set(f.dbs[hdb]["props"]) == {"종목이름", *sync.HOLDING_PROPS}
    rows = {sync.p_text(r, "티커"): r for r in f.dbs[hdb]["rows"]}
    avg = (5 * 113089 + 2 * 111885) / 7
    assert rows["102110"]["properties"]["보유수량"]["number"] == 7
    assert rows["102110"]["properties"]["매입가"]["number"] == round(avg, 2)
    assert rows["367380"]["properties"]["평가단가"]["number"] == 33640     # 현재가 없음 → 매입가 대체

    # 본문: 맨 위 두 줄 / 최근 일기만 / 보유주식 표는 기록 섹션 아래, DB 위
    kinds = [(b["type"], sync.block_text(b) if b["type"] != "table" and "rich_text" in b[b["type"]] else "")
             for b in f.list_children("PAGE")]
    order = [k[0] for k in kinds]
    assert order == ["paragraph", "paragraph", "heading_2", "paragraph", "heading_3", "table", "child_page",
                     "heading_2", "table", "child_database", "child_database", "child_database"]
    assert kinds[2][1] == "📝 매매일기 (2026-10-06)" and kinds[3][1] == "10월 글"
    main_tbl = f.list_children("PAGE")[5]["id"]
    assert [r[0] for r in [sync.row_texts(x) for x in f.list_children(main_tbl)]] == ["날짜", "2026-10-06"]
    assert "총평가금액" in kinds[1][1] and "₩" in kinds[1][1]
    assert "KST" in kinds[0][1]                       # 갱신 시각(KST) 포함

    # more 페이지: 최근 일기순
    heads = [t for t in texts(f, f.more_id) if isinstance(t, str) and t.startswith("📝")]
    assert heads == ["📝 매매일기 (2026-10-06)", "📝 매매일기 (2026-09-15)"]

    # 매매일기·매매일지 DB는 그대로
    assert f.dbs[f.diary_db]["rows"] == before_diary and f.dbs[f.journal_db]["rows"] == before_journal

    # 재실행: 표 블록이 지워지거나 새로 생기지 않고 (멱등)
    block_ids = list(f.kids["PAGE"]); hold_tbl = f.list_children("PAGE")[8]["id"]
    f.writes.clear()
    sync.run(f, "PAGE")
    assert f.kids["PAGE"] == block_ids and "create_database" not in f.writes
    assert "delete_block" not in f.writes and f.list_children("PAGE")[8]["id"] == hold_tbl


def test_new_sell_updates_holdings_and_removes_zero(monkeypatch):
    monkeypatch.setattr(sync, "fetch_prices", lambda tks: {t: 100000.0 for t in tks})
    f = build()
    sync.run(f, "PAGE")
    hdb = sync.find_child_db(f.list_children("PAGE"), "보유주식")
    hold_tbl = f.list_children("PAGE")[8]["id"]
    # 367380 전량 매도 + 새 일기/일지 없이 매도만 추가
    f.dbs[f.journal_db]["rows"].append(
        jpage("2026-10-07", "ACE 나스닥", "367380", "매도", 15, 40000, "국내ETF-해외", f.d_new, "2026-10-07T00:00:00Z"))
    sync.run(f, "PAGE")
    tickers = [sync.p_text(r, "티커") for r in f.dbs[hdb]["rows"]]
    assert tickers == ["102110"]                       # 0주가 된 종목 행 제거
    body = [sync.row_texts(r)[1] for r in f.list_children(hold_tbl)]
    assert body == ["티커", "102110"] and f.list_children("PAGE")[8]["id"] == hold_tbl
