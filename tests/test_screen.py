import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research import screen as sc  # noqa: E402


def master_line(market, code, name, **v):
    """A synthetic master line laid out like the KIS file: code(9) + std code(12) + name + fixed-width tail."""
    tail = ""
    for k, w in sc.LAYOUT[market]:
        tail += str(v.get(k, "N" if w == 1 else "")).rjust(w)[:w]
    return f"{code:<9}KR7{code}003{name}   " + tail


def test_parse_master_reads_fixed_width_fields_and_flags():
    text = "\n".join([
        master_line("kospi", "005930", "삼성전자", 그룹코드="ST", 업종="0027", 시장경고="00", 우선주="0", 영업이익=2541657, ROE="42.26", 시가총액=10470684, 기준가=179100, 전일거래량=14441255),
        master_line("kospi", "138040", "메리츠금융지주", 그룹코드="ST", 업종="0021", f18="Y", 시장경고="00", 우선주="0", 시가총액=209016, 기준가=124900, 전일거래량=500),
        master_line("kospi", "999990", "어떤스팩", 그룹코드="ST", f19="Y", 시장경고="00", 우선주="0", 시가총액=5000, 기준가=2000, 전일거래량=10000000),
    ])
    m = sc.parse_master(text, "kospi")
    s = m.iloc[0]
    assert (s["code"], s["name"], s["업종"], s["영업이익"], s["ROE"], s["시가총액"]) == ("005930", "삼성전자", "0027", 2541657, 42.26, 10470684)
    assert m.iloc[1]["financial"] and not s["financial"] and m.iloc[2]["spac"] == "Y"
    assert list(sc.universe(m)["code"]) == ["005930"]  # 메리츠: turnover < 10억; SPAC excluded


def feat(**kw):
    base = {"last": 130, "ma20": 125, "ma50": 120, "ma150": 110, "ma200": 100, "ma200_1m": 95, "low52": 80, "high52": 140,
            "ret_1d": 0.01, "ret_60d": 0.1, "rs_raw": 0.3, "영업이익": 100, "ROE": 15.0, "시가총액": 1000, "financial": False, "업종": "A"}
    return {**base, **kw}


def test_trend_template_and_value_guards_give_reasons():
    assert sc.trend_fails({**feat(), "rs": 80}) == []
    why = sc.trend_fails({**feat(ma50=135, ma200=100, ma200_1m=105, low52=120, high52=200), "rs": 50})
    assert len(why) == 5
    assert sc.value_fails(feat()) == []
    assert len(sc.value_fails(feat(financial=True, ROE=-1, ma20=140, ret_60d=-0.1, ret_1d=0.08))) == 5


def test_rank_picks_top_three_per_strategy_one_per_sector():
    rows = [feat(rs_raw=0.9 - i * 0.05, 업종=s, 영업이익=200 - i * 10, ticker=f"T{i}") for i, s in enumerate("AABCDE")]
    rows += [feat(rs_raw=-0.5 - i / 10, last=90, 업종="Z", ticker="LOSER" if i == 0 else f"L{i}") for i in range(10)]
    df = sc.rank(rows).set_index("ticker")
    trend = list(df[df["strategy"].str.contains("추세")].sort_values("trend_score", ascending=False).index)
    assert trend == ["T0", "T2", "T3"]  # T1 shares sector A with T0
    assert not df.loc["LOSER", "pick"] and df.loc["LOSER", "trend_fail"]
    assert df["strategy"].str.contains("가치").sum() == 3
