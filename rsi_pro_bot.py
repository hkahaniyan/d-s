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
#   ADX14: regime TF par haalat (25+ trend, 20 se kam choppy), trend mein +DI/-DI disha zaroori, ADX badhna aur
#   entry TF ka +DI/-DI score mein. ADX ki trend seema bot khud chunta hai: har signal par 18/19/20/21/25 (RSIP_ADX_LIST)
#   taaza backtest mein aazmata hai aur jo sabse accha ho us se trade; haftawar jaanch bhi yahi list dono hisson mein jaanchti hai.
#   Stop ki doori: 1/2/3 x ATR (RSIP_ATR_LIST), bot taaza backtest se chunta hai; paas ka support/resistance ho to uske peeche.
#   Har chuna hua option tabhi chalega jab taaza backtest ke pehle 60% aur baad ke 40% DONO mein fayda ho (kam se kam 6 trade).
#   Volume: entry candle ka volume pichhle 20 ke ausat ka 1.2/1.5/2 guna (ya koi shart nahi), bot taaza backtest se chunta hai.
#   Bhaav ke support/resistance (entry TF + din ke swing): stop paas ke support ke peeche, target agli rukawat se pehle;
#   rukawat 2.1 guna se pehle ho to trade nahi. Rasta sirf mazboot level rokte hain (2+ baar ya volume profile ka POC/VAH/VAL).
#   Volume profile (andaaze se, candle data se, pichhli 200 candle): POC/VAH/VAL level bhi hain, aur bhaav inhe chhookar
#   mude to score mein bonus.
# Settings (~/d-s/.env, har run naye sire se padhe jaate hain, bot dobara install nahi karna):
#   RSIP_LIVE=1 asli trade | RSIP_MAX_LOSS_USD=0.5 | RSIP_MAX_OPEN=10 | RSIP_DAILY_LOSS_USD=3 | RSIP_LEVERAGE=10
#   RSIP_MIN_SCORE=0.75 | RSIP_TFS=1m,3m,5m,15m,1h,4h | RSIP_LOOK_1M=4 (din) ...
#   RSIP_ADX_LIST=18,19,20,21,25 (bot inmein se chunta hai) | RSIP_VOL_LIST=1,1.2,1.5,2 (volume shart, bot chunta hai) | RSIP_ATR_LIST=1,2,3 | RSIP_ADX (sirf ek tay karni ho) | RSIP_ADX_CHOP=20 | RSIP_MAX_MARGIN_USD=10 | RSIP_FRESH_MIN_TRADES=6 | RSIP_UNIVERSE=0 (sab coin)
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
ADX_LIST = [float(v) for v in (E("RSIP_ADX") or E("RSIP_ADX_LIST", "18,19,20,21,25")).split(",") if v.strip()]
VOL_LIST = [float(v) for v in E("RSIP_VOL_LIST", "1,1.2,1.5,2").split(",") if v.strip()]   # 1 = volume ki shart nahi
ATR_LIST = [float(v) for v in E("RSIP_ATR_LIST", "1,2,3").split(",") if v.strip()]       # stop = ATR ka kitna guna, bot chunta hai
DEF = dict(atrm=2.0, vx=1.0, adx_tr=25, adx_ch=20, pb=45, tL=40, cL=30, nb=3)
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
    if E("RSIP_ADX"): out["adx_tr"] = float(E("RSIP_ADX"))          # sirf agar aap khud ek tay karna chahein
    out["adx_ch"] = min(float(E("RSIP_ADX_CHOP", "20")), out["adx_tr"] - 3)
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
        v = series(gs, "rsi"); f[k] = onto(c, step, gs, v); f["d_" + k] = onto(c, step, gs, div_series(gs, v))
        f["s_" + k] = onto(c, step, gs, [v[j] - v[j - 3] if j >= 3 and fin(v[j]) and fin(v[j - 3]) else NAN for j in range(len(v))])
    for k, s_ in SEC.items():
        if s_ < step or s_ % step: continue
        put(k, [dict(x, end=x["t"] + step) for x in c] if s_ == step else agg(c, s_, step))
    for k, gs in zip(("D", "W", "M"), dwm_groups(cd)): put(k, gs)
    if bd:
        gb = dwm_groups(bd)[0]; f["mD"] = onto(c, step, gb, series(gb, "rsi"))
    f["atr"] = series(c, "atr")
    f["dpiv"] = [(cd[k + 3]["t"] + G.D, cd[k]["h"], cd[k]["l"],
                  all(cd[k]["h"] >= cd[k + d]["h"] for d in (-3, -2, -1, 1, 2, 3)), all(cd[k]["l"] <= cd[k + d]["l"] for d in (-3, -2, -1, 1, 2, 3)))
                 for k in range(3, len(cd) - 3)]
    f["dpiv"] = [x for x in f["dpiv"] if x[3] or x[4]]
    ak = ENTRY[ek]["adx"]
    ga = [dict(x, end=x["t"] + G.D) for x in cd] if ak == "D" else agg(c, SEC[ak], step)
    A, PD, MD = adx_di(ga)
    f["adx"], f["pdi"], f["mdi"] = onto(c, step, ga, A), onto(c, step, ga, PD), onto(c, step, ga, MD)
    f["adx_s"] = onto(c, step, ga, [A[j] - A[j - 3] if j >= 3 and fin(A[j]) and fin(A[j - 3]) else NAN for j in range(len(A))])
    ge = [dict(x, end=x["t"] + step) for x in c]; A2, PD2, MD2 = adx_di(ge)
    f["eadx"], f["epdi"], f["emdi"] = A2, PD2, MD2
    r = f[ek]; sma = []
    for i in range(len(r)):
        w = [x for x in r[max(0, i - 8):i + 1] if fin(x)]
        sma.append(sum(w) / 9 if len(w) == 9 else NAN)
    f["sma"] = sma
    return f

