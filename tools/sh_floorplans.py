"""SH 공고의 평면도 후보를 SH주택정보(houseinfo)에서 받는다.

SH 장기전세, 행복주택 공고문에는 평면도가 없고 "전자팸플릿", "SH주택정보에서 단지명 검색"으로 안내한다.
- 공급형별 평면도: 공고에 묶인 단지(biznsCd)마다 공급형(59, 84 등) 이미지
- 전자팸플릿(PDF): 공고일 앞뒤 14일에 올라온 팸플릿과 --names로 준 단지명 팸플릿. 평면이 있는 쪽만 그림으로 뽑는다

사용: python3 tools/sh_floorplans.py <work> <SH 공고 seq> [--names 단지1,단지2 ...]
출력: <work>/items/SH-<seq>/sh_fp/*.jpg 와 index.json [{complex, gu, type, file, source}]
"""
import json, os, re, subprocess, sys, urllib.parse, datetime as dt

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
B = "https://www.i-sh.co.kr/houseinfo"
REF = B + "/main/mainPage.do"


def curl(url, data=None, out=None, t=60):
    cmd = ["curl", "-s", "-A", UA, "-e", REF, "--max-time", str(t), "--retry", "3", "--retry-delay", "3"]
    if data is not None: cmd += ["-X", "POST", "--data", urllib.parse.urlencode(data)]
    if out: cmd += ["-o", out]
    r = subprocess.run(cmd + [url], capture_output=True)
    return r.stdout if not out else (os.path.getsize(out) if os.path.exists(out) else 0)


def post(path, **data):
    try: return json.loads(curl(B + path, data))
    except Exception: return {}


def safe(s): return re.sub(r"[^0-9A-Za-z가-힣]+", "", s or "")[:30]


def main():
    work, seq = sys.argv[1], sys.argv[2]
    names = sys.argv[sys.argv.index("--names") + 1].split(",") if "--names" in sys.argv else []
    out = f"{work}/items/SH-{seq}/sh_fp"; os.makedirs(out, exist_ok=True)
    idx, seen_pdf = [], set()
    notices = post("/map/selectNoticeInProgressList.do").get("result", [])
    nt = next((n for n in notices if str(n["seq"]) == str(seq)), None)
    codes = [c for c in dict.fromkeys(((nt or {}).get("biznsCd") or "").split(",")) if c]
    for n in names:  # 공고 단지 목록에 없는 단지(내곡, 우면, 세곡지구 등)는 단지명으로 코드를 찾는다
        codes += [x["biznsCd"] for x in post("/main/selectSearchList.do", keyword=n).get("result5") or [] if x["biznsCd"] not in codes]
    # 1) 공급형별 평면도(단지마다 병렬, 공급형마다 3장까지)
    def one(c):
        got = []
        m = post("/map/selectHouseBscDetail.do", biznsCd=c, ctgrCd="10").get("result") or {}
        if not m.get("addr"): return got
        gu = (re.search(r"(\S+구)\s", m["addr"]) or [None, ""])[1]
        for ty in [x.strip() for x in (m.get("hsTyLst") or "").split(",") if x.strip()]:
            for k, im in enumerate((post("/map/selectSplyTyImgInfo.do", biznsCd=c, splyTy=ty).get("result") or [])[:3]):
                f = f"{out}/{safe(m['biznsViewNm'])}_{ty}_{k + 1}.jpg"
                if (os.path.exists(f) and os.path.getsize(f) > 5000) or \
                        curl(B + urllib.parse.quote(im["imgPath"] + im["imgNewFileNm"], safe="/()"), out=f) > 5000:
                    got.append({"complex": m["biznsViewNm"], "gu": gu, "type": ty, "file": f, "source": "SH주택정보 공급형별 정보",
                                "label": im.get("imgNm") or ""})
        return got
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        for g in ex.map(one, codes): idx += g
    # 2) 전자팸플릿: 공고일 앞뒤 14일 등록분 + 단지명 검색
    day = dt.datetime.strptime((nt or {}).get("recrnotiDe") or dt.date.today().strftime("%Y%m%d"), "%Y%m%d").date()
    pams = []
    for p in range(1, 4):
        r = post("/main/getTemplateItem.do", titl="", pageNum=p).get("templateItem") or []
        pams += [x for x in r if abs((dt.date.fromisoformat(x["regDate"]) - day).days) <= 14]
    for n in names:
        r = post("/main/getTemplateItem.do", titl=n, pageNum=1).get("templateItem") or []
        pams += r[:1]  # 단지명으로 찾은 가장 최근 팸플릿 1개
    import pymupdf
    for x in pams:
        if x["seq"] in seen_pdf or x.get("ext") != "pdf": continue
        seen_pdf.add(x["seq"])
        pdf = f"{out}/pam_{x['seq']}.pdf"
        url = f"https://www.i-sh.co.kr/houseinfo/cmm/fileDownload.do?brdId={x['brdId']}&fileSeq={x['fileSeq']}&seq={x['seq']}&gubun=A&profile=real"
        if curl(url, out=pdf, t=180) < 10000:  # 예전 팸플릿은 fileDownload.do가 "파일이없습니다"를 돌려주므로 본사 첨부 주소로 받는다
            curl(f"https://www.i-sh.co.kr/main/com/file/innoFD.do?brdId={x['brdId']}&seq={x['seq']}&fileTp=A&fileSeq={x['fileSeq']}", out=pdf, t=180)
        if not open(pdf, "rb").read(5).startswith(b"%PDF"): continue
        try: doc = pymupdf.open(pdf)
        except Exception: continue
        title = x["titl"]
        for i, pg in enumerate(doc):
            txt = pg.get_text()
            if not re.search(r"평면|타입|TYPE|Type|㎡형|\d{2}[A-Z]\b", txt) and len(txt) > 30: continue
            f = f"{out}/{safe(title)}_p{i + 1}.jpg"
            pg.get_pixmap(dpi=110).save(f)
            idx.append({"complex": title, "gu": "", "type": "", "file": f, "source": f"전자팸플릿 {title} {i + 1}쪽", "label": txt[:60].replace("\n", " ")})
    json.dump(idx, open(f"{out}/index.json", "w"), ensure_ascii=False, indent=1)
    print(f"SH-{seq}: 단지 {len(codes)}곳, 평면도 후보 {len(idx)}장 → {out}")


if __name__ == "__main__":
    main()
