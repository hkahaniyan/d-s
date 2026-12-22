# 1-year backtest for the RSI-zone and GFS strategies on one Delta India coin.
# Same entry rules as rsi.py (incl. daily ADX filter) / gfs.py, exit by the strategy's own ATR trailing stop.
# Results are cached per coin per day in bt_cache.json, so cron runs stay fast.
#   python bt.py rsi BTCUSD     or     python bt.py gfs ETHUSD
import datetime, json, os, sys, time, urllib.parse
import scan as S

S.STEP.update({"4h": 14400, "30m": 1800, "1d": 86400})
DAYS = int(os.environ.get("BT_DAYS", "365"))
FEE = float(os.environ.get("FEE_PCT", "0.05")) / 100      # per side
MIN_WIN = float(os.environ.get("BT_MIN_WIN", "50"))        # win % must be ABOVE this
MIN_TRADES = int(os.environ.get("BT_MIN_TRADES", "3"))
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bt_cache.json")

def fetch(sym, tf, n):
    """n closed candles, fetched in pages."""
    step = S.STEP[tf]; end = int(time.time()); start = end - n * step
    out, a = {}, start
    while a < end:
        b = min(end, a + 1500 * step)
        j = S.get("%s/v2/history/candles?resolution=%s&symbol=%s&start=%d&end=%d" % (S.DELTA, tf, urllib.parse.quote(sym), a, b))
        for x in j.get("result") or []:
            t = int(x["time"])
            if t + step <= end:
                out[t] = dict(t=t, h=float(x["high"]), l=float(x["low"]), c=float(x["close"]))
        a = b; time.sleep(0.1)
    return [out[k] for k in sorted(out)]

def rsi_series(c, n=14):
    out = [None] * len(c)
    if len(c) <= n: return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i-1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    f = lambda: 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    out[n] = f()
    for i in range(n + 1, len(c)):
        d = c[i] - c[i-1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = f()
    return out

def rsi_last(c):
    s = rsi_series(c); return s[-1] if s else None

def atr_series(c, n=14):
    out = [None] * len(c)
    if len(c) <= n: return out
    tr = lambda i: max(c[i]["h"] - c[i]["l"], abs(c[i]["h"] - c[i-1]["c"]), abs(c[i]["l"] - c[i-1]["c"]))
    a = sum(tr(i) for i in range(1, n + 1)) / n; out[n] = a
    for i in range(n + 1, len(c)):
        a = (a * (n - 1) + tr(i)) / n; out[i] = a
    return out

RSI_ADX_MIN = float(os.environ.get("RSI_ADX_MIN", "25"))   # daily ADX14 must be above this (0 = off)

def adx(c, n=14):
    if len(c) < 2 * n + 1: return None
    trs, pdm, mdm = [], [], []
    for i in range(1, len(c)):
        h, l, pc = c[i]["h"], c[i]["l"], c[i-1]["c"]
        up, dn = h - c[i-1]["h"], c[i-1]["l"] - l
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
    tr, p, m = sum(trs[:n]), sum(pdm[:n]), sum(mdm[:n])
    dxs = []
    for i in range(n, len(trs) + 1):
        if i > n:
            tr = tr - tr / n + trs[i-1]; p = p - p / n + pdm[i-1]; m = m - m / n + mdm[i-1]
        pdi = 100 * p / tr if tr else 0; mdi = 100 * m / tr if tr else 0
        dxs.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0)
    a = sum(dxs[:n]) / n
    for v in dxs[n:]: a = (a * (n - 1) + v) / n
    return a

def adx_ok(daily):
    if RSI_ADX_MIN <= 0: return True
    a = adx(daily[-500:])
    return a is not None and a > RSI_ADX_MIN

def group(daily, key):
    out, cur = [], None
    for c in daily:
        k = key(datetime.datetime.utcfromtimestamp(c["t"]))
        if k != cur: out.append(c["c"]); cur = k
        else: out[-1] = c["c"]
    return out

def simulate(bars, signals):
    """signals: {bar index: (side 'L'/'S', trail amount)}. Entry at that bar's close, exit at trailing stop."""
    trades, pos = [], None
    for i, b in enumerate(bars):
        if pos:
            L = pos["side"] == "L"
            hit = b["l"] <= pos["stop"] if L else b["h"] >= pos["stop"]
            if hit:
                px = pos["stop"]
                r = (px - pos["en"]) / pos["en"] if L else (pos["en"] - px) / pos["en"]
                trades.append(r - 2 * FEE); pos = None
            else:
                if L: pos["stop"] = max(pos["stop"], b["h"] - pos["amt"])
                else: pos["stop"] = min(pos["stop"], b["l"] + pos["amt"])
        if pos is None and i in signals:
            side, amt = signals[i]
            en = b["c"]
            pos = dict(side=side, en=en, amt=amt, stop=en - amt if side == "L" else en + amt)
    return trades

def summary(trades):
    n = len(trades); w = sum(1 for r in trades if r > 0)
    return dict(trades=n, wins=w, win=(100.0 * w / n) if n else 0.0, net=100.0 * sum(trades))

