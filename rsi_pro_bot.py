# RSI प्रो बॉट: sirf RSI. 1m, 3m, 5m, 10m, 15m, 30m, 1h, 4h, din, hafta, mahina, sab ka RSI14.
# gfs_bot.py se alag: apni state, apna cron, apna switch. Paper trade jab tak RSIP_LIVE=1 na ho.
#
# Trade kisi bhi time frame par: 1m, 3m, 5m, 15m, 1h, 4h. Disha MULTI TIME FRAME se:
#   entry TF se upar ke SAB time frame (jaise 1m ke liye 10m, 15m, 30m, 1h, 4h, din, hafta, mahina) ek hi taraf:
#   long = sab ka RSI 50 se upar, aur din/hafta/mahina 50 se kam se kam 3 upar. Sirf turant upar ke 1-2 TF
#   (setup) mein pullback chalta hai. BTC ka din RSI ulta (long ke liye 45 se neeche) ho to bhi trade nahi.
#   Haalat (ADX14): trend mein entry TF ka RSI pehle 40 tak gire (pullback) phir 50 ke upar wapas aaye = entry.
#     choppy mein entry TF RSI 30 ko neeche se kaate, par sirf badi disha ki taraf.
#   Score: setup TF mud rahe, entry RSI apne 9-avg se upar, jhukav, din/hafte RSI ka jhukav, beech ke TF mazboot.
#   Short ulta. Fees + fislan stop ka 25% se zyada khaye (bahut paas stop) to trade nahi.
# Phir usi waqt TAAZA backtest: wahi niyam, usi coin aur usi time frame par, haal ke data par
#   (1m: 4 din, 3m: 8, 5m: 14, 15m: 40, 1h: 120, 4h: 400 din). Kam se kam 6 trade aur fees ke baad fayda, tabhi trade.
# Stop loss = 2 x ATR14 (entry TF). Target bot khud tay karta hai (rr_pick): haalat, score, divergence se ek andaaza,
#   phir isi coin ke taaza backtest mein 2-3 target aazma kar jo sabse accha nikle; kabhi 2.1 guna se kam nahi. Fees + slippage milakar stop par
#   nuksaan $0.50 se zyada nahi; 1 contract bhi zyada pade to trade nahi. Ek coin par ek hi trade (GFS bot wale coin chhod kar).
# Delta par 10m candle nahi hoti, use 5m/1m jod kar banate hain. Mahina RSI sirf jin coin ka 15+ mahine ka data hai.
#
# Seekhna ("bt", har hafte): har entry TF ka pehle 60% / baad ke 40% jaanch. Jo TF baad ke 40% mein ghate mein,
#   wo band (wapas tabhi chalu jab agli jaanch mein fayda). Trigger level +-5 tabhi badle jab dono hisson mein behtar.
#   Journal (rsip_journal.jsonl) se ghate wale coin (10 trade) / haalat (20 trade) 14 din ruke. Sab Telegram par.
#
# Settings (~/d-s/.env, har run naye sire se padhe jaate hain, bot dobara install nahi karna):
#   RSIP_LIVE=1 asli trade | RSIP_MAX_LOSS_USD=0.5 | RSIP_MAX_OPEN=10 | RSIP_DAILY_LOSS_USD=3 | RSIP_LEVERAGE=10
#   RSIP_SL_ATR=2 | RSIP_MIN_SCORE=0.75 | RSIP_TFS=1m,3m,5m,15m,1h,4h | RSIP_LOOK_1M=4 (din) ...
#   RSIP_MAX_MARGIN_USD=10 | RSIP_FRESH_MIN_TRADES=6 | RSIP_UNIVERSE=0 (sab coin)
#   python3 rsi_pro_bot.py bt     -> haftawar jaanch + seekhna (5-15 min)
#   Har scan: sab coin dekho -> har mauke ka score -> sabse acche upar (khaali jagah tak, kul 10 khule trade).
#   Aaj (IST) ka ghata $3 ho gaya to aaj aur naye trade nahi.
#   python3 rsi_pro_bot.py        -> har minute (cron)
#   python3 rsi_pro_bot.py report -> sirf summary, koi order nahi
import fcntl, json, math, os, sys, time, urllib.parse
import scan as S
import trader as T
import gfs_bot as G

E = os.environ.get
LIVE = E("RSIP_LIVE", "0") == "1" and T.ON          # AUTO_TRADE=1 bhi chahiye; DRY_RUN is bot ko live nahi karta
SL_ATR = float(E("RSIP_SL_ATR", "2"))
RR_MIN = 2.1                                        # aapka niyam: fayda nuksaan ke 2 guna se zyada. Target bot khud chunta hai, ye sirf neeche ki had
MAX_LOSS = float(E("RSIP_MAX_LOSS_USD", "0.5"))
MIN_SCORE = float(E("RSIP_MIN_SCORE", "0.75"))
MIN_TR = int(E("RSIP_FRESH_MIN_TRADES", "6"))
MAX_OPEN = int(E("RSIP_MAX_OPEN", "10"))            # ek saath khule trade (aapne kaha 10)
DAY_LOSS = float(E("RSIP_DAILY_LOSS_USD", "3"))     # aaj (IST din) itna ghata ho gaya to aaj naye trade nahi
UNIVERSE = int(E("RSIP_UNIVERSE", "0"))             # 0 = Delta ke sab coin
THREADS = int(E("RSIP_THREADS", "6"))
SLIP = float(E("RSIP_SLIP_PCT", "0.02")) / 100      # har taraf, backtest aur size mein
BT_COINS = int(E("RSIP_BT_COINS", "30"))
FEE = G.FEE
HERE = os.path.dirname(os.path.abspath(__file__))
F_STATE, F_PAR = os.path.join(HERE, "rsip_state.json"), os.path.join(HERE, "rsip_params.json")
F_JOUR, F_LOG = os.path.join(HERE, "rsip_journal.jsonl"), os.path.join(HERE, "rsip_changes.log")
F_DAILY = os.path.join(HERE, "rsip_daily.json")
DEF = dict(adx_tr=25, adx_ch=20, pb=45, tL=40, cL=30, nb=3)
BNAME = {"TU": "ट्रेंड ऊपर", "TD": "ट्रेंड नीचे", "CL": "चॉपी, नीचे से", "CS": "चॉपी, ऊपर से"}
SEC = {"1m": 60, "3m": 180, "5m": 300, "10m": 600, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400}
HN = {"1m": "1 मिनट", "3m": "3 मिनट", "5m": "5 मिनट", "10m": "10 मिनट", "15m": "15 मिनट", "30m": "30 मिनट",
      "1h": "1 घंटा", "4h": "4 घंटे", "D": "दिन", "W": "हफ़्ता", "M": "महीना"}
