# GFS bot v2 (Week / Day / 1h) for Delta India perpetuals.
#
# Set #2 of the backtest page's 32,256-set search (it did NOT pass the page's strict check):
#   Long : last closed WEEK and DAY RSI14 > 50, 1h RSI14 <= 30
#   Short: last closed WEEK and DAY RSI14 < 50, 1h RSI14 >= 70
#   Filters: daily ADX14 > 25, close within 1 ATR of the 20-candle low (long) / high (short)
#            (ASSUMPTION: the page's exact support/resistance formula was not available)
#   Exit: on a 1h close 5 x ATR14(1h) back from the best close (same as the backtest).
#         A wider 7.5 x ATR trailing stop sits on Delta for crashes and outages.
#
# Off unless AUTO_TRADE=1. Paper trades unless DRY_RUN=0. Keys only from .env.
#   cron:  2 * * * *  python gfs_bot_v2.py
#   python gfs_bot_v2.py bt      -> backtest, $100 per trade (compare with the page)
#   python gfs_bot_v2.py report  -> Telegram summary, never orders
import fcntl, json, math, os, sys, time, urllib.parse
import scan as S
import trader as T

E = os.environ.get
COINS = E("GFS2_COINS", "BTCUSD,XAUTUSD,ETHUSD,PAXGUSD,SOLUSD,SKYAIUSD,INITUSD,ZECUSD,XRPUSD").split(",")
GF, SON, ADX_MIN, SR_ATR = 50.0, 30.0, 25.0, 1.0
TRAIL, HARD = 5.0, 7.5
FEE = float(E("GFS_FEE_PCT", "0.059")) / 100
RISK = float(E("GFS2_RISK_USD", "0.5"))              # loss if the hard stop is hit
LEV = int(E("GFS2_LEVERAGE", "2"))
MAX_MARGIN = float(E("GFS2_MAX_MARGIN_USD", "15"))
MAX_OPEN = int(E("GFS2_MAX_OPEN", "3"))
MAX_STOP = float(E("GFS2_MAX_STOP_PCT", "30")) / 100
MAX_SPREAD = float(E("GFS_MAX_SPREAD_PCT", "0.5")) / 100
ENTRY_WIN = int(E("GFS2_ENTRY_WINDOW_MIN", "15")) * 60
ON, DRY = T.ON, T.DRY

D, H = 86400, 3600
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "gfs2_state_%s.json" % ("dry" if DRY else "live"))
NAN = float("nan")
fin = lambda v: v is not None and v == v and abs(v) != float("inf")

def load_state():
    """A missing file is normal. A damaged one must stop the bot, or open trades get forgotten."""
    if not os.path.exists(STATE): return {}
    with open(STATE) as f: return json.load(f)

def save_state(v):
    with open(STATE + ".tmp", "w") as f: json.dump(v, f, indent=1)
    os.replace(STATE + ".tmp", STATE)

# ---------- data ----------
def candles(sym, res_, step, start, end):
    rows, a = {}, start
    while a < end:
        b = min(end, a + 2000 * step)
        j = S.get("%s/v2/history/candles?resolution=%s&symbol=%s&start=%d&end=%d" % (S.DELTA, res_, urllib.parse.quote(sym), a, b))
        for x in j.get("result") or []:
            t = int(x["time"])
            rows[t] = dict(t=t, o=float(x["open"]), h=float(x["high"]), l=float(x["low"]), c=float(x["close"]))
        a = b
        time.sleep(0.12)
    now = int(time.time())
    return [rows[t] for t in sorted(rows) if t + step <= now]   # closed candles only

def load(sym, days):
    now = int(time.time())
    return candles(sym, "1h", H, now - days * D, now), candles(sym, "1d", D, now - (days + 700) * D, now)

# ---------- indicators ----------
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
    out = []
    if not c: return out
    rg, rf, rs, ad = RSI(), RSI(), RSI(), ADX()
    pre = [x for x in daily if day_of(x["t"]) < day_of(c[0]["t"])]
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
        ll = hh = NAN
        if i >= 19:
            ll = min(y["l"] for y in c[i - 19:i + 1]); hh = max(y["h"] for y in c[i - 19:i + 1])
        out.append(dict(W=rg.val(), Dd=rf.val(), rH=rs.val(), adx=ad.step(db, False), atr=NAN if atr is None else atr, ll=ll, hh=hh))
    return out

