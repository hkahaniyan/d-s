# GFS bot (W / D / 4h) for Delta India perpetuals. The only strategy that should run on the VM.
#
# Rule (same as the "GFS बैकटेस्ट" page, mode "पिछली बंद कैंडल का"):
#   Long : last closed WEEK RSI14 > 55 and last closed DAY RSI14 > 55 and 4h RSI14 <= 50
#   Short: week RSI < 45 and day RSI < 45 and 4h RSI >= 50
#   Filters: daily ADX14 > 25, 4h volume >= 1.5 x average of the previous 20 candles
#   Exit: 2 x ATR14(4h) trailing stop
#   Coins of any 24h volume (GFS_MIN_VOL_USD, default $1) whose 1-year backtest of this same rule is
#   profitable after fees (backtest redone once a day, saved in gfs_bt.json).
# Size: risk $0.50 per trade (GFS_RISK_USD; position = risk / stop distance), 10x leverage, margin = position / 10.
#
# Off unless AUTO_TRADE=1. Dry run (paper trades, no real order) unless DRY_RUN=0.
# Keys come only from .env (DELTA_API_KEY / DELTA_API_SECRET), never printed.
#
#   python gfs_bot.py          -> normal run (cron, every 4 hours just after the 4h candle closes)
#   python gfs_bot.py report   -> summary on Telegram only (reads, never places an order)
#   python gfs_bot.py bt       -> redo the 1-year backtest now and print the pass list
import json, math, os, sys, time, urllib.parse
import scan as S
import trader as T

E = os.environ.get
GF = float(E("GFS_GF", "55"))             # grandfather/father RSI level (long above, short below 100-x)
SON = float(E("GFS_SON", "50"))           # son (4h) RSI level (long at/below, short at/above 100-x)
ADX_MIN = float(E("GFS_ADX", "25"))
VOL_X = float(E("GFS_VOLX", "1.5"))
TRAIL = float(E("GFS_TRAIL_ATR", "2"))
MIN_TO = float(E("GFS_MIN_VOL_USD", "1"))           # $1 = practically every coin
FEE = float(E("GFS_FEE_PCT", "0.059")) / 100       # per side (Delta taker 0.05% + 18% GST)
RISK = float(E("GFS_RISK_USD", "0.5"))             # loss if the first stop is hit
RISK_MAX = float(E("GFS_RISK_MAX_USD", str(1.5 * RISK)))  # 1 contract allowed up to this risk, else skip
MAX_SPREAD = float(E("GFS_MAX_SPREAD_PCT", "0.5")) / 100  # skip thin coins whose bid-ask gap is wider
LEV = int(float(E("GFS_LEVERAGE", "10")))
LIQ_MAX = float(E("GFS_MAX_STOP_PCT", "7")) / 100  # skip if the stop is this far (10x liquidates near ~9-10%)
MAX_MARGIN = float(E("GFS_MAX_MARGIN_USD", "10"))  # per trade
MAX_OPEN = int(E("GFS_MAX_OPEN", "5"))             # trades open at the same time
BT_DAYS = int(E("GFS_BT_DAYS", "365"))
BT_MIN_TRADES = int(E("GFS_BT_MIN_TRADES", "5"))
ENTRY_WIN = int(E("GFS_ENTRY_WINDOW_MIN", "30")) * 60   # enter only this soon after the 4h candle closed (backtest enters at the next open)
ON, DRY = T.ON, T.DRY

D, H4 = 86400, 4 * 3600
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "gfs_state.json")
BTF = os.path.join(HERE, "gfs_bt.json")
NAN = float("nan")
fin = lambda v: v is not None and v == v and abs(v) != float("inf")

def jload(p, d):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return d

def jsave(p, v):
    with open(p + ".tmp", "w") as f: json.dump(v, f, indent=1)
    os.replace(p + ".tmp", p)

