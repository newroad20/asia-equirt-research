"""Credit paper portfolio and macro practice (no real orders): learn to run a KRW corporate bond book.

  python -m research.bonds          macro snapshot + paper book marks + your macro calls scored

Market data: 한국은행 ECOS Open API (free key: https://ecos.bok.or.kr/api/ -> 인증키 신청), ECOS_API_KEY in .env.
  817Y002 시장금리(일별): 국고채 3·10년, 회사채 3년 AA- / BBB-, CD 91일
  722Y001 한국은행 기준금리

Your files (public, no money in them; it is a paper book):
  journal/bonds/book.yaml         positions: issuer, rating curve, maturity, coupon, entry date, why, kill rules
  journal/bonds/views/*.yaml      macro calls written BEFORE an event (금통위 etc.), scored after it from ECOS

Marking: no free issue-level 민평 yield, so each bond moves with its rating curve (AA- or BBB- 3Y)
plus a fixed spread to that curve set at entry. shortcut: curve-based, upgrade to 민평 data when available.
"""
import math
import os
from datetime import date, timedelta

import pandas as pd
import yaml

from .brokers import ROOT, BrokerError, _client, _env

BOOK = ROOT / "journal" / "bonds" / "book.yaml"
VIEWS = ROOT / "journal" / "bonds" / "views"
ECOS = "https://ecos.bok.or.kr/api"
# series name -> (stat code, item name as ECOS lists it)
SERIES = {
    "BASE": ("722Y001", "한국은행 기준금리"),
    "CD91": ("817Y002", "CD(91일)"),
    "KTB3": ("817Y002", "국고채(3년)"),
    "KTB10": ("817Y002", "국고채(10년)"),
    "AA3": ("817Y002", "회사채(3년, AA-)"),
    "BBB3": ("817Y002", "회사채(3년, BBB-)"),
}
CURVES = {"AA-": "AA3", "BBB-": "BBB3", "KTB": "KTB3"}
# derived series, in bp: credit spreads and curve slope
DERIVED = {"AA_SPREAD": ("AA3", "KTB3"), "BBB_SPREAD": ("BBB3", "KTB3"), "SLOPE_10_3": ("KTB10", "KTB3"),
           "KTB3_BASE": ("KTB3", "BASE")}


# ---------- ECOS ----------
def _get(http, url: str) -> dict:
    d = http.get(url).json()
    body = next((v for k, v in d.items() if k != "RESULT"), None)
    if body is None:
        r = d.get("RESULT", {})
        raise BrokerError(f"ECOS {r.get('CODE', '?')}: {r.get('MESSAGE', d)}")
    return body


def rates(start: date, end: date | None = None, key: str | None = None, transport=None) -> pd.DataFrame:
    """Daily levels (%) for SERIES plus DERIVED spreads (bp), forward-filled across holidays."""
    _env()
    key = key or os.environ.get("ECOS_API_KEY")
    if not key:
        raise BrokerError("ECOS_API_KEY가 .env에 없습니다 (https://ecos.bok.or.kr/api/ 에서 무료 발급)")
    end = end or date.today()
    http, cols, codes = _client(transport), {}, {}
    for stat in sorted({s for s, _ in SERIES.values()}):
        items = _get(http, f"{ECOS}/StatisticItemList/{key}/json/kr/1/500/{stat}")["row"]
        codes[stat] = {(i["ITEM_NAME"], i.get("CYCLE")): i["ITEM_CODE"] for i in items}
    for name, (stat, item) in SERIES.items():
        code = codes[stat].get((item, "D"))
        if code is None:
            raise BrokerError(f"ECOS {stat}: 일별 항목 '{item}'을 찾지 못했습니다")
        rows = _get(http, f"{ECOS}/StatisticSearch/{key}/json/kr/1/10000/{stat}/D/{start:%Y%m%d}/{end:%Y%m%d}/{code}")["row"]
        cols[name] = pd.Series({pd.Timestamp(r["TIME"]): float(r["DATA_VALUE"]) for r in rows if r.get("DATA_VALUE")})
    df = pd.DataFrame(cols).sort_index().ffill()
    for name, (a, b) in DERIVED.items():
        df[name] = ((df[a] - df[b]) * 100).round(1)
    return df


def snapshot(df: pd.DataFrame) -> list[dict]:
    """Latest level and change over 1 week / 1 month / 3 months for every column (changes in bp)."""
    last = df.index[-1]
    out = []
    for c in df.columns:
        s = df[c].dropna()
        mult = 1 if c in DERIVED else 100
        row = {"series": c, "unit": "bp" if c in DERIVED else "%", "date": f"{last:%Y-%m-%d}", "level": float(s.iloc[-1])}
        for lab, days in (("1w", 7), ("1m", 30), ("3m", 91)):
            prev = s[s.index <= last - timedelta(days=days)]
            row[f"chg_{lab}_bp"] = round((s.iloc[-1] - prev.iloc[-1]) * mult, 1) if len(prev) else None
        out.append(row)
    return out


