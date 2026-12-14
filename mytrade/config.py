import os
from dataclasses import dataclass

DEFAULT_PAGE_ID = "43638b6a981681009ca6cbc93e96a911"  # My Trading Log


@dataclass
class Config:
    token: str
    page_id: str
    dry_run: bool = False


def load(dry_run: bool = False) -> Config:
    token = os.environ.get("NOTION_TOKEN", "").strip()
    if not token:
        raise SystemExit("환경변수 NOTION_TOKEN 이 필요합니다. (README 참고)")
    page_id = os.environ.get("NOTION_PAGE_ID", "").strip() or DEFAULT_PAGE_ID
    return Config(token=token, page_id=page_id, dry_run=dry_run)