ENTRY = {   # entry TF: regime (ADX) TF, setup TFs, trend TFs, bias TFs, lookback days, how many coins (by volume)
    "1m":  dict(adx="15m", setup=["3m", "5m"], trend=["15m", "1h"], bias=["4h", "D"], look=4),
    "3m":  dict(adx="30m", setup=["15m"], trend=["1h", "4h"], bias=["D"], look=8, ),
    "5m":  dict(adx="1h", setup=["10m", "15m"], trend=["1h", "4h"], bias=["D", "W"], look=14, ),
    "15m": dict(adx="4h", setup=["30m", "1h"], trend=["4h", "D"], bias=["W", "M"], look=40, ),
    "1h":  dict(adx="D", setup=["4h"], trend=["D"], bias=["W", "M"], look=120, ),
    "4h":  dict(adx="D", setup=["D"], trend=["W"], bias=["M"], look=400, ),
}
for _k in ENTRY: ENTRY[_k]["look"] = int(E("RSIP_LOOK_" + _k.upper(), str(ENTRY[_k]["look"])))   # e.g. RSIP_LOOK_1M=4
TFS_ON = [k for k in E("RSIP_TFS", "1m,3m,5m,15m,1h,4h").replace(" ", "").split(",") if k in ENTRY]
LEV = int(float(E("RSIP_LEVERAGE", "10")))
LIQ_MAX = float(E("RSIP_MAX_STOP_PCT", str(70.0 / LEV))) / 100     # stop itna door ho to trade nahi (10x par 7%)
MAX_MARGIN = float(E("RSIP_MAX_MARGIN_USD", "10"))
COST_MAX = float(E("RSIP_MAX_COST_SHARE", "0.25"))  # fees+fislan stop ke itne hisse se zyada ho to trade nahi                 # ek trade par zyada se zyada margin
NAN = float("nan"); fin = G.fin

def params():
    p = G.jload(F_PAR, {})
    out = dict(DEF); out.update({k: v for k, v in p.get("P", {}).items() if k in DEF})
    return out, p.get("paused", {}), p.get("tf_off", [])

def log_change(txt):
    with open(F_LOG, "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M UTC ", time.gmtime()) + txt + "\n")

# ---------- indicators (har value aakhri BAND candle ki, aage ka data kabhi nahi) ----------
def agg(c, tf, step):
    out, cur = [], None
    for x in c:
        k = x["t"] // tf
        if cur and cur["k"] == k:
            cur["h"] = max(cur["h"], x["h"]); cur["l"] = min(cur["l"], x["l"]); cur["c"] = x["c"]; cur["last"] = x["t"]
        else:
            if cur: out.append(cur)
            cur = dict(k=k, t=k * tf, end=k * tf + tf, o=x["o"], h=x["h"], l=x["l"], c=x["c"], last=x["t"])
    if cur: out.append(cur)
    return [g for g in out if g["last"] + step >= g["end"]]   # only complete candles

def series(groups, kind):
    vals = []
    if kind == "rsi":
        r = G.RSI()
        for g in groups: r.push(g["c"]); vals.append(r.val())
    elif kind == "atr":
        atr, trs = None, []
        for i, g in enumerate(groups):
            if i:
                p = groups[i - 1]; tr = max(g["h"] - g["l"], abs(g["h"] - p["c"]), abs(g["l"] - p["c"]))
                if atr is None:
                    trs.append(tr)
                    if len(trs) == 14: atr = sum(trs) / 14
                else: atr = (atr * 13 + tr) / 14
            vals.append(NAN if atr is None else atr)
    else:
        a = G.ADX()
        for g in groups: vals.append(a.step(g, True))
    return vals

def onto(c, step, gs, v):
    out, j = [], -1
    for x in c:
        while j + 1 < len(gs) and gs[j + 1]["end"] <= x["t"] + step: j += 1
        out.append(v[j] if j >= 0 else NAN)
    return out

def month_end(t):
    tm = time.gmtime(t); y, m = tm.tm_year + (tm.tm_mon == 12), tm.tm_mon % 12 + 1
    return int(time.mktime((y, m, 1, 0, 0, 0, 0, 0, 0)) - time.timezone)

def dwm_groups(cd):
    D = [dict(t=x["t"], end=x["t"] + G.D, c=x["c"]) for x in cd]
    W, M = [], []
    for x in cd:
        wk = G.week_of(x["t"]); ws = wk * 7 * G.D + 4 * G.D
        if W and W[-1]["k"] == wk: W[-1]["c"] = x["c"]
        else: W.append(dict(k=wk, t=ws, end=ws + 7 * G.D, c=x["c"]))
        mk = time.gmtime(x["t"])[:2]
        if M and M[-1]["k"] == mk: M[-1]["c"] = x["c"]
        else: M.append(dict(k=mk, t=x["t"], end=month_end(x["t"]), c=x["c"]))
    return D, W, M


