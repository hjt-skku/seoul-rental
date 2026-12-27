"""서초, 강남, 용산, 동작 공공임대 공고 수집기.
사용: python3 collect.py OUTDIR
출력: OUTDIR/candidates.json, OUTDIR/items/<id>/ (detail.txt, 첨부, 첨부 텍스트, 평면도 후보 jpg)
candidates.json
- relevant: 서울 언급이 있는 공고 후보
- nationwide: 지역이 "전국"인 LH 청년, 전세임대 공고(서울 전역 공고 후보)
- vacancies: 서울 청년안심주택, 사회주택 단지 중 공실 표시가 있는 곳
  (GB-: 고방 공고 DB, OP-: 운영사 홈페이지 게시판. 공고가 이미지뿐이면 notice_*.jpg로 저장)
- aggregator: 주거나침반 서울 목록 카드(누락 대조용)
- dropped: 제목에 다른 구만 적혀 있거나 서울 언급이 없어 제외한 공고
"""
import re, html, json, os, io, sys, time, hashlib, threading, subprocess, tempfile, urllib.parse, datetime as dt
import pymupdf

OUT = sys.argv[1] if len(sys.argv) > 1 else "work"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
TODAY = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).date()
DONG = {
    "서초구": "방배 반포 잠원 서초동 양재 우면 내곡 신원동 염곡 원지동 이수역 총신대입구 사평 고속터미널 교대역 남부터미널",
    "강남구": "역삼 논현 신사동 압구정 청담 삼성동 대치 개포 일원 수서 세곡 자곡 율현 도곡 선릉 학동역 강남역",
    "용산구": "한남 이태원 이촌 서빙고 후암 갈월 남영 원효로 효창 용문 청파 보광 한강로 동자동 산천동 신계동 문배 삼각지 숙대입구",
    "동작구": "사당 상도 흑석 노량진 대방 신대방 동작동 장승배기 숭실대입구 남성역",
}
ALL_GU = ("종로구 중구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 서대문구 마포구 양천구 "
          "강서구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구").split()
GU = ALL_GU  # 수집 범위: 서울 전체(2026-12-27부터. 이전에는 서초, 강남, 용산, 동작 4개 구)
# soco 자치구 코드는 가나다순 01(강남구)~25(중랑구)
SOCO_GU = {f"{i + 1:02d}": g for i, g in enumerate(sorted(ALL_GU))}
os.makedirs(f"{OUT}/items", exist_ok=True)
log = []


host_fail = {}  # 호스트별 연속 실패 수


def get(url, data=None, ref=None, binary=False, t=40):
    """curl로 받는다. 실행 환경의 프록시 터널이 잠깐씩 끊겨(curl 35, 56, 빈 응답) 간격을 늘려 가며 재시도한다.
    curl 종료 코드 0, HTTP 2xx, 200바이트 초과일 때만 성공으로 본다. 실패하면 사유를 log에 남기고 마지막 응답을 돌려준다.
    같은 호스트가 연달아 3번 넘게 실패하면(사이트 다운) 전체 시간이 길어지지 않게 재시도를 줄인다."""
    host = urllib.parse.urlsplit(url).hostname
    fd, tmp = tempfile.mkstemp(); os.close(fd)
    cmd = ["curl", "-sSL", "-A", UA, "--max-time", str(t), "--connect-timeout", "20", "-o", tmp, "-w", "%{http_code}"]
    if ref: cmd += ["-e", ref]
    if data is not None: cmd += ["-X", "POST", "--data", data]
    waits = [3, 8, 20, 45] if host_fail.get(host, 0) < 3 else [5]
    for i in range(len(waits) + 1):
        r = subprocess.run(cmd + [url], capture_output=True)
        code = r.stdout.decode().strip()[-3:]
        body = open(tmp, "rb").read()
        if r.returncode == 0 and code.startswith("2") and len(body) > 200:
            host_fail[host] = 0
            break
        why = (f"curl {r.returncode}: {r.stderr.decode('utf-8', 'ignore').strip()[:80]}" if r.returncode
               else f"HTTP {code}, {len(body)}바이트")
        if i < len(waits): time.sleep(waits[i])
    else:
        host_fail[host] = host_fail.get(host, 0) + 1
        log.append(f"접속 실패({why}, {len(waits) + 1}회 시도): {url[:120]}")
    os.remove(tmp)
    return body if binary else body.decode("utf-8", "ignore")


def get_checked(url, check, **kw):
    """첨부나 이미지처럼 내용이 온전해야 하는 파일. check(b)가 예외를 내면(전송 중 잘린 파일 등) 잠시 뒤 한 번 더 받는다."""
    b = get(url, binary=True, **kw)
    try:
        check(b)
    except Exception:
        time.sleep(10)
        b = get(url, binary=True, **kw)
    return b


