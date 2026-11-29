"""Credit paper book and macro calls, offline (ECOS mocked, rates built by hand)."""
import sys
from pathlib import Path

import httpx
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research import bonds as bd  # noqa: E402


def test_price_par_and_duration():
    assert bd.price(4.0, 4.0, 3.0) == pytest.approx(100, abs=1e-6)  # on a coupon date, coupon = yield -> par
    assert bd.price(4.5, 4.0, 3.0) < 100 < bd.price(3.5, 4.0, 3.0)
    assert 2.7 < bd.mod_duration(4.0, 4.0, 3.0) < 2.9  # 3y quarterly 4% bond


def _df(days=120, shift=0.0):
    idx = pd.date_range("2026-08-01", periods=days, freq="D")
    up = pd.Series([shift * i / (days - 1) for i in range(days)], index=idx)  # linear move, in %
    df = pd.DataFrame({"BASE": 3.0, "CD91": 3.2, "KTB3": 3.6 + up, "KTB10": 3.9 + up, "AA3": 4.3 + up, "BBB3": 9.5 + up * 2},
                      index=idx)
    for n, (a, b) in bd.DERIVED.items():
        df[n] = ((df[a] - df[b]) * 100).round(1)
    return df


def test_mark_follows_curve_and_kill_rules():
    df = _df(shift=0.30)  # curves +30bp, BBB +60bp: spread widens 30bp
    book = [{"id": "a", "issuer": "A", "curve": "AA-", "maturity": "2029-08-01", "coupon": 4.3, "entry_date": "2026-08-01",
             "face_eok": 100, "why": "x"},
            {"id": "b", "issuer": "B", "curve": "BBB-", "maturity": "2028-08-01", "coupon": 9.5, "entry_date": "2026-08-01",
             "face_eok": 50, "why": "x", "kill": [{"metric": "BBB_SPREAD", "above": 600, "why": "w"}, {"text": "강등"}]}]
    m = {x["id"]: x for x in bd.mark(book, df)}
    assert m["a"]["entry_yield"] == pytest.approx(4.3) and m["a"]["yield_chg_bp"] == pytest.approx(30, abs=0.1)
    assert m["a"]["carry_pct"] > 0 and m["a"]["return_pct"] < m["a"]["carry_pct"]  # price loss eats into carry
    assert [k["status"] for k in m["b"]["kill"]] == ["hit", "manual"]  # BBB spread 590 -> 620bp
    s = bd.book_summary(list(m.values()))
    assert s["face_eok"] == 150 and s["dv01_mn"] == pytest.approx(m["a"]["dv01_mn"] + m["b"]["dv01_mn"], abs=0.01)
    assert 2.3 < m["a"]["dv01_mn"] < 2.8  # 100억 x ~2.5 duration (2.67y left) x 1bp = ~2.5백만원


def test_book_and_view_validation(tmp_path):
    f = tmp_path / "book.yaml"
    f.write_text("positions:\n- {id: a, issuer: A, curve: A+, maturity: 2029-01-01, coupon: 4, entry_date: 2026-01-01, face_eok: 1, why: x}\n")
    with pytest.raises(ValueError, match="curve"):
        bd.load_book(f)
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "x.yaml").write_text("made: 2026-08-10\ncheck_on: 2026-09-10\ncalls:\n- {series: NOPE, direction: up}\n")
    with pytest.raises(ValueError, match="series"):
        bd.load_views(tmp_path / "v")


def test_score_views():
    df = _df(shift=0.30)
    views = [{"_file": "v.yaml", "event": "금통위", "made": "2026-08-10", "check_on": "2026-09-30",
              "calls": [{"series": "KTB3", "direction": "up"}, {"series": "AA_SPREAD", "direction": "flat"},
                        {"series": "BBB_SPREAD", "direction": "down"}]},
             {"_file": "w.yaml", "made": "2026-11-01", "check_on": "2027-01-15", "calls": [{"series": "BASE", "direction": "up"}]}]
    sc = bd.score_views(views, df)
    assert [x["status"] for x in sc] == ["right", "right", "wrong", "pending"]


def test_rates_parses_ecos_and_reports_errors():
    names = {"722Y001": [("한국은행 기준금리", "0101000")],
             "817Y002": [("CD(91일)", "1"), ("국고채(3년)", "2"), ("국고채(10년)", "3"), ("회사채(3년, AA-)", "4"), ("회사채(3년, BBB-)", "5")]}
    level = {"0101000": "3.25", "1": "3.1", "2": "3.717", "3": "3.9", "4": "4.379", "5": "9.9"}

    def handler(req):
        p = req.url.path.split("/")
        if p[2] == "StatisticItemList":
            return httpx.Response(200, json={"StatisticItemList": {"row": [{"ITEM_NAME": n, "ITEM_CODE": c, "CYCLE": "D"} for n, c in names[p[-1]]]}})
        return httpx.Response(200, json={"StatisticSearch": {"row": [{"TIME": "20261126", "DATA_VALUE": level[p[-1]]},
                                                                    {"TIME": "20261127", "DATA_VALUE": level[p[-1]]}]}})
    df = bd.rates(pd.Timestamp("2026-11-26").date(), pd.Timestamp("2026-11-27").date(), key="k", transport=httpx.MockTransport(handler))
    assert df["AA_SPREAD"].iloc[-1] == pytest.approx(66.2) and df["KTB3_BASE"].iloc[-1] == pytest.approx(46.7)
    assert "## 매크로 스냅샷" in bd.report(df)
    bad = httpx.MockTransport(lambda req: httpx.Response(200, json={"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}}))
    with pytest.raises(bd.BrokerError, match="INFO-100"):
        bd.rates(pd.Timestamp("2026-11-26").date(), key="bad", transport=bad)


def test_clean_price_has_no_accrued_jump():
    # one day past a coupon date vs exactly on it: the clean price must not jump by a whole coupon
    assert abs(bd.price(4.34, 4.38, 3.0) - bd.price(4.34, 4.38, 3.0 + 1 / 365)) < 0.01
    assert bd.price(4.34, 4.38, 3.0) == pytest.approx(100.11, abs=0.02)