def side_at(c, f, i):
    x = f[i]
    if not all(fin(x[k]) for k in ("W", "Dd", "rH", "adx", "atr", "ll", "hh")): return None
    if x["atr"] <= 0 or x["adx"] <= ADX_MIN: return None
    if x["W"] > GF and x["Dd"] > GF and x["rH"] <= SON and c[i]["c"] - x["ll"] <= SR_ATR * x["atr"]: return "L"
    if x["W"] < 100 - GF and x["Dd"] < 100 - GF and x["rH"] >= 100 - SON and x["hh"] - c[i]["c"] <= SR_ATR * x["atr"]: return "S"
    return None

def exit_hit(p, close, atr):
    """Update the best close and say whether the 5xATR close-based exit fired."""
    L = p["side"] == "L"
    p["best"] = max(p["best"], close) if L else min(p["best"], close)
    return fin(atr) and ((close <= p["best"] - TRAIL * atr) if L else (close >= p["best"] + TRAIL * atr))

def pnl(side, px, ex, q):
    return ((ex - px) if side == "L" else (px - ex)) * q - (px + ex) * q * FEE

def backtest(c, f, start):
    trades, p = [], None
    for i in range(len(c) - 1):
        if p:
            if exit_hit(p, c[i]["c"], f[i]["atr"]):
                trades.append(pnl(p["side"], p["px"], c[i + 1]["o"], p["q"])); p = None
            continue
        if c[i]["t"] < start: continue
        s = side_at(c, f, i)
        if s:
            px = c[i + 1]["o"]; p = dict(side=s, px=px, best=px, q=100.0 / px)
    return trades

# ---------- exchange ----------
def res(j):
    if isinstance(j, dict) and j.get("success") is False:
        raise RuntimeError("Delta: " + json.dumps(j.get("error"))[:200])
    return (j or {}).get("result")

def products():
    out = {}
    for p in S.get(S.DELTA + "/v2/products?contract_types=perpetual_futures&page_size=1000").get("result") or []:
        if p["symbol"] in COINS and (p.get("state") or "live") == "live":
            out[p["symbol"]] = dict(id=int(p["id"]), cv=float(p.get("contract_value") or 0), tick=float(p.get("tick_size") or 0))
    return out

def stops(pid):
    r = res(T.api("GET", "/v2/orders", {"product_ids": str(pid), "states": "open,pending"})) or []
    return [o for o in r if o.get("stop_order_type") == "stop_loss_order" and int(o.get("product_id") or pid) == pid]

def place_stop(pid, ex_side, size, trail):
    """Trailing stop, read back from Delta. Never raises."""
    err = ""
    for _ in range(2):
        try:
            if stops(pid): return True, ""
            res(T.api("POST", "/v2/orders", data={"product_id": pid, "size": int(size), "side": ex_side, "order_type": "market_order",
                "stop_order_type": "stop_loss_order", "trail_amount": str(-trail if ex_side == "sell" else trail),
                "stop_trigger_method": "mark_price", "reduce_only": True}))
            time.sleep(2)
            if stops(pid): return True, ""
            err = "स्टॉप ऑर्डर लिस्ट में नहीं दिखा"
        except Exception as e:
            err = str(e)[:200]
    return False, err

def cancel_stops(pid):
    try:
        for o in stops(pid):
            res(T.api("DELETE", "/v2/orders", data={"id": o["id"], "product_id": pid}))
        return ""
    except Exception as e:
        return "\nपुराना स्टॉप ऑर्डर रद्द नहीं हुआ, Delta ऐप में देखें: " + str(e)[:150]

def close_now(pid, ex_side, size):
    res(T.api("POST", "/v2/orders", data={"product_id": pid, "size": int(size), "side": ex_side, "order_type": "market_order", "reduce_only": True}))

def protect(sym, pid, ex_side, size, trail, st):
    """Make sure a live position has a stop; otherwise close it."""
    ok, err = place_stop(pid, ex_side, size, trail)
    if ok: return True, ""
    try:
        close_now(pid, ex_side, size); st.pop(sym, None); save_state(st)
        return False, "ज़रूरी: %s पर स्टॉप नहीं लगा, पोज़िशन बंद कर दी। %s" % (sym, err)
    except Exception as e:
        return False, "बहुत ज़रूरी: %s पर स्टॉप नहीं है और बंद भी नहीं हुई। Delta ऐप में अभी खुद बंद करें। %s" % (sym, str(e)[:200])

