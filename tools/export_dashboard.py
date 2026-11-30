"""Snapshot for the web dashboard: positions, kill criteria, risks, orders -> outputs/dashboard/*.csv.

  python tools/export_dashboard.py

Local only (outputs/ is git-ignored). Claude uploads the CSVs to the private claude.ai dashboard.
"""
import csv
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from research import journal as jr  # noqa: E402
from research import market as mk  # noqa: E402

OUT = ROOT / "outputs" / "dashboard"
BOND_LABEL = {"BASE": "기준금리", "CD91": "CD 91일", "KTB3": "국고 3년", "KTB10": "국고 10년", "AA3": "회사채 AA- 3년",
               "BBB3": "회사채 BBB- 3년", "AA_SPREAD": "AA- 스프레드", "BBB_SPREAD": "BBB- 스프레드",
               "SLOPE_10_3": "10년-3년 기울기", "KTB3_BASE": "국고 3년-기준금리"}


def write(name: str, rows: list[dict], cols: list[str]):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def positions(trades: pd.DataFrame, theses: dict) -> list[dict]:
    rounds = [r for r in jr.rounds(trades) if r["closed"] is None]
    allpx = mk.prices([r["ticker"] for r in rounds] + ["^KS11"], period="1y", refresh=True)
    kospi, out = allpx["^KS11"].dropna(), []
    for r in rounds:
        t, start = r["ticker"], pd.Timestamp(r["opened"])
        px = allpx[t].dropna()
        since, k = px[px.index >= start], kospi[kospi.index >= start]
        last, avg = float(px.iloc[-1]), r["cost_open"] / r["qty"]
        ret, kret = (last / avg - 1) * 100, (float(k.iloc[-1]) / float(k.iloc[0]) - 1) * 100
        th = theses.get(t) or {}
        out.append({"ticker": t, "company": th.get("company", t), "status": th.get("status", "논거 없음"),
                    "opened": f"{start:%Y-%m-%d}", "qty": r["qty"], "avg_cost": round(avg), "last": round(last),
                    "last_date": f"{px.index[-1]:%Y-%m-%d}", "return_pct": round(ret, 1), "kospi_pct": round(kret, 1),
                    "vs_kospi_pp": round(ret - kret, 1), "from_high_pct": round((last / float(since.max()) - 1) * 100, 1),
                    "ma20": round(float(px.tail(20).mean())), "ma60": round(float(px.tail(60).mean()))})
    return out


def main():
    theses = jr.load_theses()
    pos = positions(jr.load_trades(jr.TRADES), theses)
    write("positions.csv", pos, list(pos[0]) if pos else ["ticker"])
    kill = [{"ticker": t, "criterion": c["criterion"], "status": c["status"], "latest": c.get("text") or "",
             "why": c.get("why") or ""} for t, cs in jr.kill_status(theses).items() for c in cs]
    write("kill.csv", kill, ["ticker", "criterion", "status", "latest", "why"])
    risks = []
    for t, th in theses.items():
        j = ROOT / "outputs" / "debates" / Path(th.get("debate") or "none").with_suffix(".json").name
        rv = (json.loads(j.read_text(encoding="utf-8")).get("risk") or {}) if j.exists() else {}
        risks += [{"ticker": t, "severity": x.get("severity", ""), "risk": x.get("risk", ""),
                   "evidence": ", ".join(x.get("evidence_ids") or [])} for x in rv.get("risks") or []]
    write("risks.csv", risks, ["ticker", "severity", "risk", "evidence"])
    log = ROOT / "data" / "orders.jsonl"
    orders = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.exists() else []
    write("orders.csv", orders, ["time", "broker", "env", "side", "ticker", "qty", "price", "order_no", "reason"])
    n_bonds = bonds_export()
    n_today = today_export(pos)
    n_picks = picks_export({p["ticker"] for p in pos})
    print({"today": n_today, "picks": n_picks, "positions": len(pos), "kill": len(kill), "risks": len(risks), "orders": len(orders), **n_bonds, "dir": str(OUT)})


def bonds_export() -> dict:
    """ECOS macro snapshot, paper credit book and macro calls. Skipped (not failed) without ECOS_API_KEY."""
    from datetime import date, timedelta
    from research import bonds as bd
    try:
        df = bd.rates(date.today() - timedelta(days=400))
    except bd.BrokerError as e:
        print("채권 데이터 건너뜀:", e)
        return {}
    macro = [{**r, "label": BOND_LABEL.get(r["series"], r["series"]), "level": round(r["level"], 3)} for r in bd.snapshot(df)]
    write("macro.csv", macro, ["series", "label", "unit", "date", "level", "chg_1w_bp", "chg_1m_bp", "chg_3m_bp"])
    marks = bd.mark(bd.load_book(), df) if bd.BOOK.exists() else []
    write("bond_book.csv", [{**m, "kill": " / ".join(f"{k['status']}: {k['rule']}" for k in m["kill"])} for m in marks],
          ["id", "issuer", "rating", "curve", "face_eok", "entry_yield", "yield", "yield_chg_bp", "years_left", "mod_dur",
           "price", "return_pct", "carry_pct", "dv01_mn", "kill"])
    calls = bd.score_views(bd.load_views(), df)
    write("macro_calls.csv", calls, ["file", "event", "series", "call", "actual", "move_bp", "status", "why"])
    return {"macro": len(macro), "bond_book": len(marks), "macro_calls": len(calls)}