def prepare(c, ek, cd, bd=None):
    """c = entry-TF candles. RSI (aur uska jhukav) har TF ka jo entry se bada hai, c se; D/W/M daily se;
    ATR(entry), ADX(regime TF), entry RSI ka 9-avg, aur BTC ka din RSI (bazaar ki disha) agar bd diya."""
    step = SEC[ek]; f = {"_step": step, "_ek": ek}
    def put(k, gs):
        v = series(gs, "rsi"); f[k] = onto(c, step, gs, v)
        f["s_" + k] = onto(c, step, gs, [v[j] - v[j - 3] if j >= 3 and fin(v[j]) and fin(v[j - 3]) else NAN for j in range(len(v))])
    for k, s_ in SEC.items():
        if s_ < step or s_ % step: continue
        put(k, [dict(x, end=x["t"] + step) for x in c] if s_ == step else agg(c, s_, step))
    for k, gs in zip(("D", "W", "M"), dwm_groups(cd)): put(k, gs)
    if bd:
        gb = dwm_groups(bd)[0]; f["mD"] = onto(c, step, gb, series(gb, "rsi"))
    f["atr"] = series(c, "atr")
    ak = ENTRY[ek]["adx"]
    ga = [dict(x, end=x["t"] + G.D) for x in cd] if ak == "D" else agg(c, SEC[ak], step)
    f["adx"] = onto(c, step, ga, series(ga, "adx"))
    r = f[ek]; sma = []
    for i in range(len(r)):
        w = [x for x in r[max(0, i - 8):i + 1] if fin(x)]
        sma.append(sum(w) / 9 if len(w) == 9 else NAN)
    f["sma"] = sma
    return f

def diverg(c, r, i, up):
    """Bullish (up) / bearish divergence on the entry TF over the last 30 candles."""
    if i < 30: return False
    a, b = range(i - 29, i - 14), range(i - 14, i + 1)
    if up:
        j1 = min(a, key=lambda k: c[k]["l"]); j2 = min(b, key=lambda k: c[k]["l"])
        return fin(r[j1]) and fin(r[j2]) and c[j2]["l"] < c[j1]["l"] and r[j2] > r[j1]
    j1 = max(a, key=lambda k: c[k]["h"]); j2 = max(b, key=lambda k: c[k]["h"])
    return fin(r[j1]) and fin(r[j2]) and c[j2]["h"] > c[j1]["h"] and r[j2] < r[j1]

ORDER = ["1m", "3m", "5m", "10m", "15m", "30m", "1h", "4h", "D", "W", "M"]

def analyze(c, f, i, P):
    """Multi time frame: entry TF se upar ke SAB time frame ek hi disha mein hon, tabhi trade.
    (side, bucket, checks, passed, total) or None. checks = [(text, ok, required)]"""
    ek = f["_ek"]; e = ENTRY[ek]
    if i < 12: return None
    g = lambda k, j=i: f[k][j] if k in f else NAN
    er, ep, adx, sm = g(ek), g(ek, i - 1), g("adx"), g("sma")
    free = set(e["setup"])                                    # turant upar wale 1-2 TF: inmein pullback chalega
    lad = [(k, g(k)) for k in ORDER[ORDER.index(ek) + 1:] if k not in free and fin(g(k))]
    se = [(k, g(k)) for k in e["setup"] if fin(g(k))]
    if not (fin(er) and fin(ep) and fin(adx) and se and any(k == "D" for k, _ in lad) and len(lad) >= 3): return None
    t = lambda lst: ", ".join("%s %.0f" % (HN[k], v) for k, v in lst)
    win = [x for x in f[ek][i - 11:i + 1] if fin(x)]; lo, hi = min(win), max(win)
    slope = er - g(ek, i - 3); mk = g("mD"); nb = P["nb"]
    if adx >= P["adx_tr"]: reg = "T"
    elif adx <= P["adx_ch"]: reg = "C"
    else: return None
    for side, up in (("L", True), ("S", False)):
        sg = 1 if up else -1
        agree = all(sg * (v - 50) > 0 for _, v in lad)
        top = [(k, v) for k, v in lad if k in ("D", "W", "M")]
        strong = all(sg * (v - 50) >= nb for _, v in top)
        if reg == "T":
            dip = (lo <= P["tL"]) if up else (hi >= 100 - P["tL"])
            cross = (ep < 50 <= er) if up else (ep > 50 >= er)
            trig = ("%s RSI %s %g तक गया, अब 50 %s पार किया (%.0f→%.0f)" % (HN[ek], "नीचे" if up else "ऊपर", P["tL"] if up else 100 - P["tL"],
                    "ऊपर" if up else "नीचे", ep, er), dip and cross)
        else:
            lv = P["cL"] if up else 100 - P["cL"]
            trig = ("%s RSI ने %g %s पार किया (%.0f→%.0f)" % (HN[ek], lv, "ऊपर" if up else "नीचे", ep, er), (ep < lv <= er) if up else (ep > lv >= er))
        ch = [(("हालत ट्रेंड: %s ADX %.0f" if reg == "T" else "हालत चॉपी: %s ADX %.0f") % (HN[e["adx"]], adx), True, True),
              ("ऊपर के सब टाइमफ़्रेम %s: %s" % ("ऊपर (50 से ऊपर)" if up else "नीचे (50 से नीचे)", t(lad)), agree, True),
              ("बड़े टाइमफ़्रेम पक्के, 50 से %g दूर: %s" % (nb, t(top)), strong, True),
              trig[:1] + (trig[1], True)]
        if fin(mk): ch.append(("बाज़ार (BTC दिन RSI %.0f) उल्टा नहीं" % mk, (mk > 45) if up else (mk < 55), True))
        sD, sW = g("s_D"), g("s_W")
        ch += [("सेटअप (%s) मुड़ रहा %s" % (t(se), "ऊपर" if up else "नीचे"), all(fin(g("s_" + k)) and sg * g("s_" + k) > 0 for k, _ in se), False),
               ("%s RSI अपने 9-औसत %s %s" % (HN[ek], ("%.0f" % sm) if fin(sm) else "–", "से ऊपर" if up else "से नीचे"), bool(fin(sm) and sg * (er - sm) > 0), False),
               ("%s RSI का झुकाव %+.0f" % (HN[ek], slope), sg * slope > 0, False),
               ("दिन RSI का झुकाव %s" % ("%+.0f" % sD if fin(sD) else "–"), bool(fin(sD) and sg * sD >= 0), False),
               ("हफ़्ते RSI का झुकाव %s" % ("%+.0f" % sW if fin(sW) else "–"), bool(fin(sW) and sg * sW >= 0), False),
               ("बीच के टाइमफ़्रेम मज़बूत (50 से 5+ दूर)", all(sg * (v - 50) >= 5 for k, v in lad if k not in ("D", "W", "M")), False)]
        if not all(x[1] for x in ch if x[2]): continue
        opt = [x for x in ch if not x[2]]; p = sum(1 for x in opt if x[1])
        if p / len(opt) < MIN_SCORE: continue
        if diverg(c, f[ek], i, up): ch.append(("बोनस: %s डाइवर्जेंस (भाव और RSI उल्टे)" % ("बुलिश" if up else "बेयरिश"), True, False))
        return side, ("TU" if up else "TD") if reg == "T" else ("CL" if up else "CS"), ch, p, len(opt)
    return None