def check_open(st, prods):
    msgs = []
    for sym in list(st):
        p = st[sym]
        try:
            x = prods.get(sym)
            n = 0
            if not p["dry"]:
                if not x: raise RuntimeError("कॉइन की जानकारी नहीं मिली, Delta ऐप में पोज़िशन देखें")
                n = T.pos_size(x["id"])
                if n == 0 or (n > 0) != (p["side"] == "L"):
                    note = cancel_stops(x["id"]) if n == 0 else ""
                    st.pop(sym); save_state(st)
                    msgs.append("%s: बॉट वाला ट्रेड बंद हो चुका है (स्टॉप लगा या आपने बदला)।%s" % (sym, note))
                    continue
                ex_side = "sell" if n > 0 else "buy"
                if not stops(x["id"]):
                    ok, m = protect(sym, x["id"], ex_side, abs(n), p["dist"], st)
                    msgs.append(m or "%s: स्टॉप गायब था, दोबारा लगा दिया।" % sym)
                    if not ok: continue
            c, d = load(sym, 60)
            f = prepare(c, d)
            for i, k in enumerate(c):
                if k["t"] <= p["seen"]: continue
                hit = exit_hit(p, k["c"], f[i]["atr"])
                hard = False
                if p["dry"]:   # paper version of the exchange stop
                    L = p["side"] == "L"
                    level = p["peak"] - p["dist"] if L else p["peak"] + p["dist"]
                    hard = k["l"] <= level if L else k["h"] >= level
                    p["peak"] = max(p["peak"], k["h"]) if L else min(p["peak"], k["l"])
                p["seen"] = k["t"]
                if not (hit or hard): continue
                if p["dry"]:
                    ex = level if hard else (c[i + 1]["o"] if i + 1 < len(c) else k["c"])
                    msgs.append("DRY RUN निकास %s: $%.2f (फ़ीस के बाद)" % (sym, pnl(p["side"], p["px"], ex, p["q"])))
                else:
                    close_now(x["id"], ex_side, abs(n))
                    msgs.append("असली ट्रेड बंद किया: %s (5 × ATR निकास)। नतीजा Delta ऐप में देखें।%s" % (sym, cancel_stops(x["id"])))
                st.pop(sym)
                break
            save_state(st)     # only reached when nothing failed, so a failed close is retried next run
        except Exception as e:
            saved = load_state()
            if sym in saved: st[sym] = saved[sym]
            msgs.append("ज़रूरी: %s की जाँच/निकास फ़ेल, अगली बार फिर कोशिश होगी। %s" % (sym, str(e)[:200]))
    return msgs

def size(px, atr, cv):
    dist = HARD * atr
    if not (px > 0 and dist > 0 and cv > 0): return 0, "भाव/कॉन्ट्रैक्ट की जानकारी नहीं"
    if dist / px >= MAX_STOP: return 0, "स्टॉप बहुत दूर"
    n = min(int(RISK / dist / cv + 1e-9), int(MAX_MARGIN * LEV / (px * cv) + 1e-9))
    return (n, "") if n >= 1 else (0, "1 कॉन्ट्रैक्ट भी जोखिम/मार्जिन सीमा से बड़ा")

def spread(sym):
    q = (S.get(S.DELTA + "/v2/tickers/" + urllib.parse.quote(sym)).get("result") or {}).get("quotes") or {}
    b, a = float(q.get("best_bid") or 0), float(q.get("best_ask") or 0)
    return (a - b) / ((a + b) / 2) if 0 < b <= a else None