# ---------- data ----------
def candles(sym, res, step, start, end):
    rows, a, chunk = {}, start, 2000 * step
    while a < end:
        b = min(end, a + chunk)
        j = S.get("%s/v2/history/candles?resolution=%s&symbol=%s&start=%d&end=%d" % (S.DELTA, res, urllib.parse.quote(sym), a, b))
        for x in j.get("result") or []:
            t = int(x["time"])
            rows[t] = dict(t=t, o=float(x["open"]), h=float(x["high"]), l=float(x["low"]), c=float(x["close"]), v=float(x.get("volume") or 0))
        a = b
        time.sleep(0.12)
    now = int(time.time())
    return [rows[t] for t in sorted(rows) if t + step <= now]   # closed candles only

def load(sym, days):
    now = int(time.time())
    c = candles(sym, "4h", H4, now - (days + 20) * D, now)
    d = candles(sym, "1d", D, now - (days + 700) * D, now)
    return c, d

# ---------- indicators (line by line the same as the backtest page) ----------
class RSI:
    def __init__(s, n=14): s.n, s.cnt, s.prev, s.sg, s.sl, s.ag, s.al = n, 0, None, 0.0, 0.0, None, None
    def push(s, c):
        if s.prev is not None:
            d = c - s.prev; g, l = max(d, 0.0), max(-d, 0.0)
            if s.ag is None:
                s.sg += g; s.sl += l; s.cnt += 1
                if s.cnt == s.n: s.ag, s.al = s.sg / s.n, s.sl / s.n
            else:
                s.ag = (s.ag * (s.n - 1) + g) / s.n; s.al = (s.al * (s.n - 1) + l) / s.n
        s.prev = c
    def val(s):
        if s.ag is None: return NAN
        if s.al == 0: return 50.0 if s.ag == 0 else 100.0
        return 100 - 100 / (1 + s.ag / s.al)

class ADX:
    def __init__(s, n=14): s.n, s.prev, s.k, s.sTR, s.sP, s.sM, s.dxs, s.adx = n, None, 0, 0.0, 0.0, 0.0, [], None
    def step(s, b, commit):
        if s.prev is None:
            if commit: s.prev = b
            return NAN
        p, n = s.prev, s.n
        tr = max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"]))
        up, dn = b["h"] - p["h"], p["l"] - b["l"]
        pdm = up if up > dn and up > 0 else 0.0
        mdm = dn if dn > up and dn > 0 else 0.0
        k = s.k + 1
        if k <= n: sTR, sP, sM = s.sTR + tr, s.sP + pdm, s.sM + mdm
        else: sTR, sP, sM = s.sTR - s.sTR / n + tr, s.sP - s.sP / n + pdm, s.sM - s.sM / n + mdm
        adx, dxs, adxv = NAN, s.dxs, s.adx
        if k >= n and sTR > 0:
            pdi, mdi = 100 * sP / sTR, 100 * sM / sTR
            dx = 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0
            if adxv is None:
                arr = dxs + [dx]
                if len(arr) == n: adxv = sum(arr) / n; adx = adxv
                if commit: dxs = arr
            else:
                adxv = (adxv * (n - 1) + dx) / n; adx = adxv
        if commit: s.prev, s.k, s.sTR, s.sP, s.sM, s.dxs, s.adx = b, k, sTR, sP, sM, dxs, adxv
        return adx

day_of = lambda t: t // D
week_of = lambda t: (t - 4 * D) // (7 * D)   # weeks start Monday (UTC)

