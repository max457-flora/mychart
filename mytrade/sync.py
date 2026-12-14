"""매매일기·매매일지 DB(읽기 전용) → 보유주식 DB/표 + 페이지 본문 동기화."""
import logging

from . import holdings as H
from .kst import fmt_korean_datetime, fmt_timestamp, now_kst
from .prices import fetch_prices

log = logging.getLogger("mytrade.sync")

HOLDINGS_TITLE = "보유주식"
HOLDINGS_HEADING = "💼 보유주식"
CATEGORIES = ["국내종목", "국내ETF", "해외종목", "국내ETF-해외", "해외ETF"]
HOLDING_PROPS = {
    "티커": {"rich_text": {}},
    "평가금액": {"number": {"format": "won"}},
    "수익": {"number": {"format": "won"}},
    "수익률": {"number": {"format": "number"}},   # 값 자체가 퍼센트(4.76 = 4.76%)
    "보유수량": {"number": {"format": "number"}},
    "매입가": {"number": {"format": "won"}},
    "평가단가": {"number": {"format": "won"}},
    "분류": {"select": {"options": [{"name": c} for c in CATEGORIES]}},
}
TITLE_NAME = "종목이름"


# ---------- 속성/블록 읽기 헬퍼 ----------
def p_title(page, name):
    return "".join(t["plain_text"] for t in page["properties"].get(name, {}).get("title", []))


def p_text(page, name):
    return "".join(t["plain_text"] for t in page["properties"].get(name, {}).get("rich_text", []))


def p_num(page, name):
    return page["properties"].get(name, {}).get("number")


def p_sel(page, name):
    s = page["properties"].get(name, {}).get("select")
    return s["name"] if s else None


def p_date(page, name):
    d = page["properties"].get(name, {}).get("date")
    return d["start"][:10] if d and d.get("start") else None


def p_rel(page, name):
    return tuple(r["id"] for r in page["properties"].get(name, {}).get("relation", []))


def block_text(b):
    return "".join(t["plain_text"] for t in b[b["type"]].get("rich_text", []))


def row_texts(row):
    return ["".join(t["plain_text"] for t in cell) for cell in row["table_row"]["cells"]]


def find_child_db(blocks, title):
    for b in blocks:
        if b["type"] == "child_database" and b["child_database"]["title"] == title:
            return b["id"]
    return None


# ---------- 블록 빌더 ----------
def rt(text, bold=False):
    if not text:
        return []
    out = []
    for i in range(0, len(text), 1900):  # rich_text 한 조각은 2000자 제한
        item = {"type": "text", "text": {"content": text[i:i + 1900]}}
        if bold:
            item["annotations"] = {"bold": True}
        out.append(item)
    return out


def cells_payload(row):
    return [rt(str(c)) for c in row]


def row_block(row):
    return {"object": "block", "type": "table_row", "table_row": {"cells": cells_payload(row)}}


def table_block(header, rows):
    return {"object": "block", "type": "table", "table": {
        "table_width": len(header), "has_column_header": True, "has_row_header": False,
        "children": [row_block(header)] + [row_block(r) for r in rows]}}


def build_block(d):
    if d["type"] == "table":
        return table_block(d["header"], d["rows"])
    return {"object": "block", "type": d["type"], d["type"]: {"rich_text": rt(d["text"])}}


# ---------- 표(행 내용만 갱신) ----------
def sync_table(notion, table_id, header, rows):
    """표 블록은 그대로 두고 행 내용만 갱신한다 (행 추가/삭제 포함, 표 자체는 삭제하지 않음)."""
    existing = notion.list_children(table_id)
    updates, appends, deletes = H.plan_rows([row_texts(r) for r in existing], [header] + rows)
    for i, row in updates:
        notion.update_block(existing[i]["id"], {"table_row": {"cells": cells_payload(row)}})
    for i in deletes:
        notion.delete_block(existing[i]["id"])
    if appends:
        notion.append_children(table_id, [row_block(r) for r in appends])
    if updates or appends or deletes:
        log.info("표 갱신: 수정 %d · 추가 %d · 삭제 %d", len(updates), len(appends), len(deletes))