def div_series(gs, v, w=24):
    """Har band candle par RSI divergence (sirf band candles, aakhri pivot kam se kam 1 candle purana):
    +1 regular bullish (bhaav neecha low, RSI ooncha low), +2 hidden bullish (bhaav ooncha low, RSI neecha low),
    -1 regular bearish, -2 hidden bearish, 0 kuch nahi."""
    out, h = [], w // 2
    for j in range(len(gs)):
        if j < w or not fin(v[j]): out.append(0); continue
        A, B = range(j - w + 1, j - h + 1), range(j - h + 1, j)
        a1 = min(A, key=lambda k: gs[k]["c"]); b1 = min(B, key=lambda k: gs[k]["c"])
        a2 = max(A, key=lambda k: gs[k]["c"]); b2 = max(B, key=lambda k: gs[k]["c"])
        bu = be = 0
        if fin(v[a1]) and fin(v[b1]):
            if gs[b1]["c"] < gs[a1]["c"] and v[b1] > v[a1] + 2 and v[b1] < 50: bu = 1
            elif gs[b1]["c"] > gs[a1]["c"] and v[b1] < v[a1] - 2 and v[b1] < 55: bu = 2
        if fin(v[a2]) and fin(v[b2]):
            if gs[b2]["c"] > gs[a2]["c"] and v[b2] < v[a2] - 2 and v[b2] > 50: be = -1
            elif gs[b2]["c"] < gs[a2]["c"] and v[b2] > v[a2] + 2 and v[b2] > 45: be = -2
        out.append(0 if (bu and be) else (bu or be))
    return out

def adx_di(gs, n=14):
    """ADX14 ke saath +DI aur -DI (Wilder). Har group ke liye (adx, pdi, mdi)."""
    A, PD, MD = [], [], []; sTR = sP = sM = 0.0; adx = None; dxs = []; k = 0
    for j, b in enumerate(gs):
        if j == 0: A.append(NAN); PD.append(NAN); MD.append(NAN); continue
        p_ = gs[j - 1]; k += 1
        tr = max(b["h"] - b["l"], abs(b["h"] - p_["c"]), abs(b["l"] - p_["c"]))
        up, dn = b["h"] - p_["h"], p_["l"] - b["l"]
        pdm = up if up > dn and up > 0 else 0.0; mdm = dn if dn > up and dn > 0 else 0.0
        if k <= n: sTR += tr; sP += pdm; sM += mdm
        else: sTR += tr - sTR / n; sP += pdm - sP / n; sM += mdm - sM / n
        if k >= n and sTR > 0:
            pdi, mdi = 100 * sP / sTR, 100 * sM / sTR
            dx = 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0
            if adx is None:
                dxs.append(dx)
                if len(dxs) == n: adx = sum(dxs) / n
            else: adx = (adx * (n - 1) + dx) / n
            A.append(NAN if adx is None else adx); PD.append(pdi); MD.append(mdi)
        else: A.append(NAN); PD.append(NAN); MD.append(NAN)
    return A, PD, MD

DIVN = {1: "रेगुलर बुलिश", 2: "हिडन बुलिश", -1: "रेगुलर बेयरिश", -2: "हिडन बेयरिश"}

def rsi_struct(r, i, up, n=120):
    """RSI ki apni trendline aur support/resistance (sirf pakke pivot: 3 candle dono taraf)."""
    lo = max(3, i - n)
    def piv(hi):
        out = []
        for k in range(lo, i - 2):
            if not fin(r[k]): continue
            nb_ = [r[k + d] for d in (-3, -2, -1, 1, 2, 3)]
            if all(fin(x) for x in nb_) and all((r[k] >= x) if hi else (r[k] <= x) for x in nb_): out.append(k)
        return out
    PH, PL = piv(True), piv(False)
    res = dict(tl=False, tl_t="RSI ट्रेंडलाइन: साफ़ लाइन नहीं", sr=False, sr_t="RSI सपोर्ट/रेज़िस्टेंस: कोई साफ़ लेवल नहीं")
    ps = PH if up else PL                         # long: girti RSI highs ki line toote; short: chadhti lows ki line toote
    for q in range(len(ps) - 1, 0, -1):
        p2 = ps[q]; p1 = next((x for x in reversed(ps[:q]) if (r[x] > r[p2] if up else r[x] < r[p2])), None)
        if p1 is None: continue
        m = (r[p2] - r[p1]) / (p2 - p1); L = lambda k: r[p2] + m * (k - p2)
        brk = any(fin(r[k]) and fin(r[k - 1]) and ((r[k - 1] <= L(k - 1) and r[k] > L(k)) if up else (r[k - 1] >= L(k - 1) and r[k] < L(k))) for k in range(i - 2, i + 1))
        res["tl"] = brk
        res["tl_t"] = "RSI की %s ट्रेंडलाइन (%.0f → %.0f) अभी %s" % ("गिरती" if up else "चढ़ती", r[p1], r[p2], ("टूटी " + ("ऊपर" if up else "नीचे")) if brk else "नहीं टूटी")
        break
    sup = [r[k] for k in (PL if up else PH)]
    zones = []
    for v in sorted(sup):
        if zones and abs(v - zones[-1][-1]) <= 3: zones[-1].append(v)
        else: zones.append([v])
    zones = [sum(z) / len(z) for z in zones if len(z) >= 2]
    rec = [x for x in r[i - 5:i + 1] if fin(x)]
    if rec and zones:
        z = min(zones, key=lambda z: abs((min(rec) if up else max(rec)) - z))
        touch = abs((min(rec) if up else max(rec)) - z) <= 3
        away = (r[i] > z + 3) if up else (r[i] < z - 3)
        res["sr"] = touch and away
        res["sr_t"] = "RSI का %s ज़ोन %.0f (2+ बार टिका): %s" % ("सपोर्ट" if up else "रेज़िस्टेंस", z,
                       ("छूकर " + ("ऊपर उछला" if up else "नीचे लौटा")) if res["sr"] else "अभी उससे उछाल नहीं")
    return res

ORDER = ["1m", "3m", "5m", "10m", "15m", "30m", "1h", "4h", "D", "W", "M"]

