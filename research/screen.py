"""Daily buy-review candidates across all of KOSPI and KOSDAQ, KIS data only.

These are rules, not advice. A candidate is a name worth reading about today; buying still needs a
thesis file (journal/theses/) and an order the user confirms (research/orders.py).

Borrowed from the most-starred open-source screeners (checked on GitHub 2026-11-30):
  universe   KIS stock master files, parsed as in koreainvestment/open-trading-api (1.7k stars)
  filters    liquidity / no trading halt / no warning / no SPAC or preferred, as in ZhuLinsen/alphasift
             (635 stars) hard_filters, plus one pick per sector (its portfolio_profile hard_cap)
  trend      Minervini Trend Template, as in xang1234/stock-screener (427 stars, Korea supported)
  value      Greenblatt Magic Formula ranks (earnings yield + return on capital), with alphasift
             quality_value's guards (above the 20-day average, not chasing a big up day)

Data: master files give market cap, operating profit and ROE for every listed stock (one download).
Daily closes come from KIS and are cached under data/cache/kis_px/, so after the first run each stock
costs one call a day.
"""
import io
import zipfile
from datetime import date, timedelta
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MASTER_DIR = ROOT / "data" / "cache" / "kis_master"
PX_DIR = ROOT / "data" / "cache" / "kis_px"
MASTER_URL = "https://new.real.download.dws.co.kr/common/master/{}_code.mst.zip"

# Fixed-width tail of each master line (koreainvestment/open-trading-api stocks_info/kis_*_code_mst.py).
_MID = [("기준가", 9), ("u1", 5), ("u2", 5), ("거래정지", 1), ("정리매매", 1), ("관리종목", 1), ("시장경고", 2), ("경고예고", 1),
        ("불성실공시", 1), ("우회상장", 1), ("u3", 2), ("u4", 2), ("u5", 2), ("u6", 3), ("u7", 1), ("u8", 3), ("전일거래량", 12),
        ("u9", 12), ("상장일자", 8), ("u10", 15), ("u11", 21), ("u12", 2), ("u13", 7), ("우선주", 1)]
_END = [("매출액", 9), ("영업이익", 9), ("경상이익", 9), ("당기순이익", 5), ("ROE", 9), ("기준년월", 8), ("시가총액", 9),
        ("u18", 3), ("u19", 1), ("u20", 1), ("u21", 1)]
_HEAD = [("그룹코드", 2), ("시총규모", 1), ("업종", 4), ("업종중", 4), ("업종소", 4)]
LAYOUT = {"kospi": _HEAD + [(f"f{i}", 1) for i in range(5, 31)] + _MID + [(f"g{i}", 1) for i in range(4)] + _END,
          "kosdaq": _HEAD + [(f"f{i}", 1) for i in range(5, 26)] + _MID + [(f"g{i}", 1) for i in range(3)] + _END}
SPAC_FLAG = {"kospi": "f19", "kosdaq": "f14"}                                    # 기업인수목적회사 여부
FIN_FLAGS = {"kospi": ("f18", "f26", "f28"), "kosdaq": ("f13", "f21", "f23")}  # KRX 은행 / 증권 / 보험

FILTERS = {"mcap_min_eok": 3000, "turnover_min_eok": 10}  # 시가총액 3천억, 전일 거래대금 10억 이상
TOP = 3


def parse_master(text: str, market: str) -> pd.DataFrame:
    layout = LAYOUT[market]
    width, rows = sum(w for _, w in layout), []
    for line in text.splitlines():
        head, tail = line[:-width], line[-width:]
        r, i = {"code": head[:9].strip(), "name": head[21:].strip(), "market": market}, 0
        for k, w in layout:
            r[k] = tail[i:i + w].strip()
            i += w
        r["spac"], r["financial"] = r[SPAC_FLAG[market]], any(r[f] == "Y" for f in FIN_FLAGS[market])
        rows.append(r)
    df = pd.DataFrame(rows)
    for c in ("기준가", "전일거래량", "매출액", "영업이익", "ROE", "시가총액"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df[["code", "name", "market", "그룹코드", "업종", "거래정지", "정리매매", "관리종목", "시장경고", "우선주", "spac",
               "financial", "기준가", "전일거래량", "매출액", "영업이익", "ROE", "기준년월", "시가총액"]]


def master(refresh: bool = True) -> pd.DataFrame:
    MASTER_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for m in ("kospi", "kosdaq"):
        f = MASTER_DIR / f"{m}_code.mst"
        if refresh or not f.exists():
            z = zipfile.ZipFile(io.BytesIO(httpx.get(MASTER_URL.format(m), timeout=60).content))
            f.write_bytes(z.read(f"{m}_code.mst"))
        out.append(parse_master(f.read_text(encoding="cp949"), m))
    return pd.concat(out, ignore_index=True)


def universe(m: pd.DataFrame) -> pd.DataFrame:
    ok = ((m["그룹코드"] == "ST") & (m["거래정지"] != "Y") & (m["정리매매"] != "Y") & (m["관리종목"] != "Y")
          & m["시장경고"].isin(["00", "0", ""]) & m["우선주"].isin(["0", ""]) & (m["spac"] != "Y")
          & (m["시가총액"] >= FILTERS["mcap_min_eok"])
          & (m["기준가"] * m["전일거래량"] / 1e8 >= FILTERS["turnover_min_eok"]))
    return m[ok].reset_index(drop=True)


def cached_closes(kis, code: str, today: date | None = None) -> pd.Series:
    """About 13 months of closes; after the first run only the missing recent days are fetched."""
    today = today or date.today()
    PX_DIR.mkdir(parents=True, exist_ok=True)
    f = PX_DIR / f"{code}.csv"
    old = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0] if f.exists() else pd.Series(dtype=float)
    if len(old) and old.index[-1].date() >= today:
        return old
    start = old.index[-1].date() - timedelta(days=7) if len(old) else today - timedelta(days=400)
    new = kis.closes(code + ".KS", start, today)  # the suffix only selects the stock endpoint; KOSDAQ codes work too
    s = pd.concat([old[old.index < pd.Timestamp(start)], new]).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    s.rename("close").to_csv(f)
    return s


