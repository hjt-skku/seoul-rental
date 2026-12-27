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


def locate(it):
    if it.get("lat") and it.get("lon"): return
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
    locate(it)
    q = urllib.parse.quote(it.get("address") or it["name"])
    it.setdefault("links", {})["kakao"] = f"https://map.kakao.com/link/search/{q}"
    out = []
    for k, src in enumerate(it.get("floorplans", [])):
        if src.startswith("fp/"):
            out.append(src); keep.add(os.path.basename(src)); continue
        if src.startswith(("http://", "https://")):  # 주소로 준 이미지는 받아서 fp/에 둔다(원본 주소가 바뀌어도 남도록)
            tmp = os.path.join(tempfile.gettempdir(), f"fp_dl_{it['id']}_{k}.jpg")
            subprocess.run(["curl", "-sL", "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36",
                            "--max-time", "60", "-o", tmp, src])
            if os.path.exists(tmp) and os.path.getsize(tmp) > 5000: src = tmp
            else: continue
        name = f"{it['id']}_{k + 1}.jpg"
        if os.path.exists(src):
            shutil.copy(src, f"{DOCS}/fp/{name}"); out.append(f"fp/{name}"); keep.add(name)
    it["floorplans"] = out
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
    print(f"- {x['id']} {x['name']} | {x.get('loc_precision')} | 평면도 {len(x['floorplans'])} | {'신규' if x['new'] else ''}")
