# Delta India auto-trader for RSI and GFS signals. Runs only on the Oracle VM.
# Off unless AUTO_TRADE=1. Dry run (no real order) unless DRY_RUN=0.
# Every trade: size from .env (default $1 margin x 2x = $2 position), market entry,
# then a trailing stop (reduce-only) with the strategy's own trail amount.
# If the trailing stop can't be placed, the position is closed at once.
#
# Commands:
#   python trader.py check              -> tests key + IP whitelist (reads balance only)
#   python trader.py test BTCUSD buy     -> one DRY RUN trade (add 'live' at the end for a real one)
import hashlib, hmac, json, math, os, sys, time, urllib.error, urllib.parse, urllib.request
import scan as S

KEY = os.environ.get("DELTA_API_KEY", "").strip()
SECRET = os.environ.get("DELTA_API_SECRET", "").strip()
ON = os.environ.get("AUTO_TRADE", "0").strip() == "1"
DRY = os.environ.get("DRY_RUN", "1").strip() != "0"
# Sizing (not final yet, change in .env):
#   SIZE_MODE=margin -> position = MARGIN_USD x LEVERAGE   (default $1 x 2 = $2)
#   SIZE_MODE=risk   -> position sized so the trailing-stop distance loses about RISK_USD,
#                       capped at MAX_POS_USD
SIZE_MODE = os.environ.get("SIZE_MODE", "margin").strip().lower()
MARGIN_USD = float(os.environ.get("MARGIN_USD", "1"))
RISK_USD = float(os.environ.get("RISK_USD", "1"))
MAX_POS_USD = float(os.environ.get("MAX_POS_USD", "20"))
LEV = os.environ.get("LEVERAGE", "2").strip()
MAX_OPEN = int(os.environ.get("MAX_OPEN", "5"))       # max coins open at once
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trader_state.json")
DRY_HOLD = 24 * 3600                                  # dry run: same coin again only after 24h

def load():
    try:
        with open(STATE) as f: return json.load(f)
    except Exception: return {}