def sync_blocks(notion, parent_id, existing, desired, resize):
    """existing 블록들을 desired 와 위치별로 맞춘다. 같은 종류 블록은 내용만 수정(표는 행만 수정).
    resize=True(더보기 페이지)면 부족분 추가/초과분 삭제, False(본문 섹션)면 구조가 다를 때 경고만 한다."""
    for i, d in enumerate(desired):
        if i < len(existing) and existing[i]["type"] == d["type"]:
            b = existing[i]
            if d["type"] == "table":
                sync_table(notion, b["id"], d["header"], d["rows"])
            elif block_text(b) != d["text"]:
                notion.update_block(b["id"], {d["type"]: {"rich_text": rt(d["text"])}})
        elif i < len(existing) and not resize:
            log.warning("본문 구조가 예상과 달라 %d번째 블록을 건너뜁니다.", i)
        elif i < len(existing):  # 종류가 달라진 경우: 이후를 지우고 다시 채움
            for b in existing[i:]:
                notion.delete_block(b["id"])
            notion.append_children(parent_id, [build_block(x) for x in desired[i:]])
            return
        elif resize:
            notion.append_children(parent_id, [build_block(x) for x in desired[i:]])
            return
        else:
            log.warning("본문에 %s 블록이 없어 건너뜁니다.", d["type"])
    if resize:
        for b in existing[len(desired):]:
            notion.delete_block(b["id"])


# ---------- 읽기 전용 데이터 로드 ----------
def read_trades(notion, journal_db):
    trades = []
    for pg in notion.query_database(journal_db):
        date, side = p_date(pg, "날짜"), p_sel(pg, "매수/매도")
        qty, price = p_num(pg, "수량"), p_num(pg, "단가")
        ticker = p_text(pg, "티커").strip()
        if not (date and side and qty is not None and price is not None and ticker):
            log.warning("필수 값이 비어 있는 매매일지를 건너뜁니다: %s", pg["url"])
            continue
        trades.append(H.Trade(date, pg["created_time"], p_title(pg, "종목이름"), ticker, side, qty, price,
                              p_sel(pg, "분류") or "", p_text(pg, "사유"), p_rel(pg, "매매일기")))
    return trades


def read_diaries(notion, diary_db):
    out = []
    for pg in notion.query_database(diary_db):
        out.append({"id": pg["id"], "title": p_title(pg, "제목"), "date": p_date(pg, "작성일") or "",
                    "created": pg["created_time"], "text": p_text(pg, "내용")})
    out.sort(key=lambda d: (d["date"], d["created"]), reverse=True)  # 최근 매매일기순
    return out


def diary_blocks(diary, trades):
    mine = sorted((t for t in trades if diary["id"] in t.diary_ids), key=lambda t: (t.date, t.created))
    return [
        {"type": "heading_2", "text": f"📝 {diary['title']}"},
        {"type": "paragraph", "text": diary["text"]},
        {"type": "heading_3", "text": "📒 매매일지"},
        {"type": "table", "header": H.JOURNAL_HEADER, "rows": [H.journal_cells(t) for t in mine]},
    ]


# ---------- 보유주식 DB ----------
def ensure_holdings_db(notion, page_id, top_blocks):
    db_id = find_child_db(top_blocks, HOLDINGS_TITLE)
    if db_id is None:
        log.info("보유주식 데이터베이스가 없어 새로 생성합니다.")
        props = {"Name": {"title": {}}, **HOLDING_PROPS}   # 기본 제목 열은 'Name' 으로 만든다
        created = notion.create_database(page_id, HOLDINGS_TITLE, props)
        db_id = created["id"]
        if notion.dry_run:
            return None
    verify_schema(notion, db_id)
    return db_id