def check_file(ext):
    def pdf(b):  # pymupdf는 잘린 PDF도 복구해 열어 버리므로 끝 표시(%%EOF)를 따로 본다
        assert b.startswith(b"%PDF") and b"%%EOF" in b[-4096:], "PDF가 끝까지 오지 않음"
        pymupdf.open(stream=b, filetype="pdf")
    if ext == "pdf": return pdf
    if ext in ("xlsx", "xls"): return lambda b: __import__("openpyxl").load_workbook(io.BytesIO(b), read_only=True)
    return lambda b: __import__("PIL.Image").Image.open(io.BytesIO(b)).load()


def clean(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def d(s):
    m = re.search(r"(\d{4})[.-](\d{1,2})[.-](\d{1,2})", s or "")
    return dt.date(*map(int, m.groups())) if m else None


def gu_hits(text):
    hits = {}
    for g in GU:
        n = text.count(g)
        dn = [w for w in DONG.get(g, "").split() if w in text]
        # SH 본사(강남구 개포로 621), LH 지역본부, 주거복지지사 같은 문의처 주소는 단지 위치가 아니므로 문맥에서 뺀다
        ms = [m for m in re.finditer(g, text)
              if not re.search(r"개포로\s*621|본사|지역본부|주거복지|지사|센터|사무소|청사", text[max(0, m.start() - 40):m.end() + 40])]
        n = len(ms)
        if n or len(dn) >= 2:
            ctx = [text[max(0, m.start() - 50):m.end() + 50].replace("\n", " ") for m in ms[:3]]
            hits[g] = {"구명": n, "동명": dn[:6], "문맥": ctx}
    return hits


def soco_complexes(kind):
    """서울시 단지 전체 목록. kind=youth(청년안심주택) 또는 soHouse(사회주택). 공실 표시(silYn, statusCnt) 포함"""
    base = {"youth": ("youth", "yohome", "yoHomeListJson", "400002"), "soHouse": ("soHouse", "sohome", "soHomeListJson", "300006")}[kind]
    out = []
    for page in (1, 2, 3):
        raw = get(f"https://soco.seoul.go.kr/{base[0]}/pgm/home/{base[1]}/{base[2]}.json",
                  data=f"pageNum={page}&rowCount=100&searchAdresGu=",
                  ref=f"https://soco.seoul.go.kr/{base[0]}/pgm/home/{base[1]}/list.do?menuNo={base[3]}")
        try: rows = json.loads(raw)["resultList"]
        except Exception as e:
            log.append(f"{kind} 단지목록 p{page} 실패: {e}"); break
        out += rows
        if len(rows) < 100: break
    for x in out:
        x["url"] = f"https://soco.seoul.go.kr/{base[0]}/pgm/home/{base[1]}/view.do?menuNo={base[3]}&homeCode={x['homeCode']}"
    return out


def other_gu_only(title):
    """제목에 4개 구가 아닌 구 이름만 있으면 True(첨부를 받지 않고 제외)"""
    named = [g for g in ALL_GU if g in title and not (g == "중구" and re.search(r"[가-힣]중구", title))]
    return bool(named) and not any(g in title for g in GU)


def norm(s): return re.sub(r"[\s()\[\]·.,]", "", s or "")


cands = []

# 1) SH: 서울주거포털 SH 공공임대 목록(상태 포함)
for cp in range(1, 4):
    s = get(f"https://housing.seoul.go.kr/site/main/sh/publicLease/list?cp={cp}&supplyType=publicLease")
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
        link = re.search(r'href="(https://www\.i-sh\.co\.kr/[^"]*view\.do\?seq=(\d+))"', r)
        if len(tds) < 7 or not link: continue
        title = re.sub(r"^-->\s*", "", tds[2])
        posted, status = d(tds[3]), tds[5]
        if status == "모집중" or (posted and (TODAY - posted).days <= 14):
            cands.append({"id": f"SH-{link.group(2)}", "source": "SH", "type": tds[1], "title": title,
                          "posted": str(posted), "list_status": status, "url": link.group(1)})
log.append(f"SH 주거포털 목록 후보 {sum(c['source'] == 'SH' for c in cands)}건")

# 1-2) SH 공지 게시판: 주거포털에 안 올라오는 특화형 매입임대, 사회주택, 잔여세대 모집 등. 제목에 "모집"이 들어간 최근 45일 글
SKIP_TITLE = r"채용|당첨|발표|결과|합격|면접|상가|입찰|매각|분양|용지|어린이집|선정|계약체결|계약 ?안내|심사서류|서류 ?제출 ?안내|돌보미|운영기관 모집|사업자 모집|위원"
n0 = len(cands)
for page in range(1, 6):
    s = get("https://www.i-sh.co.kr/main/lay2/program/S1T294C295/www/brd/m_241/list.do", data=f"page={page}&srchTp=0&srchWord=%EB%AA%A8%EC%A7%91")
    rows = [r for r in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S) if "getDetailView" in r]
    old = False
    for r in rows:
        seq = re.search(r"getDetailView\('(\d+)'", r).group(1)
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
        title, dept, posted = tds[1], tds[2], d(tds[3])
        if posted and (TODAY - posted).days > 45: old = True; continue
        if re.search(SKIP_TITLE, title): continue
        cands.append({"id": f"SH-{seq}", "source": "SH", "type": "SH 공지", "title": title, "posted": str(posted), "dept": dept,
                      "url": f"https://www.i-sh.co.kr/main/lay2/program/S1T294C295/www/brd/m_241/view.do?seq={seq}"})
    if old or not rows: break
