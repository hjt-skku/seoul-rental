# 매일 갱신 절차

서울 서초구, 강남구, 용산구, 동작구의 공공임대 공고(청년안심주택, 행복주택, 매입임대, 국민임대, 장기전세 등)를 모아
`docs/data.json`을 갱신하고 GitHub Pages(`docs/`)로 보여 준다. 신청 대상자 조건과 메일 수신 주소는 이 레포에 두지 않고
예약 작업 프롬프트에만 둔다.

## 1. 수집

```bash
pip install --break-system-packages -q pymupdf
python3 -W ignore tools/collect.py /tmp/work
```

- 출처
  - SH: 서울주거포털 SH 공공임대 목록(상태 포함), SH 공지 게시판의 "모집" 글(특화형 매입임대, 사회주택, 잔여세대 등 주거포털에 없는 공고)
  - LH: LH청약플러스 임대 공고(서울, "전국"으로 표시된 서울지역본부 공고, 전국 단위 청년 및 전세임대 공고)
  - 청약홈(`AH-`): 공급지역이 서울인 공공지원민간임대 중 최근 60일 공고, 청약 마감이 지나지 않은 것. 청년안심주택 게시판에 없는 리츠형 등.
    상세(공급위치, 청약일정, 공급대상 표)는 `detail.txt`, 모집공고문은 `f0.pdf`
  - 서울시 청년안심주택(soco): 4개 구 모집공고, 단지별 정보(타입별 금액, 평면도, 공실 표시)
  - 서울시 사회주택(soco soHouse): 4개 구 단지의 공실 수
  - 고방 공고 DB(api.gobang.kr youth-notices): 4개 구 공고 중 접수 예정이나 접수 중이면서 위 출처와 제목이 겹치지 않는 것(`GB-`).
    운영사 홈페이지에만 올라온 청년안심주택 추가모집, 공실 모집, 공공지원 민간임대 공실 모집이 여기서 잡힌다. 신청 안내에 원문 주소가 있으면 원문도 저장(`src/`)
  - 운영사 홈페이지(`OP-`): 4개 구 청년안심주택 단지 정보의 "홈페이지"에서 모집, 공지 게시판을 찾아 최근 45일 모집, 공실, 재임대 글.
    여러 단지를 운영하는 사이트(롯데건설 엘리스)는 4개 구 단지 이름이 든 글만. 해외 접속을 막는 사이트는 `log`에 "접근 제한"으로 남는다.
    이런 단지는 판정 단계에서 홈페이지의 공지사항, 입주신청 메뉴를 열어 최근 모집 글을 직접 확인하고 `checked.boards`에 적는다.
    사용자 컴퓨터(국내 IP)의 내장 브라우저를 쓸 수 있는 실행이면 그 브라우저로 열고, 아니면 WebFetch로 연다(저장 사본일 수 있음)
  - 주거나침반(jugeo.co.kr) 서울 목록: 누락 대조용
- `candidates.json`
  - `relevant`: 4개 구 언급이 있는 공고. `nationwide`: 전국 단위 청년, 전세임대 공고(서울 전역 칸 후보)
  - `vacancies`: 4개 구 청년안심주택, 사회주택 중 공실 표시가 있는 단지(`vacancy/<homeCode>/complex.txt`)
  - `aggregator`: 주거나침반 카드. 4개 구 공고인데 `relevant`에 없으면 원문을 확인한다
  - `dropped`: 제목에 다른 구만 있거나 4개 구 언급이 없어 뺀 공고
- `/tmp/work/candidates.json`의 `relevant`가 4개 구 언급이 있는 후보다. `gu_hits.문맥`으로 실제 단지 위치인지 확인한다
  (문의처 주소, 다른 구 단지 목록에 섞인 언급은 제외).
- 공고마다 `items/<id>/detail.txt`(공고 페이지 본문), 첨부 텍스트(`f*.pdf.txt`, `f*.xlsx.txt`),
  청년안심주택은 `complex.txt`(단지별 정보: 타입별 보증금, 월세 표), 평면도 후보 이미지(`fp_*.jpg`)가 있다.
  `GB-`, `OP-` 후보는 공고가 이미지뿐인 경우가 많아 `notice_*.jpg`(GB는 `src/notice_*.jpg`)를 Read로 직접 보고 판정한다.
