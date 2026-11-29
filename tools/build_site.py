"""Public portfolio site (one static page) from the dashboard CSVs: % and reasoning only.

  python tools/export_dashboard.py && python tools/build_site.py    -> site/index.html

Never written to the page: quantities, prices, average cost, order log, account numbers. Equity returns are %,
the bond book is a paper book (no real money). tests/test_site.py checks the leak rules.
"""
import csv
import html
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from research import journal as jr  # noqa: E402

SRC = ROOT / "outputs" / "dashboard"
OUT = ROOT / "site" / "index.html"
PUBLIC_POSITION_FIELDS = ("ticker", "company", "status", "opened", "return_pct", "kospi_pct", "vs_kospi_pp")


def read(name: str, src: Path) -> list[dict]:
    p = src / name
    return list(csv.DictReader(p.open(encoding="utf-8"))) if p.exists() else []


def e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def pct(v, unit="%") -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    n = 0.0 if abs(n) < 0.05 else n  # no "-0.0"
    return f"{'+' if n > 0 else ''}{n:.1f}{unit}"


def tone(v) -> str:
    try:
        return "up" if float(v) >= 0 else "down"
    except (TypeError, ValueError):
        return ""


PILL = {"hit": ("충족", "bad"), "ok": ("괜찮음", "good"), "manual": ("직접 확인", "muted"), "n/a": ("데이터 없음", "muted"),
        "high": ("높음", "bad"), "medium": ("중간", "warn"), "low": ("낮음", "muted"),
        "right": ("맞음", "good"), "wrong": ("틀림", "bad"), "pending": ("대기", "muted")}


def pill(key) -> str:
    text, cls = PILL.get(key, (key, "muted"))
    return f'<span class="pill {cls}">{e(text)}</span>'


