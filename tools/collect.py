"""서초, 강남, 용산, 동작 공공임대 공고 수집기.
사용: python3 collect.py OUTDIR
출력: OUTDIR/candidates.json, OUTDIR/items/<id>/ (detail.txt, 첨부, 첨부 텍스트, 평면도 후보 jpg)
"""
import re, html, json, os, sys, time, subprocess, datetime as dt
import pymupdf

OUT = sys.argv[1] if len(sys.argv) > 1 else "work"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
TODAY = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).date()
GU = ["서초구", "강남구", "용산구", "동작구"]
DONG = {
    "서초구": "방배 반포 잠원 서초동 양재 우면 내곡 신원동 염곡 원지동 이수역 총신대입구 사평 고속터미널 교대역 남부터미널",
    "강남구": "역삼 논현 신사동 압구정 청담 삼성동 대치 개포 일원 수서 세곡 자곡 율현 도곡 선릉 학동역 강남역",
    "용산구": "한남 이태원 이촌 서빙고 후암 갈월 남영 원효로 효창 용문 청파 보광 한강로 동자동 산천동 신계동 문배 삼각지 숙대입구",
    "동작구": "사당 상도 흑석 노량진 대방 신대방 동작동 장승배기 숭실대입구 남성역",
}
SOCO_GU = {"01": "강남구", "12": "동작구", "15": "서초구", "21": "용산구"}
os.makedirs(f"{OUT}/items", exist_ok=True)
log = []


def get(url, data=None, ref=None, binary=False, t=40):
    cmd = ["curl", "-sL", "-A", UA, "--max-time", str(t)]
    if ref: cmd += ["-e", ref]
    if data is not None: cmd += ["-X", "POST", "--data", data]
    for attempt in range(4):
        r = subprocess.run(cmd + [url], capture_output=True)
        if len(r.stdout) > 200: break
        time.sleep(3)
    else:
        log.append(f"접속 실패: {url[:120]}")
    return r.stdout if binary else r.stdout.decode("utf-8", "ignore")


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
        dn = [w for w in DONG[g].split() if w in text]
        # SH 본사(강남구 개포로 621), LH 지역본부, 주거복지지사 같은 문의처 주소는 단지 위치가 아니므로 문맥에서 뺀다
        ms = [m for m in re.finditer(g, text)
              if not re.search(r"개포로\s*621|본사|지역본부|주거복지|지사|센터|사무소|청사", text[max(0, m.start() - 40):m.end() + 40])]
        n = len(ms)
        if n or len(dn) >= 2:
            ctx = [text[max(0, m.start() - 50):m.end() + 50].replace("\n", " ") for m in ms[:3]]
            hits[g] = {"구명": n, "동명": dn[:6], "문맥": ctx}
    return hits


def soco_complexes():
    """청년안심주택 단지 목록(4개 구): 이름, 코드, 주소, 보증금과 월세 범위, 홈페이지"""
    out = []
    for code in SOCO_GU:
        raw = get("https://soco.seoul.go.kr/youth/pgm/home/yohome/maplist.json", data=f"searchAdresGu={code}",
                  ref="https://soco.seoul.go.kr/youth/pgm/home/yohome/list.do?menuNo=400002")
        try: out += json.loads(raw)["mapResultList"]
        except Exception as e: log.append(f"soco 단지목록 {code} 실패: {e}")
    return out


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
log.append(f"SH 목록 후보 {sum(c['source'] == 'SH' for c in cands)}건")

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
    if not ("서울" in tds[3] or (tds[3] == "전국" and "서울" in tds[2])): continue
    p, c, u, a = ids.groups()
    cands.append({"id": f"LH-{p}", "source": "LH", "type": tds[1], "title": re.sub(r"\s*\d+일전$", "", tds[2]),
                  "posted": str(d(tds[5])), "deadline_list": str(d(tds[6])), "list_status": tds[7],
                  "url": f"https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do?panId={p}&ccrCnntSysDsCd={c}&uppAisTpCd={u}&aisTpCd={a}&mi=1026"})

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


COMPLEXES = soco_complexes()
for c in cands:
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
        b = get(url, ref=c["url"], binary=True, t=90)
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
        c["files"].append(info)
    c["gu_hits"] = gu_hits(alltext) if c["source"] != "청년안심주택" else {c["gu"]: {"구명": 1, "동명": []}}
    if c["source"] == "청년안심주택":
        # 단지별 정보 페이지: 주소, 타입별 보증금과 월세 표, 평면도 이미지
        cx = next((x for x in COMPLEXES if norm(x["homeName"]) and norm(x["homeName"]) in norm(c["title"])), None)
        if not cx:
            cx = next((x for x in COMPLEXES if norm(x.get("adresDetail")) and norm(x["adresDetail"]) in norm(c["title"])), None)
        if cx:
            cu = f"https://soco.seoul.go.kr/youth/pgm/home/yohome/view.do?menuNo=400002&homeCode={cx['homeCode']}"
            cs = get(cu)
            open(f"{folder}/complex.txt", "w").write(clean(cs))
            c["complex"] = {"name": cx["homeName"], "url": cu, "address": f"서울 {cx['adres']}", "homepage": cx.get("homepage"),
                            "subway": cx.get("optionSubway"), "deposit": f"{cx.get('fnMoneyDepositLow')}~{cx.get('fnMoneyDepositHigh')}",
                            "rent": f"{cx.get('fnMoneyRentalLow')}~{cx.get('fnMoneyRentalHigh')}", "txt": f"{folder}/complex.txt"}
            for k, (src, alt) in enumerate(re.findall(r'src="(/cohome/cmmn/file/fileDown\.do\?[^"]+)"\s+alt="([^"]*평면도[^"]*)"', cs)[:12]):
                b = get("https://soco.seoul.go.kr" + html.unescape(src), ref=cu, binary=True)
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
        else:
            log.append(f"{c['id']} 단지별 정보 매칭 실패")

rel = [c for c in cands if c["gu_hits"]]
json.dump({"date": str(TODAY), "relevant": rel,
           "dropped_no_target_gu": [{k: c[k] for k in ("id", "source", "type", "title", "url")} for c in cands if not c["gu_hits"]],
           "log": log}, open(f"{OUT}/candidates.json", "w"), ensure_ascii=False, indent=1)
print(f"후보 {len(cands)}건, 4개 구 관련 {len(rel)}건 -> {OUT}/candidates.json")
print("로그:", log)
for c in rel:
    print(f"- {c['id']} [{c['type']}] {c['title'][:60]} | 구: {list(c['gu_hits'])} | 첨부 {len([f for f in c['files'] if 'path' in f])} | 평면도 {len(c['floorplans'])}")