def verify_schema(notion, db_id):
    """생성 직후(및 매 실행마다) 열이 다 있는지 확인하고, 빠진 열은 채운다.
    '종목이름'은 새로 추가하지 않고 기본 제목 열의 이름을 바꾼다."""
    db = notion.retrieve_database(db_id)
    props = db.get("properties", {})
    title_key = next((k for k, v in props.items() if v["type"] == "title"), None)
    patch = {}
    if title_key and title_key != TITLE_NAME:
        patch[title_key] = {"name": TITLE_NAME}
    patch.update({k: v for k, v in HOLDING_PROPS.items() if k not in props})
    if patch:
        log.info("보유주식 DB 열 보정: %s", ", ".join(patch))
        notion.update_database(db_id, patch)
        again = notion.retrieve_database(db_id).get("properties", {})
        missing = [k for k in [TITLE_NAME, *HOLDING_PROPS] if k not in again]
        if missing and not notion.dry_run:
            raise RuntimeError(f"보유주식 DB에 열을 만들지 못했습니다: {missing}")


def row_properties(r):
    return {
        TITLE_NAME: {"title": rt(r.name)},
        "티커": {"rich_text": rt(r.ticker)},
        "평가금액": {"number": round(r.eval_amount)},
        "수익": {"number": round(r.profit)},
        "수익률": {"number": round(r.profit_rate, 4)},
        "보유수량": {"number": round(r.qty, 6)},
        "매입가": {"number": round(r.avg_price, 2)},
        "평가단가": {"number": round(r.price, 2)},
        "분류": {"select": {"name": r.category}} if r.category else {"select": None},
    }


def sync_holdings_db(notion, db_id, rows):
    existing = {}
    for pg in notion.query_database(db_id):
        tk = p_text(pg, "티커").strip()
        if tk in existing:                       # 중복 행 정리
            notion.archive_row(pg["id"])
        else:
            existing[tk] = pg
    keep = {r.ticker for r in rows}
    for r in rows:
        props = row_properties(r)
        if r.ticker in existing:
            notion.update_row(existing[r.ticker]["id"], props)
        else:
            notion.create_row(db_id, props)
    for tk, pg in existing.items():              # 0주가 되어 사라진 종목
        if tk not in keep:
            notion.archive_row(pg["id"])


def stored_prices(notion, db_id):
    """조회 실패 시 대체용: 직전에 저장된 평가단가."""
    out = {}
    for pg in notion.query_database(db_id):
        v = p_num(pg, "평가단가")
        if v is not None:
            out[p_text(pg, "티커").strip()] = v
    return out


# ---------- 페이지 본문 ----------
def top_lines(rows):
    ev, profit, rate = H.totals(rows)
    sign = "+" if profit > 0 else "-" if profit < 0 else ""
    l1 = [("📅 작성일자", True), (f" : {fmt_korean_datetime(now_kst())}", False)]   # 갱신 시각(KST)
    l2 = [("💰 총평가금액", True), (f" : ₩{int(round(ev)):,}　|　", False),
          ("📊 총수익", True), (f" : {sign}₩{abs(int(round(profit))):,}　|　", False),
          ("🔥 총수익률", True), (f" : {H.pct(rate)}", False)]
    return l1, l2


def update_top_lines(notion, blocks, rows):
    l1, l2 = top_lines(rows)
    for prefix, parts in (("📅 작성일자", l1), ("💰 총평가금액", l2)):
        b = next((x for x in blocks if x["type"] == "paragraph" and block_text(x).startswith(prefix)), None)
        if b is None:
            log.warning("맨 위 줄 '%s' 을(를) 찾지 못했습니다.", prefix)
            continue
        if block_text(b) != "".join(t for t, _ in parts):
            notion.update_block(b["id"], {"paragraph": {"rich_text": [
                {"type": "text", "text": {"content": t}, **({"annotations": {"bold": True}} if bold else {})}
                for t, bold in parts]}})


def locate_sections(blocks):
    i_diary = next((i for i, b in enumerate(blocks)
                    if b["type"] == "heading_2" and block_text(b).startswith("📝 매매일기")), None)
    if i_diary is None:
        return None, None, None
    i_end = next((i for i in range(i_diary + 1, len(blocks))
                  if blocks[i]["type"] in ("child_page", "child_database")
                  or (blocks[i]["type"] == "heading_2" and block_text(blocks[i]) == HOLDINGS_HEADING)),
                 len(blocks))
    i_more = next((i for i in range(i_diary, len(blocks)) if blocks[i]["type"] == "child_page"), None)
    return i_diary, i_end, i_more