log.append(f"SH 공지 게시판 후보 {len(cands) - n0}건(중복 포함)")

# 2) LH: 청약플러스 임대 공고, 최근 90일을 10일 단위로 조회(목록이 50건까지만 나옴).
#    지역이 서울특별시인 공고와, 지역이 "전국"으로 표시된 서울지역본부 공고를 모두 본다. 마감 아닌 것만.
lh_rows = []
for k in range(9):
    end, start = TODAY - dt.timedelta(days=10 * k), TODAY - dt.timedelta(days=10 * k + 9)
    s = get(f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancList.do?mi=1026&cnpCd=&panSs=&startDt={start}&endDt={end}")
    lh_rows += re.findall(r"<tr>(.*?)</tr>", s, re.S)
for r in lh_rows:
    if "wrtancInfoBtn" not in r: continue
    tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
    ids = re.search(r'data-id1="(\d+)" data-id2="(\d+)" data-id3="(\d+)" data-id4="(\d+)"', r)
    if len(tds) < 8 or not ids or tds[7] == "접수마감": continue
    nationwide = tds[3] == "전국" and "서울" not in tds[2] and ("청년" in tds[2] or "전세임대" in tds[1]) and not re.search(r"상가|용지", tds[1] + tds[2])
    if not ("서울" in tds[3] or (tds[3] == "전국" and "서울" in tds[2]) or nationwide): continue
    p, c, u, a = ids.groups()
    cands.append({"id": f"LH-{p}", "source": "LH", "type": tds[1], "title": re.sub(r"\s*\d+일전$", "", tds[2]), "nationwide": nationwide,
                  "posted": str(d(tds[5])), "deadline_list": str(d(tds[6])), "list_status": tds[7],
                  "url": f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do?panId={p}&ccrCnntSysDsCd={c}&uppAisTpCd={u}&aisTpCd={a}&mi=1026"})

# 2-2) 청약홈: 공급지역이 서울인 공공지원민간임대(청년안심주택 게시판에 없는 리츠형 등). 최근 60일 공고 중 청약 마감이 지나지 않은 것
n0 = len(cands)
for page in (1, 2):
    s = get("https://www.applyhome.co.kr/ai/aia/selectOtherLttotPblancListView.do",
            data=f"beginPd={TODAY - dt.timedelta(days=60):%Y%m}&endPd={TODAY:%Y%m}&searchHouseSecd=0303&suplyAreaCode=%EC%84%9C%EC%9A%B8&pageIndex={page}")
    rows = re.findall(r'<tr data-pbno="(\d+)" data-hmno="(\d+)" data-hsecd="(\d+)" data-honm="[^"]*">(.*?)</tr>', s, re.S)
    for pb, hm, sec, r in rows:
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]  # 지역, 주택구분, 주택명, 시행사, 문의처, 모집공고일, 청약기간, 당첨자발표
        if len(tds) < 7 or (d(tds[6].split("~")[-1]) or TODAY) < TODAY: continue
        cands.append({"id": f"AH-{pb}", "source": "청약홈", "type": tds[1], "title": tds[2], "posted": str(d(tds[5])), "apply_list": tds[6],
                      "url": f"https://www.applyhome.co.kr/ai/aia/selectPRMOLttotPblancDetailView.do?houseManageNo={hm}&pblancNo={pb}&houseSecd={sec}"})
    if len(rows) < 10: break
log.append(f"청약홈 공공지원민간임대(서울) 후보 {len(cands) - n0}건")

# 3) 서울시 청년안심주택(soco): 4개 구, 최근 75일 게시
for code, g in SOCO_GU.items():
    for page in (1, 2):
        raw = get("https://soco.seoul.go.kr/youth/pgm/home/yohome/bbsListJson.json",
                  data=f"bbsId=BMSR00015&pageIndex={page}&searchAdresGu={code}&searchCondition=&searchKeyword=&optn2=&optn5=",
                  ref="https://soco.seoul.go.kr/youth/bbs/BMSR00015/list.do?menuNo=400008")
        try: rows = json.loads(raw)["resultList"]
        except Exception as e:
            log.append(f"soco {g} p{page} 실패: {e}"); break
        for x in rows:
            posted = d(x.get("optn1"))
            if posted and (TODAY - posted).days <= 75:
                cands.append({"id": f"SOCO-{x['boardId']}", "source": "청년안심주택", "gu": g,
                              "type": {"1": "공공임대", "2": "민간임대"}.get(x.get("optn2"), "") + {"1": " 최초", "2": " 추가"}.get(x.get("optn5"), ""),
                              "title": x["nttSj"], "posted": str(posted), "apply_date_list": x.get("optn4"), "operator": x.get("optn3"),
                              "url": f"https://soco.seoul.go.kr/youth/bbs/BMSR00015/view.do?boardId={x['boardId']}&menuNo=400008"})

# 중복 제거
seen, uniq = set(), []
for c in cands:
    if c["id"] not in seen: seen.add(c["id"]); uniq.append(c)
cands = uniq


def attachments(c, s):
    if c["source"] == "SH":
        m = re.search(r"initParam\.downList\s*=\s*(\[.*?\]);", s, re.S)
        lst = json.loads(m.group(1)) if m else []
        return [(f["oriFileNm"], f"https://www.i-sh.co.kr/main/com/file/innoFD.do?brdId={f['brdId']}&seq={f['seq']}&fileTp={f['fileTp']}&fileSeq={f['fileSeq']}") for f in lst]
    if c["source"] == "LH":
        return [(clean(n), f"https://apply.lh.or.kr/lhapply/lhFile.do?fileid={i}") for i, n in re.findall(r"fileDownLoad\('(\d+)'\);\">(.*?)</a>", s)]
    if c["source"] == "청약홈":
        return [("입주자모집공고문.pdf", html.unescape(u)) for u in re.findall(r'href="(https://static\.applyhome\.co\.kr/ai/aia/getAtchmnfl\.do\?[^"]+)"', s)][:1]
    return [(clean(n), "https://soco.seoul.go.kr" + html.unescape(u)) for u, n in re.findall(r'href="(/coHouse/cmmn/file/fileDown\.do\?[^"]+)"\s*>(.*?)</a>', s)]


def floorplan_pages(doc):
    sc = []
    for i, pg in enumerate(doc):
        t = pg.get_text()
        if "평면" not in t and "타입" not in t.upper() and "TYPE" not in t.upper(): continue
        imgs, draws = len(pg.get_images()), len(pg.get_drawings())
        score = (3 if "평면도" in t else 1) + min(imgs, 6) + min(draws // 150, 6) - len(t) // 1500
        if imgs or draws > 150: sc.append((score, i))
    return [i for _, i in sorted(sc, reverse=True)[:4]]


def save_complex(c, cx, folder):
    """단지별 정보 페이지: 주소, 타입별 보증금과 월세 표, 평면도 이미지"""
    cu = cx["url"]
    cs = get(cu)
    open(f"{folder}/complex.txt", "w").write(clean(cs))
    hp = re.search(r"홈페이지 : (https?://\S+)", clean(cs))
    c["complex"] = {"name": cx["homeName"], "url": cu, "address": ("" if cx["adres"].startswith("서울") else "서울 ") + cx["adres"],
                    "homepage": hp.group(1) if hp else None, "vacancy_flag": cx.get("silYn"),
                    "subway": cx.get("optionSubway"), "deposit": f"{cx.get('fnMoneyDepositLow')}~{cx.get('fnMoneyDepositHigh')}",
                    "rent": f"{cx.get('fnMoneyRentalLow')}~{cx.get('fnMoneyRentalHigh')}", "txt": f"{folder}/complex.txt"}
    for k, (src, alt) in enumerate(re.findall(r'src="(/cohome/cmmn/file/fileDown\.do\?[^"]+)"\s+alt="([^"]*평면도[^"]*)"', cs)[:12]):
        b = get_checked("https://soco.seoul.go.kr" + html.unescape(src), check_file("img"), ref=cu)
        jp = f"{folder}/fp_cx{k}.jpg"
        try:
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(b)).convert("RGB")
            im.thumbnail((1000, 1400))
            im.save(jp, quality=75)
            c["floorplans"].append({"file": alt, "page": None, "path": jp})
        except Exception as e:
            log.append(f"{c['id']} 평면도 이미지 실패: {e}")
    if any(f["page"] is None for f in c["floorplans"]):
        c["floorplans"] = [f for f in c["floorplans"] if f["page"] is None]


COMPLEXES = soco_complexes("youth")
SOCIAL = soco_complexes("soHouse")
# 4) 청년안심주택 민간임대의 추가모집, 공실 모집은 서울시 게시판에 없이 운영사 홈페이지에만 올라오기도 한다(예: 롯데건설 엘리스).
#    고방 공고 DB와 서울 단지 운영사 홈페이지 게시판을 보고, 위 출처와 제목이 겹치지 않는 공고를 후보로 더한다.
POSTKW = re.compile(r"모집|공실|재임대|잔여세대")
NOTPOST = re.compile(r"당첨|결과|발표|현황|계약 ?안내|서류|선정|명단|\.(hwp|pdf|zip|jpe?g|png)|^[■□※▶●·\-]")
BOARDKW = re.compile(r"모집|공지|공고|공실|notice|recruit", re.I)
NOTBOARD = re.compile(r"질문|faq|qna|개인정보|약관|당첨|결과|자격|금융|임대료|관심|소득|자산|javascript|download", re.I)
JS_PAGE = """() => [(document.body ? document.body.innerText : '').split('\\n').map(s => s.trim()).filter(Boolean),
  [...document.querySelectorAll('a')].map(a => [a.innerText.trim().replace(/\\s+/g, ' '), a.href]),
  [...document.querySelectorAll('img')].filter(i => i.naturalWidth >= 500).map(i => i.src)]"""
known = {norm(c["title"]) for c in cands}


def dates(s):
    out = []
    for y, m, dd in re.findall(r"(20\d\d|\d\d)[.\-/] ?(\d{1,2})[.\-/] ?(\d{1,2})", s):
        try: out.append(dt.date(int(y) + (2000 if len(y) == 2 else 0), int(m), int(dd)))
        except ValueError: pass
    return [x for x in out if x <= TODAY]


def find_complex(title, gus, pool=None, need=1):
    """제목에 단지 이름 낱말이 가장 많이(need개 이상) 들어간 서울 청년안심주택 단지"""
    best, hit = None, need - 1
    for x in pool or COMPLEXES:
        if x.get("adresGu") not in gus: continue
        n = sum(norm(w) in norm(title) for w in set(re.split(r"[\s()]+", x["homeName"])) if len(w) >= 2)
        if n > hit: best, hit = x, n
    return best


def save_page(pg, url, folder):
    """공고 페이지 본문(detail.txt), 공고 이미지(notice_k.jpg), PDF 첨부를 저장. 공고가 이미지뿐인 곳이 많다"""
    pg.goto(url, wait_until="domcontentloaded", timeout=40000); pg.wait_for_timeout(3000)
    lines, links, imgs = pg.evaluate(JS_PAGE)
    open(f"{folder}/detail.txt", "w").write("\n".join(lines))
    shots, files = [], []
    from PIL import Image
    for k, src in enumerate(imgs[:6]):
        try:
            im = Image.open(io.BytesIO(pg.request.get(src, timeout=60000).body())).convert("RGB")
            im.thumbnail((1400, 4000)); im.save(f"{folder}/notice_{k}.jpg", quality=80); shots.append(f"{folder}/notice_{k}.jpg")
        except Exception as e: log.append(f"공고 이미지 실패({url[:60]}): {str(e)[:60]}")
    pdfs = [(i, t, h) for i, (t, h) in enumerate(links) if h.startswith("http") and re.search(r"\.pdf", t + h, re.I)][:3]
    for k, (i, t, h) in enumerate(pdfs):
        try:
            b = pg.request.get(h, timeout=90000).body()
            try: check_file("pdf")(b)
            except Exception:  # imweb 첨부는 href="#"이고 스크립트로 내려받는다: i번째 링크를 눌러 다운로드를 받는다
                with pg.expect_download(timeout=60000) as dl:
                    pg.locator("a").nth(i).dispatch_event("click")
                b = open(dl.value.path(), "rb").read(); check_file("pdf")(b)
            open(f"{folder}/f{k}.pdf", "wb").write(b)
            open(f"{folder}/f{k}.pdf.txt", "w").write("\n".join(p.get_text() for p in pymupdf.open(f"{folder}/f{k}.pdf")))
            files.append({"name": t[:80], "url": h, "path": f"{folder}/f{k}.pdf", "txt": f"{folder}/f{k}.pdf.txt"})
        except Exception as e: log.append(f"공고 PDF 실패({h[:60]}): {str(e)[:60]}")
    return shots, files


def extra_sources():
    """4-1, 4-2를 따로 돌린다(본 수집의 첨부 내려받기와 겹쳐 실행해 시간을 줄임). 결과는 extra 목록"""
    extra = []
    # 4-1) 고방 공고 DB(api.gobang.kr): 서울, 최근 60일 등록, 접수 예정(WAIT)이나 접수 중(RECRUIT)인 서울 공고
    for page in range(1, 15):
        try: rows = json.loads(get(f"https://api.gobang.kr/v2/youth-notices?pageNo={page}&pageSize=20&sidoCode=11"))["result"]
        except Exception as e:
            log.append(f"고방 공고 목록 p{page} 실패: {str(e)[:60]}"); break
        for x in rows:
            gus = [g for g in GU if g in (x.get("dongNameList") or "")]
            if gus and x.get("noticeStatus") in ("WAIT", "RECRUIT") and norm(x["title"]) not in known:
                known.add(norm(x["title"]))
                extra.append({"id": f"GB-{x['no']}", "source": "고방", "type": "고방 공고 DB", "title": x["title"], "gus": gus,
                              "posted": x["createdAt"][:10], "apply_list": f"{(x.get('noticeStartDate') or '')[:10]} ~ {(x.get('noticeEndDate') or '')[:10]}",
                              "url": f"https://gobang.kr/notices/{x['no']}"})
        if not rows or rows[-1]["createdAt"][:10] < str(TODAY - dt.timedelta(days=60)): break

    # 4-2) 운영사 홈페이지: 단지별 정보의 "홈페이지"에서 모집, 공지 게시판을 찾아 최근 14일 모집 글을 모은다
    sites = {}
    from concurrent.futures import ThreadPoolExecutor
    pool = [x for x in COMPLEXES if x.get("adresGu") in GU]
    with ThreadPoolExecutor(8) as ex:
        pages = list(ex.map(lambda x: clean(get(x["url"])), pool))
    for x, txt in zip(pool, pages):
        hp = re.search(r"홈페이지 : (https?://\S+)", txt)
        if hp: sites.setdefault(hp.group(1).rstrip("/"), []).append(x)
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        br = pw.chromium.launch()
        pg = br.new_context(ignore_https_errors=True, user_agent=UA).new_page()  # 공고 원문(이미지 포함)
        scan = br.new_context(ignore_https_errors=True, user_agent=UA)  # 게시판 훑기: 이미지, 영상, 외부 스크립트는 받지 않는다
        scan.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") or re.search(
            r"youtube|google|kakao|facebook|daum|doubleclick|naver\.net|channel\.io", r.request.url) else r.continue_())
        sp = scan.new_page()
    except Exception as e:
        pg = None; log.append(f"Playwright 실행 실패, 운영사 홈페이지와 고방 공고 원문을 못 봄: {str(e)[:80]}")
    blocked, t0, skipped = [], time.time(), []
    lock = threading.Lock()
    site_list = list(sites.items()) if pg else []

    def scan_worker(part):
        """운영사 홈페이지 게시판 훑기. 스레드마다 Playwright를 따로 띄운다(서울 전체 단지라 병렬로)"""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p2:
            b2 = p2.chromium.launch()
            ctx = b2.new_context(ignore_https_errors=True, user_agent=UA)
            ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") or re.search(
                r"youtube|google|kakao|facebook|daum|doubleclick|naver\.net|channel\.io", r.request.url) else r.continue_())
            sp = ctx.new_page()
            for home, cxs in part:
                if time.time() - t0 > 480:  # 8분을 넘기면 나머지는 건너뛴다(고방 공고 DB가 대부분을 잡는다)
                    with lock: skipped.append(cxs[0]["homeName"].strip())
                    continue
                _scan_one(sp, home, cxs)
            b2.close()

    def _scan_one(sp, home, cxs):
            try:
                sp.goto(home, wait_until="load", timeout=25000); sp.wait_for_timeout(1500)
                if "접근 제한" in sp.title(): blocked.append(cxs[0]["homeName"].strip()); return
                host = urllib.parse.urlsplit(sp.url).hostname.replace("www.", "")
                boards = list(dict.fromkeys(h for t, h in sp.evaluate(JS_PAGE)[1]
                                            if host in h and BOARDKW.search(t + " " + h) and not NOTBOARD.search(t + " " + h)))[:4]
                for b in [home] + boards:
                    if b != home: sp.goto(b, wait_until="load", timeout=25000); sp.wait_for_timeout(1000)
                    lines, links, _ = sp.evaluate(JS_PAGE)
                    # imweb 게시판(ul.li_body가 table-row-group)은 행 사이에 줄바꿈 없이 칸만 탭으로 이어져 목록 전체가 한 줄이 된다.
                    # 칸 단위로 나눠야 제목 한 줄과 바로 뒤 작성일 칸을 본다
                    lines = [x.strip() for l in lines for x in l.split("\t") if x.strip()]
                    for i, l in enumerate(lines):
                        if not (6 <= len(l) <= 150 and POSTKW.search(l)) or NOTPOST.search(l) or norm(l) in known: continue
                        ds = [y for z in lines[i:i + 3] for y in dates(z)]
                        if not ds or (TODAY - ds[0]).days > 14: continue
                        cx = cxs[0] if len(cxs) == 1 else find_complex(l, GU, cxs, need=2)
                        if not cx: continue  # 여러 단지를 운영하는 사이트(엘리스 등)는 서울 단지 이름 낱말이 2개 이상 든 글만
                        href = next((h for t, h in links if POSTKW.search(t) and (t[:20] in l or l[:20] in t) and h.startswith("http")), b)
                        known.add(norm(l))
                        extra.append({"id": "OP-" + hashlib.sha1((href if href != b else l).encode()).hexdigest()[:10],
                                      "source": "운영사", "type": "운영사 홈페이지", "title": l, "gus": [cx["adresGu"]], "cx": cx,
                                      "posted": str(ds[0]), "board": b, "url": href})
            except Exception as e:
                log.append(f"운영사 홈페이지 실패({home}): {str(e)[:60]}")

    parts = [site_list[i::4] for i in range(4)]
    ths = [threading.Thread(target=scan_worker, args=(pt,)) for pt in parts]
    for t in ths: t.start()
    for t in ths: t.join()
    if skipped: log.append(f"운영사 홈페이지 시간 초과로 못 본 곳 {len(skipped)}곳: {', '.join(skipped[:40])}")
    if blocked: log.append(f"운영사 홈페이지 접근 제한 {len(blocked)}곳(해외 접속 차단으로 보임): {', '.join(blocked)}")

    for c in extra:
        folder = f"{OUT}/items/{c['id']}"
        os.makedirs(folder, exist_ok=True)
        c["files"], c["floorplans"], c["notice_images"] = [], [], []
        if c["source"] == "고방":
            try: j = json.loads(get(f"https://api.gobang.kr/v2/youth-notices/{c['id'][3:]}"))["result"]
            except Exception as e:
                j = {"title": c["title"]}; log.append(f"{c['id']} 고방 공고 상세 실패: {str(e)[:60]}")
            keep = ("title applyMethodText inquiryDescription targetLayerTypes homeOwnershipTypes incomeConditionType totalAssetsConditionType "
                    "recruitCount schedules originalNoticeUrl originalNoticePdfUrl leaseConditionText targetHouseText scheduleGuidanceText").split()
            txt = json.dumps({k: j.get(k) for k in keep if j.get(k)}, ensure_ascii=False, indent=1) + "\n" + clean(j.get("content") or "")
            open(f"{folder}/detail.txt", "w").write(txt)
            src = [u for u in re.findall(r"https?://[^\s)\"']+", " ".join(str(j.get(k) or "") for k in ("applyMethodText", "originalNoticeUrl")))
                   if "gobang" not in u][:1]
            if pg and src:
                try:
                    os.makedirs(f"{folder}/src", exist_ok=True)
                    c["notice_images"], c["files"] = save_page(pg, src[0], f"{folder}/src"); c["source_url"] = src[0]
                except Exception as e: log.append(f"{c['id']} 원문 열기 실패({src[0][:60]}): {str(e)[:60]}")
            c["cx"] = find_complex(c["title"], c["gus"])
        elif c["url"] != c["board"]:
            try: c["notice_images"], c["files"] = save_page(pg, c["url"], folder)
            except Exception as e: log.append(f"{c['id']} 글 열기 실패: {str(e)[:60]}")
        else:  # 글 주소가 없는 게시판이나 첫 화면 팝업: 그 화면 전체를 저장
            try: c["notice_images"], c["files"] = save_page(pg, c["board"], folder)
            except Exception as e: log.append(f"{c['id']} 게시판 열기 실패: {str(e)[:60]}")
            body = open(f"{folder}/detail.txt").read() if os.path.exists(f"{folder}/detail.txt") else ""
            open(f"{folder}/detail.txt", "w").write(f"글 주소를 못 찾아 게시판(또는 첫 화면) 전체를 저장함. 제목: {c['title']}\n\n" + body)
        c["detail_txt"] = f"{folder}/detail.txt"
        c["gu_hits"] = {g: {"구명": 1, "동명": []} for g in c.pop("gus")}
        cx = c.pop("cx", None)
        if cx: save_complex(c, cx, folder)
    if pg: br.close(); pw.stop()
    return extra