def analyze(c, f, i, P, why=None):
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
        pdi, mdi, ads = g("pdi"), g("mdi"), g("adx_s"); epd, emd = g("epdi"), g("emdi")
        ch = [(("हालत ट्रेंड: %s ADX %.0f >= %g" if reg == "T" else "हालत चॉपी: %s ADX %.0f <= %g") % (HN[e["adx"]], adx, P["adx_tr"] if reg == "T" else P["adx_ch"]), True, True),
              ("ऊपर के सब टाइमफ़्रेम %s: %s" % ("ऊपर (50 से ऊपर)" if up else "नीचे (50 से नीचे)", t(lad)), agree, True),
              ("बड़े टाइमफ़्रेम पक्के, 50 से %g दूर: %s" % (nb, t(top)), strong, True),
              trig[:1] + (trig[1], True)]
        vs = [x["v"] for x in c[i - 20:i] if x.get("v")]; va = sum(vs) / len(vs) if len(vs) >= 10 else 0
        vxr = c[i]["v"] / va if va > 0 else NAN
        if P.get("vx", 1) > 1: ch.append(("वॉल्यूम: %s कैंडल का वॉल्यूम पिछले 20 के औसत का %s गुना (चाहिए %.1f+)" % (HN[ek], "%.1f" % vxr if fin(vxr) else "–", P["vx"]), bool(fin(vxr) and vxr >= P["vx"]), True))
        if reg == "T": ch.append(("ADX की दिशा: %s +DI %.0f %s -DI %.0f" % (HN[e["adx"]], pdi, ">" if up else "<", mdi), bool(fin(pdi) and fin(mdi) and sg * (pdi - mdi) > 0), True))
        if fin(mk): ch.append(("बाज़ार (BTC दिन RSI %.0f) उल्टा नहीं" % mk, (mk > 45) if up else (mk < 55), True))
        opp = [k for k in ("1h", "4h", "D") if k in f and k != ek and ORDER.index(k) > ORDER.index(ek) and g("d_" + k) == -sg]
        ch.append(("बड़े TF (1 घंटा/4 घंटे/दिन) पर उल्टा रेगुलर डाइवर्जेंस नहीं%s" % ((": " + ", ".join(HN[k] for k in opp)) if opp else ""), not opp, True))
        if why is not None and not all(x[1] for x in ch if x[2]):
            why.append(next(x[0] for x in ch if x[2] and not x[1])); continue
        sD, sW = g("s_D"), g("s_W")
        ch += [("सेटअप (%s) मुड़ रहा %s" % (t(se), "ऊपर" if up else "नीचे"), all(fin(g("s_" + k)) and sg * g("s_" + k) > 0 for k, _ in se), False),
               ("%s RSI अपने 9-औसत %s %s" % (HN[ek], ("%.0f" % sm) if fin(sm) else "–", "से ऊपर" if up else "से नीचे"), bool(fin(sm) and sg * (er - sm) > 0), False),
               ("%s RSI का झुकाव %+.0f" % (HN[ek], slope), sg * slope > 0, False),
               ("दिन RSI का झुकाव %s" % ("%+.0f" % sD if fin(sD) else "–"), bool(fin(sD) and sg * sD >= 0), False),
               ("हफ़्ते RSI का झुकाव %s" % ("%+.0f" % sW if fin(sW) else "–"), bool(fin(sW) and sg * sW >= 0), False),
               (("ADX बढ़ रहा (%s), ट्रेंड मज़बूत हो रहा" % ("%+.1f" % ads if fin(ads) else "–")) if reg == "T" else ("ADX सपाट या गिर रहा (%s), बाज़ार अभी भी साइडवेज़" % ("%+.1f" % ads if fin(ads) else "–")),
                bool(fin(ads) and (ads > 0 if reg == "T" else ads <= 0.5)), False),
               ("%s पर भी +DI/-DI साथ (%s/%s)" % (HN[ek], "%.0f" % epd if fin(epd) else "–", "%.0f" % emd if fin(emd) else "–"), bool(fin(epd) and fin(emd) and sg * (epd - emd) > 0), False),
               ("बीच के टाइमफ़्रेम मज़बूत (50 से 5+ दूर)", all(sg * (v - 50) >= 5 for k, v in lad if k not in ("D", "W", "M")), False)]
        if not all(x[1] for x in ch if x[2]): continue
        opt = [x for x in ch if not x[2]]; p = sum(1 for x in opt if x[1])
        if p + 1 < MIN_SCORE * len(opt):
            if why is not None: why.append("स्कोर कम (%d/%d)" % (p, len(opt)))
            continue
        bon = []                                              # mehnga hissa: sirf jab baaki sab theek ho
        dv = [k for k in [ek] + list(e["setup"]) if k in f and g("d_" + k) * sg > 0]
        if dv: bon.append("बोनस: डाइवर्जेंस %s" % ", ".join("%s %s" % (HN[k], DIVN[int(g("d_" + k))]) for k in dv))
        vok, vtx, vp_ = vp_read(c, f, i, side)
        if vok: bon.append("बोनस: " + vtx)
        stc = rsi_struct(f[ek], i, up)
        if stc["tl"]: bon.append("बोनस: " + stc["tl_t"])
        if stc["sr"]: bon.append("बोनस: " + stc["sr_t"])
        if p + len(bon) < MIN_SCORE * len(opt):
            if why is not None: why.append("स्कोर कम (%d/%d, बोनस %d)" % (p, len(opt), len(bon)))
            continue
        ch += [(t_, True, False) for t_ in bon]
        info = dict(vptx=vtx, vxr=vxr, vx=P.get("vx", 1), pdi=pdi, mdi=mdi, ads=ads, lad=lad, se=se, top=top, mk=mk, adx=adx, reg=reg, stc=stc, dv=dv, er=er, ep=ep, sm=sm, slope=slope)
        return side, ("TU" if up else "TD") if reg == "T" else ("CL" if up else "CS"), ch, p, len(opt), info
    return None

def rr_guess(a):
    """Target ka andaaza: trend mein 2.5, choppy mein 2.1, poora score/divergence par thoda aur, 3 tak."""
    s, b, ch, p, tot = a[:5]
    base = 2.5 if b in ("TU", "TD") else RR_MIN
    if p == tot: base += 0.3
    if any(t.startswith("बोनस") for t, _, _ in ch): base += 0.2
    return round(max(RR_MIN, min(3.0, base)), 1)

