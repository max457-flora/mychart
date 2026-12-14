import argparse
import logging

from . import config
from .kst import kst_log_converter
from .notion_client import Notion
from .sync import run


def main():
    ap = argparse.ArgumentParser(prog="mytrade", description="My Trading Log 자동 동기화")
    ap.add_argument("--dry-run", action="store_true", help="Notion에 쓰지 않고 읽기만 하며 계획을 출력")
    args = ap.parse_args()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S KST")
    fmt.converter = kst_log_converter
    h = logging.StreamHandler()
    h.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[h])
    cfg = config.load(dry_run=args.dry_run)
    run(Notion(cfg.token, dry_run=cfg.dry_run), cfg.page_id)


if __name__ == "__main__":
    main()
