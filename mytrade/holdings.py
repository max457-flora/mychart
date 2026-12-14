"""보유주식 계산 로직 (순수 함수, 네트워크 없음).

규칙
- 매수: 기존 종목이면 수량 가산 + 매입가를 수량 가중평균으로 재계산, 신규 종목이면 새 행.
- 매도: 보유수량에서 매도수량 차감. 0이 되면 제거. 매입가는 매도로 변경하지 않음.
- 매매일지 전체를 (날짜, 생성시각) 순으로 처음부터 재생(replay)하므로 몇 번을 실행해도 결과가 같다(멱등).
"""
from dataclasses import dataclass
from typing import Optional

BUY, SELL = "매수", "매도"
EPS = 1e-9


@dataclass(frozen=True)
class Trade:
    date: str            # YYYY-MM-DD
    created: str         # Notion created_time (같은 날짜 내 순서 결정)
    name: str
    ticker: str
    side: str            # 매수 / 매도
    qty: float
    price: float
    category: str
    reason: str = ""
    diary_ids: tuple = ()


@dataclass
class Position:
    name: str
    ticker: str
    category: str
    qty: float
    avg_price: float     # 매입가: 1주당 매입단가(가중평균)


@dataclass
class Row:
    name: str
    ticker: str
    eval_amount: float   # 평가금액 = 보유수량 × 평가단가
    profit: float        # 수익 = 평가금액 − 보유수량 × 매입가
    profit_rate: float   # 수익률 = 수익 ÷ (매입가 × 보유수량) × 100  (4.76 = 4.76%)
    qty: float
    avg_price: float     # 매입가
    price: float         # 평가단가: 현재 조회된 1주당 가격
    category: str


def apply_trades(trades):
    """-> (positions: dict[ticker, Position], warnings: list[str])"""
    positions: dict = {}
    warnings: list = []
    for t in sorted(trades, key=lambda x: (x.date, x.created)):
        pos = positions.get(t.ticker)
        if t.side == BUY:
            if pos is None:
                positions[t.ticker] = Position(t.name, t.ticker, t.category, t.qty, t.price)
            else:
                total = pos.qty + t.qty
                pos.avg_price = (pos.qty * pos.avg_price + t.qty * t.price) / total
                pos.qty = total
                pos.name, pos.category = t.name, t.category
        elif t.side == SELL:
            if pos is None:
                warnings.append(f"{t.date} {t.name}({t.ticker}) 매도: 보유 내역이 없어 무시합니다.")
                continue
            sell = t.qty
            if sell > pos.qty + EPS:
                warnings.append(
                    f"{t.date} {t.name}({t.ticker}) 매도 {t.qty:g}주가 보유 {pos.qty:g}주보다 많아 보유수량만큼만 차감합니다."
                )
                sell = pos.qty
            pos.qty -= sell                      # 매입가는 변경하지 않는다
            if pos.qty <= EPS:
                del positions[t.ticker]           # 0주가 되면 행 제거
        else:
            warnings.append(f"{t.date} {t.name}: 알 수 없는 구분 '{t.side}' 은(는) 무시합니다.")
    return positions, warnings


def value_positions(positions, prices):
    """prices: dict[ticker, float|None]. 현재가 없으면 매입가로 대체(수익 0)."""
    rows = []
    for pos in positions.values():
        price: Optional[float] = prices.get(pos.ticker)
        if price is None:
            price = pos.avg_price
        cost = pos.qty * pos.avg_price
        eval_amount = pos.qty * price
        profit = eval_amount - cost
        rate = profit / cost * 100 if cost else 0.0
        rows.append(Row(pos.name, pos.ticker, eval_amount, profit, rate,
                        pos.qty, pos.avg_price, price, pos.category))
    return rows


def totals(rows):
    """-> (총평가금액, 총수익, 총수익률). 총수익률 = 총수익 ÷ 총매입금액(매입가×보유수량의 합) × 100"""
    ev = sum(r.eval_amount for r in rows)
    pr = sum(r.profit for r in rows)
    cost = sum(r.qty * r.avg_price for r in rows)
    return ev, pr, (pr / cost * 100 if cost else 0.0)


# ---------- 표시 형식 ----------
def qty_str(q: float) -> str:
    return f"{int(round(q))}" if abs(q - round(q)) < EPS else f"{q:g}"


def won(n: float) -> str:
    return f"{int(round(n)):,}원"


def signed_won(n: float) -> str:
    v = int(round(n))
    return f"{'+' if v > 0 else '-' if v < 0 else ''}{abs(v):,}원"


def pct(rate: float) -> str:
    """rate 는 이미 ×100 된 퍼센트 값 (4.76 → '+4.76%')."""
    v = round(rate, 2)
    return f"{'+' if v > 0 else ''}{v:.2f}%"


HOLDING_HEADER = ["종목이름", "티커", "평가금액", "수익", "수익률", "보유수량", "매입가", "평가단가", "분류"]


def holding_cells(r: Row):
    return [r.name, r.ticker, won(r.eval_amount), signed_won(r.profit), pct(r.profit_rate),
            f"{qty_str(r.qty)}주", won(r.avg_price), won(r.price), r.category]


JOURNAL_HEADER = ["날짜", "종목이름", "티커", "매수/매도", "수량", "단가", "분류", "사유"]


def journal_cells(t: Trade):
    return [t.date, t.name, t.ticker, t.side, f"{qty_str(t.qty)}주", won(t.price), t.category, t.reason]


def plan_rows(existing, desired):
    """표 행 갱신 계획: 블록 자체는 지우지 않고 행 내용만 맞춘다.
    existing/desired: list[list[str]] (헤더 포함). -> (updates[(i,row)], appends[row], deletes[i])"""
    n = min(len(existing), len(desired))
    updates = [(i, desired[i]) for i in range(n) if list(existing[i]) != list(desired[i])]
    appends = [list(r) for r in desired[n:]]
    deletes = list(range(n, len(existing)))
    return updates, appends, deletes