def run_extra():
    try: extra_result.extend(extra_sources())
    except Exception as e: log.append(f"고방, 운영사 홈페이지 수집 실패: {str(e)[:100]}")


extra_result = []
th = threading.Thread(target=run_extra)
th.start()

def process(c):
    # 서울 전체 청년안심주택 게시판에는 접수가 끝난 추가모집이 많다. 접수일이 지난 공고는 받지 않는다(제목은 중복 판정에 남김)
    if c["source"] == "청년안심주택" and (d((c.get("apply_date_list") or "").split("~")[-1]) or TODAY) < TODAY:
        c["gu_hits"], c["drop_reason"] = {}, "접수일 지남"; return
    if c["source"] != "청년안심주택" and not c.get("nationwide") and other_gu_only(c["title"]):
        c["gu_hits"], c["drop_reason"] = {}, "제목에 다른 구만 있음"; return
    folder = f"{OUT}/items/{c['id']}"
    os.makedirs(folder, exist_ok=True)
    s = get(c["url"], t=40)
    det = clean(s)
    open(f"{folder}/detail.txt", "w").write(det)
    c["detail_txt"], c["files"], c["floorplans"] = f"{folder}/detail.txt", [], []
    alltext = c["title"] + " " + det
    for k, (name, url) in enumerate(attachments(c, s)[:8]):
        ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
        if ext not in ("pdf", "xlsx", "xls"): c["files"].append({"name": name, "url": url, "skipped": True}); continue
        b = get_checked(url, check_file(ext), ref=c["url"], t=90)
        path = f"{folder}/f{k}.{ext}"
        open(path, "wb").write(b)
        info = {"name": name, "url": url, "path": path, "bytes": len(b)}
        try:
            if ext == "pdf":
                doc = pymupdf.open(path)
                txt = "\n".join(f"[p{i+1}]\n" + p.get_text() for i, p in enumerate(doc))
                for i in floorplan_pages(doc):
                    jp = f"{folder}/fp_f{k}_p{i+1}.jpg"
                    doc[i].get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4)).pil_save(jp, quality=70)
                    c["floorplans"].append({"file": name, "page": i + 1, "path": jp})
            else:
                import openpyxl
                wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
                txt = "\n".join(" | ".join(str(v) for v in row if v is not None) for ws in wb for row in ws.iter_rows(values_only=True))
            open(path + ".txt", "w").write(txt)
            info["txt"], info["chars"] = path + ".txt", len(txt)
            alltext += " " + txt
        except Exception as e:
            info["error"] = str(e)[:200]
            log.append(f"{c['id']} 첨부 해석 실패({name[:40]}, {len(b)}바이트): {str(e)[:80]}")
        c["files"].append(info)
    c["gu_hits"] = gu_hits(alltext) if c["source"] != "청년안심주택" else {c["gu"]: {"구명": 1, "동명": []}}
    if c["source"] == "청년안심주택":
        # 단지별 정보 페이지: 주소, 타입별 보증금과 월세 표, 평면도 이미지
        cx = next((x for x in COMPLEXES if norm(x["homeName"]) and norm(x["homeName"]) in norm(c["title"])), None)
        if not cx:
            cx = next((x for x in COMPLEXES if norm(x.get("adresDetail")) and norm(x["adresDetail"]) in norm(c["title"])), None)
        if cx:
            save_complex(c, cx, folder)
        else:
            log.append(f"{c['id']} 단지별 정보 매칭 실패")