def price_levels(c, f, i, n=150):
    """Bhaav ke support/resistance: entry TF ke pakke swing high/low (3 candle dono taraf) aur din ke swing, jo i tak pakke ho chuke."""
    atr = f["atr"][i]; t_now = c[i]["t"] + f["_step"]; H, Lw = [], []
    for k in range(max(3, i - n), i - 2):
        nb_ = range(k - 3, k + 4)
        if all(c[k]["h"] >= c[j]["h"] for j in nb_): H.append(c[k]["h"])
        if all(c[k]["l"] <= c[j]["l"] for j in nb_): Lw.append(c[k]["l"])
    for tc, h, l, ih, il in f.get("dpiv", [])[-60:]:
        if tc <= t_now:
            if ih: H.append(h)
            if il: Lw.append(l)
    def zones(v):
        out = []
        for x in sorted(v):
            if out and fin(atr) and abs(x - out[-1][-1]) <= 0.5 * atr: out[-1].append(x)
            else: out.append([x])
        return [(sum(z) / len(z), len(z)) for z in out]
    return zones(H), zones(Lw)

def vol_profile(c, i, n=200, bins=40):
    """Volume profile (andaaze se, candle data se): har candle ka volume uske high-low par barabar baanto.
    Lautata hai (POC, VAH, VAL) - sabse zyada volume wala bhaav, aur 70% volume wala daayra."""
    w = [x for x in c[max(0, i - n + 1):i + 1] if x.get("v")]
    if len(w) < 30: return None
    lo, hi = min(x["l"] for x in w), max(x["h"] for x in w)
    if hi <= lo: return None
    bs = (hi - lo) / bins; vol = [0.0] * bins
    for x in w:
        a_ = int((x["l"] - lo) / bs); b_ = min(bins - 1, int((x["h"] - lo) / bs)); a_ = min(a_, b_)
        share = x["v"] / (b_ - a_ + 1)
        for k in range(a_, b_ + 1): vol[k] += share
    tot = sum(vol)
    if tot <= 0: return None
    pk = max(range(bins), key=lambda k: vol[k]); lo_k = hi_k = pk; acc = vol[pk]
    while acc < 0.7 * tot and (lo_k > 0 or hi_k < bins - 1):
        up = vol[hi_k + 1] if hi_k < bins - 1 else -1; dn = vol[lo_k - 1] if lo_k > 0 else -1
        if up >= dn: hi_k += 1; acc += up
        else: lo_k -= 1; acc += dn
    mid = lambda k: lo + (k + 0.5) * bs
    return mid(pk), lo + (hi_k + 1) * bs, lo + lo_k * bs

def sl_tp(c, f, i, px, side, rr, atrm=None):
    """Stop: agar paas mein (0.8-3.5 ATR) support/resistance hai to uske peeche, warna 2 x ATR.
    Target: rr guna; beech mein bhaav ki rukawat ho to usse thoda pehle, par kabhi 2.1 guna se kam nahi (warna trade nahi).
    (stop_doori, target_doori, note, sup, res) ya (0, 0, wajah, ...)"""
    atr = f["atr"][i]; L = side == "L"
    if not (fin(atr) and atr > 0): return 0, 0, "ATR नहीं", None, None
    hz, lz = price_levels(c, f, i)
    vp = vol_profile(c, i)
    if vp:                                                    # POC/VAH/VAL ko mazboot level maano (2 touch ke barabar)
        for lv in vp: hz.append((lv, 2)); lz.append((lv, 2))
    below = [z for z in lz if z[0] < px - 0.3 * atr] if L else [z for z in hz if z[0] > px + 0.3 * atr]
    above = [z for z in hz if z[0] > px + 0.2 * atr] if L else [z for z in lz if z[0] < px - 0.2 * atr]
    sup = max(below, key=lambda z: z[0]) if (below and L) else (min(below, key=lambda z: z[0]) if below else None)
    strong = [z for z in above if z[1] >= 2]                  # rasta sirf mazboot level rokte hain (2+ baar ya volume profile)
    res = min(strong, key=lambda z: z[0]) if (strong and L) else (max(strong, key=lambda z: z[0]) if strong else None)
    am = atrm or SL_ATR; sd, note = am * atr, []
    if sup and 0.8 * atr <= abs(px - sup[0]) <= (am + 1.5) * atr:
        sd = abs(px - sup[0]) + 0.3 * atr; note.append("स्टॉप %s %s के पीछे" % ("सपोर्ट" if L else "रेज़िस्टेंस", S.fp(sup[0])))
    else: note.append("स्टॉप %g × ATR (पास में साफ़ %s नहीं)" % (am, "सपोर्ट" if L else "रेज़िस्टेंस"))
    td = rr * sd
    if res and abs(res[0] - px) < td:
        room = abs(res[0] - px) - 0.1 * atr
        if room < RR_MIN * sd:
            return 0, 0, "रास्ते में %s %s बहुत पास (स्टॉप की दूरी का %.1f गुना पर), टारगेट की जगह नहीं" % (
                "रेज़िस्टेंस" if L else "सपोर्ट", S.fp(res[0]), abs(res[0] - px) / sd), sup, res
        td = room; note.append("टारगेट %s %s से ठीक पहले" % ("रेज़िस्टेंस" if L else "सपोर्ट", S.fp(res[0])))
    elif res: note.append("अगली %s %s, टारगेट उससे पहले" % ("रेज़िस्टेंस" if L else "सपोर्ट", S.fp(res[0])))
    else: note.append("ऊपर पास में कोई बड़ी रुकावट नहीं" if L else "नीचे पास में कोई बड़ा सपोर्ट नहीं")
    return sd, td, "; ".join(note), sup, res

def vp_read(c, f, i, side):
    """Volume profile se padhai: bhaav POC/VAL (long) ya POC/VAH (short) ko chhookar wapas mud raha? (ok, text, vp)"""
    vp = vol_profile(c, i); atr = f["atr"][i]
    if not vp or not fin(atr): return False, "वॉल्यूम प्रोफ़ाइल: डेटा कम", None
    poc, vah, val = vp; L = side == "L"; rec = c[max(0, i - 5):i + 1]; px = c[i]["c"]
    lv = [("POC", poc), ("VAL", val)] if L else [("POC", poc), ("VAH", vah)]
    hit = [(nm, v) for nm, v in lv if (min(x["l"] for x in rec) <= v + 0.5 * atr and px > v) if L] if L else \
          [(nm, v) for nm, v in lv if (max(x["h"] for x in rec) >= v - 0.5 * atr and px < v)]
    pos = "वैल्यू एरिया के ऊपर" if px > vah else "वैल्यू एरिया के नीचे" if px < val else "वैल्यू एरिया के अंदर"
    t = "वॉल्यूम प्रोफ़ाइल (पिछली 200 कैंडल, अंदाज़न): POC %s, VAH %s, VAL %s, भाव %s" % (S.fp(poc), S.fp(vah), S.fp(val), pos)
    if hit: t += "; भाव %s छूकर %s मुड़ा" % (hit[0][0], "ऊपर" if L else "नीचे")
    return bool(hit), t, vp

