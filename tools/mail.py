"""docs/data.json과 build.py가 만든 mail_summary.json으로 알림 메일 본문을 만든다.
사용: python3 tools/mail.py MAIL_SUMMARY_JSON  -> 같은 폴더에 mail.json {subject, body, htmlBody}
"""
import json, os, sys, html

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "https://hjt-skku.github.io/seoul-rental/"
summ = json.load(open(sys.argv[1]))
data = json.load(open(f"{ROOT}/docs/data.json"))
items, new, sw_new = data["items"], summ["new"], summ["seoulwide_new"]
e = html.escape
N = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔㉕㉖㉗㉘㉙㉚㉛㉜㉝㉞㉟㊱㊲㊳㊴㊵㊶㊷㊸㊹㊺㊻㊼㊽㊾㊿"
idx = {x["id"]: i for i, x in enumerate(items)}


def num(x): return N[idx[x["id"]]] if idx[x["id"]] < len(N) else "-"


def line(x):
    return f"{x['name']} ({x['gu']}, {x['category']}) | 청약 {x['schedule'].get('apply', '-')} | {x.get('summary', '')}"


subject = f"[임대주택] {summ['date']} 신규 {len(new)}건" + (f", 서울 전역 신규 {len(sw_new)}건" if sw_new else "") + \
    (f", 새 공실 {len(summ.get('vacancies_new', []))}곳" if summ.get("vacancies_new") else "") + \
    (f", 새 지원정책 {len(summ.get('policies_new', []))}건" if summ.get("policies_new") else "")
txt = [f"서울 공공임대 {summ['date']}", f"지도와 상세: {PAGE}", ""]
h = [f'<div style="font-family:sans-serif;font-size:15px;line-height:1.6;color:#111">',
     f'<p>서울 공공임대 {e(summ["date"])}<br><a href="{PAGE}">지도와 상세 보기</a></p>']
if new:
    txt.append(f"신규 {len(new)}건")
    h.append(f"<p><b>신규 {len(new)}건</b></p><ul>")
    for x in new:
        n = N[idx[x["id"]]] if idx.get(x["id"], 99) < len(N) else "-"
        txt.append(f"{n} {line(x)}")
        h.append(f'<li>{n} <a href="{PAGE}#{e(x["id"])}">{e(x["name"])}</a> ({e(x["gu"])}, {e(x["category"])})<br>'
                 f'청약 {e(x["schedule"].get("apply", "-"))}<br>{e(x.get("summary", ""))}</li>')
    h.append("</ul>")
else:
    txt.append("신규 없음")
    h.append("<p>신규 없음</p>")
rest = [x for x in items if not x.get("new")]
if rest:
    txt += ["", f"접수 중이거나 예정인 기존 공고 {len(rest)}건"] + [f"{num(x)} {x['name']} | 청약 {x['schedule'].get('apply', '-')}" for x in rest]
    h.append(f"<p>접수 중이거나 예정인 기존 공고 {len(rest)}건</p><ul>" +
             "".join(f"<li>{num(x)} {e(x['name'])}, 청약 {e(x['schedule'].get('apply', '-'))}</li>" for x in rest) + "</ul>")
if sw_new:
    txt += ["", "서울 전역 대상 신규"] + [f"- {x['name']} | {x['apply']}" for x in sw_new]
    h.append("<p>서울 전역 대상 신규</p><ul>" + "".join(f"<li>{e(x['name'])}, {e(x['apply'])}</li>" for x in sw_new) + "</ul>")
vn = summ.get("vacancies_new", [])
if vn:
    txt += ["", f"새로 공실이 난 단지 {len(vn)}곳(선착순 또는 상시 계약)"] + [f"- {x['name']} ({x['gu']}, {x['kind']}) | {x.get('summary', '')}" for x in vn]
    h.append(f"<p>새로 공실이 난 단지 {len(vn)}곳(선착순 또는 상시 계약)</p><ul>" +
             "".join(f'<li><a href="{PAGE}#{e(x["id"])}">{e(x["name"])}</a> ({e(x["gu"])}, {e(x["kind"])})<br>{e(x.get("summary", ""))}</li>' for x in vn) + "</ul>")
pols = data.get("policies", [])
if pols:
    pn = [x for x in pols if x.get("new")]
    po = [x for x in pols if not x.get("new") and x.get("status") in ("접수 중", "상시", "접수 예정")]
    if pn:
        txt += ["", f"새로 확인한 주거비 지원 정책 {len(pn)}건"] + [f"- {x['name']} [{x.get('status', '')}] {x.get('apply', '')} | {x.get('summary', '')}" for x in pn]
        h.append(f"<p><b>새로 확인한 주거비 지원 정책 {len(pn)}건</b></p><ul>" +
                 "".join(f'<li><a href="{PAGE}#{e(x["id"])}">{e(x["name"])}</a> [{e(x.get("status", ""))}] {e(x.get("apply", ""))}<br>{e(x.get("summary", ""))}</li>' for x in pn) + "</ul>")
    if po:
        txt += ["", f"신청할 수 있는 주거비 지원 정책 {len(po)}건"] + [f"- {x['name']} [{x.get('status', '')}] {x.get('apply', '')}" for x in po]
        h.append(f"<p>신청할 수 있는 주거비 지원 정책 {len(po)}건</p><ul>" +
                 "".join(f"<li>{e(x['name'])} [{e(x.get('status', ''))}] {e(x.get('apply', ''))}</li>" for x in po) + "</ul>")
boards = data.get("checked", {}).get("boards", [])
if boards:
    txt += ["", "운영사 홈페이지 대체 확인"] + [f"- {b}" for b in boards]
    h.append('<p style="color:#555;font-size:13px">운영사 홈페이지 대체 확인</p><ul style="color:#555;font-size:13px">' +
             "".join(f"<li>{e(b)}</li>" for b in boards) + "</ul>")
err = data.get("checked", {}).get("errors", [])
if err:
    txt += ["", "확인 실패: " + ", ".join(err)]
    h.append(f'<p style="color:#555;font-size:13px">확인 실패: {e(", ".join(err))}</p>')
h.append("</div>")
out = {"subject": subject, "body": "\n".join(txt), "htmlBody": "".join(h)}
json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "mail.json"), "w"), ensure_ascii=False, indent=1)
print(out["subject"]); print(out["body"])