# 서울 전체로 넓히며 후보가 늘어 공고마다 병렬로 받는다
from concurrent.futures import ThreadPoolExecutor
dropped = []
with ThreadPoolExecutor(6) as _ex:
    for _f in [_ex.submit(process, c) for c in cands]:
        try: _f.result()
        except Exception as e: log.append(f"후보 처리 실패: {str(e)[:100]}")

th.join()
cands += extra_result

# 공실: 서울 청년안심주택(silYn=Y), 사회주택(statusCnt>0) 단지 페이지 저장
vac = []
for kind, L in (("청년안심주택", COMPLEXES), ("사회주택", SOCIAL)):
    for x in L:
        if x.get("adresGu") not in GU: continue
        if not (x.get("silYn") == "Y" or (x.get("statusCnt") or 0) > 0): continue
        folder = f"{OUT}/vacancy/{x['homeCode']}"
        os.makedirs(folder, exist_ok=True)
        open(f"{folder}/complex.txt", "w").write(clean(get(x["url"])))
        vac.append({"id": f"VAC-{x['homeCode']}", "kind": kind, "name": x["homeName"].strip(), "gu": x["adresGu"],
                    "address": f"서울 {x['adres']}".replace("서울 서울", "서울"), "vacant": x.get("statusCnt"), "silYn": x.get("silYn"),
                    "gender": {"99": "제한없음", "01": "남성전용", "02": "여성전용"}.get(str(x.get("movinHoman")), str(x.get("movinHoman"))),
                    "deposit": f"{x.get('fnMoneyDepositLow')}~{x.get('fnMoneyDepositHigh')}", "rent": f"{x.get('fnMoneyRentalLow')}~{x.get('fnMoneyRentalHigh')}",
                    "url": x["url"], "txt": f"{folder}/complex.txt"})

