"""Order guards and request shapes, offline (httpx.MockTransport)."""
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from research import brokers as br  # noqa: E402
from research import orders as od  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "TOKENS", tmp_path / "tokens")
    monkeypatch.setattr(br, "SUFFIX_CACHE", tmp_path / "krx.json")
    monkeypatch.setattr(od, "THESES", tmp_path / "theses")
    monkeypatch.setattr(od, "LOG", tmp_path / "orders.jsonl")
    for k in ("ORDER_MAX_KRW", "ORDER_ALLOW_REAL"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "theses").mkdir()
    (tmp_path / "theses" / "000660.KS.yaml").write_text("ticker: 000660.KS\n")


def resolve(code):
    return ".KS"


def transport(seen, ok=True):
    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.path == "/oauth2/tokenP":
            return httpx.Response(200, json={"access_token": "tok", "access_token_token_expired": "2099-01-01 00:00:00"})
        if req.url.path == "/oauth2/token":
            return httpx.Response(200, json={"token": "tok", "expires_dt": "20990101000000", "return_code": 0})
        if req.url.path.endswith("order-cash"):
            return httpx.Response(200, json={"rt_cd": "0", "output": {"ODNO": "0000123"}} if ok else
                                  {"rt_cd": "1", "msg_cd": "APBK0013", "msg1": "주문가능금액 부족"})
        if req.url.path == "/api/dostk/ordr":
            return httpx.Response(200, json={"return_code": 0, "ord_no": "0000456"})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_kis_demo_buy_sends_limit_order_and_logs():
    seen = []
    kis = br.KIS("key", "secret", "12345678-01", "demo", transport=transport(seen))
    rec = od.place(kis, "buy", "000660", 2, 200000, resolve, reason="HBM 수요 논거")
    req = [r for r in seen if r.url.path.endswith("order-cash")][0]
    assert req.headers["tr_id"] == "VTTC0012U"
    assert json.loads(req.content) == {"CANO": "12345678", "ACNT_PRDT_CD": "01", "PDNO": "000660", "ORD_DVSN": "00",
                                       "ORD_QTY": "2", "ORD_UNPR": "200000"}
    assert rec["order_no"] == "0000123" and rec["ticker"] == "000660.KS"
    logged = json.loads(od.LOG.read_text().splitlines()[0])
    assert logged["order_no"] == "0000123" and logged["reason"] == "HBM 수요 논거"


def test_kiwoom_sell_needs_no_thesis():
    seen = []
    kw = br.Kiwoom("key", "secret", "demo", transport=transport(seen))
    rec = od.place(kw, "sell", "005930", 1, 50000, resolve)
    req = [r for r in seen if r.url.path == "/api/dostk/ordr"][0]
    assert req.headers["api-id"] == "kt10001" and json.loads(req.content)["trde_tp"] == "0"
    assert rec["order_no"] == "0000456"


@pytest.mark.parametrize("env,side,code,qty,price,match", [
    ("demo", "buy", "005930", 1, 50000, "no thesis"),        # buy without a thesis file
    ("demo", "buy", "000660", 10, 200000, "ORDER_MAX_KRW"),   # 2,000,000 over default cap
    ("demo", "buy", "000660", 1, 0, "positive"),              # market order (price 0) refused
    ("demo", "buy", "66", 1, 1000, "6-digit"),
    ("real", "sell", "000660", 1, 1000, "ORDER_ALLOW_REAL"),  # real account without the opt-in
])
def test_guards_refuse_before_sending(env, side, code, qty, price, match):
    seen = []
    kis = br.KIS("key", "secret", "12345678-01", env, transport=transport(seen))
    with pytest.raises(br.BrokerError, match=match):
        od.place(kis, side, code, qty, price, resolve)
    assert seen == [] and not od.LOG.exists()


def test_real_order_with_opt_in_and_refusal_is_not_logged(monkeypatch):
    monkeypatch.setenv("ORDER_ALLOW_REAL", "1")
    seen = []
    kis = br.KIS("key", "secret", "12345678-01", "real", transport=transport(seen, ok=False))
    with pytest.raises(br.BrokerError, match="주문가능금액 부족"):
        od.place(kis, "sell", "000660", 1, 1000, resolve)
    assert [r.headers["tr_id"] for r in seen if r.url.path.endswith("order-cash")] == ["TTTC0011U"]
    assert not od.LOG.exists()