def daily_maps(d):
    """For each closed day index: (day close time, D RSI, W RSI, M RSI, ADX)."""
    rows = []
    closes = [x["c"] for x in d]
    rd = rsi_series(closes)
    for k in range(len(d)):
        upto = d[:k + 1]
        rw = rsi_last(group(upto, lambda t: t.isocalendar()[:2]))
        mo = group(upto, lambda t: (t.year, t.month))
        rm = rsi_last(mo) if len(mo) >= 15 else None
        rows.append((d[k]["t"] + 86400, rd[k], rw, rm, upto))
    return rows, adx

def day_index(rows, t):
    """Index of the last day closed at or before time t."""
    lo, hi, ans = 0, len(rows) - 1, -1
    while lo <= hi:
        m = (lo + hi) // 2
        if rows[m][0] <= t: ans = m; lo = m + 1
        else: hi = m - 1
    return ans

def bt_rsi(sym):
    import rsi as R
    d = fetch(sym, "1d", DAYS + 420)
    b = fetch(sym, "4h", DAYS * 6 + 60)
    if len(b) < 200 or len(d) < 60: return None
    rows, _ = daily_maps(d)
    s4 = rsi_series([x["c"] for x in b]); A = atr_series(b)
    t0 = b[-1]["t"] - DAYS * 86400
    sig, adx_cache = {}, {}
    for i in range(1, len(b)):
        if b[i]["t"] < t0 or s4[i] is None or s4[i-1] is None or A[i] is None: continue
        up = s4[i-1] < R.BUY_X <= s4[i]; dn = s4[i-1] > R.SELL_X >= s4[i]
        if not (up or dn): continue
        k = day_index(rows, b[i]["t"] + 14400)
        if k < 0: continue
        r1d, r1w = rows[k][1], rows[k][2]
        if r1d is None or r1w is None: continue
        if up and r1d > R.TREND and r1w > R.TREND: side = "L"
        elif dn and r1d < R.TREND and r1w < R.TREND: side = "S"
        else: continue
        if k not in adx_cache: adx_cache[k] = adx_ok(rows[k][4])
        if not adx_cache[k]: continue   # daily trend must be strong
        sig[i] = (side, S.ATR_MULT * A[i])
    return summary(simulate([x for x in b], sig))

def bt_gfs(sym):
    import gfs as G
    d = fetch(sym, "1d", DAYS + 480)
    b = fetch(sym, "30m", DAYS * 48 + 220)
    if len(b) < 500: return None
    rows, adx = daily_maps(d)
    s30 = rsi_series([x["c"] for x in b]); A = atr_series(b)
    t0 = b[-1]["t"] - DAYS * 86400
    side_cache, sig = {}, {}
    for i in range(1, len(b)):
        if b[i]["t"] < t0 or s30[i] is None or s30[i-1] is None or A[i] is None: continue
        k = day_index(rows, b[i]["t"] + 1800)
        if k < 0: continue
        if k not in side_cache:
            _, rd, rw, rm, upto = rows[k]
            side = None
            if None not in (rd, rw, rm):
                side = "L" if min(rm, rw, rd) > G.UP else "S" if max(rm, rw, rd) < G.DN else None
                if side:
                    ad = adx(upto[-500:])
                    if ad is None or ad <= G.ADX_MIN: side = None
            side_cache[k] = side
        side = side_cache[k]
        if not side: continue
        ok = (lambda r: r <= G.SON_L) if side == "L" else (lambda r: r >= G.SON_S)
        if ok(s30[i]) and not ok(s30[i-1]):
            sig[i] = (side, S.ATR_MULT * A[i])
    return summary(simulate(b, sig))

def result(strategy, sym):
    """Cached daily. Returns dict(trades, wins, win, net) or None if not enough data."""
    day = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    key = "%s:%s" % (strategy, sym)
    try:
        with open(CACHE) as f: cache = json.load(f)
    except Exception: cache = {}
    hit = cache.get(key)
    if hit and hit.get("day") == day: return hit.get("res")
    res = bt_rsi(sym) if strategy == "RSI" else bt_gfs(sym)
    cache[key] = {"day": day, "res": res}
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f: json.dump(cache, f)
    os.replace(tmp, CACHE)
    return res

def passes(res):
    return bool(res) and res["trades"] >= MIN_TRADES and res["win"] > MIN_WIN

def text(res):
    if not res: return "1 साल का बैकटेस्ट: डेटा कम है"
    return ("1 साल का बैकटेस्ट: %d ट्रेड, %d जीते (%.0f%%), कुल नतीजा %+.1f%% (फ़ीस काटकर)" %
            (res["trades"], res["wins"], res["win"], res["net"]))

if __name__ == "__main__":
    st, sym = sys.argv[1].upper(), sys.argv[2].upper()
    r = bt_rsi(sym) if st == "RSI" else bt_gfs(sym)
    print(sym, st, r, "PASS" if passes(r) else "FAIL")
