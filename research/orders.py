"""Place domestic (KRX) stock orders through 한국투자증권 or 키움증권. Kept apart from brokers.py,
which stays read-only.

  한국투자증권  POST /uapi/domestic-stock/v1/trading/order-cash  TTTC0012U 매수 / TTTC0011U 매도 (모의: VTTC…)
  키움증권      POST /api/dostk/ordr                            kt10000 매수 / kt10001 매도

Guards, all checked before anything is sent:
  - limit orders only, so the amount is known: qty * price <= ORDER_MAX_KRW (default 1,000,000)
  - real accounts need ORDER_ALLOW_REAL=1 in .env on top of KIS_ENV/KIWOOM_ENV=real
  - a buy needs a thesis file journal/theses/<ticker>.yaml (no thesis, no position)
  - the CLI asks you to type "yes"; every sent order is appended to data/orders.jsonl with its reason
Fills land in journal/trades.csv the usual way: python -m research.brokers <start>.
"""
import json
import os
from datetime import datetime

from .brokers import ROOT, KIS, Kiwoom, BrokerError, krx_ticker

THESES = ROOT / "journal" / "theses"
LOG = ROOT / "data" / "orders.jsonl"
KIS_ORDER = ("/uapi/domestic-stock/v1/trading/order-cash", {"buy": "TTTC0012U", "sell": "TTTC0011U"})
KIWOOM_ORDER = ("/api/dostk/ordr", {"buy": "kt10000", "sell": "kt10001"})


def check(broker, side: str, code: str, qty: int, price: int, resolve=None) -> str:
    """Raise BrokerError if the order breaks a guard; return the Yahoo ticker."""
    if side not in ("buy", "sell"):
        raise BrokerError("side must be buy or sell")
    if not (len(code) == 6 and code.isdigit()):
        raise BrokerError("code must be a 6-digit KRX code, e.g. 000660")
    if qty <= 0 or price <= 0:
        raise BrokerError("qty and price must be positive (limit orders only)")
    limit = int(os.environ.get("ORDER_MAX_KRW", "1000000"))
    if qty * price > limit:
        raise BrokerError(f"order amount {qty * price:,} KRW is over ORDER_MAX_KRW {limit:,}")
    if broker.env == "real" and os.environ.get("ORDER_ALLOW_REAL") != "1":
        raise BrokerError("real account: set ORDER_ALLOW_REAL=1 in .env to allow real orders")
    ticker = krx_ticker(code, resolve)
    if side == "buy" and not (THESES / f"{ticker}.yaml").exists():
        raise BrokerError(f"no thesis for {ticker}: write journal/theses/{ticker}.yaml before buying")
    return ticker


def place(broker, side: str, code: str, qty: int, price: int, resolve=None, reason: str = "") -> dict:
    """Send one limit order. Returns {"broker", "order_no", ...}; raises BrokerError on refusal."""
    ticker = check(broker, side, code, qty, price, resolve)
    if isinstance(broker, KIS):
        path, ids = KIS_ORDER
        tr_id = ids[side] if broker.env == "real" else "V" + ids[side][1:]
        headers = {"content-type": "application/json; charset=utf-8", "authorization": f"Bearer {broker.token()}",
                   "appkey": broker.key, "appsecret": broker.secret, "tr_id": tr_id, "custtype": "P"}
        body = {"CANO": broker.cano, "ACNT_PRDT_CD": broker.prod, "PDNO": code, "ORD_DVSN": "00",  # 00 지정가
                "ORD_QTY": str(qty), "ORD_UNPR": str(price)}
        r = broker.http.post(f"{broker.host}{path}", headers=headers, json=body)
        d = r.json() if r.content else {}
        if r.status_code != 200 or d.get("rt_cd") != "0":
            raise BrokerError(f"KIS order refused: {d.get('msg_cd', r.status_code)} {d.get('msg1', '')}".strip())
        order_no = (d.get("output") or {}).get("ODNO", "")
    elif isinstance(broker, Kiwoom):
        path, ids = KIWOOM_ORDER
        headers = {"content-type": "application/json;charset=UTF-8", "authorization": f"Bearer {broker.token()}",
                   "api-id": ids[side], "cont-yn": "", "next-key": ""}
        body = {"dmst_stex_tp": "KRX", "stk_cd": code, "ord_qty": str(qty), "ord_uv": str(price),
                "trde_tp": "0", "cond_uv": ""}  # trde_tp 0 보통(지정가)
        r = broker.http.post(f"{broker.host}{path}", headers=headers, json=body)
        d = r.json() if r.content else {}
        if r.status_code != 200 or str(d.get("return_code", "")) != "0":
            raise BrokerError(f"Kiwoom order refused: {d.get('return_msg') or r.status_code}")
        order_no = d.get("ord_no", "")
    else:
        raise BrokerError(f"unsupported broker {type(broker).__name__}")
    rec = {"time": datetime.now().isoformat(timespec="seconds"), "broker": type(broker).__name__, "env": broker.env,
           "side": side, "ticker": ticker, "qty": qty, "price": price, "order_no": order_no, "reason": reason}
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


if __name__ == "__main__":  # python -m research.orders kis buy 000660 1 200000
    import argparse

    ap = argparse.ArgumentParser(description="국내 주식 지정가 주문 (한국투자증권 / 키움증권)")
    ap.add_argument("broker", choices=["kis", "kiwoom"])
    ap.add_argument("side", choices=["buy", "sell"])
    ap.add_argument("code", help="6자리 종목코드")
    ap.add_argument("qty", type=int)
    ap.add_argument("price", type=int, help="지정가 (원)")
    ap.add_argument("--reason", required=True, help="왜 사고/파는지 한두 문장 (data/orders.jsonl에 남음)")
    ap.add_argument("--yes", action="store_true", help="확인 질문 없이 보내기")
    a = ap.parse_args()
    b = (KIS if a.broker == "kis" else Kiwoom).from_env()
    if b is None:
        raise SystemExit(f"{a.broker} 키가 .env에 없습니다 (research/brokers.py 상단 참고)")
    ticker = check(b, a.side, a.code, a.qty, a.price)
    print(f"[{a.broker} {b.env}] {a.side} {ticker} {a.qty}주 @ {a.price:,}원 = {a.qty * a.price:,}원\n이유: {a.reason}")
    if not a.yes and input('보내려면 "yes": ').strip() != "yes":
        raise SystemExit("취소")
    print(place(b, a.side, a.code, a.qty, a.price, reason=a.reason))
