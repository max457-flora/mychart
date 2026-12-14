"""Notion REST API 최소 클라이언트 (표준 라이브러리만 사용).

안전장치: protect()로 지정한 DB(매매일기·매매일지)에는 어떤 쓰기(POST/PATCH/DELETE)도 하지 못한다.
조회용 query(POST .../query)만 허용된다.
"""
import json
import logging
import time
import urllib.error
import urllib.request

log = logging.getLogger("mytrade.notion")
API = "https://api.notion.com/v1"
VERSION = "2022-06-28"


class NotionError(Exception):
    def __init__(self, status, body):
        super().__init__(f"Notion API {status}: {body[:500]}")
        self.status = status


def norm_id(s: str) -> str:
    return s.replace("-", "").lower()


class Notion:
    def __init__(self, token: str, dry_run: bool = False):
        self.token = token
        self.dry_run = dry_run
        self._protected = set()
        self._last = 0.0

    # ----- 보호 -----
    def protect(self, *db_ids):
        self._protected.update(norm_id(i) for i in db_ids if i)

    def _guard(self, path, body):
        blob = norm_id(path + json.dumps(body or {}, ensure_ascii=False))
        for pid in self._protected:
            if pid in blob:
                raise PermissionError(f"읽기 전용 DB({pid})에는 쓸 수 없습니다: {path}")

    # ----- 저수준 -----
    def _request(self, method, path, body=None, write=False):
        if write:
            self._guard(path, body)
            if self.dry_run:
                log.info("[dry-run] %s %s", method, path)
                return {"id": "dry-run", "results": []}
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Notion-Version": VERSION,
                   "Content-Type": "application/json"}
        for attempt in range(5):
            gap = 0.35 - (time.monotonic() - self._last)  # Notion 평균 3 req/s 제한
            if gap > 0:
                time.sleep(gap)
            req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self._last = time.monotonic()
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                self._last = time.monotonic()
                if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(float(e.headers.get("Retry-After", 2 ** attempt)))
                    continue
                raise NotionError(e.code, e.read().decode(errors="replace")) from None
            except urllib.error.URLError:
                if attempt < 4:
                    time.sleep(2 ** attempt)
                    continue
                raise

    # ----- 읽기 -----
    def query_database(self, db_id):
        out, cursor = [], None
        while True:
            body = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            r = self._request("POST", f"/databases/{db_id}/query", body)  # 조회 전용
            out += r["results"]
            if not r.get("has_more"):
                return out
            cursor = r["next_cursor"]

    def list_children(self, block_id):
        out, cursor = [], None
        while True:
            q = "?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
            r = self._request("GET", f"/blocks/{block_id}/children{q}")
            out += r["results"]
            if not r.get("has_more"):
                return out
            cursor = r["next_cursor"]

    def retrieve_database(self, db_id):
        return self._request("GET", f"/databases/{db_id}")

    # ----- 쓰기 (보유주식 DB / 페이지 본문 전용) -----
    def create_database(self, parent_page_id, title, properties):
        body = {"parent": {"type": "page_id", "page_id": parent_page_id}, "is_inline": True,
                "title": [{"type": "text", "text": {"content": title}}], "properties": properties}
        return self._request("POST", "/databases", body, write=True)

    def update_database(self, db_id, properties):
        return self._request("PATCH", f"/databases/{db_id}", {"properties": properties}, write=True)

    def create_row(self, db_id, properties):
        body = {"parent": {"database_id": db_id}, "properties": properties}
        return self._request("POST", "/pages", body, write=True)

    def update_row(self, page_id, properties):
        return self._request("PATCH", f"/pages/{page_id}", {"properties": properties}, write=True)

    def archive_row(self, page_id):
        return self._request("PATCH", f"/pages/{page_id}", {"archived": True}, write=True)

    def update_block(self, block_id, payload):
        return self._request("PATCH", f"/blocks/{block_id}", payload, write=True)

    def delete_block(self, block_id):
        return self._request("DELETE", f"/blocks/{block_id}", write=True)

    def append_children(self, block_id, children, after=None):
        """children 을 100개씩 나눠 추가. 생성된 블록 목록을 반환."""
        created = []
        for i in range(0, len(children), 100):
            body = {"children": children[i:i + 100]}
            if after:
                body["after"] = after
            r = self._request("PATCH", f"/blocks/{block_id}/children", body, write=True)
            res = r.get("results", [])
            created += res
            if after and res:
                after = res[-1]["id"]
        return created