def table(head: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return f'<p class="empty">{e(empty)}</p>'
    th = "".join(f"<th>{e(h)}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


CSS = """
/* Layout: one reading column with ledger-like tables, a research desk's blotter rather than a landing page */
:root { --bg:#f6f7f5; --panel:#ffffff; --fg:#1b1f1d; --muted:#5d6661; --line:#dde2de; --accent:#1f5f4a;
  --up:#b3261e; --down:#1d4fa8; --good:#1f7a4d; --bad:#b3261e; --warn:#9a6700;
  --sans:"IBM Plex Sans KR", system-ui, -apple-system, "Apple SD Gothic Neo", sans-serif;
  --mono:"IBM Plex Mono", ui-monospace, Menlo, monospace; }
@media (prefers-color-scheme: dark) { :root { --bg:#121614; --panel:#1a1f1c; --fg:#e6ebe7; --muted:#9aa59f; --line:#2c3430;
  --accent:#7cc4a6; --up:#ff8a80; --down:#8ab4ff; --good:#6fd3a0; --bad:#ff8a80; --warn:#f0c060; color-scheme: dark; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.65 var(--sans); }
.wrap { max-width:960px; margin:0 auto; padding-block:48px 64px; padding-left:max(16px, env(safe-area-inset-left));
  padding-right:max(16px, env(safe-area-inset-right)); display:grid; gap:48px; }
h1 { font-size:clamp(28px, 5vw, 40px); line-height:1.2; margin:0 0 8px; font-weight:600; letter-spacing:-0.01em; text-wrap:balance; }
h2 { font-size:20px; margin:0 0 4px; font-weight:600; }
h3 { font-size:17px; margin:0; font-weight:600; }
h4 { font-size:12px; margin:12px 0 4px; color:var(--muted); font-weight:500; letter-spacing:0.06em; }
.lede { color:var(--muted); max-width:62ch; margin:0; }
.kicker { font:500 12px var(--mono); color:var(--accent); letter-spacing:0.08em; text-transform:uppercase; margin-bottom:12px; }
.flow { display:flex; flex-wrap:wrap; gap:6px 4px; margin-top:16px; font:13px var(--mono); color:var(--muted); }
.flow span { border:1px solid var(--line); padding:2px 8px; border-radius:4px; background:var(--panel); }
.flow i { font-style:normal; }
.note { color:var(--muted); font-size:13px; margin:0 0 16px; max-width:70ch; }
.cards { display:grid; grid-template-columns:repeat(auto-fit, minmax(280px, 1fr)); gap:16px; }
.card { background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:20px; min-width:0; }
.card header { display:grid; gap:2px; }
.tk, code, .since { font-family:var(--mono); font-size:12px; color:var(--muted); font-weight:400; }
.ret { display:grid; margin:12px 0; }
.ret b { font:500 32px var(--mono); font-variant-numeric:tabular-nums; }
.ret span { font-size:13px; color:var(--muted); }
.up { color:var(--up); } .down { color:var(--down); }
.thesis { font-size:14px; margin:0; }
.kills { list-style:none; margin:0; padding:0; display:grid; gap:6px; font-size:13px; }
.kills small { display:block; color:var(--muted); font-family:var(--mono); font-size:12px; }
.pill { display:inline-block; font-size:12px; padding:0 8px; border-radius:999px; border:1px solid currentColor; white-space:nowrap; margin-right:4px; }
.pill.good { color:var(--good); } .pill.bad { color:var(--bad); } .pill.warn { color:var(--warn); } .pill.muted { color:var(--muted); }
.scroll { overflow-x:auto; border:1px solid var(--line); border-radius:6px; background:var(--panel); }
table { border-collapse:collapse; width:100%; font-size:13px; }
th, td { text-align:left; padding:8px 12px; border-bottom:1px solid var(--line); vertical-align:top; }
th { color:var(--muted); font-weight:500; font-size:12px; white-space:nowrap; }
tr:last-child td { border-bottom:0; }
td { font-variant-numeric:tabular-nums; }
.bsum { font:13px var(--mono); margin:0 0 12px; }
.empty { color:var(--muted); font-size:13px; }
footer { color:var(--muted); font-size:12px; border-top:1px solid var(--line); padding-top:16px; }
"""


def build(src: Path = SRC, theses: dict | None = None) -> str:
    theses = jr.load_theses() if theses is None else theses
    pos = [{k: p.get(k, "") for k in PUBLIC_POSITION_FIELDS} for p in read("positions.csv", src)]
    kill, risks = read("kill.csv", src), read("risks.csv", src)
    macro, book, calls = read("macro.csv", src), read("bond_book.csv", src), read("macro_calls.csv", src)
    asof = next((r["date"] for r in macro), date.today().isoformat())

    cards = []
    for p in pos:
        th = theses.get(p["ticker"], {})
        ks = "".join(f"<li>{pill(k['status'])} {e(k['criterion'])}<small>{e(k['latest'])}</small></li>"
                     for k in kill if k["ticker"] == p["ticker"])
        cards.append(f"""<article class="card">
  <header><h3>{e(p['company'])} <span class="tk">{e(p['ticker'])}</span></h3>
  <span class="since">{e(p['opened'])} 편입 · {e(jr.STATUS_KO.get(p['status'], p['status']))}</span></header>
  <div class="ret"><b class="{tone(p['return_pct'])}">{pct(p['return_pct'])}</b>
  <span>같은 기간 코스피 {pct(p['kospi_pct'])} · 초과 {pct(p['vs_kospi_pp'], '%p')}</span></div>
  <p class="thesis">{e(th.get('thesis', ''))}</p>
  <h4>틀리면 팔 조건</h4><ul class="kills">{ks or '<li class="empty">없음</li>'}</ul>
</article>""")

    risk_rows = [[e(r["ticker"]), pill(r["severity"]), e(r["risk"]), f"<code>{e(r['evidence'])}</code>"] for r in risks]
    macro_rows = [[e(r["label"]), f"{float(r['level']):.1f}bp" if r["unit"] == "bp" else f"{float(r['level']):.3f}%",
                   pct(r["chg_1w_bp"], "bp"), pct(r["chg_1m_bp"], "bp"), pct(r["chg_3m_bp"], "bp")] for r in macro]
    book_head = ""
    if book:
        face = sum(float(b["face_eok"]) for b in book)
        wavg = lambda f: sum(float(b[f]) * float(b["face_eok"]) for b in book) / face
        book_head = (f"<p class='bsum'>액면 {face:.0f}억 · 가중 YTM {wavg('yield'):.2f}% · 수정듀레이션 {wavg('mod_dur'):.2f} · "
                     f"DV01 {sum(float(b['dv01_mn']) for b in book):.2f}백만원/bp · 편입 후 {pct(wavg('return_pct'))}</p>")
    book_rows = [[e(b["issuer"]), e(b["face_eok"]), f"{float(b['yield']):.2f}%", pct(b["yield_chg_bp"], "bp"),
                  e(b["years_left"]), e(b["mod_dur"]), pct(b["return_pct"]), e(b["kill"])] for b in book]
    CALL = {"up": "상승", "down": "하락", "flat": "보합"}
    call_rows = [[e(c["event"]), e(c["series"]), CALL.get(c["call"], e(c["call"])), CALL.get(c.get("actual") or "", "—"),
                  pct(c.get("move_bp"), "bp"), pill(c["status"]), e(c["why"])] for c in calls]
    done = [c for c in calls if c["status"] != "pending"]
    hit = sum(c["status"] == "right" for c in done)

    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>투자 리서치 일지</title>
<meta name="description" content="재무제표, AI 반대 논거 토론, 리스크 검토를 거친 매매 기록과 크레딧 모의 북, 매크로 콜 채점.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>{CSS}</style></head>
<body><main class="wrap">
<header>
  <div class="kicker">Research journal · {e(asof)} 기준</div>
  <h1>투자 리서치 일지</h1>
  <p class="lede">숫자로 질문을 만들고, AI 반대 논거와 토론하고, 리스크를 점검한 뒤에 매매한다. 모든 포지션에는 틀리면 판다는 조건이 붙어 있고, 코드가 최신 재무 지표로 판정한다. 채권은 크레딧 모의 북과 매크로 예상 채점으로 연습한다.</p>
  <div class="flow"><span>재무제표</span><i>→</i><span>숫자가 던지는 질문</span><i>→</i><span>BULL vs AI BEAR 토론</span><i>→</i><span>독립 심판</span><i>→</i><span>리스크 관리자</span><i>→</i><span>논거와 팔 조건</span><i>→</i><span>주문과 기록</span></div>
</header>
<section id="equity"><h2>주식 포지션</h2>
  <p class="note">수익률은 평균 매입가 대비 %, 코스피는 편입일부터 같은 기간. 수량·가격·금액은 공개하지 않는다.</p>
  <div class="cards">{''.join(cards) or '<p class="empty">보유 종목 없음</p>'}</div></section>
<section id="risk"><h2>리스크 관리자 검토</h2>
  <p class="note">토론 뒤 별도의 AI 리스크 관리자가 근거 id를 달아 낸 리스크. 근거 id가 틀린 항목은 코드가 걸러낸다.</p>
  {table(["종목", "심각도", "리스크", "근거"], risk_rows, "검토 없음")}</section>
<section id="macro"><h2>채권 매크로 스냅샷</h2>
  <p class="note">한국은행 ECOS 시장금리. 스프레드·기울기는 bp, 변화는 모두 bp. 국고 3년 − 기준금리는 시장이 추가 인상·인하를 얼마나 반영했는지.</p>
  {table(["지표", "수준", "1주", "1개월", "3개월"], macro_rows, "데이터 없음")}</section>
<section id="book"><h2>크레딧 모의 북</h2>
  <p class="note">실제 매수 없는 연습용 회사채 북. 등급 커브(회사채 3년 AA-·BBB-) 변동으로 평가하고 듀레이션·DV01·캐리를 계산한다.</p>
  {book_head}{table(["종목", "액면(억)", "YTM", "편입 후", "잔존(년)", "듀레이션", "수익률", "팔 조건"], book_rows, "포지션 없음")}</section>
<section id="calls"><h2>매크로 콜 채점</h2>
  <p class="note">금통위 같은 이벤트 전에 방향과 이유를 적고, 이벤트 뒤 ECOS 실제 값으로 채점한다. 지금까지 {hit}/{len(done)} 적중, 대기 {len(calls) - len(done)}.</p>
  {table(["이벤트", "지표", "예상", "실제", "움직임", "결과", "이유"], call_rows, "첫 콜은 2027년 1월 금통위 전에 적는다.")}</section>
<footer>투자 권유가 아닌 개인 학습 기록입니다. 데이터: 한국투자증권 체결(비율만), Yahoo Finance, 한국은행 ECOS. 생성 {e(date.today().isoformat())}.</footer>
</main></body></html>
"""


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(build(), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