def rr_guess(a):
    """Target ka andaaza: trend mein 2.5, choppy mein 2.1, poora score/divergence par thoda aur, 3 tak."""
    s, b, ch, p, tot = a
    base = 2.5 if b in ("TU", "TD") else RR_MIN
    if p == tot: base += 0.3
    if any(t.startswith("बोनस") for t, _, _ in ch): base += 0.2
    return round(max(RR_MIN, min(3.0, base)), 1)

def plan(px, atr, cv, side, rr):
    """SL/TP and size: loss at the stop, both fees + slippage included, at most MAX_LOSS. (n, sl, tp, loss, why)"""
    sd = SL_ATR * atr
    if not (px > 0 and sd > 0 and cv > 0): return 0, 0, 0, 0, "भाव/कॉन्ट्रैक्ट की जानकारी नहीं"
    if sd / px >= LIQ_MAX: return 0, 0, 0, 0, "स्टॉप %.1f%% दूर, %dx पर लिक्विडेशन के पास" % (100 * sd / px, LEV)
    if 2 * px * (FEE + SLIP) > COST_MAX * sd: return 0, 0, 0, 0, "स्टॉप बहुत पास: फ़ीस स्टॉप का %.0f%% खा जाती" % (100 * 2 * px * (FEE + SLIP) / sd)
    per = cv * (sd + 2 * px * (FEE + SLIP))
    n = int(math.floor(MAX_LOSS / per + 1e-9))
    if n < 1: return 0, 0, 0, 0, "1 कॉन्ट्रैक्ट पर ही नुकसान $%.2f, सीमा $%.2f" % (per, MAX_LOSS)
    n = min(n, int(math.floor(MAX_MARGIN * LEV / (px * cv) + 1e-9)))
    if n < 1: return 0, 0, 0, 0, "मार्जिन $%.0f से ज़्यादा लगता" % MAX_MARGIN
    L = side == "L"
    return n, (px - sd if L else px + sd), (px + rr * sd if L else px - rr * sd), n * per, ""

def exit_hit(p, bar):
    """SL/TP on a candle's high/low. Both in one candle -> stop (worst case). A gap past a level fills at the open."""
    if p["s"] == "L":
        if bar["l"] <= p["sl"]: return min(bar["o"], p["sl"]), "SL"
        if bar["h"] >= p["tp"]: return max(bar["o"], p["tp"]), "TP"
    else:
        if bar["h"] >= p["sl"]: return max(bar["o"], p["sl"]), "SL"
        if bar["l"] <= p["tp"]: return min(bar["o"], p["tp"]), "TP"
    return None, None

def pnl(p, ex):
    L = p["s"] == "L"
    return ((ex - p["px"]) if L else (p["px"] - ex)) * p["q"] - (p["px"] + ex) * p["q"] * (FEE + SLIP)

def run(c, f, P, cv, split=None, upto=None, rr=None):
    """Backtest one coin on one entry TF. Entry at the next candle's open, SL/TP on each candle's high/low."""
    tr, pos = [], None; upto = len(c) - 1 if upto is None else upto
    for i in range(upto):
        x = c[i]
        if pos:
            if x["t"] >= pos["t"]:
                ex, why = exit_hit(pos, x)
                if ex is not None: tr.append((split is not None and pos["t"] >= split, pos["b"], pnl(pos, ex), why)); pos = None
            continue
        a = analyze(c, f, i, P)
        if not a: continue
        px = c[i + 1]["o"]; n, sl, tp, _, _ = plan(px, f["atr"][i], cv, a[0], rr or rr_guess(a))
        if n < 1: continue
        pos = dict(s=a[0], b=a[1], px=px, sl=sl, tp=tp, q=n * cv, t=c[i + 1]["t"])
    st = dict(n=len(tr), w=sum(1 for t in tr if t[2] > 0), net=sum(t[2] for t in tr), tp=sum(1 for t in tr if t[3] == "TP"),
              nI=sum(1 for t in tr if not t[0]), netI=sum(t[2] for t in tr if not t[0]),
              nO=sum(1 for t in tr if t[0]), netO=sum(t[2] for t in tr if t[0]), b={})
    for _, b, v, _w in tr: st["b"][b] = st["b"].get(b, 0.0) + v
    return st