# ---------- bond math (quarterly coupons, the KRW corporate convention) ----------
def price(ytm: float, coupon: float, years: float, freq: int = 4) -> float:
    """Clean price per 100 face from yield (% p.a.), coupon (% p.a.), years to maturity.
    Accrued interest is taken out so coupons are not counted twice: mark() adds them as carry."""
    if years <= 0:
        return 100.0
    n = max(1, math.ceil(years * freq - 1e-9))
    first = years * freq - (n - 1)  # periods to the next coupon (0 < first <= 1)
    y, c = ytm / 100 / freq, coupon / freq
    dirty = sum(c / (1 + y) ** (first + k) for k in range(n)) + 100 / (1 + y) ** (first + n - 1)
    return dirty - c * (1 - first)


def mod_duration(ytm: float, coupon: float, years: float) -> float:
    h = 0.01  # 1bp in % terms
    return (price(ytm - h, coupon, years) - price(ytm + h, coupon, years)) / (2 * price(ytm, coupon, years) * h / 100)


def _years(d0, d1) -> float:
    return (pd.Timestamp(d1) - pd.Timestamp(d0)).days / 365.0


def _on(s: pd.Series, d) -> float:
    s = s.dropna()
    s = s[s.index <= pd.Timestamp(d)]
    if s.empty:
        raise BrokerError(f"{pd.Timestamp(d):%Y-%m-%d} 이전 금리 데이터가 없습니다")
    return float(s.iloc[-1])


# ---------- paper book ----------
def load_book(path=None) -> list[dict]:
    path = path or BOOK
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for p in doc.get("positions") or []:
        for k in ("id", "issuer", "curve", "maturity", "coupon", "entry_date", "face_eok", "why"):
            if p.get(k) in (None, ""):
                raise ValueError(f"{path.name}: position {p.get('id', '?')} needs '{k}'")
        if p["curve"] not in CURVES:
            raise ValueError(f"{path.name}: {p['id']} curve must be one of {list(CURVES)}")
        for k in p.get("kill") or []:
            if not (k.get("text") or (k.get("metric") in DERIVED and ("above" in k) != ("below" in k))):
                raise ValueError(f"{path.name}: {p['id']} kill rule {k} needs text, or a metric from {list(DERIVED)} "
                                 "with exactly one of above/below (bp)")
        out.append(p)
    return out


def check_kill(p: dict, df: pd.DataFrame) -> list[dict]:
    out = []
    for k in p.get("kill") or []:
        if k.get("text"):
            out.append({"rule": k["text"], "status": "manual", "why": k.get("why", "")})
            continue
        op = "above" if "above" in k else "below"
        v = float(df[k["metric"]].dropna().iloc[-1])
        hit = v > k[op] if op == "above" else v < k[op]
        out.append({"rule": f"{k['metric']} {'>' if op == 'above' else '<'} {k[op]}bp", "status": "hit" if hit else "ok",
                    "value": v, "why": k.get("why", "")})
    return out


def mark(book: list[dict], df: pd.DataFrame, asof=None) -> list[dict]:
    """Each position's yield, price, duration and return since entry, moved with its rating curve."""
    asof = pd.Timestamp(asof or df.index[-1])
    out = []
    for p in book:
        curve = df[CURVES[p["curve"]]]
        y0 = float(p["entry_yield"]) if p.get("entry_yield") is not None else _on(curve, p["entry_date"])
        y1 = y0 + _on(curve, asof) - _on(curve, p["entry_date"])  # spread to the curve held fixed
        t0, t1 = _years(p["entry_date"], p["maturity"]), _years(asof, p["maturity"])
        p0, p1 = price(y0, p["coupon"], t0), price(y1, p["coupon"], t1)
        carry = p["coupon"] * _years(p["entry_date"], asof)  # coupon earned per 100 face
        dur = mod_duration(y1, p["coupon"], t1)
        out.append({"id": p["id"], "issuer": p["issuer"], "rating": p.get("rating", p["curve"]), "curve": p["curve"],
                    "face_eok": p["face_eok"], "entry_yield": round(y0, 3), "yield": round(y1, 3),
                    "yield_chg_bp": round((y1 - y0) * 100, 1), "years_left": round(t1, 2), "mod_dur": round(dur, 2),
                    "price": round(p1, 3), "return_pct": round(((p1 + carry) / p0 - 1) * 100, 2),
                    "carry_pct": round(carry / p0 * 100, 2),
                    "dv01_mn": round(p["face_eok"] * 100 * p1 / 100 * dur / 1e4, 3),  # 백만원 per 1bp (1억 = 100백만)
                    "kill": check_kill(p, df)})
    return out