INDICES = [("주식", "^KS11", "KOSPI"), ("주식", "^KQ11", "KOSDAQ"), ("주식", "^N225", "닛케이225"), ("주식", "000001.SS", "상해종합"),
           ("주식", "^HSI", "항셍"), ("주식", "^GSPC", "S&P500"), ("주식", "^IXIC", "나스닥"), ("주식", "^SOX", "필라델피아 반도체"),
           ("환율", "KRW=X", "원/달러")]
COINS = "KRW-BTC,KRW-ETH,KRW-XRP,KRW-SOL,KRW-USDT"


def today_export(pos: list[dict]) -> int:
    """One-day moves: indices (Korea from KIS), ECOS rates vs the previous business day, Upbit coins, my holdings."""
    from datetime import date, timedelta
    import httpx
    from research import bonds as bd

    px = mk.prices([t for _, t, _ in INDICES] + [p["ticker"] for p in pos], period="1mo", refresh=True)
    day = lambda t: px[t].dropna().tail(2)  # noqa: E731
    rows = []
    for g, t, n in INDICES:
        s = day(t)
        if len(s) == 2:
            rows.append({"group": g, "name": n, "date": f"{s.index[-1]:%Y-%m-%d}", "last": round(float(s.iloc[-1]), 2),
                         "chg": round(float(s.iloc[-1] / s.iloc[-2] - 1) * 100, 2), "unit": "%"})
    try:
        df = bd.rates(date.today() - timedelta(days=20)).dropna(how="all")
        df = df[(df.diff().abs().sum(axis=1) > 0) | (df.index == df.index[-1])].tail(2)  # skip carried-forward weekend rows
        for c in df.columns:
            isbp = c in ("AA_SPREAD", "BBB_SPREAD", "SLOPE_10_3", "KTB3_BASE")
            rows.append({"group": "채권", "name": BOND_LABEL.get(c, c), "date": f"{df.index[-1]:%Y-%m-%d}",
                         "last": round(float(df[c].iloc[-1]), 3), "unit": "bp", "level_unit": "bp" if isbp else "%",
                         "chg": round(float(df[c].iloc[-1] - df[c].iloc[-2]) * (1 if isbp else 100), 1)})
    except bd.BrokerError as e:
        print("채권 데이터 건너뜀:", e)
    for x in httpx.get("https://api.upbit.com/v1/ticker", params={"markets": COINS}, timeout=10).json():
        d = x["trade_date_kst"]
        rows.append({"group": "디지털 자산", "name": x["market"].replace("KRW-", ""), "date": f"{d[:4]}-{d[4:6]}-{d[6:]}",
                     "last": x["trade_price"], "chg": round(x["signed_change_rate"] * 100, 2), "unit": "%"})
    for p in pos:
        s = day(p["ticker"])
        rows.append({"group": "내 자산", "name": p["ticker"], "date": f"{s.index[-1]:%Y-%m-%d}", "last": round(float(s.iloc[-1])),
                     "chg": round(float(s.iloc[-1] / s.iloc[-2] - 1) * 100, 2), "unit": "%", "qty": p["qty"],
                     "prev": round(float(s.iloc[-2])), "avg_cost": p["avg_cost"]})
    write("today.csv", rows, ["group", "name", "date", "last", "chg", "unit", "level_unit", "qty", "prev", "avg_cost"])
    return len(rows)


def picks_export(held: set[str]) -> int:
    """Daily buy-review candidates across KOSPI and KOSDAQ (research/screen.py). Skipped without KIS keys."""
    from research import brokers as br, screen

    kis = br.KIS.from_env()
    if not kis:
        print("매수 검토 후보 건너뜀: 한투 키 없음")
        return 0
    df = screen.screen(kis, held)
    df["sector"] = ""
    for i in df.index[df["pick"]]:  # sector names only for the few picks (one quote call each)
        df.at[i, "sector"] = kis.quote(df.at[i, "code"]).get("bstp_kor_isnm", "")
    df["market"] = df["market"].str.upper()
    for c in ("ret_1d", "ret_60d"):
        df[c] = (df[c] * 100).round(1)
    df = df.sort_values(["pick", "trend_score", "value_score"], ascending=False)
    write("picks.csv", df.round(1).to_dict("records"),
          ["ticker", "name", "market", "sector", "pick", "strategy", "trend_score", "value_score", "held", "last", "ma50",
           "ma200", "high52", "low52", "rs", "ret_1d", "ret_60d", "ey", "ROE", "시가총액", "기준년월", "trend_fail", "value_fail"])
    return len(df)

if __name__ == "__main__":
    main()
