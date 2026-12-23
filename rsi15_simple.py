# RSI 15 minute simple: RSI प्रो का आख़िरी सीधा-सादा रूप। rsi_pro_bot.py को नहीं छूता।
#
# Niyam (sirf ye, aur kuch nahi):
#   Disha: din ka RSI aur 4 ghante ka RSI dono 50 se upar = sirf long; dono 50 se neeche = sirf short; warna kuch nahi.
#   Entry (15 minute, band candle par): long = 15m RSI ne 40 ko neeche se upar kaata; short = 60 ko upar se neeche kaata.
#   Entry agli 15m candle ke open par.
#   Stop: 2 x ATR14 (15m). Target: stop ki doori ka 2.5 guna (2.1 se zyada, aapka niyam).
#   Trailing stop: bhaav 1 guna (1R) fayde mein aaye to stop entry par (nuksaan khatam); 1.5R ke baad stop
#   sabse acche bhaav se 1R peeche chalta rahe.
#   Size: stop lagne par nuksaan, fees + fislan milakar, $0.50 tak. Fees stop ka 25% se zyada khaayein to trade nahi.
#   Ek coin par ek waqt mein ek trade.
# Jaanch: sab coin, pichhle 60 din, pehle 60% aur baad ke 40% alag-alag. Koi live/paper order nahi lagta.
#
#   python3 rsi15_simple.py        -> backtest, nateeja Telegram par (sab coin: karib 10-20 minute)
import json, os, time
import scan as S
import gfs_bot as G
import rsi_pro_bot as R

E = os.environ.get
DAYS = int(E("S15_DAYS", "60"))
LV = float(E("S15_LEVEL", "40"))
RR = float(E("S15_RR", "2.5"))
SLX = float(E("S15_SL_ATR", "2"))
COINS = int(E("S15_COINS", "0"))          # 0 = sab coin
STEP = 900
fin = G.fin
OUT = os.path.join(R.HERE, "rsi15_bt.json")

def prepare(c, cd):
    f = {"r": R.series(c, "rsi"), "atr": R.series(c, "atr")}
    g4 = R.agg(c, 14400, STEP); f["r4"] = R.onto(c, STEP, g4, R.series(g4, "rsi"))
    gd = R.dwm_groups(cd)[0]; f["rD"] = R.onto(c, STEP, gd, R.series(gd, "rsi"))
    return f

def signal(f, i):
    r, p, r4, rD = f["r"][i], f["r"][i - 1], f["r4"][i], f["rD"][i]
    if not all(fin(v) for v in (r, p, r4, rD)): return None
    if r4 > 50 and rD > 50 and p < LV <= r: return "L"
    if r4 < 50 and rD < 50 and p > 100 - LV >= r: return "S"
    return None

def run(c, f, cv, split):
    tr, pos = [], None
    for i in range(30, len(c) - 1):
        x = c[i]
        if pos:
            if x["t"] >= pos["t"]:
                L = pos["s"] == "L"
                ex, why = R.exit_hit(pos, x)                     # pehle stop (worst case), phir target
                if ex is not None:
                    tr.append((pos["t"] >= split, pos["s"], R.pnl(pos, ex), why if why == "TP" else ("BE/TRAIL" if pos["moved"] else "SL")))
                    pos = None; continue
                best = x["h"] if L else x["l"]                  # trailing candle band hone ke baad hi badle
                pos["best"] = max(pos["best"], best) if L else min(pos["best"], best)
                gain = (pos["best"] - pos["px"]) if L else (pos["px"] - pos["best"])
                if gain >= 1.5 * pos["sd"]:
                    ns = pos["best"] - pos["sd"] if L else pos["best"] + pos["sd"]
                elif gain >= pos["sd"]:
                    ns = pos["px"]
                else: ns = None
                if ns is not None and ((ns > pos["sl"]) if L else (ns < pos["sl"])): pos["sl"] = ns; pos["moved"] = True
            continue
        s = signal(f, i)
        if not s or not fin(f["atr"][i]): continue
        px = c[i + 1]["o"]; sd = SLX * f["atr"][i]
        n, sl, tp, loss, why = R.plan(px, sd, RR * sd, cv, s)
        if n < 1: continue
        pos = dict(s=s, px=px, sl=sl, tp=tp, q=n * cv, t=c[i + 1]["t"], sd=sd, best=px, moved=False)
    return tr

def bt():
    coins = G.coin_list()
    if COINS > 0: coins = coins[:COINS]
    now = int(time.time()); allt, per, t0 = [], {}, time.time()
    for k, x in enumerate(coins):
        try:
            c = G.candles(x["sym"], "15m", STEP, now - DAYS * G.D, now)
            if len(c) < 500: continue
            cd = R.daily(x["sym"])
            split = c[0]["t"] + 0.6 * (c[-1]["t"] - c[0]["t"])
            t = run(c, prepare(c, cd), x["cv"], split)
            if t: per[x["sym"]] = t; allt += t
        except Exception as e:
            print(x["sym"], e)
        if k % 20 == 0: print("%d/%d, %.0f min" % (k + 1, len(coins), (time.time() - t0) / 60), flush=True)
    sm = lambda ts: sum(t[2] for t in ts)
    I, O = [t for t in allt if not t[0]], [t for t in allt if t[0]]
    Lt, St = [t for t in allt if t[1] == "L"], [t for t in allt if t[1] == "S"]
    hows = {h: sum(1 for t in allt if t[3] == h) for h in ("TP", "SL", "BE/TRAIL")}
    both = [s for s, ts in per.items() if sm([t for t in ts if not t[0]]) > 0 and sm([t for t in ts if t[0]]) > 0]
    n = len(allt); w = sum(1 for t in allt if t[2] > 0)
    ok = sm(I) > 0 and sm(O) > 0 and n >= 100
    G.jsave(OUT, dict(day=time.strftime("%Y-%m-%d", time.gmtime()), n=n, net=sm(allt), netI=sm(I), netO=sm(O), coins_both=both))
    R.tg(("RSI 15 मिनट सिंपल बैकटेस्ट: %d कॉइन, पिछले %d दिन, फ़ीस + फिसलन के बाद, हर ट्रेड $0.50 तक नुकसान, टारगेट %.1f गुना, ट्रेलिंग स्टॉप\n"
          "नतीजा: %s\n"
          "कुल %d ट्रेड, जीत %.0f%%, $%.2f\n"
          "पहले 60%%: %d ट्रेड, $%.2f | बाद के 40%%: %d ट्रेड, $%.2f\n"
          "लॉन्ग: %d ट्रेड, $%.2f | शॉर्ट: %d ट्रेड, $%.2f\n"
          "कैसे बंद हुए: टारगेट %d, स्टॉप लॉस %d, ट्रेलिंग/बराबरी पर %d\n"
          "दोनों हिस्सों में फ़ायदे वाले कॉइन: %d (%s)") % (
        len(per), DAYS, RR, "दोनों हिस्सों में फ़ायदा, टिकता दिखा" if ok else "नहीं टिका (दोनों हिस्सों में फ़ायदा नहीं या 100 से कम ट्रेड)",
        n, 100.0 * w / n if n else 0, sm(allt), len(I), sm(I), len(O), sm(O), len(Lt), sm(Lt), len(St), sm(St),
        hows["TP"], hows["SL"], hows["BE/TRAIL"], len(both), ", ".join(both[:12]) + (" ..." if len(both) > 12 else "")))

if __name__ == "__main__":
    bt()