def ensure_holdings_table(notion, page_id, blocks, rows, i_end, i_more):
    """처음 한 번만 제목+표를 만들고, 이후에는 표 안의 행 내용만 갱신한다."""
    rows_cells = [H.holding_cells(r) for r in rows]
    h = next((i for i, b in enumerate(blocks)
              if b["type"] == "heading_2" and block_text(b) == HOLDINGS_HEADING), None)
    if h is not None:
        nxt = blocks[h + 1] if h + 1 < len(blocks) else None
        if nxt is not None and nxt["type"] == "table":
            sync_table(notion, nxt["id"], H.HOLDING_HEADER, rows_cells)
            return
        anchor = blocks[h]["id"]
        notion.append_children(page_id, [table_block(H.HOLDING_HEADER, rows_cells)], after=anchor)
        return
    # 기록 섹션(매매일기·매매일지·more 링크)보다 아래, 데이터베이스보다 위에 만든다
    anchor_idx = i_more if i_more is not None else i_end - 1
    log.info("본문에 '%s' 제목과 표를 새로 만듭니다.", HOLDINGS_HEADING)
    notion.append_children(page_id, [
        {"object": "block", "type": "heading_2", "heading_2": {"rich_text": rt(HOLDINGS_HEADING)}},
        table_block(H.HOLDING_HEADER, rows_cells)], after=blocks[anchor_idx]["id"])


def rebuild_more_page(notion, more_id, diaries, trades):
    desired = []
    for d in diaries:
        desired += diary_blocks(d, trades)
    sync_blocks(notion, more_id, notion.list_children(more_id), desired, resize=True)


# ---------- 진입점 ----------
def run(notion, page_id):
    log.info("동기화 시작 (%s)", fmt_timestamp(now_kst()))
    top = notion.list_children(page_id)
    diary_db, journal_db = find_child_db(top, "매매일기"), find_child_db(top, "매매일지")
    if not (diary_db and journal_db):
        raise SystemExit("페이지에서 매매일기/매매일지 데이터베이스를 찾지 못했습니다.")
    notion.protect(diary_db, journal_db)          # 이후 이 두 DB에는 쓰기 불가

    trades = read_trades(notion, journal_db)
    diaries = read_diaries(notion, diary_db)
    positions, warns = H.apply_trades(trades)
    for w in warns:
        log.warning(w)

    holdings_db = ensure_holdings_db(notion, page_id, top)
    fallback = stored_prices(notion, holdings_db) if holdings_db else {}
    prices = fetch_prices(list(positions))
    for tk, v in prices.items():
        if v is None:
            prices[tk] = fallback.get(tk)         # 없으면 value_positions 가 매입가로 대체
    rows = H.value_positions(positions, prices)

    if holdings_db:
        sync_holdings_db(notion, holdings_db, rows)

    top = notion.list_children(page_id)           # DB 생성 후 블록 목록 다시 읽기
    update_top_lines(notion, top, rows)
    i_diary, i_end, i_more = locate_sections(top)
    if i_diary is None:
        log.warning("본문에서 매매일기 섹션을 찾지 못해 본문 동기화를 건너뜁니다.")
        return
    if diaries:                                   # My Trading Log 에는 최근 매매일기만
        sync_blocks(notion, page_id, top[i_diary:i_end], diary_blocks(diaries[0], trades), resize=False)
    ensure_holdings_table(notion, page_id, top, rows, i_end, i_more)
    if i_more is not None:
        rebuild_more_page(notion, top[i_more]["id"], diaries, trades)
    else:
        log.warning("more 페이지를 찾지 못해 전체 목록 갱신을 건너뜁니다.")
    log.info("동기화 완료: 보유 %d종목", len(rows))
