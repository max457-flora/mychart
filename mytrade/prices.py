"""평가단가(현재가) 조회: FinanceDataReader 의 최신 종가.

가격 = 최근 거래일의 Close. 조회 실패 시 None → 호출 측에서 직전 평가단가 → 매입가 순으로 대체한다.
(pip 패키지명은 finance-datareader, import 이름은 FinanceDataReader)
"""
import logging
from datetime import timedelta

from .kst import now_kst

log = logging.getLogger("mytrade.prices")


def fetch_price_fdr(ticker: str) -> float:
    import FinanceDataReader as fdr  # 지연 import: 설치되지 않은 환경(테스트)에서도 다른 코드는 동작

    start = (now_kst() - timedelta(days=14)).strftime("%Y-%m-%d")   # 휴장일 대비 최근 2주
    df = fdr.DataReader(ticker, start)
    if df is None or df.empty:
        raise ValueError("조회된 가격 데이터가 없습니다")
    return float(df["Close"].dropna().iloc[-1])


def fetch_prices(tickers, fetcher=fetch_price_fdr):
    out = {}
    for tk in tickers:
        try:
            out[tk] = fetcher(tk)
        except Exception as e:  # noqa: BLE001 - 네트워크/형식 오류는 경고 후 대체
            log.warning("현재가 조회 실패 %s: %s", tk, e)
            out[tk] = None
    return out