CACHE = os.path.join(HERE, "rsip_cache")

def load(sym, ek, cache=True):
    """Entry-TF candles for the fresh-backtest window. Cached on disk, only new candles fetched."""
    now = int(time.time()); st = SEC[ek]; lo = now - ENTRY[ek]["look"] * G.D
    fn = os.path.join(CACHE, "%s_%s.json" % (sym, ek)); rows = G.jload(fn, []) if cache else []
    rows = [dict(t=r[0], o=r[1], h=r[2], l=r[3], c=r[4], v=r[5]) for r in rows if r[0] >= lo]
    a = rows[-1]["t"] + st if rows else lo
    if a + st <= now: rows += [x for x in G.candles(sym, ek, st, a, now) if x["t"] >= a]
    if cache:
        os.makedirs(CACHE, exist_ok=True)
        G.jsave(fn, [[x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]] for x in rows])
    return rows

def quick_trigger(sym, ek, P, bnd):
    """Sasta pehla filter: entry TF ki aakhri 150 candles ka RSI, kya abhi kisi trigger level ko kaata?"""
    st = SEC[ek]; c = G.candles(sym, ek, st, bnd - 150 * st, bnd)
    if len(c) < 60 or c[-1]["t"] + st != bnd: return False
    r = series(c, "rsi"); p, x = r[-2], r[-1]
    if not (fin(p) and fin(x)): return False
    lv = [50, P["cL"]]
    return any(p < l <= x for l in lv) or any(p > 100 - l >= x for l in lv)

def opp_score(a, fr):
    """Mauke ka score 0-100: jaanch ka score (60), divergence (10), taaza backtest ka fayda prati trade (30)."""
    s, b, ch, p, tot = a
    div = any(t.startswith("बोनस") for t, _, _ in ch)
    exp_r = fr["net"] / fr["n"] / MAX_LOSS if fr["n"] else 0
    return round(60.0 * p / tot + (10 if div else 0) + 30 * max(0.0, min(1.0, exp_r)), 1)

def daily(sym, cache=None):
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if cache is not None and cache.get(sym, {}).get("day") == today: return cache[sym]["rows"]
    now = int(time.time()); rows = G.candles(sym, "1d", G.D, now - 800 * G.D, now)
    if cache is not None: cache[sym] = dict(day=today, rows=rows)
    return rows

# ---------- haftawar jaanch + seekhna ----------
def bt():
    P, paused, _ = params()
    coins = [x for x in G.coin_list()][:BT_COINS]
    grid = [dict(P, tL=P["tL"] + a, cL=P["cL"] + b) for a in (-5, 0, 5) for b in (-5, 0, 5)]
    key = lambda q: "%g/%g" % (q["tL"], q["cL"]); cur = key(P)
    R = {ek: {} for ek in ENTRY}; t0 = time.time()
    try: btcd = daily("BTCUSD")
    except Exception: btcd = None
    for k, x in enumerate(coins):
        try: cd = daily(x["sym"])
        except Exception as ex: print(x["sym"], ex); continue
        for ek in ENTRY:
            try:
                c = load(x["sym"], ek, cache=False)
                if len(c) < 300: continue
                f = prepare(c, ek, cd, btcd); split = c[0]["t"] + 0.6 * (c[-1]["t"] - c[0]["t"])
                R[ek][x["sym"]] = {key(q): run(c, f, q, x["cv"], split) for q in grid}
            except Exception as ex: print(x["sym"], ek, ex)
        print("bt %d/%d, %.0f min" % (k + 1, len(coins), (time.time() - t0) / 60), flush=True)
    tot = lambda ek, kk, fl: sum(r[kk][fl] for r in R[ek].values())
    allp = lambda kk, fl, tfs: sum(tot(ek, kk, fl) for ek in tfs)
    msgs, lines = [], []
    # TF ki jaanch: baad ke 40% mein ghata ya kam trade -> band
    tf_off = []
    for ek in ENTRY:
        n, nO, netO = tot(ek, cur, "n"), tot(ek, cur, "nO"), tot(ek, cur, "netO")
        w = sum(r[cur]["w"] for r in R[ek].values())
        lines.append("%s: %d ट्रेड, जीत %.0f%%, $%.2f (पहले 60%% $%.2f, बाद के 40%% $%.2f)" % (
            HN[ek], n, 100.0 * w / n if n else 0, tot(ek, cur, "net"), tot(ek, cur, "netI"), netO))
        if nO < 10 or netO <= 0: tf_off.append(ek)
    on = [ek for ek in ENTRY if ek not in tf_off]
    msgs.append("चालू एंट्री टाइमफ़्रेम: %s" % (", ".join(HN[k] for k in on) or "कोई नहीं (सब बाद के 40% में घाटे में)"))
    if tf_off: msgs.append("बंद किए (बाद के 40%% में घाटा या 10 से कम ट्रेड): %s" % ", ".join(HN[k] for k in tf_off))
    tfs = on or list(ENTRY)
    best = max(grid, key=lambda q: allp(key(q), "netI", tfs))
    if key(best) != cur and allp(key(best), "nI", tfs) >= 100 and allp(key(best), "netO", tfs) > allp(cur, "netO", tfs):
        msgs.append("सीखा: ट्रिगर बदला, ट्रेंड %g→%g, चॉपी %g→%g (दोनों हिस्सों में बेहतर)" % (P["tL"], best["tL"], P["cL"], best["cL"]))
        P = best
    else: msgs.append("ट्रिगर नहीं बदले: कोई बदलाव दोनों हिस्सों में बेहतर नहीं निकला।")
    now = time.time(); paused = {k: v for k, v in paused.items() if v > now}; jr = []
    try:
        with open(F_JOUR) as fh: jr = [json.loads(l) for l in fh if l.strip()]
    except Exception: pass
    jr = [j for j in jr if j.get("t", 0) > now - 30 * G.D]
    for sym in set(j["sym"] for j in jr):
        last = [j["net"] for j in jr if j["sym"] == sym][-10:]
        if len(last) == 10 and sum(last) < 0 and sym not in paused:
            paused[sym] = now + 14 * G.D; msgs.append("सीखा: %s 14 दिन रोका, पिछले 10 ट्रेड में $%.2f" % (sym, sum(last)))
    for b in BNAME:
        last = [j["net"] for j in jr if j["b"] == b][-20:]
        if len(last) == 20 and sum(last) < 0 and b not in paused:
            paused[b] = now + 14 * G.D; msgs.append("सीखा: हालत '%s' 14 दिन रोकी, पिछले 20 ट्रेड में $%.2f" % (BNAME[b], sum(last)))
    for m in msgs: log_change(m)
    G.jsave(F_PAR, dict(P={k: P[k] for k in DEF}, paused=paused, tf_off=tf_off, day=time.strftime("%Y-%m-%d", time.gmtime())))
    S.send("RSI प्रो हफ़्तावार जाँच: वॉल्यूम में ऊपर के %d कॉइन, हाल का डेटा, फ़ीस + फिसलन के बाद, हर ट्रेड $%g तक नुकसान, टारगेट बॉट खुद चुनता है (कम से कम %g गुना)\n%s\n%s" % (
        len(coins), MAX_LOSS, RR_MIN, "\n".join(lines), "\n".join(msgs)))

