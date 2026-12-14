import pytest

from mytrade import holdings as H
from mytrade.kst import fmt_korean_date, KST
from mytrade.notion_client import Notion
from datetime import datetime, timezone


def T(date, name, tk, side, qty, price, cat="국내ETF", created=None):
    return H.Trade(date, created or date + "T00:00:00Z", name, tk, side, qty, price, cat)


def test_buy_weighted_average_and_new_row():
    pos, w = H.apply_trades([
        T("2026-09-01", "TIGER 200", "102110", "매수", 5, 113089),
        T("2026-10-06", "TIGER 200", "102110", "매수", 2, 111885),
        T("2026-10-06", "ACE", "367380", "매수", 6, 31845),
    ])
    p = pos["102110"]
    assert p.qty == 7
    assert p.avg_price == pytest.approx((5 * 113089 + 2 * 111885) / 7)
    assert pos["367380"].qty == 6 and not w


def test_sell_reduces_qty_keeps_avg_and_removes_at_zero():
    pos, _ = H.apply_trades([
        T("2026-09-01", "A", "111", "매수", 10, 1000),
        T("2026-09-02", "A", "111", "매수", 10, 2000),
        T("2026-09-03", "A", "111", "매도", 5, 5000),
    ])
    assert pos["111"].qty == 15 and pos["111"].avg_price == pytest.approx(1500)
    pos, _ = H.apply_trades([T("2026-09-01", "A", "111", "매수", 10, 1000),
                             T("2026-09-03", "A", "111", "매도", 10, 5000)])
    assert pos == {}


def test_rebuy_after_zero_starts_fresh():
    pos, _ = H.apply_trades([T("2026-09-01", "A", "1", "매수", 1, 100), T("2026-09-02", "A", "1", "매도", 1, 150),
                             T("2026-09-03", "A", "1", "매수", 2, 300)])
    assert pos["1"].qty == 2 and pos["1"].avg_price == 300


def test_order_independent_of_input_order_and_idempotent():
    a = [T("2026-09-01", "A", "1", "매수", 2, 100), T("2026-09-02", "A", "1", "매도", 1, 150)]
    assert H.apply_trades(a)[0]["1"].qty == H.apply_trades(list(reversed(a)))[0]["1"].qty == 1
    assert H.apply_trades(a)[0]["1"].qty == H.apply_trades(a)[0]["1"].qty


def test_oversell_and_unknown_sell_warn():
    pos, w = H.apply_trades([T("2026-09-01", "A", "1", "매수", 1, 100), T("2026-09-02", "A", "1", "매도", 5, 100),
                             T("2026-09-03", "B", "2", "매도", 1, 100)])
    assert pos == {} and len(w) == 2


def test_valuation_and_totals():
    pos, _ = H.apply_trades([T("2026-09-01", "A", "1", "매수", 10, 1000), T("2026-09-01", "B", "2", "매수", 5, 2000)])
    rows = H.value_positions(pos, {"1": 1100, "2": None})   # B는 현재가 없음 → 매입가 대체
    a, b = rows
    assert a.eval_amount == 11000 and a.profit == 1000 and a.profit_rate == pytest.approx(10.0)
    assert b.profit == 0 and b.price == 2000
    ev, pr, rate = H.totals(rows)
    assert (ev, pr) == (21000, 1000) and rate == pytest.approx(1000 / 20000 * 100)


def test_formats():
    assert H.signed_won(2380000) == "+2,380,000원" and H.signed_won(-5) == "-5원" and H.signed_won(0) == "0원"
    assert H.pct(4.76) == "+4.76%" and H.pct(-6.26) == "-6.26%" and H.pct(0) == "0.00%"
    assert H.qty_str(5.0) == "5" and H.qty_str(0.5) == "0.5"


def test_plan_rows_keeps_block_updates_only_changed():
    ex = [["h"], ["a", "1"], ["b", "2"]]
    u, ap, d = H.plan_rows(ex, [["h"], ["a", "1"], ["b", "9"], ["c", "3"]])
    assert u == [(2, ["b", "9"])] and ap == [["c", "3"]] and d == []
    u, ap, d = H.plan_rows(ex, [["h"]])
    assert u == [] and ap == [] and d == [1, 2]


def test_kst_datetime_and_prices_fallback():
    from mytrade.kst import fmt_korean_datetime
    from mytrade.prices import fetch_prices
    dt = datetime(2026, 12, 14, 10, 30, tzinfo=timezone.utc)      # UTC 10:30 = KST 19:30
    assert fmt_korean_datetime(dt) == "2026년 12월 14일 (월) 19:30 KST"
    def f(tk):
        if tk == "bad":
            raise RuntimeError("x")
        return 1.5
    assert fetch_prices(["ok", "bad"], fetcher=f) == {"ok": 1.5, "bad": None}


def test_config_empty_secret_uses_default(monkeypatch=None):
    import os
    from mytrade import config
    os.environ["NOTION_TOKEN"] = "t"; os.environ["NOTION_PAGE_ID"] = ""
    assert config.load().page_id == config.DEFAULT_PAGE_ID


def test_kst_date():
    dt = datetime(2026, 12, 13, 16, 0, tzinfo=timezone.utc)   # UTC 16:00 = KST 다음날 01:00 (월요일)
    assert fmt_korean_date(dt) == "2026년 12월 14일 (월)"


def test_protected_db_is_never_written():
    n = Notion("x")
    n.protect("43638b6a-9816-81fa-a75d-000b614e61d4")
    with pytest.raises(PermissionError):
        n.update_row("43638b6a981681faa75d000b614e61d4", {})            # 경로에 보호 ID
    with pytest.raises(PermissionError):
        n.create_row("43638b6a-9816-81fa-a75d-000b614e61d4", {})        # 보호 DB에 행 생성
