"""Snapshot for the web dashboard: positions, kill criteria, risks, orders -> outputs/dashboard/*.csv.

  python tools/export_dashboard.py

Local only (outputs/ is git-ignored). Claude uploads the CSVs to the private claude.ai dashboard.
"""
import csv
import json
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from research import journal as jr  # noqa: E402

OUT = ROOT / "outputs" / "dashboard"


def write(name: str, rows: list[dict], cols: list[str]):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _closes(ticker: str) -> pd.Series:
    s = yf.Ticker(ticker).history(period="1y")["Close"]
    s.index = s.index.tz_localize(None)
    return s


def positions(trades: pd.DataFrame, theses: dict) -> list[dict]:
    kospi, out = _closes("^KS11"), []
    for r in jr.rounds(trades):
        if r["closed"] is not None:
            continue
        t, start = r["ticker"], pd.Timestamp(r["opened"])
        px = _closes(t)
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
    print({"positions": len(pos), "kill": len(kill), "risks": len(risks), "orders": len(orders), **n_bonds, "dir": str(OUT)})


def bonds_export() -> dict:
    """ECOS macro snapshot, paper credit book and macro calls. Skipped (not failed) without ECOS_API_KEY."""
    from datetime import date, timedelta
    from research import bonds as bd
    try:
        df = bd.rates(date.today() - timedelta(days=400))
    except bd.BrokerError as e:
        print("채권 데이터 건너뜀:", e)
        return {}
    LABEL = {"BASE": "기준금리", "CD91": "CD 91일", "KTB3": "국고 3년", "KTB10": "국고 10년", "AA3": "회사채 AA- 3년",
             "BBB3": "회사채 BBB- 3년", "AA_SPREAD": "AA- 스프레드", "BBB_SPREAD": "BBB- 스프레드",
             "SLOPE_10_3": "10년-3년 기울기", "KTB3_BASE": "국고 3년-기준금리"}
    macro = [{**r, "label": LABEL.get(r["series"], r["series"]), "level": round(r["level"], 3)} for r in bd.snapshot(df)]
    write("macro.csv", macro, ["series", "label", "unit", "date", "level", "chg_1w_bp", "chg_1m_bp", "chg_3m_bp"])
    marks = bd.mark(bd.load_book(), df) if bd.BOOK.exists() else []
    write("bond_book.csv", [{**m, "kill": " / ".join(f"{k['status']}: {k['rule']}" for k in m["kill"])} for m in marks],
          ["id", "issuer", "rating", "curve", "face_eok", "entry_yield", "yield", "yield_chg_bp", "years_left", "mod_dur",
           "price", "return_pct", "carry_pct", "dv01_mn", "kill"])
    calls = bd.score_views(bd.load_views(), df)
    write("macro_calls.csv", calls, ["file", "event", "series", "call", "actual", "move_bp", "status", "why"])
    return {"macro": len(macro), "bond_book": len(marks), "macro_calls": len(calls)}


if __name__ == "__main__":
    main()
