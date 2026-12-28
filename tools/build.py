"""report.json(그날 정리한 공고)을 docs/data.json으로 반영하고 평면도 이미지를 docs/fp/로 복사한다.
사용: python3 tools/build.py REPORT_JSON
- 좌표가 없는 단지는 OSM Nominatim으로 찾는다(주소, 역, 동 순서). 결과는 data/geocache.json에 캐시.
- first_seen은 이전 data.json에서 이어받고, 처음 보는 공고면 오늘 날짜를 넣는다.
- 출력: docs/data.json, docs/fp/*.jpg, 표준출력에 메일용 요약 JSON(mail_summary.json도 같은 폴더에 저장)
"""
import json, os, re, sys, time, shutil, subprocess, tempfile, urllib.parse, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS, CACHE = f"{ROOT}/docs", f"{ROOT}/data/geocache.json"
TODAY = str((dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).date())
UA = "seoul-rental-map/1.0 (https://github.com/hjt-skku/seoul-rental)"

rep = json.load(open(sys.argv[1]))
old = json.load(open(f"{DOCS}/data.json")) if os.path.exists(f"{DOCS}/data.json") else {"items": []}
first_seen = {x["id"]: x.get("first_seen", TODAY) for x in old.get("items", [])}
cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}


def nominatim(q):
    if q in cache: return cache[q]
    u = "https://nominatim.openstreetmap.org/search?format=json&limit=1&countrycodes=kr&q=" + urllib.parse.quote(q)
    r = subprocess.run(["curl", "-s", "-A", UA, "--max-time", "20", u], capture_output=True, text=True).stdout
    time.sleep(1.1)
    try:
        j = json.loads(r)
        cache[q] = {"lat": float(j[0]["lat"]), "lon": float(j[0]["lon"]), "name": j[0]["display_name"]} if j else None
    except Exception:
        return None
    return cache[q]


def road(a):  # "서울특별시 서초구 신반포로 270 (반포동)" -> "서초구신반포로270"
    return re.sub(r"\s|^서울(특별시)?", "", re.sub(r"\(.*?\)|,.*", "", a or ""))


def sh_xy(name, addr):
    """SH주택정보에서 단지명으로 찾아 주소가 같은 단지의 좌표를 쓴다(posX가 위도, posY가 경도)."""
    key = "SH " + road(addr)
    if key in cache: return cache[key]
    full = re.sub(r"\s", "", name)
    for q in dict.fromkeys([full, name.split(" ")[0], re.sub(r"[\d-]+단지$|\d+차$", "", full), full[-4:], full[:4]]):
        r = subprocess.run(["curl", "-s", "-A", "Mozilla/5.0", "-e", "https://www.i-sh.co.kr/houseinfo/main/mainPage.do", "--max-time", "20",
                            "-X", "POST", "--data", urllib.parse.urlencode({"keyword": q}),
                            "https://www.i-sh.co.kr/houseinfo/main/selectSearchList.do"], capture_output=True).stdout
        try: rows = json.loads(r).get("result5") or []
        except Exception: continue
        for x in rows:
            if road(x.get("addr")) == road(addr) and x.get("posX") and x.get("posY"):
                cache[key] = {"lat": float(x["posX"]), "lon": float(x["posY"]), "name": x["nm"]}
                return cache[key]
    return None


def locate(it):
    if it.get("lat") and it.get("lon"): return
    if it.get("source") == "SH":
        p = sh_xy(it["name"], it.get("address"))
        if p: it.update(lat=p["lat"], lon=p["lon"], loc_precision="주소"); return
    addr = it.get("address", "")
    num = re.search(r"(\d+)(?:-\d+)?(?:번지)?\s*$", re.sub(r"\(.*?\)", "", addr).strip())
    a = nominatim(re.sub(r"번지", "", re.sub(r"\(.*?\)", "", addr)).strip()) if addr else None
    if a and num and num.group(1) in a["name"].split(",")[0] + a["name"].split(",")[1]:
        it.update(lat=a["lat"], lon=a["lon"], loc_precision="주소"); return
    st = re.search(r"([가-힣0-9]+(?:\([가-힣]+\))?)역", it.get("station", "") + " " + it.get("name", ""))
    if st:
        s = nominatim(re.sub(r"\(.*?\)", "", st.group(1)) + "역 서울")
        if s: it.update(lat=s["lat"], lon=s["lon"], loc_precision=f"{st.group(1)}역 기준 근사"); return
    if a: it.update(lat=a["lat"], lon=a["lon"], loc_precision="동 기준 근사"); return
    it.update(loc_precision="위치 미확인")