def features(px: pd.Series) -> dict | None:
    """Trend-template inputs from daily closes; None with less than a year of history."""
    if len(px) < 252:
        return None
    ma = {n: px.rolling(n).mean() for n in (20, 50, 150, 200)}
    r = lambda n: float(px.iloc[-1] / px.iloc[-1 - n] - 1)  # noqa: E731
    yr = px.tail(252)
    return {"last": float(px.iloc[-1]), "ma20": float(ma[20].iloc[-1]), "ma50": float(ma[50].iloc[-1]),
            "ma150": float(ma[150].iloc[-1]), "ma200": float(ma[200].iloc[-1]), "ma200_1m": float(ma[200].iloc[-22]),
            "low52": float(yr.min()), "high52": float(yr.max()), "ret_1d": r(1), "ret_60d": r(60),
            # IBD-style relative strength: the last quarter counts double
            "rs_raw": 0.4 * r(63) + 0.2 * r(126) + 0.2 * r(189) + 0.2 * r(251)}


def trend_fails(f: dict) -> list[str]:
    """Minervini Trend Template; `rs` is the 1-99 percentile across the whole universe."""
    why = []
    if not f["last"] > f["ma50"] > f["ma150"] > f["ma200"]:
        why.append("이평 정배열 아님")
    if not f["ma200"] > f["ma200_1m"]:
        why.append("200일 평균 하락 중")
    if not f["last"] >= 1.3 * f["low52"]:
        why.append("52주 저점 대비 +30% 미만")
    if not f["last"] >= 0.75 * f["high52"]:
        why.append("52주 고점 대비 -25% 넘게 하락")
    if not f["rs"] >= 70:
        why.append(f"RS {f['rs']:.0f} < 70")
    return why


def value_fails(f: dict) -> list[str]:
    """Magic Formula needs positive operating profit and ROE and skips financials; alphasift guards."""
    why = []
    if f["financial"]:
        why.append("금융업 제외")
    if not (f["영업이익"] > 0 and f["ROE"] > 0):
        why.append("영업이익 또는 ROE 0 이하")
    if not f["last"] > f["ma20"]:
        why.append("20일 평균 아래")
    if not f["ret_60d"] >= 0:
        why.append("60일 수익률 마이너스")
    if not f["ret_1d"] <= 0.05:
        why.append("오늘 +5% 넘게 급등")
    return why


def pick_diverse(order: pd.DataFrame, top: int = TOP) -> list:
    """Best-first, at most one name per sector (alphasift portfolio_profile max_same_bucket: 1)."""
    seen, out = set(), []
    for i, sector in order["업종"].items():
        if len(out) == top:
            break
        if sector not in seen:
            seen.add(sector)
            out.append(i)
    return out


def rank(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["rs"] = (df["rs_raw"].rank(pct=True) * 98 + 1).round(0)
    df["ey"] = (df["영업이익"] / df["시가총액"] * 100).round(1)  # operating-profit yield on market cap, %
    recs = df.to_dict("records")
    df["trend_fail"] = [" / ".join(trend_fails(r)) for r in recs]
    df["value_fail"] = [" / ".join(value_fails(r)) for r in recs]
    df["trend_score"] = df["rs"].where(df["trend_fail"] == "")
    v = df["value_fail"] == ""
    combined = df.loc[v, "ey"].rank(ascending=False) + df.loc[v, "ROE"].rank(ascending=False)  # lower = better
    df["value_score"] = (100 * (1 - combined.rank(pct=True)) + 100 / max(v.sum(), 1)).round(0)
    df["strategy"] = ""
    for name, col in (("추세", "trend_score"), ("가치", "value_score")):
        for i in pick_diverse(df[df[col].notna()].sort_values(col, ascending=False)):
            df.at[i, "strategy"] = (df.at[i, "strategy"] + "+" if df.at[i, "strategy"] else "") + name
    df["pick"] = df["strategy"] != ""
    return df


def screen(kis, held: set[str] = frozenset()) -> pd.DataFrame:
    uni, rows, skipped = universe(master()), [], 0
    for r in uni.to_dict("records"):
        try:
            f = features(cached_closes(kis, r["code"]))
        except Exception as e:  # one bad ticker must not sink the daily run
            print(f"{r['code']} {r['name']}: 가격 실패 {e}")
            f = None
        if f is None:
            skipped += 1
            continue
        t = r["code"] + (".KS" if r["market"] == "kospi" else ".KQ")
        rows.append({**r, **f, "ticker": t, "held": t in held})
    print(f"유니버스 {len(uni)}종목 중 {len(rows)}종목 평가, {skipped}종목 제외 (상장 1년 미만 또는 가격 실패)")
    return rank(rows)