# ---------- live / paper ----------
def journal(sym, p, net, how):
    with open(F_JOUR, "a") as fh:
        fh.write(json.dumps(dict(t=int(time.time()), sym=sym, tf=p.get("tf"), b=p["b"], side=p["s"], why=p.get("why"), net=round(net, 4), how=how)) + "\n")

def stop_orders(pid):
    r = G.res(T.api("GET", "/v2/orders", {"product_ids": str(pid), "states": "open,pending"})) or []
    return [o for o in r if o.get("stop_order_type") in ("stop_loss_order", "take_profit_order")]

def cancel_all(pid):
    for o in stop_orders(pid):
        try: G.res(T.api("DELETE", "/v2/orders", data={"id": o["id"], "product_id": pid}))
        except Exception as e: print("cancel", pid, e)

def place_sl_tp(pid, ex_side, n, sl, tp, tick, have=()):
    rd = lambda v: S.tick_round(v, tick) if tick else v
    for typ, price in (("stop_loss_order", sl), ("take_profit_order", tp)):
        if typ in have: continue
        try:
            G.res(T.api("POST", "/v2/orders", data={"product_id": pid, "size": int(n), "side": ex_side, "order_type": "market_order",
                         "stop_order_type": typ, "stop_price": str(rd(price)), "stop_trigger_method": "mark_price", "reduce_only": True}))
        except Exception as e: print(typ, e)
    time.sleep(2)
    got = set(o.get("stop_order_type") for o in stop_orders(pid))
    return "stop_loss_order" in got, "take_profit_order" in got

def check_open(st, prods, report):
    msgs = []
    for sym in list(st):
        p = st[sym]
        try:
            if p.get("dry"):
                now = int(time.time()); c = G.candles(sym, "1m", 60, max(p["t"] - 60, now - 2 * G.D), now)
                for x in c:
                    if x["t"] < p["t"] or x["t"] <= p.get("seen", 0): continue
                    p["seen"] = x["t"]; ex, why = exit_hit(p, x)
                    if ex is not None:
                        net = pnl(p, ex)
                        msgs.append("RSI प्रो पेपर निकास (%s, %s): %s %s, एंट्री %s, निकास %s, फ़ीस के बाद $%.2f" % (
                            "टारगेट" if why == "TP" else "स्टॉप लॉस", HN.get(p.get("tf"), ""), sym, "लॉन्ग" if p["s"] == "L" else "शॉर्ट", S.fp(p["px"]), S.fp(ex), net))
                        if not report: journal(sym, p, net, "paper")
                        st.pop(sym); break
            elif sym in prods and T.KEY and T.SECRET:
                pid = prods[sym]["id"]; n = T.pos_size(pid)
                if n == 0:
                    if not report: cancel_all(pid)          # bacha hua SL ya TP hatao, warna agle trade ko band kar dega
                    tk = S.get(S.DELTA + "/v2/tickers/" + urllib.parse.quote(sym)).get("result") or {}
                    mk = float(tk.get("mark_price") or p["px"])
                    net = pnl(p, mk)
                    msgs.append("RSI प्रो: असली ट्रेड बंद %s (शायद %s), अंदाज़न $%.2f। सही नतीजा Delta ऐप में।" % (
                        sym, "टारगेट" if abs(mk - p["tp"]) < abs(mk - p["sl"]) else "स्टॉप लॉस", net))
                    if not report: journal(sym, p, net, "live~")
                    st.pop(sym)
                elif not report:
                    have = set(o.get("stop_order_type") for o in stop_orders(pid))
                    if len(have) < 2:
                        ex = "sell" if n > 0 else "buy"
                        okS, okT = place_sl_tp(pid, ex, abs(n), p["sl"], p["tp"], prods[sym]["tick"], have)
                        if okS: msgs.append("ज़रूरी: RSI प्रो %s पर SL/TP पूरा नहीं था, दोबारा लगाया%s।" % (sym, "" if okT else " (टारगेट अभी नहीं लगा)"))
                        else:
                            try: G.close_now(pid, ex, abs(n)); cancel_all(pid); st.pop(sym); msgs.append("ज़रूरी: RSI प्रो %s पर स्टॉप लॉस नहीं लगा, पोज़िशन बंद की।" % sym)
                            except Exception as e: msgs.append("बहुत ज़रूरी: RSI प्रो %s पर स्टॉप नहीं और बंद भी नहीं हुई, Delta ऐप में खुद बंद करें। %s" % (sym, str(e)[:150]))
        except Exception as e:
            print("open", sym, e)
    return msgs