def plan(px, sd, td, cv, side):
    """Size: stop lagne par nuksaan, dono fees + fislan milakar, MAX_LOSS se zyada nahi. (n, sl, tp, loss, why)"""
    if not (px > 0 and sd > 0 and cv > 0): return 0, 0, 0, 0, "भाव/स्टॉप की जानकारी नहीं"
    if not (px > 0 and sd > 0 and cv > 0): return 0, 0, 0, 0, "भाव/कॉन्ट्रैक्ट की जानकारी नहीं"
    if sd / px >= LIQ_MAX: return 0, 0, 0, 0, "स्टॉप %.1f%% दूर, %dx पर लिक्विडेशन के पास" % (100 * sd / px, LEV)
    if 2 * px * (FEE + SLIP) > COST_MAX * sd: return 0, 0, 0, 0, "स्टॉप बहुत पास: फ़ीस स्टॉप का %.0f%% खा जाती" % (100 * 2 * px * (FEE + SLIP) / sd)
    per = cv * (sd + 2 * px * (FEE + SLIP))
    n = int(math.floor(MAX_LOSS / per + 1e-9))
    if n < 1: return 0, 0, 0, 0, "1 कॉन्ट्रैक्ट पर ही नुकसान $%.2f, सीमा $%.2f" % (per, MAX_LOSS)
    n = min(n, int(math.floor(MAX_MARGIN * LEV / (px * cv) + 1e-9)))
    if n < 1: return 0, 0, 0, 0, "मार्जिन $%.0f से ज़्यादा लगता" % MAX_MARGIN
    L = side == "L"
    return n, (px - sd if L else px + sd), (px + td if L else px - td), n * per, ""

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
        px = c[i + 1]["o"]; sd, td, _, _, _ = sl_tp(c, f, i, px, a[0], rr or rr_guess(a), P.get("atrm"))
        if sd <= 0: continue
        n, sl, tp, _, _ = plan(px, sd, td, cv, a[0])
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
    """Mauke ka score 0-100: jaanch (50), bonus divergence/trendline/support (8 har ek, 24 tak), taaza backtest (26)."""
    s, b, ch, p, tot = a[:5]
    nb_ = sum(1 for t, _, _ in ch if t.startswith("बोनस"))
    exp_r = fr["net"] / fr["n"] / MAX_LOSS if fr["n"] else 0
    return round(50.0 * p / tot + min(24, 8 * nb_) + 26 * max(0.0, min(1.0, exp_r)), 1)

def zone(v):
    return ("बहुत गरम (ओवरबॉट)" if v >= 70 else "मज़बूत तेज़ी" if v >= 60 else "हल्की तेज़ी" if v > 50 else
            "हल्की मंदी" if v > 40 else "मज़बूत मंदी" if v > 30 else "बहुत ठंडा (ओवरसोल्ड)")

def tf_words(f, k, i):
    v = f[k][i]
    if not fin(v): return None
    sl_ = f.get("s_" + k, [NAN] * (i + 1))[i]; d = int(f.get("d_" + k, [0] * (i + 1))[i] or 0)
    mv = "सपाट" if not fin(sl_) or abs(sl_) < 1.5 else ("बढ़ रहा %+.0f" % sl_ if sl_ > 0 else "गिर रहा %+.0f" % sl_)
    return "%s: RSI %.0f, %s, %s%s" % (HN[k], v, zone(v), mv, (", " + DIVN[d] + " डाइवर्जेंस") if d else "")