- 실행 환경의 프록시 터널이 잠깐씩 끊겨(curl 35, 56, 빈 응답) 스크립트가 간격을 늘려 가며 5번까지 재시도한다.
  첨부 PDF, 엑셀, 평면도 이미지는 끝까지 받았는지 확인하고 잘렸으면 다시 받는다.
  그래도 실패하면 `log`에 사유(curl 종료 코드나 HTTP 상태)와 함께 남는다.

## 2. 판정 및 정리

- 이전 `docs/data.json`의 item 중 청약 마감일이 지나지 않은 것은 report.json에 그대로 옮긴다(floorplans의 `fp/...` 경로 유지).
  build.py는 report.json의 item만 남기므로 옮기지 않은 item은 페이지에서 빠진다.
  id가 달라도 이전 item과 같은 공고(같은 단지, 같은 접수일)인 후보는 새로 넣지 않는다.
- 새 후보는 본문과 첨부를 읽고 아래를 판정한다.
  - 단지 위치가 4개 구 안인가. 여러 구를 묶은 공고는 4개 구 단지만 남긴다(단지마다 item을 나눠도 됨).
  - 접수가 끝나지 않았는가(청약 마감일 >= 오늘, 또는 접수 예정, 또는 상시 접수).
  - 대상자 조건(예약 작업 프롬프트)으로 신청할 수 있는 공급 계층이 하나라도 있는가.
    신혼부부, 고령자, 수급자 전용처럼 보이는 공고도 청년이나 1인 가구 계층이 섞여 있을 수 있으니 공급 표를 끝까지 본다.
- `GB-`, `OP-` 후보가 `SOCO-`, `SH-`, `LH-` 후보와 같은 공고면(제목이 달라도 단지와 접수일이 같으면) 그쪽 id로 판정하고 GB, OP는 넣지 않는다.
  운영사 공고는 추가모집이 매주 다시 올라오기도 하니(예: 용산원효루미니) 같은 단지라도 접수일이 다르면 새 공고로 본다.
- 구를 정하지 않는 서울 전역 공고(보증금지원형 장기안심주택, 전세임대 등)는 `seoulwide`에 한 줄로 넣는다.
- 주거비 지원 정책(`policies`): 임대주택 공고가 아니라 직접 구한 집에 쓰는 전세대출, 이자지원, 보증금 지원, 반환보증 보증료, 이사비, 중개보수 지원
  (국토부, 주택도시기금, 서울시, 4개 구청). 이전 data.json의 policies를 옮기고, 상태(상시, 접수 중, 접수 예정, 마감)와 조건이 바뀌었는지 확인한다.
  새 정책이나 새 모집 공고가 나오면 넣는다. 투룸(전용 85㎡ 이하 등)에 쓸 수 있는지, 보증금 상한, 소득 기준을 `conditions`에 적는다.
- 공실 단지는 `complex.txt`로 신청 방법과 대상(성별 전용, 청년 전용 등)을 확인해 대상자가 들어갈 수 있는 곳만 `vacancies`에 넣는다.

## 3. report.json 형식

```json
{
 "updated": "YYYY-MM-DD HH:MM",
 "items": [{
  "id": "SOCO-6917",
  "source": "청년안심주택 | SH | LH",
  "category": "청년안심주택 민간임대",
  "name": "총신대입구(이수)역 브릭스 방배",
  "gu": "서초구",
  "address": "서울 서초구 방배동 1955",
  "station": "4,7호선 총신대입구(이수)역 1번 출구 150m",
  "summary": "메일용 한 줄: 신청 가능 세대수, 면적, 보증금과 월세 범위",
  "schedule": {"apply": "12.11(금) 00:00 ~ 12.14(월) 23:00", "apply_start": "2026-12-11", "apply_end": "2026-12-14",
               "announce": "...", "contract": "...", "move_in": "..."},
  "my_eligibility": ["신청 가능한 계층과 이유, 확인이 필요한 조건"],
  "units": [{"track": "청년 일반공급", "type": "20A", "area": "20.17㎡", "count": 28,
             "prices": [{"label": "보증금 50%", "deposit": "1억4,900만", "rent": "62만"}]}],
  "units_note": "보증금 비율은 50%, 60%, 70% 중 선택",
  "eligibility": ["공고의 신청 자격 요약"],
  "notes": ["관리비, 주차, 전환 비율 등"],
  "links": {"notice": "공고 URL", "apply": "청약 신청 URL", "homepage": "단지 홈페이지"},
  "floorplans": ["/tmp/work/items/.../fp_cx0.jpg 또는 이전 data.json의 fp/... 경로"],
  "lat": null, "lon": null
 }],
 "seoulwide": [{"id": "SH-313843", "name": "...", "apply": "...", "summary": "...", "link": "..."}],
 "vacancies": [{"id": "VAC-20000539", "kind": "사회주택", "name": "...", "gu": "강남구", "address": "...", "vacant": 4,
                "summary": "대상, 방 형태, 보증금과 월세", "how": "운영사 연락처나 신청 방법", "url": "단지 정보 URL", "homepage": "운영사 URL"}],
 "policies": [{"id": "POL-SEOUL-GUARANTEE-FEE", "kind": "보증료 지원", "name": "...", "status": "상시 | 접수 중 | 접수 예정 | 마감",
               "apply": "신청 기간과 방법", "summary": "한 줄 요약", "conditions": ["보증금 상한, 소득, 면적 등"], "notes": ["확인 필요 사항"], "link": "공식 URL"}],
 "checked": {"sources": ["SH", "LH", "청년안심주택"],
             "boards": ["양재역 도곡 더써밋타워 12.03 공고(12.07 마감)", "신대방삼거리역 골든노블레스 최근 모집 글 없음(마지막 글 2025.12.24)"],
             "errors": []}
}
```