def prepare(c, daily):
    """For every closed 4h candle: last closed week RSI, last closed day RSI, 4h RSI, daily ADX, ATR, S/R, avg volume."""
    out = []
    rg, rf, rs, ad = RSI(), RSI(), RSI(), ADX()
    if not c: return out
    d0 = day_of(c[0]["t"])
    pre = [x for x in daily if day_of(x["t"]) < d0]
    for x in pre: ad.step(x, True)
    def prime(st, key):
        k0, k, last = key(c[0]["t"]), None, None
        for x in pre:
            kk = key(x["t"])
            if kk >= k0: break
            if k is not None and kk != k: st.push(last)
            k, last = kk, x["c"]
        if k is not None: st.push(last)
    prime(rg, week_of); prime(rf, day_of)
    gk = gc = fk = fc = dk = db = atr = None
    trs = []
    for i, x in enumerate(c):
        a, b = week_of(x["t"]), day_of(x["t"])
        if gk is not None and a != gk: rg.push(gc)
        if fk is not None and b != fk: rf.push(fc)
        if dk is not None and b != dk: ad.step(db, True); db = None
        gk, gc, fk, fc, dk = a, x["c"], b, x["c"], b
        db = dict(h=max(db["h"], x["h"]), l=min(db["l"], x["l"]), c=x["c"]) if db else dict(h=x["h"], l=x["l"], c=x["c"])
        rs.push(x["c"])
        if i > 0:
            p = c[i - 1]; tr = max(x["h"] - x["l"], abs(x["h"] - p["c"]), abs(x["l"] - p["c"]))
            if atr is None:
                trs.append(tr)
                if len(trs) == 14: atr = sum(trs) / 14
            else: atr = (atr * 13 + tr) / 14
        ll = hh = va = NAN
        if i >= 19:
            ll = min(c[k]["l"] for k in range(i - 19, i + 1)); hh = max(c[k]["h"] for k in range(i - 19, i + 1))
        if i >= 20: va = sum(c[k]["v"] for k in range(i - 20, i)) / 20
        out.append(dict(W=rg.val(), Dd=rf.val(), rH=rs.val(), adx=ad.step(db, False), atr=NAN if atr is None else atr, ll=ll, hh=hh, va=va))
    return out

def side_at(c, f, i):
    x = f[i]
    if not (fin(x["W"]) and fin(x["Dd"]) and fin(x["rH"])): return None
    if x["W"] > GF and x["Dd"] > GF and x["rH"] <= SON: s = "L"
    elif x["W"] < 100 - GF and x["Dd"] < 100 - GF and x["rH"] >= 100 - SON: s = "S"
    else: return None
    if not (fin(x["adx"]) and x["adx"] > ADX_MIN): return None
    if not (fin(x["va"]) and c[i]["v"] >= VOL_X * x["va"]): return None
    if not (fin(x["atr"]) and x["atr"] > 0): return None
    return s

def size(px, atr, cv):
    """Contracts for $RISK at a 2xATR stop. Returns (contracts, why_skipped)."""
    stop = TRAIL * atr
    if not (px > 0 and stop > 0 and cv > 0): return 0, "भाव/कॉन्ट्रैक्ट की जानकारी नहीं"
    if stop / px >= LIQ_MAX: return 0, "स्टॉप %.1f%% दूर, %dx पर लिक्विडेशन के पास" % (100 * stop / px, LEV)
    n = int(math.floor(RISK / stop / cv + 1e-9))
    if n < 1:
        if stop * cv <= RISK_MAX: n = 1
        else: return 0, "1 कॉन्ट्रैक्ट पर जोखिम $%.2f, सीमा $%.2f" % (stop * cv, RISK_MAX)
    m = int(math.floor(MAX_MARGIN * LEV / (px * cv) + 1e-9))
    if m < n: n = m
    if n < 1: return 0, "मार्जिन $%.0f से ज़्यादा लगता" % MAX_MARGIN
    return n, ""