def make_report(x, ek, a, c, f, i, fr, rr, rr_note, pl, px):
    """Har trade se pehle poori soch-samajh wali report (sab RSI se, bina kisi paid AI ke)."""
    s, b, ch, p, tot, info = a; L = s == "L"; n, sl, tp, loss, why = pl; e = ENTRY[ek]
    dirw = "ऊपर (लॉन्ग)" if L else "नीचे (शॉर्ट)"
    out = ["%sRSI प्रो रिपोर्ट: %s, %s की एंट्री, दिशा %s" % ("" if LIVE else "पेपर (असली ऑर्डर नहीं) · ", x["sym"], HN[ek], dirw)]
    mk = info["mk"]
    ads = info.get("ads", NAN)
    ap = info.get("adx_pick")
    out.append("\n1) बाज़ार की हालत\n- %s (%s ADX %.0f: %s)%s\n- ADX %s, +DI %s / -DI %s: %s\n- BTC दिन RSI %s" % (
        BNAME[b], HN[e["adx"]], info["adx"], "साफ़ ट्रेंड है" if info["reg"] == "T" else "बाज़ार ऊपर-नीचे घूम रहा है, ट्रेंड नहीं",
        ("\n- ADX की सीमा बॉट ने चुनी: %g (आज़माईं %s, इस कॉइन के ताज़ा बैकटेस्ट में यही सबसे अच्छी)" % (ap, "/".join("%g" % v for v in info.get("adx_tried", [])))) if ap else "",
        ("बढ़ रहा %+.1f" % ads if ads > 0 else "गिर रहा %+.1f" % ads) if fin(ads) else "–",
        "%.0f" % info.get("pdi", NAN) if fin(info.get("pdi", NAN)) else "–", "%.0f" % info.get("mdi", NAN) if fin(info.get("mdi", NAN)) else "–",
        ("ख़रीदार भारी" if info["pdi"] > info["mdi"] else "बेचने वाले भारी") if fin(info.get("pdi", NAN)) and fin(info.get("mdi", NAN)) else "–",
        ("%.0f, %s, यानी पूरा बाज़ार %s" % (mk, zone(mk), "साथ दे रहा" if (mk > 50) == L else "थोड़ा ढीला है, पर उल्टा नहीं")) if fin(mk) else "नहीं मिला"))
    lines = [tf_words(f, k, i) for k in reversed(ORDER[ORDER.index(ek):]) if k in f]
    out.append("\n2) हर टाइमफ़्रेम, ऊपर से नीचे\n- " + "\n- ".join(l_ for l_ in lines if l_))
    agree = ["%s %.0f" % (HN[k], v) for k, v in info["lad"]]; se = ", ".join("%s %.0f" % (HN[k], v) for k, v in info["se"])
    out.append("\n3) दिशा %s क्यों\n- बड़े टाइमफ़्रेम सब एक तरफ़: %s\n- सेटअप (%s) में %s, यही वह पुलबैक है जिसके बाद एंट्री ली जाती है\n- बड़े टाइमफ़्रेम पर कोई उल्टा रेगुलर डाइवर्जेंस नहीं" % (
        dirw, ", ".join(agree), se, "हल्की गिरावट या रुकावट" if L else "हल्की उछाल या रुकावट"))
    stc = info["stc"]
    vxr, vx = info.get("vxr", NAN), info.get("vx", 1)
    out.append("\n4) एंट्री क्यों अभी\n- %s\n- वॉल्यूम %s%s\n- RSI का 9-औसत %s, RSI %s\n- %s\n- %s\n- डाइवर्जेंस: %s" % (
        next((t for t, ok, rq in ch if rq and "पार किया" in t), "%s RSI %.0f → %.0f" % (HN[ek], info["ep"], info["er"])),
        ("पिछले 20 कैंडल के औसत का %.1f गुना" % vxr) if fin(vxr) else "–",
        (", बॉट ने शर्त चुनी: %.1f गुना या ज़्यादा" % vx) if vx > 1 else ", इस कॉइन पर ताज़ा बैकटेस्ट में वॉल्यूम की शर्त से फ़ायदा नहीं दिखा, इसलिए शर्त नहीं",
        ("%.0f" % info["sm"]) if fin(info["sm"]) else "–", "उसके ऊपर" if fin(info["sm"]) and info["er"] > info["sm"] else "उसके नीचे",
        stc["tl_t"], stc["sr_t"], ", ".join("%s %s" % (HN[k], DIVN[int(f["d_" + k][i])]) for k in info["dv"]) or "एंट्री/सेटअप TF पर इस दिशा का कोई नहीं"))
    if n >= 1:
        sup, res = info.get("sup"), info.get("res")
        out.append("\n5) स्टॉप लॉस और टारगेट\n- एंट्री लगभग %s\n- भाव के लेवल (%s के स्विंग + दिन के स्विंग): %s %s, %s %s\n- %s\n- स्टॉप लॉस %s: %s। यहाँ तक आया तो यह पुलबैक नहीं, दिशा बदल गई\n- टारगेट %s: स्टॉप की दूरी का %.1f गुना (बॉट ने चुना%s)\n- स्टॉप पर नुकसान फ़ीस + फिसलन मिलाकर करीब $%.2f, टारगेट पर फ़ायदा करीब $%.2f" % (
            S.fp(px), HN[ek], "नीचे सपोर्ट" if L else "ऊपर रेज़िस्टेंस", ("%s (%d बार)" % (S.fp(sup[0]), sup[1])) if sup else "पास में नहीं",
            "ऊपर रेज़िस्टेंस" if L else "नीचे सपोर्ट", ("%s (%d बार)" % (S.fp(res[0]), res[1])) if res else "पास में नहीं",
            info.get("vptx", "वॉल्यूम प्रोफ़ाइल: –"), S.fp(sl), info.get("lvl", ""), S.fp(tp), abs(tp - px) / abs(px - sl) if px != sl else 0, rr_note, loss, n * x["cv"] * (abs(tp - px) - 2 * px * (FEE + SLIP))))
    risk = ["स्टॉप लॉस लगना (ऊपर लिखा)"]
    nxt = next((k for k, v in info["lad"]), None)
    if nxt: risk.append("%s का RSI 50 के %s चला जाए तो दिशा कमज़ोर" % (HN[nxt], "नीचे" if L else "ऊपर"))
    if fin(mk) and abs(mk - 50) < 8: risk.append("BTC का RSI 50 के पास है, बाज़ार कभी भी मुड़ सकता है")
    hot = [HN[k] for k, v in info["lad"] if (v >= 70 if L else v <= 30)]
    if hot: risk.append("%s पहले से %s, बहुत ऊपर तक जगह कम हो सकती है" % (", ".join(hot), "ओवरबॉट" if L else "ओवरसोल्ड"))
    out.append("\n6) जोखिम, ट्रेड कब गलत\n- " + "\n- ".join(risk))
    out.append("\n7) ताज़ा बैकटेस्ट (%s, पिछले %d दिन, इसी कॉइन पर, इसी नियम से)\n- %d ट्रेड, जीत %.0f%%, टारगेट तक %d, फ़ीस के बाद $%.2f\n- पहले 60%% में $%.2f, बाद के 40%% में $%.2f (दोनों में फ़ायदा, तभी ट्रेड)" % (
        HN[ek], e["look"], fr["n"], 100.0 * fr["w"] / fr["n"] if fr["n"] else 0, fr.get("tp", 0), fr["net"], fr.get("netI", 0), fr.get("netO", 0)))
    nb_ = [t[len("बोनस: "):] for t, _, _ in ch if t.startswith("बोनस")]
    out.append("\n8) भरोसा और फ़ैसला\n- जाँच: ज़रूरी सब ✓, स्कोर %d/%d, बोनस %d%s\n- कमज़ोर बातें: %s\n- फ़ैसला: %s" % (
        p, tot, len(nb_), (" (" + "; ".join(nb_) + ")") if nb_ else "",
        "; ".join(t for t, ok, rq in ch if not ok) or "कोई नहीं",
        ("ट्रेड लो, %s" % dirw) if n >= 1 else ("ट्रेड छोड़ा: " + why)))
    return "\n".join(out)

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
    R_adx = sorted(set(ADX_LIST + [P["adx_tr"]]))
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
                for v in R_adx: R[ek][x["sym"]]["adx%g" % v] = run(c, f, dict(P, adx_tr=v, adx_ch=min(P["adx_ch"], v - 3)), x["cv"], split)
                for v in VOL_LIST: R[ek][x["sym"]]["vol%g" % v] = run(c, f, dict(P, vx=v), x["cv"], split)
                for v in ATR_LIST: R[ek][x["sym"]]["atr%g" % v] = run(c, f, dict(P, atrm=v), x["cv"], split)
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
    if R_adx:
        ka = lambda v: "adx%g" % v
        res_ = {v: (allp(ka(v), "nI", tfs), allp(ka(v), "netI", tfs), allp(ka(v), "netO", tfs)) for v in R_adx}
        lines.append("ADX जाँच (ट्रेंड की सीमा → पहले 60%% / बाद के 40%%): " + ", ".join("%g → $%.1f / $%.1f" % (v, r_[1], r_[2]) for v, r_ in sorted(res_.items())))
        cand = [v for v, r_ in res_.items() if v != P["adx_tr"] and r_[0] >= 100 and r_[1] > res_.get(P["adx_tr"], (0, -1e9, -1e9))[1] and r_[2] > res_.get(P["adx_tr"], (0, -1e9, -1e9))[2]]
        if cand:
            v = max(cand, key=lambda v: res_[v][1])
            msgs.append("सीखा: ADX ट्रेंड सीमा %g→%g (दोनों हिस्सों में बेहतर)" % (P["adx_tr"], v)); P = dict(P, adx_tr=v)
        else: msgs.append("ADX सीमा %g ही रखी (बाकी दोनों हिस्सों में बेहतर नहीं निकलीं)" % P["adx_tr"])
    kv = lambda v: "vol%g" % v
    rv = {v: (allp(kv(v), "nI", tfs), allp(kv(v), "netI", tfs), allp(kv(v), "netO", tfs)) for v in VOL_LIST}
    lines.append("वॉल्यूम जाँच (औसत का कितना गुना → पहले 60%% / बाद के 40%%): " + ", ".join("%g → $%.1f / $%.1f" % (v, r_[1], r_[2]) for v, r_ in sorted(rv.items())))
    base_v = rv.get(P["vx"], (0, -1e9, -1e9))
    cv_ = [v for v, r_ in rv.items() if v != P["vx"] and r_[0] >= 100 and r_[1] > base_v[1] and r_[2] > base_v[2]]
    if cv_:
        v = max(cv_, key=lambda v: rv[v][1]); msgs.append("सीखा: वॉल्यूम शर्त %g→%g गुना (दोनों हिस्सों में बेहतर)" % (P["vx"], v)); P = dict(P, vx=v)
    else: msgs.append("वॉल्यूम शर्त %g गुना ही रखी" % P["vx"])
    ka2 = lambda v: "atr%g" % v
    ra = {v: (allp(ka2(v), "nI", tfs), allp(ka2(v), "netI", tfs), allp(ka2(v), "netO", tfs)) for v in ATR_LIST}
    lines.append("स्टॉप ATR जाँच (कितना गुना → पहले 60%% / बाद के 40%%): " + ", ".join("%g → $%.1f / $%.1f" % (v, r_[1], r_[2]) for v, r_ in sorted(ra.items())))
    base_a = ra.get(P["atrm"], (0, -1e9, -1e9))
    ca_ = [v for v, r_ in ra.items() if v != P["atrm"] and r_[0] >= 100 and r_[1] > base_a[1] and r_[2] > base_a[2]]
    if ca_:
        v = max(ca_, key=lambda v: ra[v][1]); msgs.append("सीखा: स्टॉप %g→%g × ATR (दोनों हिस्सों में बेहतर)" % (P["atrm"], v)); P = dict(P, atrm=v)
    else: msgs.append("स्टॉप %g × ATR ही रखा" % P["atrm"])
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