def enter(x, ek, a, c, f, fr, st, rr=None, rr_note=""):
    s, b, checks, sc, tot = a; L = s == "L"; i = len(c) - 1; px = c[i]["c"]
    rr = rr or rr_guess(a)
    n, sl, tp, loss, why = plan(px, f["atr"][i], x["cv"], s, rr)
    lines = "\n".join(("✓ " if ok else "✗ ") + txt for txt, ok, req in checks)
    head = "%sRSI प्रो: %s %s, %s की एंट्री\nहालत: %s, स्कोर %d/%d (ज़रूरी सब ✓)\n%s\nताज़ा बैकटेस्ट (%s, पिछले %d दिन, इसी कॉइन पर): %d ट्रेड, जीत %.0f%%, फ़ीस के बाद $%.2f" % (
        "" if LIVE else "पेपर (असली ऑर्डर नहीं): ", x["sym"], "लॉन्ग (buy)" if L else "शॉर्ट (sell)", HN[ek], BNAME[b], sc, tot, lines,
        HN[ek], ENTRY[ek]["look"], fr["n"], 100.0 * fr["w"] / fr["n"] if fr["n"] else 0, fr["net"])
    if n < 1: return head + "\nट्रेड छोड़ा: " + why
    sp = G.spread(x["sym"])
    if sp is not None and sp > G.MAX_SPREAD: return head + "\nट्रेड छोड़ा: खरीद-बिक्री भाव का फ़र्क %.2f%%" % (100 * sp)
    pos = n * x["cv"] * px
    body = "\nएंट्री लगभग %s\nस्टॉप लॉस %s (%g × ATR %s), टारगेट %s, R:R 1:%.1f (बॉट ने चुना%s)\nसाइज़ %d कॉन्ट्रैक्ट = $%.2f, %dx पर मार्जिन $%.2f\nस्टॉप पर नुकसान (फ़ीस + फिसलन मिलाकर) करीब $%.2f, टारगेट पर फ़ायदा करीब $%.2f" % (
        S.fp(px), S.fp(sl), SL_ATR, HN[ek], S.fp(tp), rr, rr_note, n, pos, LEV, pos / LEV, loss, n * x["cv"] * (abs(tp - px) - 2 * px * (FEE + SLIP)))
    rec = dict(t=c[i]["t"] + SEC[ek], tf=ek, s=s, b=b, px=px, sl=sl, tp=tp, q=n * x["cv"], why="%d/%d" % (sc, tot))
    if not LIVE:
        st[x["sym"]] = dict(rec, dry=True); return head + body
    side, ex_side = ("buy", "sell") if L else ("sell", "buy")
    try:
        if T.pos_size(x["id"]) != 0: return None
        cancel_all(x["id"])
        G.res(T.api("POST", "/v2/products/%d/orders/leverage" % x["id"], data={"leverage": str(LEV)}))
        G.res(T.api("POST", "/v2/orders", data={"product_id": x["id"], "size": int(n), "side": side, "order_type": "market_order", "client_order_id": "rsip%d" % int(time.time())}))
        time.sleep(2); filled = abs(T.pos_size(x["id"]))
        if filled < 1: return head + body + "\nऑर्डर गया पर पोज़िशन नहीं बनी, Delta ऐप देखें।"
    except Exception as e:
        return head + body + "\nऑर्डर नहीं लगा: " + str(e)[:150]
    okS, okT = place_sl_tp(x["id"], ex_side, filled, sl, tp, x["tick"])
    if not okS:
        have = set(o.get("stop_order_type") for o in stop_orders(x["id"]))
        okS, okT = place_sl_tp(x["id"], ex_side, filled, sl, tp, x["tick"], have)
    if okS:
        st[x["sym"]] = dict(rec, dry=False, q=filled * x["cv"])
        return "असली ट्रेड लगा! " + head + body + "\nDelta पर स्टॉप लॉस लगा और पक्का किया" + (", टारगेट भी।" if okT else "। टारगेट नहीं लगा, अगले मिनट फिर कोशिश होगी।")
    try:
        G.close_now(x["id"], ex_side, filled); cancel_all(x["id"])
        return "ज़रूरी: RSI प्रो %s पर स्टॉप लॉस नहीं लगा, पोज़िशन तुरंत बंद की।" % x["sym"]
    except Exception as e:
        st[x["sym"]] = dict(rec, dry=False, q=filled * x["cv"])
        return "बहुत ज़रूरी: RSI प्रो %s पर स्टॉप नहीं लगा और बंद भी नहीं हुई, Delta ऐप में खुद बंद करें। %s" % (x["sym"], str(e)[:150])

def today_loss():
    """Aaj (IST din) ke band trade ka kul nateeja, journal se."""
    day = (int(time.time()) + 19800) // G.D; tot = 0.0
    try:
        with open(F_JOUR) as fh:
            for l in fh:
                j = json.loads(l)
                if (j.get("t", 0) + 19800) // G.D == day: tot += j.get("net", 0)
    except Exception: pass
    return tot