def backtest(c, f, start, cv):
    trades, pos = [], None
    for i in range(len(c) - 1):
        x, q = c[i], f[i]
        if pos:
            L = pos["s"] == "L"
            pos["best"] = max(pos["best"], x["c"]) if L else min(pos["best"], x["c"])
            if fin(q["atr"]) and ((x["c"] <= pos["best"] - TRAIL * q["atr"]) if L else (x["c"] >= pos["best"] + TRAIL * q["atr"])):
                ex = c[i + 1]["o"]; g = ((ex - pos["px"]) if L else (pos["px"] - ex)) * pos["q"]
                trades.append(g - (pos["px"] + ex) * pos["q"] * FEE); pos = None
            continue
        if x["t"] < start: continue
        s = side_at(c, f, i)
        if not s: continue
        px = c[i + 1]["o"]; n, _ = size(px, q["atr"], cv)
        if n < 1: continue
        pos = dict(s=s, px=px, best=px, q=n * cv)
    w = sum(1 for t in trades if t > 0)
    return dict(n=len(trades), win=100.0 * w / len(trades) if trades else 0.0, net=sum(trades))

# ---------- coins and the daily backtest ----------
def coin_list():
    prods = {}
    for p in S.get(S.DELTA + "/v2/products?contract_types=perpetual_futures&page_size=1000").get("result") or []:
        if (p.get("state") or "live") == "live":
            prods[p["symbol"]] = dict(id=int(p["id"]), cv=float(p.get("contract_value") or 0), tick=float(p.get("tick_size") or 0))
    tk = S.get(S.DELTA + "/v2/tickers?contract_types=perpetual_futures").get("result") or []
    out = []
    for x in tk:
        s = x.get("symbol") or ""
        if s in prods and s.endswith("USD") and float(x.get("turnover_usd") or 0) >= MIN_TO:
            out.append(dict(sym=s, to=float(x.get("turnover_usd") or 0), **prods[s]))
    return sorted(out, key=lambda r: -r["to"])

def daily_bt(force=False):
    today = time.strftime("%Y-%m-%d", time.gmtime())
    bt = jload(BTF, {})
    if bt.get("day") == today and not force: return bt
    coins = coin_list(); res, errs = {}, 0
    start = int(time.time()) - BT_DAYS * D
    for k, x in enumerate(coins):
        try:
            c, d = load(x["sym"], BT_DAYS)
            if len(c) < 300: continue
            r = backtest(c, prepare(c, d), start, x["cv"])
            r.update(to=x["to"]); res[x["sym"]] = r
        except Exception as e:
            errs += 1; print(x["sym"], e)
        if k % 20 == 0: print("backtest", k + 1, "/", len(coins))
    bt = dict(day=today, coins=res, checked=len(coins), errs=errs,
              rule="W&D>%g, 4h<=%g, ADX>%g, vol x%g, %gxATR, risk $%g" % (GF, SON, ADX_MIN, VOL_X, TRAIL, RISK))
    jsave(BTF, bt)
    return bt

def passing(bt):
    return {s: r for s, r in bt.get("coins", {}).items() if r["net"] > 0 and r["n"] >= BT_MIN_TRADES}

def bt_line(r):
    return "1 साल का बैकटेस्ट (इसी नियम से, $%g जोखिम): %d ट्रेड, जीत %.0f%%, फ़ीस के बाद $%.2f" % (RISK, r["n"], r["win"], r["net"])

# ---------- trading ----------
def res(j):
    if isinstance(j, dict) and j.get("success") is False:
        raise RuntimeError("Delta: " + json.dumps(j.get("error"))[:200])
    return (j or {}).get("result")

def stops(pid):
    """Open (untriggered) stop orders on this product."""
    r = res(T.api("GET", "/v2/orders", {"product_ids": str(pid), "states": "open,pending"})) or []
    return [o for o in r if o.get("stop_order_type") == "stop_loss_order" and int(o.get("product_id") or pid) == pid]