def enter(sym, x, s, c, f, st):
    px, a = c[-1]["c"], f[-1]["atr"]
    head = "%sGFS2 %s %s" % ("DRY RUN: " if DRY else "", sym, "लॉन्ग" if s == "L" else "शॉर्ट")
    n, why = size(px, a, x["cv"])
    if not n: return head + " छोड़ा: " + why
    sp = spread(sym)
    if sp is None or sp > MAX_SPREAD: return head + " छोड़ा: bid-ask भाव नहीं मिला या फ़र्क ज़्यादा"
    dist = HARD * a if DRY else S.tick_round(HARD * a, x["tick"])
    info = head + "\nभाव लगभग %s, %d कॉन्ट्रैक्ट, आपातकालीन स्टॉप की दूरी %s" % (S.fp(px), n, S.fp(dist))
    if not ON: return info + "\n(AUTO_TRADE=1 नहीं है, सिर्फ़ सिग्नल)"
    pos = dict(dry=DRY, side=s, px=px, best=px, peak=px, seen=c[-1]["t"], q=n * x["cv"], dist=dist)
    if DRY:
        st[sym] = pos; save_state(st)
        return info
    if not (T.KEY and T.SECRET): return info + "\nऑर्डर नहीं लगा: API keys नहीं हैं"
    side, ex_side = ("buy", "sell") if s == "L" else ("sell", "buy")
    try:
        if T.pos_size(x["id"]) != 0: return None
        note = cancel_stops(x["id"])
        if note: return info + "\nट्रेड नहीं लिया।" + note
        res(T.api("POST", "/v2/products/%d/orders/leverage" % x["id"], data={"leverage": str(LEV)}))
    except Exception as e:
        return info + "\nऑर्डर नहीं लगा: " + str(e)[:200]
    st[sym] = pos; save_state(st)     # written BEFORE the order, so it can never be forgotten
    note = ""
    try:
        res(T.api("POST", "/v2/orders", data={"product_id": x["id"], "size": n, "side": side, "order_type": "market_order",
                                              "client_order_id": "gfs2-%d-%d" % (x["id"], c[-1]["t"])}))
    except Exception as e:
        note = str(e)[:200]           # a timeout does not prove the order failed
    time.sleep(2)
    try:
        filled = abs(T.pos_size(x["id"]))
    except Exception:
        filled = n                    # unknown: assume filled; stop and close are reduce_only
    if filled < 1:
        return info + "\nपोज़िशन नहीं दिखी, Delta ऐप में देखें। " + note   # state is rechecked next run
    pos["q"] = filled * x["cv"]; save_state(st)
    ok, m = protect(sym, x["id"], ex_side, filled, dist, st)
    return "असली ट्रेड! " + info + "\nDelta पर स्टॉप लगा और पढ़कर पक्का किया।" if ok else info + "\n" + m

# ---------- main ----------
def main(report=False):
    st = load_state()
    prods = products()
    msgs = [] if report else check_open(st, prods)
    closed_now = {s for s in COINS for m in msgs if s in m}
    sigs = []
    for sym in COINS:
        x = prods.get(sym)
        if not x or sym in st or sym in closed_now: continue
        try:
            c, d = load(sym, 60)
            if len(c) < 300 or not 0 <= time.time() - (c[-1]["t"] + H) <= ENTRY_WIN: continue
            f = prepare(c, d)
            s = side_at(c, f, len(c) - 1)
            if not s: continue
            sigs.append(sym + " " + s)
            if report: continue
            if len(st) >= MAX_OPEN:
                msgs.append("GFS2 %s छोड़ा: %d ट्रेड पहले से खुले हैं" % (sym, len(st))); continue
            m = enter(sym, x, s, c, f, st)
            if m: msgs.append(m)
        except Exception as e:
            msgs.append("GFS2 %s में गड़बड़: %s" % (sym, str(e)[:200]))
    if report:
        msgs.append("GFS2 रिपोर्ट: %s, AUTO_TRADE=%s, खुले %d/%d (%s), सिग्नल: %s" % (
            "DRY RUN" if DRY else "LIVE", "1" if ON else "0", len(st), MAX_OPEN, ", ".join(st) or "-", ", ".join(sigs) or "कोई नहीं"))
    for m in msgs: S.send(m)

def run_bt():
    start = int(time.time()) - 1100 * D
    total, count = 0.0, 0
    for sym in COINS:
        try:
            c, d = load(sym, 1100)
            t = backtest(c, prepare(c, d), start)
            total += sum(t); count += len(t)
            print("%-9s ट्रेड %4d  $%.2f" % (sym, len(t), sum(t)))
        except Exception as e:
            print(sym, "फ़ेल:", e)
    print("कुल ट्रेड %d, $%.2f (पेज: 329 ट्रेड, +$733.85)" % (count, total))

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["bt"]:
        run_bt()
    else:
        with open(os.path.join(HERE, "gfs2.lock"), "w") as lock:
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError: sys.exit("पिछला रन अभी चल रहा है")
            try:
                main(report=a[:1] == ["report"])
            except Exception as e:
                S.send("ज़रूरी: GFS2 बॉट रुक गया: " + str(e)[:300])
                raise