- `units`에는 신청 가능한 계층의 타입만 넣는다.
- 평면도는 공급 타입의 평면이 보이는 이미지만 고른다(표지, 배치도, 표 페이지는 제외). 없으면 빈 배열.
- 공고문에 평면도가 없고 다른 곳을 안내하면(예: SH 장기전세, 행복주택의 "전자팸플릿", "SH주택정보에서 단지명 검색") 그곳에서 찾아 넣는다. 빈 배열로 두는 것은 안내된 곳에도 없을 때만.
  - SH주택정보(https://www.i-sh.co.kr/houseinfo)는 해외 IP를 막으므로 내장 브라우저(국내 IP)에서 연다. 페이지의 jQuery로 아래를 POST하면 JSON이 온다.
    - 공고 단지 목록: 첫 화면 "진행 중인 모집공고"의 `selectHouseList(1,'<단지코드들>',...,'<공고 seq>')` 링크에 단지코드가 있다.
      단지마다 `/houseinfo/map/selectHouseRentWithFilter.do` {pageNum:1, biznsCds:코드, sortGubun:'hoCntSort'} 로 이름, 주소, 공급형(hsTyLst)을 얻는다.
      목록에 없는 단지는 `/houseinfo/main/selectSearchList.do` {keyword:단지명(공백 없이)} 의 result5에서 코드를 찾는다.
    - 공급형별 평면도: `/houseinfo/map/selectSplyTyImgInfo.do` {biznsCd, splyTy:'59' 등} → result[].imgPath+imgNewFileNm.
      이미지 주소는 `https://www.i-sh.co.kr/houseinfo` + 경로(URL 인코딩)를 floorplans에 그대로 넣는다(build.py가 http 주소는 복사하지 않고 유지, 국내에서 보면 열린다).
      신청 가능한 타입마다 1장, 조감도, 사진은 빼고 평면인지 화면으로 확인한다.
    - 신규 단지 전자팸플릿(PDF): `/houseinfo/main/getTemplateItem.do` {titl:단지명 일부, pageNum:1} → brdId, seq.
      다운로드 주소 `https://www.i-sh.co.kr/houseinfo/cmm/fileDownload.do?brdId=<brdId>&fileSeq=<fileSeq>&seq=<seq>&gubun=A&profile=real` 를 notes에 "평면도: 전자팸플릿(PDF) 주소"로 적는다.
  - 운영사 홈페이지에 평면도 메뉴(세대평면도, 타입별 상세보기 등)가 있는 청년안심주택도 같은 방식으로 이미지 주소를 넣는다.
- 좌표는 비워 두면 build.py가 찾는다.

## 4. 반영과 배포

```bash
python3 tools/build.py /tmp/work/report.json   # docs/data.json, docs/fp/ 갱신, /tmp/work/mail_summary.json 생성
python3 tools/mail.py /tmp/work/mail_summary.json   # /tmp/work/mail.json {subject, body, htmlBody}
git add -A && git commit -m "data: YYYY-MM-DD" && git push
```

## 문체

명사를 가운뎃점으로 나열하지 않고 쉼표나 "및"을 쓴다. 기호와 숫자는 반각으로 쓴다.