def place_stop(pid, ex_side, size, trail):
    """Trailing stop, then read it back from Delta. True only if Delta shows it."""
    ta = str(-trail) if ex_side == "sell" else str(trail)   # Delta: negative trail for a sell stop
    err = ""
    for _ in range(2):
        try:
            res(T.api("POST", "/v2/orders", data={"product_id": pid, "size": int(size), "side": ex_side, "order_type": "market_order",
                       "stop_order_type": "stop_loss_order", "trail_amount": ta, "stop_trigger_method": "mark_price", "reduce_only": True}))
        except Exception as e:
            err = str(e)[:200]
        time.sleep(2)
        try:
            if stops(pid): return True, ""
        except Exception as e:
            err = err or str(e)[:200]
        err = err or "Delta ने ऑर्डर लिया पर स्टॉप ऑर्डर की लिस्ट में नहीं दिखा"
    return False, err

def close_now(pid, ex_side, size):
    res(T.api("POST", "/v2/orders", data={"product_id": pid, "size": int(size), "side": ex_side, "order_type": "market_order", "reduce_only": True}))

def check_open(st, prods):
    """Paper trades: close on the same 2xATR trail rule at 4h closes. Real trades: forget closed positions."""
    msgs = []
    for sym in list(st):
        p = st[sym]
        try:
            if p.get("dry"):
                c, d = load(sym, 30)
                f = prepare(c, d)
                for i, x in enumerate(c):
                    if x["t"] < p["t"] or x["t"] <= p.get("seen", 0): continue
                    L = p["side"] == "L"
                    p["best"] = max(p["best"], x["c"]) if L else min(p["best"], x["c"])
                    p["seen"] = x["t"]
                    a = f[i]["atr"]
                    if fin(a) and ((x["c"] <= p["best"] - TRAIL * a) if L else (x["c"] >= p["best"] + TRAIL * a)):
                        ex = c[i + 1]["o"] if i + 1 < len(c) else x["c"]
                        g = ((ex - p["px"]) if L else (p["px"] - ex)) * p["q"]; net = g - (p["px"] + ex) * p["q"] * FEE
                        msgs.append("DRY RUN निकास: %s %s, एंट्री %s, निकास लगभग %s, फ़ीस के बाद $%.2f" % (sym, "लॉन्ग" if L else "शॉर्ट", S.fp(p["px"]), S.fp(ex), net))
                        st.pop(sym); break
            elif sym in prods and T.KEY and T.SECRET:
                pid = prods[sym]["id"]; n = T.pos_size(pid)
                if n == 0:
                    msgs.append("असली ट्रेड बंद हो चुका: %s (ट्रेलिंग स्टॉप लगा या आपने बंद किया)। Delta ऐप में नतीजा देखें।" % sym)
                    st.pop(sym)
                elif not READ_ONLY and not stops(pid):
                    # a live position with no stop on Delta: put the 2xATR trailing stop back, or close it
                    c, d = load(sym, 30); a = prepare(c, d)[-1]["atr"]
                    ex = "sell" if n > 0 else "buy"
                    ok, err = place_stop(pid, ex, abs(n), S.tick_round(TRAIL * a, prods[sym]["tick"])) if fin(a) else (False, "ATR नहीं बना")
                    if ok: msgs.append("ज़रूरी: %s पर स्टॉप नहीं मिला था, बॉट ने %g × ATR ट्रेलिंग स्टॉप दोबारा लगा दिया। Delta ऐप में Stop Orders में देख लें।" % (sym, TRAIL))
                    else:
                        try:
                            close_now(pid, ex, abs(n)); st.pop(sym)
                            msgs.append("ज़रूरी: %s पर स्टॉप नहीं लग पाया, इसलिए पोज़िशन बंद कर दी।\n%s" % (sym, err))
                        except Exception as e:
                            msgs.append("बहुत ज़रूरी: %s पर स्टॉप नहीं है और बॉट पोज़िशन बंद नहीं कर पाया। Delta ऐप में अभी खुद बंद करें।\n%s" % (sym, str(e)[:200]))
        except Exception as e:
            print("open check", sym, e)
    return msgs

