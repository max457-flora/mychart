"""시간 표기는 모두 한국 표준시(KST, UTC+9) 기준."""
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")
WEEKDAYS = "월화수목금토일"


def now_kst() -> datetime:
    return datetime.now(KST)


def fmt_korean_date(dt: datetime) -> str:
    dt = dt.astimezone(KST)
    return f"{dt.year}년 {dt.month}월 {dt.day}일 ({WEEKDAYS[dt.weekday()]})"


def fmt_korean_datetime(dt: datetime) -> str:
    dt = dt.astimezone(KST)
    return f"{fmt_korean_date(dt)} {dt:%H:%M} KST"


def fmt_timestamp(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def kst_log_converter(ts: float):
    """logging.Formatter.converter 용: 로그 시각을 KST로 표기."""
    return datetime.fromtimestamp(ts, KST).timetuple()