def main(report=False, force_tf=None):
    from concurrent.futures import ThreadPoolExecutor
    lock = open(os.path.join(HERE, ".rsip.lock"), "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: print("पिछला रन अभी चल रहा है"); return
    P, paused, tf_off = params(); now = int(time.time()); bnd = now // 60 * 60
    closed = [force_tf] if force_tf else [ek for ek in TFS_ON if bnd % SEC[ek] == 0 and ek not in tf_off]
    coins = G.coin_list()
    if UNIVERSE > 0: coins = coins[:UNIVERSE]
    prods = {x["sym"]: x for x in coins}
    st = G.jload(F_STATE, {}); gfs = G.jload(G.STATE, {}); dc = G.jload(F_DAILY, {})
    msgs = check_open(st, prods, report)
    try: btcd = daily("BTCUSD", dc)
    except Exception: btcd = None
    if not report: G.jsave(F_STATE, st)
    dl = today_loss(); free = MAX_OPEN - len(st)
    if dl <= -DAY_LOSS:
        if not report: print("aaj ka ghata $%.2f, naye trade band" % dl)
        closed = []
    jobs = [(x, ek) for ek in ([] if report or free <= 0 else closed) for x in coins
            if x["sym"] not in st and x["sym"] not in gfs and paused.get(x["sym"], 0) <= now]
    def trig(j):
        try: return j if quick_trigger(j[0]["sym"], j[1], P, bnd) else None
        except Exception as e: print(j[0]["sym"], j[1], e); return None
    with ThreadPoolExecutor(THREADS) as ex: hits = [j for j in ex.map(trig, jobs) if j]
    cands = []
    for x, ek in hits:                                   # poori jaanch + taaza backtest, sirf jahan trigger bana
        try:
            c = load(x["sym"], ek)
            if len(c) < 300 or c[-1]["t"] + SEC[ek] != bnd: continue
            f = prepare(c, ek, daily(x["sym"], dc), btcd); i = len(c) - 1
            a = analyze(c, f, i, P)
            if not a or paused.get(a[1], 0) > now: continue
            g = rr_guess(a); tries = sorted(set([RR_MIN, g]))
            frs = {r: run(c, f, P, x["cv"], upto=i, rr=r) for r in tries}   # isi coin + TF, haal ke din, aaj ki candle chhod kar
            ok = {r: v for r, v in frs.items() if v["n"] >= MIN_TR and v["net"] > 0}
            if not ok:
                print("taaza backtest fail", x["sym"], ek, [(r, v["n"], round(v["net"], 2)) for r, v in frs.items()]); continue
            rr = max(ok, key=lambda r: ok[r]["net"]); fr = ok[rr]
            note = ": जाँच से %.1f का अंदाज़ा, ताज़ा बैकटेस्ट में %s आज़माए, %.1f सबसे अच्छा" % (g, "/".join("%.1f" % r for r in tries), rr)
            cands.append(dict(x=x, ek=ek, a=a, c=c, f=f, fr=fr, rr=rr, note=note, sc=opp_score(a, fr)))
        except Exception as e:
            print(x["sym"], ek, e)
    best = {}
    for k in cands:                                      # ek coin par ek hi mauka (sabse acchha TF)
        if k["x"]["sym"] not in best or k["sc"] > best[k["x"]["sym"]]["sc"]: best[k["x"]["sym"]] = k
    rank = sorted(best.values(), key=lambda k: -k["sc"])
    taken = []
    for n, k in enumerate(rank, 1):
        if len(st) >= MAX_OPEN: break
        m = enter(k["x"], k["ek"], k["a"], k["c"], k["f"], k["fr"], st, k["rr"], k["note"])
        if m:
            msgs.append("मौका #%d (स्कोर %.0f/100)\n%s" % (n, k["sc"], m))
            if k["x"]["sym"] in st: taken.append(k["x"]["sym"])
    G.jsave(F_DAILY, dc)
    if not report: G.jsave(F_STATE, st)
    if rank:
        msgs.insert(0, "RSI प्रो स्कैन: %d कॉइन, %s कैंडल बंद, %d जगह ट्रिगर, %d पूरी जाँच + ताज़ा बैकटेस्ट में पास। टॉप मौके:\n%s\nखुले ट्रेड %d/%d" % (
            len(coins), ", ".join(HN[k] for k in closed), len(hits), len(rank),
            "\n".join("%d. %s %s %s, स्कोर %.0f%s" % (n, k["x"]["sym"], HN[k["ek"]], "लॉन्ग" if k["a"][0] == "L" else "शॉर्ट", k["sc"],
                      " ← ट्रेड" if k["x"]["sym"] in taken else "") for n, k in enumerate(rank[:10], 1)), len(st), MAX_OPEN))
    for m in msgs: S.send(m)
    print("run", time.strftime("%H:%M", time.gmtime()), "TF", closed, "jobs", len(jobs), "trig", len(hits), "pass", len(rank), "open", len(st))
    if report:
        S.send("RSI प्रो (%s): खुले ट्रेड %d/%d, आज का नतीजा $%.2f (सीमा -$%g), चालू TF: %s, बंद TF: %s, ट्रिगर ट्रेंड %g / चॉपी %g, टारगेट बॉट चुनता है (कम से कम %g गुना), हर ट्रेड नुकसान $%g तक, रुके: %s" % (
            "LIVE" if LIVE else "पेपर", len(st), MAX_OPEN, dl, DAY_LOSS, ", ".join(HN[k] for k in TFS_ON if k not in tf_off), ", ".join(HN[k] for k in ENTRY if k in tf_off or k not in TFS_ON) or "कोई नहीं",
            P["tL"], P["cL"], RR_MIN, MAX_LOSS, ", ".join(paused) or "कोई नहीं"))

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "bt": bt()
    elif a and a[0] == "report": main(report=True)
    elif a and a[0] == "tf" and len(a) > 1: main(force_tf=a[1])
    else: main()