def spread(sym):
    """Bid-ask gap as a fraction of mid price, or None if Delta gives no quotes."""
    try:
        q = (S.get(S.DELTA + "/v2/tickers/" + urllib.parse.quote(sym)).get("result") or {}).get("quotes") or {}
        b, a = float(q.get("best_bid") or 0), float(q.get("best_ask") or 0)
        return (a - b) / ((a + b) / 2) if a > 0 and b > 0 and a >= b else None
    except Exception:
        return None

def enter(x, s, c, f, bt, st):
    i = len(c) - 1; px = c[i]["c"]; a = f[i]["atr"]
    L = s == "L"; name = "लॉन्ग (buy)" if L else "शॉर्ट (sell)"
    stop_d = TRAIL * a; stop = px - stop_d if L else px + stop_d
    n, why = size(px, a, x["cv"])
    q = (f[i]["W"], f[i]["Dd"], f[i]["rH"], f[i]["adx"])
    head = "%sGFS सिग्नल: %s %s\nRSI हफ़्ता %.0f, दिन %.0f, 4 घंटे %.0f, दिन का ADX %.0f" % ("DRY RUN (असली ऑर्डर नहीं): " if DRY else "", x["sym"], name, *q)
    if n < 1:
        return head + "\nट्रेड छोड़ा: " + why + "\n" + bt_line(bt)
    sp = spread(x["sym"])
    if sp is not None and sp > MAX_SPREAD:
        return head + "\nट्रेड छोड़ा: खरीद-बिक्री भाव का फ़र्क %.2f%% है (सीमा %.2f%%), पतला कॉइन, फिसलन ज़्यादा होगी।\n%s" % (100 * sp, 100 * MAX_SPREAD, bt_line(bt))
    pos = n * x["cv"] * px; margin = pos / LEV; risk = n * x["cv"] * stop_d
    body = "\nएंट्री लगभग %s (4 घंटे की कैंडल बंद)\nशुरुआती स्टॉप %s (%g × ATR, ट्रेलिंग)\nसाइज़ %d कॉन्ट्रैक्ट = $%.2f, %dx पर मार्जिन $%.2f, स्टॉप पर नुकसान करीब $%.2f\n%s" % (
        S.fp(px), S.fp(stop), TRAIL, n, pos, LEV, margin, risk, bt_line(bt)) + ("" if sp is not None else "\n(खरीद-बिक्री भाव का फ़र्क नहीं मिला, जाँच नहीं हुई)")
    if not ON: return head + body + "\n(AUTO_TRADE=1 नहीं है, इसलिए सिर्फ़ सिग्नल)"
    if DRY:
        st[x["sym"]] = dict(dry=True, t=c[i]["t"] + H4, seen=c[i]["t"], side=s, px=px, best=px, q=n * x["cv"])
        return head + body
    if not (T.KEY and T.SECRET): return head + body + "\nऑर्डर नहीं लगा: .env में DELTA_API_KEY / DELTA_API_SECRET नहीं हैं।"
    side, ex_side = ("buy", "sell") if L else ("sell", "buy")
    try:
        if T.pos_size(x["id"]) != 0: return None
        res(T.api("POST", "/v2/products/%d/orders/leverage" % x["id"], data={"leverage": str(LEV)}))
        o = res(T.api("POST", "/v2/orders", data={"product_id": x["id"], "size": int(n), "side": side, "order_type": "market_order", "client_order_id": "gfs%d" % int(time.time())})) or {}
        time.sleep(2)
        filled = abs(T.pos_size(x["id"]))
        if filled < 1: return head + body + "\nऑर्डर भेजा (%s) पर पोज़िशन नहीं बनी। Delta ऐप में देख लें।" % o.get("id")
    except Exception as e:
        return head + body + "\nऑर्डर नहीं लगा: " + str(e)[:200]
    t = S.tick_round(stop_d, x["tick"])
    ok, err = place_stop(x["id"], ex_side, filled, t)
    if ok:
        st[x["sym"]] = dict(dry=False, t=int(time.time()), side=s, px=px, q=filled * x["cv"])
        return "असली ट्रेड लगा! " + head + body + "\nDelta पर %g × ATR ट्रेलिंग स्टॉप लगा और वापस पढ़कर पक्का किया (अमाउंट %s)। ऐप में Orders > Stop Orders में दिखेगा।" % (TRAIL, S.fp(t))
    try:
        close_now(x["id"], ex_side, filled)
        return "ज़रूरी: %s पर ट्रेलिंग स्टॉप नहीं लग पाया, इसलिए पोज़िशन तुरंत बंद कर दी।\n%s" % (x["sym"], err)
    except Exception as e:
        st[x["sym"]] = dict(dry=False, t=int(time.time()), side=s, px=px, q=filled * x["cv"])
        return "बहुत ज़रूरी: %s पर ट्रेलिंग स्टॉप नहीं लगा और पोज़िशन बंद भी नहीं हुई। Delta ऐप में अभी खुद बंद करें।\n%s" % (x["sym"], str(e)[:200])

