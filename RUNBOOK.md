# 매일 갱신 절차

서울 서초구, 강남구, 용산구, 동작구의 공공임대 공고(청년안심주택, 행복주택, 매입임대, 국민임대, 장기전세 등)를 모아
`docs/data.json`을 갱신하고 GitHub Pages(`docs/`)로 보여 준다. 신청 대상자 조건과 메일 수신 주소는 이 레포에 두지 않고
예약 작업 프롬프트에만 둔다.

## 1. 수집

```bash
pip install --break-system-packages -q pymupdf
python3 -W ignore tools/collect.py /tmp/work
```

- 출처: 서울주거포털 SH 공공임대 목록(상태 포함), LH청약플러스 임대 공고(서울 및 "전국"으로 표시된 서울지역본부 공고),
  서울시 청년안심주택(soco) 4개 구 모집공고와 단지별 정보.
- `/tmp/work/candidates.json`의 `relevant`가 4개 구 언급이 있는 후보다. `gu_hits.문맥`으로 실제 단지 위치인지 확인한다
  (문의처 주소, 다른 구 단지 목록에 섞인 언급은 제외).
- 공고마다 `items/<id>/detail.txt`(공고 페이지 본문), 첨부 텍스트(`f*.pdf.txt`, `f*.xlsx.txt`),
  청년안심주택은 `complex.txt`(단지별 정보: 타입별 보증금, 월세 표), 평면도 후보 이미지(`fp_*.jpg`)가 있다.
- 사이트 접속이 일시적으로 끊기는 일이 잦아 스크립트가 재시도한다. 그래도 실패하면 `log`에 남는다.

## 2. 판정 및 정리

- 이전 `docs/data.json`의 item 중 청약 마감일이 지나지 않은 것은 report.json에 그대로 옮긴다(floorplans의 `fp/...` 경로 유지).
  build.py는 report.json의 item만 남기므로 옮기지 않은 item은 페이지에서 빠진다.
- 새 후보는 본문과 첨부를 읽고 아래를 판정한다.
  - 단지 위치가 4개 구 안인가. 여러 구를 묶은 공고는 4개 구 단지만 남긴다(단지마다 item을 나눠도 됨).
  - 접수가 끝나지 않았는가(청약 마감일 >= 오늘, 또는 접수 예정, 또는 상시 접수).
  - 대상자 조건(예약 작업 프롬프트)으로 신청할 수 있는 공급 계층이 하나라도 있는가.
    신혼부부, 고령자, 수급자 전용처럼 보이는 공고도 청년이나 1인 가구 계층이 섞여 있을 수 있으니 공급 표를 끝까지 본다.
- 구를 정하지 않는 서울 전역 공고(보증금지원형 장기안심주택, 전세임대 등)는 `seoulwide`에 한 줄로 넣는다.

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
 "checked": {"sources": ["SH", "LH", "청년안심주택"], "errors": []}
}
```

- `units`에는 신청 가능한 계층의 타입만 넣는다.
- 평면도는 공급 타입의 평면이 보이는 이미지만 고른다(표지, 배치도, 표 페이지는 제외). 없으면 빈 배열.
- 좌표는 비워 두면 build.py가 찾는다.

## 4. 반영과 배포

```bash
python3 tools/build.py /tmp/work/report.json   # docs/data.json, docs/fp/ 갱신, /tmp/work/mail_summary.json 생성
python3 tools/mail.py /tmp/work/mail_summary.json   # /tmp/work/mail.json {subject, body, htmlBody}
git add -A && git commit -m "data: YYYY-MM-DD" && git push
```

## 문체

명사를 가운뎃점으로 나열하지 않고 쉼표나 "및"을 쓴다. 기호와 숫자는 반각으로 쓴다.
