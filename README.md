# mytrade (private)

일기·매매기록·보유주식 데이터를 관리하는 프로그램 저장소.
Notion **My Trading Log** 페이지를 **매매일기·매매일지 데이터베이스와 항상 일치**하도록 자동 갱신한다.
Python 3.10+ , 외부 패키지는 `finance-datareader`(가격 조회) 하나뿐이다. `pip install -r requirements.txt` 모든 시각 표기는 **KST(UTC+9)**.

## 하는 일 (실행할 때마다)
1. 매매일기·매매일지 DB를 **읽기만** 한다 (코드에서 쓰기 자체를 차단: `Notion.protect`).
2. 매매일지 전체를 (날짜, 생성시각) 순으로 재생해 보유주식을 계산한다 → 몇 번 실행해도 결과가 같다(멱등).
   - 매수: 기존 종목이면 수량 가산 + 매입가 = 수량 가중평균, 신규 종목이면 새 행
   - 매도: 수량 차감(매입가 불변), 0주가 되면 행 제거
3. 보유주식 표(종목이름·티커·평가금액·수익·수익률·보유수량·매입가·평가단가·분류) 갱신
   - **보유주식 DB**: 없으면 처음 실행 때 자동 생성 → 직후 열을 검증하고 빠진 열은 채움.
     `종목이름`은 새로 추가하지 않고 기본 제목 열 이름을 바꿔서 만든다.
   - **본문 표**: `💼 보유주식` 제목+표를 기록 섹션(매매일기·매매일지·more) 아래, DB 위에 처음 한 번만 만들고,
     이후에는 표 블록을 지우거나 새로 만들지 않고 **행 내용만** 갱신한다.
4. 페이지 본문 동기화: 맨 위 두 줄(작성일자 / 총평가금액·총수익·총수익률), 최근 매매일기 1건 + 매매일지 표,
   `more` 페이지(전체 매매일기 최근순).

## 설정
1. https://www.notion.so/profile/integrations 에서 내부 통합 생성 → 토큰 복사
2. My Trading Log 페이지 ··· → **연결(Connections)** 에 그 통합 추가 (하위 페이지/DB 포함 공유)
3. 환경변수 / GitHub Secrets
   - `NOTION_TOKEN` (필수, 코드에 직접 넣지 말 것)
   - `NOTION_PAGE_ID` (선택, 기본값: My Trading Log `43638b6a981681009ca6cbc93e96a911`)

## 실행
```bash
export NOTION_TOKEN=secret_xxx
python -m mytrade --dry-run   # 쓰기 없이 계획만 확인
python -m mytrade             # 실제 동기화
python -m pytest              # 테스트 (pip install -r requirements-dev.txt)
```

## 비공개 저장소 만들기 + 자동 실행 (GitHub Actions)
```bash
cd mytrade && git init && git add . && git commit -m "init mytrade"
gh repo create mytrade --private --source=. --push
gh secret set NOTION_TOKEN          # Secret 이름은 정확히 NOTION_TOKEN (토큰은 코드에 넣지 않는다)
gh secret set NOTION_PAGE_ID --body 43638b6a981681009ca6cbc93e96a911
```
`.github/workflows/sync.yml` 이 **매시 30분**에 자동 실행 1개로 돈다. 새 매매일지 등록이나 가격 변동 여부를 판단하지 않고, 매번 매매일지 전체를 다시 읽어 보유주식 재계산과 가격 재조회를 함께 처리한다. 등록 직후 바로 반영하려면 GitHub **Actions 화면 → sync-my-trading-log → Run workflow** 로 수동 실행한다.

## 알아둘 점
- **평가단가(현재가)** 는 FinanceDataReader 로 조회한 최근 거래일 종가이고, 평가금액 = 평가단가 × 보유수량.
  (pip 패키지명 `finance-datareader` ≠ import 이름 `FinanceDataReader`)
  조회 실패 시: 직전에 저장된 평가단가 → 없으면 매입가로 대체하고 경고 로그를 남긴다.
- Notion API는 **표 열 너비(90px)를 지정할 수 없다.** 이미 만든 표는 내용만 갱신하므로 너비가 유지되지만,
  새로 생기는 표(보유주식 표, more 페이지에 추가되는 새 일기 표)는 기본 너비이니 필요하면 Notion에서 한 번 조정.
- 보유주식 DB 열 순서와 DB의 열 너비는 API로 지정할 수 없어 Notion에서 직접 정렬한다.
- 수익 = 평가금액 − 매입가×보유수량, 수익률 = 수익 ÷ (매입가×보유수량) × 100, 총수익률 = 총수익 ÷ 총매입금액 × 100.
  보유주식 DB의 '수익률' 열에는 ×100 값(4.76)이 숫자로 저장되고, 표/상단 요약에는 `+4.76%`로 표시된다.
- 페이지 최상단 '작성일자'는 갱신 시각(KST, 예: 2026년 12월 14일 (월) 19:30 KST)으로 매 실행마다 바뀐다.