READ_ONLY = False

def main(report=False):
    global READ_ONLY
    READ_ONLY = report
    bt = daily_bt()
    ok = passing(bt)
    coins = {x["sym"]: x for x in coin_list()}
    st = jload(STATE, {})
    msgs = check_open(st, coins)
    sigs = 0
    for sym in sorted(ok, key=lambda s: -ok[s]["net"]):
        x = coins.get(sym)
        if not x or sym in st: continue
        try:
            c, d = load(sym, 60)
            if len(c) < 60: continue
            now = int(time.time())
            if c[-1]["t"] // H4 >= now // H4: c = c[:-1]          # never use the 4h candle that is still forming
            if now - (c[-1]["t"] + H4) > ENTRY_WIN: continue        # too late after the close: backtest enters at the next open
            f = prepare(c, d)
            s = side_at(c, f, len(c) - 1)
            if not s: continue
            sigs += 1
            if report: continue                                    # report never places an order
            if len(st) >= MAX_OPEN:
                msgs.append("GFS सिग्नल %s %s छोड़ा: पहले से %d ट्रेड खुले हैं (सीमा GFS_MAX_OPEN=%d)।" % (sym, "लॉन्ग" if s == "L" else "शॉर्ट", len(st), MAX_OPEN)); continue
            m = enter(x, s, c, f, ok[sym], st)
            if m: msgs.append(m)
        except Exception as e:
            print(sym, e)
    if not report: jsave(STATE, st)
    for m in msgs: S.send(m)
    first_run_of_day = time.gmtime().tm_hour == 0
    if report or first_run_of_day:
        top = sorted(ok.items(), key=lambda kv: -kv[1]["net"])[:15]
        S.send("GFS बॉट (%s): %d कॉइन देखे, 1 साल के बैकटेस्ट में %d फ़ायदे में (कम से कम %d ट्रेड)। इस बार %d सिग्नल, खुले ट्रेड %d/%d। %s, AUTO_TRADE=%s.\nसबसे अच्छे: %s" % (
            bt.get("rule", ""), bt.get("checked", 0), len(ok), BT_MIN_TRADES, sigs, len(st), MAX_OPEN,
            "DRY RUN" if DRY else "LIVE", "1" if ON else "0",
            ", ".join("%s $%.1f (%d)" % (s, r["net"], r["n"]) for s, r in top) or "कोई नहीं"))

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "bt":
        bt = daily_bt(force=True); ok = passing(bt)
        for s, r in sorted(ok.items(), key=lambda kv: -kv[1]["net"]): print(s, r)
        print(len(ok), "पास /", len(bt.get("coins", {})))
    else:
        main(report=bool(a and a[0] == "report"))