def save(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f: json.dump(st, f, indent=1)
    os.replace(tmp, STATE)

def sign(method, path, query, body, ts):
    msg = method + ts + path + query + body
    return hmac.new(SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()

def api(method, path, params=None, data=None):
    query = ("?" + urllib.parse.urlencode(params)) if params else ""
    body = json.dumps(data, separators=(",", ":")) if data is not None else ""
    ts = str(int(time.time()))
    hd = {"api-key": KEY, "timestamp": ts, "signature": sign(method, path, query, body, ts),
          "User-Agent": "d-s-trader", "Content-Type": "application/json"}
    req = urllib.request.Request(S.DELTA + path + query, data=body.encode() if body else None, headers=hd, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        txt = e.read().decode(errors="replace")[:300]
        raise RuntimeError("Delta %s %s: %s" % (e.code, path, txt))

def product(sym):
    p = S.get(S.DELTA + "/v2/products/" + urllib.parse.quote(sym)).get("result") or {}
    return int(p["id"]), float(p.get("contract_value") or 0), float(p.get("tick_size") or 0)

def pos_size(pid):
    r = api("GET", "/v2/positions", {"product_id": pid}).get("result") or {}
    return int(float(r.get("size") or 0))

def order(pid, side, size, **extra):
    d = {"product_id": pid, "size": size, "side": side, "order_type": "market_order"}
    d.update(extra)
    return api("POST", "/v2/orders", data=d).get("result") or {}

def pos_usd(price, trail):
    if SIZE_MODE == "risk" and trail > 0:
        return min(RISK_USD * price / trail, MAX_POS_USD)
    return MARGIN_USD * float(LEV)

def contracts_for(price, cv, usd):
    if not (price > 0 and cv > 0): return 0
    return int(math.floor(usd / (price * cv) + 1e-9))

def maybe_trade(sym, side, price, trail, strategy):
    """side: 'buy' (long) or 'sell' (short). trail: Delta trail amount in price units."""
    if not ON: return
    tag = "DRY RUN: " if DRY else ""
    st = load(); now = time.time()
    if sym in st:
        if DRY and now - st[sym]["t"] > DRY_HOLD: st.pop(sym); save(st)
        elif DRY:
            print("skip, dry position already noted", sym); return
    try:
        pid, cv, tick = product(sym)
    except Exception as e:
        S.send("%sऑटो ट्रेड: %s का प्रोडक्ट नहीं मिला (%s)" % (tag, sym, str(e)[:120])); return
    usd = pos_usd(price, trail)
    n = contracts_for(price, cv, usd)
    val = n * price * cv
    if n < 1:
        S.send("%sऑटो ट्रेड छोड़ा: %s %s, एक कॉन्ट्रैक्ट ($%.2f) $%.2f से महंगा है।" % (tag, strategy, sym, price * cv, usd)); return
    name = "लॉन्ग (buy)" if side == "buy" else "शॉर्ट (sell)"
    if DRY:
        open_dry = [k for k, v in st.items() if now - v["t"] <= DRY_HOLD]
        if len(open_dry) >= MAX_OPEN:
            S.send("DRY RUN: %s %s छोड़ा, पहले से %d कॉइन खुले हैं।" % (strategy, sym, len(open_dry))); return
        st[sym] = {"t": now, "side": side, "strategy": strategy}; save(st)
        S.send("DRY RUN (असली ऑर्डर नहीं): %s सिग्नल पर %s %s\n%d कॉन्ट्रैक्ट, भाव लगभग %s, पोज़िशन करीब $%.2f (%sx लीवरेज, मार्जिन करीब $%.2f)\nट्रेलिंग स्टॉप अमाउंट %s" %
               (strategy, sym, name, n, S.fp(price), val, LEV, val / float(LEV), S.fp(trail)))
        return
    if not (KEY and SECRET):
        S.send("ऑटो ट्रेड नहीं लगा: .env में DELTA_API_KEY / DELTA_API_SECRET नहीं हैं।"); return
    try:
        if pos_size(pid) != 0:
            print("skip, position already open", sym); return
        st = {k: v for k, v in st.items() if k != sym}
        if len(st) >= MAX_OPEN:
            # forget coins whose position is already closed
            for k in list(st):
                try:
                    if pos_size(product(k)[0]) == 0: st.pop(k)
                except Exception: pass
            save(st)
            if len(st) >= MAX_OPEN:
                S.send("ऑटो ट्रेड छोड़ा: %s %s, पहले से %d कॉइन खुले हैं।" % (strategy, sym, len(st))); return
        api("POST", "/v2/products/%d/orders/leverage" % pid, data={"leverage": LEV})
        o = order(pid, side, n, client_order_id="ds%d" % int(now))
        time.sleep(2)
        filled = abs(pos_size(pid))
        if filled < 1:
            S.send("ऑटो ट्रेड: %s %s का ऑर्डर भेजा पर पोज़िशन नहीं बनी (ऑर्डर %s)। Delta ऐप में देख लें।" % (sym, name, o.get("id"))); return
    except Exception as e:
        S.send("ऑटो ट्रेड नहीं लगा: %s %s\n%s" % (sym, name, str(e)[:250])); return
    exit_side = "sell" if side == "buy" else "buy"
    # Delta: trail_amount is negative for a sell stop (closing a long), positive for a buy stop.
    t = S.tick_round(trail, tick)
    ta = str(-t) if exit_side == "sell" else str(t)
    stop_ok, err = False, ""
    for _ in range(2):
        try:
            order(pid, exit_side, filled, stop_order_type="stop_loss_order", trail_amount=ta,
                  stop_trigger_method="mark_price", reduce_only="true")
            stop_ok = True; break
        except Exception as e:
            err = str(e)[:200]; time.sleep(2)
    if not stop_ok:
        try:
            order(pid, exit_side, filled, reduce_only="true")
            S.send("ज़रूरी: %s पर ट्रेलिंग स्टॉप नहीं लग पाया, इसलिए पोज़िशन तुरंत बंद कर दी।\n%s" % (sym, err))
        except Exception as e:
            S.send("बहुत ज़रूरी: %s पर ट्रेलिंग स्टॉप नहीं लगा और पोज़िशन बंद भी नहीं हुई। Delta ऐप में अभी खुद बंद करें।\n%s" % (sym, str(e)[:200]))
        return
    st[sym] = {"t": now, "side": side, "strategy": strategy}; save(st)
    S.send("असली ट्रेड लगा: %s सिग्नल पर %s %s\n%d कॉन्ट्रैक्ट, भाव लगभग %s, पोज़िशन करीब $%.2f (%sx)\nट्रेलिंग स्टॉप लगा, अमाउंट %s" %
           (strategy, sym, name, filled, S.fp(price), filled * price * cv, LEV, S.fp(t)))

def check():
    if not (KEY and SECRET):
        print("DELTA_API_KEY / DELTA_API_SECRET .env में नहीं मिले"); return
    r = api("GET", "/v2/wallet/balances").get("result") or []
    for b in r:
        sym = b.get("asset_symbol") or ""
        if sym in ("USD", "USDT", "INR") or float(b.get("balance") or 0):
            print("बैलेंस", sym, b.get("available_balance") or b.get("balance"))
    print("चाबी ठीक है, IP whitelist ठीक है। AUTO_TRADE=%s DRY_RUN=%s" % ("1" if ON else "0", "1" if DRY else "0"))

def test(sym, side, live=False):
    global ON, DRY
    ON = True
    DRY = not live  # test is always a dry run unless you add the word live at the end
    tk = S.get(S.DELTA + "/v2/tickers/" + urllib.parse.quote(sym)).get("result") or {}
    px = float(tk.get("mark_price") or tk.get("close"))
    tick = product(sym)[2]
    b = S.candles(sym, "1d", 40)
    A = S.atr(b) or px * 0.02
    print("भाव", px, "ट्रेल", S.tick_round(S.ATR_MULT * A, tick), "DRY_RUN", DRY)
    maybe_trade(sym, side, px, S.tick_round(S.ATR_MULT * A, tick), "TEST")

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "check": check()
    elif len(a) in (3, 4) and a[0] == "test": test(a[1].upper(), a[2].lower(), len(a) == 4 and a[3] == "live")
    else: print("use: check | test SYMBOL buy|sell [live]")