def enter(x, ek, a, c, f, fr, st, rr=None, rr_note="", atrm=None):
    s, b, checks, sc, tot = a[:5]; L = s == "L"; i = len(c) - 1; px = c[i]["c"]
    rr = rr or rr_guess(a)
    sd, td, lvl, sup, res = sl_tp(c, f, i, px, s, rr, atrm)
    pl = plan(px, sd, td, x["cv"], s) if sd > 0 else (0, 0, 0, 0, lvl); n, sl, tp, loss, why = pl
    a[5]["lvl"], a[5]["sup"], a[5]["res"] = lvl, sup, res
    rep = make_report(x, ek, a, c, f, i, fr, rr, rr_note, pl, px)
    if n < 1: return rep
    sp = G.spread(x["sym"])
    if sp is not None and sp > G.MAX_SPREAD: return rep + "\nपर छोड़ा: खरीद-बिक्री भाव का फ़र्क %.2f%%" % (100 * sp)
    head, body = rep, ""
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

def tg(m):
    """Telegram 4096 akshar tak leta hai; lambi report line par todkar kai hisson mein."""
    part = ""
    for line in m.split("\n"):
        if len(part) + len(line) + 1 > 3800: S.send(part); part = ""
        part += ("\n" if part else "") + line
    if part: S.send(part)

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
    cands, miss = [], []
    for x, ek in hits:                                   # poori jaanch + taaza backtest, sirf jahan trigger bana
        try:
            c = load(x["sym"], ek)
            if len(c) < 300 or c[-1]["t"] + SEC[ek] != bnd: continue
            f = prepare(c, ek, daily(x["sym"], dc), btcd); i = len(c) - 1
            # Bot khud chunta hai, taaza backtest se: pehle ADX ki seema (18/19/20/21/25...), phir volume ki shart (1/1.2/1.5/2 guna),
            # phir target (2.1 ya andaaza). Har kadam par wahi jo isi coin ke haal ke din mein sabse accha.
            wy = []; opts = []
            def trial(Pa, r=None):
                a_ = analyze(c, f, i, Pa, why=wy)
                if not a_ or paused.get(a_[1], 0) > now: return None
                g_ = rr_guess(a_); return (a_, g_, run(c, f, Pa, x["cv"], split=spl, upto=i, rr=r or g_))
            spl = c[0]["t"] + 0.6 * (c[i]["t"] - c[0]["t"])
            good = lambda v: v["n"] >= MIN_TR and v["net"] > 0 and v["netI"] > 0 and v["netO"] > 0   # dono hisson mein fayda
            best_a = None
            for av in sorted(set(ADX_LIST + [P["adx_tr"]])):
                Pa = dict(P, vx=1.0, adx_tr=av, adx_ch=min(P["adx_ch"], av - 3)); t_ = trial(Pa)
                if t_: opts.append((av, 1.0, t_[1], t_[0], t_[2], Pa.get("atrm")))
                if t_ and (best_a is None or t_[2]["net"] > best_a[1]["net"]): best_a = (Pa, t_[2])
            if best_a:
                Pv, bv = best_a
                for vx in VOL_LIST:
                    if vx <= 1: continue
                    Pb = dict(Pv, vx=vx); t_ = trial(Pb)
                    if t_: opts.append((Pb["adx_tr"], vx, t_[1], t_[0], t_[2], Pb.get("atrm")))
                    if t_ and good(t_[2]) and t_[2]["net"] > bv["net"]: Pv, bv = Pb, t_[2]
                for am in ATR_LIST:
                    if am == Pv.get("atrm"): continue
                    Pb = dict(Pv, atrm=am); t_ = trial(Pb)
                    if t_: opts.append((Pb["adx_tr"], Pb["vx"], t_[1], t_[0], t_[2], am))
                    if t_ and good(t_[2]) and t_[2]["net"] > bv["net"]: Pv, bv = Pb, t_[2]
                t_ = trial(Pv, RR_MIN)
                if t_: opts.append((Pv["adx_tr"], Pv["vx"], RR_MIN, t_[0], t_[2], Pv.get("atrm")))
            if not opts:
                if wy: miss.append("%s %s: %s" % (x["sym"], HN[ek], wy[0]))
                continue
            ok = [o for o in opts if good(o[4])]
            if not ok:
                bo = max(opts, key=lambda o: o[4]["net"])
                miss.append("%s %s: जाँच पास, पर ताज़ा बैकटेस्ट के दोनों हिस्सों में फ़ायदा नहीं (सबसे अच्छा ADX %g, वॉल्यूम %.1f, ATR %g: %d ट्रेड, $%.2f)" % (x["sym"], HN[ek], bo[0], bo[1], bo[5], bo[4]["n"], bo[4]["net"]))
                print("taaza backtest fail", x["sym"], ek, [(o[0], o[1], o[2], o[4]["n"], round(o[4]["net"], 2)) for o in opts]); continue
            av, vx, rr, a, fr, am = max(ok, key=lambda o: o[4]["net"])
            tried = sorted(set(o[0] for o in opts))
            note = ": ताज़ा बैकटेस्ट में ADX सीमा %s, वॉल्यूम %s, टारगेट %s आज़माए; सबसे अच्छा ADX %g, वॉल्यूम %.1f गुना, टारगेट %.1f गुना" % (
                "/".join("%g" % v for v in tried), "/".join(sorted(set("%.1f" % o[1] for o in opts))), "/".join(sorted(set("%.1f" % o[2] for o in opts))), av, vx, rr) + "; स्टॉप ATR %s आज़माए, चुना %g गुना" % ("/".join("%g" % v for v in sorted(set(o[5] for o in opts))), am)
            a[5]["adx_pick"] = av; a[5]["adx_tried"] = tried
            cands.append(dict(x=x, ek=ek, a=a, c=c, f=f, fr=fr, rr=rr, note=note, am=am, sc=opp_score(a, fr)))
        except Exception as e:
            print(x["sym"], ek, e)
    best = {}
    for k in cands:                                      # ek coin par ek hi mauka (sabse acchha TF)
        if k["x"]["sym"] not in best or k["sc"] > best[k["x"]["sym"]]["sc"]: best[k["x"]["sym"]] = k
    rank = sorted(best.values(), key=lambda k: -k["sc"])
    taken = []
    for n, k in enumerate(rank, 1):
        if len(st) >= MAX_OPEN: break
        m = enter(k["x"], k["ek"], k["a"], k["c"], k["f"], k["fr"], st, k["rr"], k["note"], k["am"])
        if m:
            msgs.append("मौका #%d, स्कोर %.0f/100\n%s" % (n, k["sc"], m))
            if k["x"]["sym"] in st: taken.append(k["x"]["sym"])
    G.jsave(F_DAILY, dc)
    if not report: G.jsave(F_STATE, st)
    if rank:
        msgs.insert(0, "RSI प्रो स्कैन: %d कॉइन, %s कैंडल बंद, %d जगह ट्रिगर, %d पूरी जाँच + ताज़ा बैकटेस्ट में पास। टॉप मौके:\n%s\nखुले ट्रेड %d/%d" % (
            len(coins), ", ".join(HN[k] for k in closed), len(hits), len(rank),
            "\n".join("%d. %s %s %s, स्कोर %.0f%s" % (n, k["x"]["sym"], HN[k["ek"]], "लॉन्ग" if k["a"][0] == "L" else "शॉर्ट", k["sc"],
                      " ← ट्रेड" if k["x"]["sym"] in taken else "") for n, k in enumerate(rank[:10], 1)), len(st), MAX_OPEN))
    if miss and (rank or bnd % 3600 == 0):
        msgs.append("RSI प्रो: जो मौके करीब थे पर पास नहीं हुए (वजह के साथ):\n" + "\n".join("- " + m for m in miss[:8]))
    for m in msgs: tg(m)
    print("run", time.strftime("%H:%M", time.gmtime()), "TF", closed, "jobs", len(jobs), "trig", len(hits), "pass", len(rank), "open", len(st))
    if report:
        S.send("RSI प्रो (%s): खुले ट्रेड %d/%d, आज का नतीजा $%.2f (सीमा -$%g), चालू TF: %s, बंद TF: %s, ADX सीमा बॉट चुनता है (%s, अभी %g), ट्रिगर ट्रेंड %g / चॉपी %g, टारगेट बॉट चुनता है (कम से कम %g गुना), हर ट्रेड नुकसान $%g तक, रुके: %s" % (
            "LIVE" if LIVE else "पेपर", len(st), MAX_OPEN, dl, DAY_LOSS, ", ".join(HN[k] for k in TFS_ON if k not in tf_off), ", ".join(HN[k] for k in ENTRY if k in tf_off or k not in TFS_ON) or "कोई नहीं",
            "/".join("%g" % v for v in ADX_LIST), P["adx_tr"], P["tL"], P["cL"], RR_MIN, MAX_LOSS, ", ".join(paused) or "कोई नहीं"))

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "bt": bt()
    elif a and a[0] == "report": main(report=True)
    elif a and a[0] == "tf" and len(a) > 1: main(force_tf=a[1])
    else: main()