os.makedirs(f"{DOCS}/fp", exist_ok=True)
keep = set()
for it in rep["items"]:
    it["first_seen"] = first_seen.get(it["id"], TODAY)
    it["new"] = it["first_seen"] == TODAY
    # 단지가 여럿인 공고(sites): 단지마다 id와 좌표를 붙이고, 지도에는 단지마다 따로 표시한다
    for k, s in enumerate(it.get("sites", [])):
        s["id"] = f"{it['id']}-s{k + 1}"
        s["kakao"] = f"https://map.kakao.com/link/search/{urllib.parse.quote(s['address'])}"
        t = {**s, "source": it.get("source")}
        locate(t)
        s.update({z: t[z] for z in ("lat", "lon", "loc_precision") if z in t})
    if it.get("sites"): it.pop("lat", None); it.pop("lon", None); it.pop("loc_precision", None)
    else: locate(it)
    q = urllib.parse.quote(it.get("address") or it["name"])
    it.setdefault("links", {})["kakao"] = f"https://map.kakao.com/link/search/{q}"
    out, moved = [], {}
    used = {os.path.basename(x) for x in it.get("floorplans", []) if x.startswith("fp/")}
    for k, src in enumerate(it.get("floorplans", [])):
        if src.startswith("fp/"):
            out.append(src); keep.add(os.path.basename(src)); continue
        given = src
        if src.startswith(("http://", "https://")):  # 주소로 준 이미지는 받아서 fp/에 둔다(원본 주소가 바뀌어도 남도록)
            tmp = os.path.join(tempfile.gettempdir(), f"fp_dl_{it['id']}_{k}.jpg")
            subprocess.run(["curl", "-sL", "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36",
                            "--max-time", "60", "-o", tmp, src])
            if os.path.exists(tmp) and os.path.getsize(tmp) > 5000: src = tmp
            else: continue
        n = k + 1
        while f"{it['id']}_{n}.jpg" in used: n += 1
        name = f"{it['id']}_{n}.jpg"; used.add(name)
        if os.path.exists(src):
            shutil.copy(src, f"{DOCS}/fp/{name}"); out.append(f"fp/{name}"); keep.add(name); moved[given] = f"fp/{name}"
    it["floorplans"] = out
    for u in it.get("units", []):  # units[].plan은 floorplans에 준 경로와 같은 값. 복사된 뒤의 경로로 바꾼다
        if "plan" in u: u["plan"] = moved.get(u["plan"], u["plan"])
        if u.get("plan") and u["plan"] not in out: u.pop("plan")
# 공실 단지: 처음 본 날짜를 이어받고 카카오맵 링크를 붙인다
old_vac = {x["id"]: x.get("first_seen", TODAY) for x in old.get("vacancies", [])}
for v in rep.get("vacancies", []):
    v["first_seen"] = old_vac.get(v["id"], TODAY)
    v["new"] = v["first_seen"] == TODAY
    v["kakao"] = f"https://map.kakao.com/link/search/{urllib.parse.quote(v.get('address') or v['name'])}"
    locate(v)
# 주거비 지원 정책(대출, 보증금 지원, 보증료, 이사비 등): 처음 본 날짜를 이어받는다
old_pol = {x["id"]: x.get("first_seen", TODAY) for x in old.get("policies", [])}
for p in rep.get("policies", []):
    p["first_seen"] = old_pol.get(p["id"], TODAY)
    p["new"] = p["first_seen"] == TODAY
for f in os.listdir(f"{DOCS}/fp"):
    if f not in keep: os.remove(f"{DOCS}/fp/{f}")

rep["items"].sort(key=lambda x: (not x["new"], x.get("schedule", {}).get("apply_end") or "9999"))
rep["updated"] = rep.get("updated") or (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
json.dump(rep, open(f"{DOCS}/data.json", "w"), ensure_ascii=False, indent=1)
os.makedirs(os.path.dirname(CACHE), exist_ok=True)
json.dump(cache, open(CACHE, "w"), ensure_ascii=False, indent=1)

summary = {
    "date": TODAY,
    "new": [x for x in rep["items"] if x["new"]],
    "open_count": len(rep["items"]),
    "seoulwide_new": [x for x in rep.get("seoulwide", []) if x["id"] not in {y["id"] for y in old.get("seoulwide", [])}],
    "vacancies_new": [x for x in rep.get("vacancies", []) if x["new"]],
    "vacancy_count": len(rep.get("vacancies", [])),
    "policies_new": [x for x in rep.get("policies", []) if x["new"]],
}
json.dump(summary, open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "mail_summary.json"), "w"), ensure_ascii=False, indent=1)
print(f"items {len(rep['items'])}, new {len(summary['new'])}, seoulwide {len(rep.get('seoulwide', []))}")
for x in rep["items"]:
    loc = x.get("loc_precision") or f"단지 {len(x['sites'])}곳, 주소로 찾은 곳 {sum(s.get('loc_precision') == '주소' for s in x['sites'])}"
    print(f"- {x['id']} {x['name']} | {loc} | 평면도 {len(x['floorplans'])} | {'신규' if x['new'] else ''}")