# 주거나침반 서울 목록 카드(누락 대조용)
agg = []
s = get("https://jugeo.co.kr/region/seoul")
for u, t in re.findall(r'<a[^>]*href="(/announcements/[0-9a-f-]{36})"[^>]*>(.*?)</a>', s, re.S):
    if all(a["url"] != "https://jugeo.co.kr" + u for a in agg):
        agg.append({"url": "https://jugeo.co.kr" + u, "text": clean(t)[:300]})

rel = [c for c in cands if c.get("gu_hits") and not c.get("nationwide")]
nat = [c for c in cands if c.get("nationwide") and "detail_txt" in c]
json.dump({"date": str(TODAY), "relevant": rel, "nationwide": nat, "vacancies": vac, "aggregator": agg,
           "dropped": [{k: c.get(k) for k in ("id", "source", "type", "title", "url", "drop_reason")} for c in cands
                       if not c.get("gu_hits") and not c.get("nationwide")],
           "log": log}, open(f"{OUT}/candidates.json", "w"), ensure_ascii=False, indent=1)
print(f"후보 {len(cands)}건, 서울 관련 {len(rel)}건, 전국 {len(nat)}건, 공실 단지 {len(vac)}곳, 대조 카드 {len(agg)}건 -> {OUT}/candidates.json")
print("로그:", log)
for c in rel + nat:
    print(f"- {c['id']} [{c['type']}] {c['title'][:60]} | 구: {list(c.get('gu_hits', {}))} | 첨부 {len([f for f in c['files'] if 'path' in f])} | 평면도 {len(c['floorplans'])}")
for v in vac:
    print(f"- 공실 {v['kind']} {v['name']} ({v['gu']}) 공실 {v['vacant']} {v['gender']}")