def book_summary(marks: list[dict]) -> dict:
    face = sum(m["face_eok"] for m in marks)
    if not face:
        return {"face_eok": 0}
    w = lambda f: round(sum(m[f] * m["face_eok"] for m in marks) / face, 2)
    return {"face_eok": face, "yield": w("yield"), "mod_dur": w("mod_dur"), "return_pct": w("return_pct"),
            "dv01_mn": round(sum(m["dv01_mn"] for m in marks), 2)}


# ---------- macro calls ----------
def load_views(folder=None) -> list[dict]:
    folder = folder or VIEWS
    out = []
    for f in sorted(folder.glob("*.yaml")) if folder.exists() else []:
        v = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        for k in ("made", "check_on", "calls"):
            if not v.get(k):
                raise ValueError(f"{f.name}: '{k}' is required")
        for c in v["calls"]:
            if c.get("series") not in {**SERIES, **DERIVED} or c.get("direction") not in ("up", "down", "flat"):
                raise ValueError(f"{f.name}: call {c} needs series from {list(SERIES) + list(DERIVED)} and direction up/down/flat")
        v["_file"] = f.name
        out.append(v)
    return out


def score_views(views: list[dict], df: pd.DataFrame) -> list[dict]:
    """Each call: the move from `made` to `check_on` (bp) against your direction. flat = within `band_bp` (default 5)."""
    out = []
    for v in views:
        due = pd.Timestamp(v["check_on"]) <= df.index[-1]
        for c in v["calls"]:
            row = {"file": v["_file"], "event": v.get("event", ""), "series": c["series"], "call": c["direction"],
                   "why": c.get("why", ""), "status": "pending"}
            if due:
                mult = 1 if c["series"] in DERIVED else 100
                move = round((_on(df[c["series"]], v["check_on"]) - _on(df[c["series"]], v["made"])) * mult, 1)
                band = c.get("band_bp", 5)
                actual = "flat" if abs(move) <= band else ("up" if move > 0 else "down")
                row.update(move_bp=move, actual=actual, status="right" if actual == c["direction"] else "wrong")
            out.append(row)
    return out


def report(df: pd.DataFrame | None = None) -> str:
    df = rates(date.today() - timedelta(days=400)) if df is None else df
    fmt = lambda v: "-" if v is None else f"{v:+.1f}bp"
    L = [f"## 매크로 스냅샷 ({df.index[-1]:%Y-%m-%d})", "| 지표 | 수준 | 1주 | 1개월 | 3개월 |", "|---|---|---|---|---|"]
    for r in snapshot(df):
        lvl = f"{r['level']:.1f}bp" if r["unit"] == "bp" else f"{r['level']:.3f}%"
        L.append(f"| {r['series']} | {lvl} | {fmt(r['chg_1w_bp'])} | {fmt(r['chg_1m_bp'])} | {fmt(r['chg_3m_bp'])} |")
    if BOOK.exists():
        marks = mark(load_book(), df)
        s = book_summary(marks)
        L += ["", f"## 모의 북 ({s['face_eok']}억, 가중 YTM {s.get('yield')}%, 수정듀레이션 {s.get('mod_dur')}, "
                  f"DV01 {s.get('dv01_mn')}백만원/bp, 편입 후 {s.get('return_pct')}%)",
              "| 종목 | 커브 | 편입→현재 YTM | 잔존 | 듀레이션 | 수익률 | 팔 조건 |", "|---|---|---|---|---|---|---|"]
        for m in marks:
            flags = " ".join({"hit": "🔴", "ok": "🟢", "manual": "⚪"}[k["status"]] for k in m["kill"])
            L.append(f"| {m['issuer']} | {m['curve']} | {m['entry_yield']}→{m['yield']}% | {m['years_left']}y | "
                     f"{m['mod_dur']} | {m['return_pct']:+.2f}% | {flags} |")
    sc = score_views(load_views(), df)
    if sc:
        done = [x for x in sc if x["status"] != "pending"]
        right = sum(x["status"] == "right" for x in done)
        L += ["", f"## 내 매크로 콜 ({right}/{len(done)} 맞음, 대기 {len(sc) - len(done)})",
              "| 이벤트 | 지표 | 내 예상 | 실제 | 결과 |", "|---|---|---|---|---|"]
        for x in sc:
            L.append(f"| {x['event']} | {x['series']} | {x['call']} | {x.get('actual', '-')} {fmt(x.get('move_bp'))} | {x['status']} |")
    return "\n".join(L)


if __name__ == "__main__":
    print(report())
