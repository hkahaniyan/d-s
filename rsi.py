# RSI zone scanner (same rule as the "RSI ज़ोन" tab) on Delta India perpetuals -> Telegram.
# BUY : 1D and 1W RSI14 > 50, and 4h RSI14 crosses UP through 40 on the latest closed 4h candle.
# SELL: 1D and 1W RSI14 < 50, and 4h RSI14 crosses DOWN through 60 on the latest closed 4h candle.
# Filter: daily ADX14 > RSI_ADX_MIN (default 25, 0 = off).
# Stop: 3x ATR14 (4h) trailing. On the VM with AUTO_TRADE=1 it also calls trader.py (dry run unless DRY_RUN=0).
import datetime, os, time
import scan as S
import trader as T
import bt as BT

S.STEP["4h"] = 14400
TREND = float(os.environ.get("TREND_LEVEL", "50"))
BUY_X = float(os.environ.get("BUY_CROSS", "40"))
SELL_X = float(os.environ.get("SELL_CROSS", "60"))
OB, OS = 70.0, 30.0
CAP_INR = float(os.environ.get("MAX_POS_INR", "8000"))  # ₹4,000 x 2 leverage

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

def last_rsi(c):
    s = rsi_series(c)
    return s[-1] if s else None

def weekly(daily):
    out, cur = [], None
    for x in daily:
        k = datetime.datetime.utcfromtimestamp(x["t"]).isocalendar()[:2]
        if k != cur: out.append(x["c"]); cur = k
        else: out[-1] = x["c"]
    return out

def main():
    prods = {}
    try:
        for p in S.get(S.DELTA + "/v2/products?contract_types=perpetual_futures&page_size=1000").get("result") or []:
            prods[p["symbol"]] = (float(p.get("tick_size") or 0), float(p.get("contract_value") or 0))
    except Exception as e:
        print("products failed", e)
    tick = S.get(S.DELTA + "/v2/tickers?contract_types=perpetual_futures").get("result") or []
    coins = [x for x in tick if float(x.get("turnover_usd") or 0) >= S.MIN_VOL]
    alerts, ob, osd, errs, trades, bt_fail = [], [], [], 0, [], []
    for x in coins:
        sym = x["symbol"]
        try:
            b = S.candles(sym, "4h", 200)
            s4 = rsi_series([c["c"] for c in b])
            if len(s4) < 2 or s4[-1] is None or s4[-2] is None: continue
            r_now, r_prev = s4[-1], s4[-2]
            if r_now >= OB: ob.append("%s %.0f" % (sym, r_now))
            elif r_now <= OS: osd.append("%s %.0f" % (sym, r_now))
            up_x = r_prev < BUY_X <= r_now
            dn_x = r_prev > SELL_X >= r_now
            if not (up_x or dn_x): continue
            d = S.candles(sym, "1d", 400)
            r1d, r1w = last_rsi([c["c"] for c in d]), last_rsi(weekly(d))
            if r1d is None or r1w is None: continue
            if up_x and r1d > TREND and r1w > TREND: side = "BUY"
            elif dn_x and r1d < TREND and r1w < TREND: side = "SELL"
            else: continue
            if not BT.adx_ok(d):
                print("ADX filter skip", sym); continue   # daily ADX14 must be above RSI_ADX_MIN (default 25)
            A = S.atr(b)
            if not A: continue
            px = float(x.get("mark_price") or x.get("close") or b[-1]["c"])
            tk, cv = prods.get(sym, (0, 0))
            amt = S.tick_round(S.ATR_MULT * A, tk)
            stop = px - amt if side == "BUY" else px + amt
            risk = amt / px
            pos_inr = S.RISK_INR / risk
            capped = pos_inr > CAP_INR
            if capped: pos_inr = CAP_INR
            pos_usd = pos_inr / S.USD_INR
            when = datetime.datetime.utcfromtimestamp(b[-1]["t"] + 14400) + datetime.timedelta(hours=5, minutes=30)
            msg = ("RSI सिग्नल: %s %s\nभाव लगभग %s\n4 घंटे RSI %.1f → %.1f (%s पार, कैंडल बंद %s IST)\nट्रेंड: 1D RSI %.1f, 1W RSI %.1f\n"
                   "ट्रेलिंग स्टॉप %gxATR (4 घंटे): डेल्टा ट्रेल अमाउंट %s\nशुरुआती स्टॉप %s (जोखिम %.1f%%)\n₹%d जोखिम पर पोज़िशन ₹%d ($%.2f)" %
                   (sym, side, S.fp(px), r_prev, r_now, "40 के ऊपर" if side == "BUY" else "60 के नीचे", when.strftime("%d %b %I:%M %p"),
                    r1d, r1w, S.ATR_MULT, S.fp(amt), S.fp(stop), risk * 100, S.RISK_INR, pos_inr, pos_usd))
            if cv:
                ct = int(pos_usd / px / cv)
                msg += (", करीब %d कॉन्ट्रैक्ट" % ct) if ct >= 1 else ", 1 कॉन्ट्रैक्ट से कम"
            if capped: msg += "\n(2x लीवरेज की सीमा ₹%d पर रोका, असली जोखिम करीब ₹%d)" % (CAP_INR, CAP_INR * risk)
            res = BT.result("RSI", sym)
            if not BT.passes(res):
                bt_fail.append("%s (%s)" % (sym, BT.text(res).replace("1 साल का बैकटेस्ट: ", "")))
                print("backtest filter skip", sym, res); continue
            msg += "\n" + BT.text(res) + ", पास (जीत %.0f%% से ऊपर)" % BT.MIN_WIN
            msg += "\nये सिर्फ़ सिग्नल है, फ़ैसला आपका।"
            alerts.append(msg)
            trades.append((sym, "buy" if side == "BUY" else "sell", px, amt))
        except Exception as ex:
            errs += 1; print(sym, ex)
        time.sleep(0.15)
    for a in alerts: S.send(a)
    for t in trades:
        try: T.maybe_trade(*t, strategy="RSI")
        except Exception as ex: S.send("ऑटो ट्रेड में दिक्कत %s: %s" % (t[0], str(ex)[:200]))
    if S.MANUAL:
        msg = "RSI स्कैनर ठीक चल रहा है। %d कॉइन देखे, %d नए सिग्नल, %d पढ़ नहीं पाए।" % (len(coins), len(alerts), errs)
        if ob: msg += "\n4 घंटे पर ओवरबॉट (70+): " + ", ".join(ob[:20])
        if osd: msg += "\n4 घंटे पर ओवरसोल्ड (30 या नीचे): " + ", ".join(osd[:20])
        if bt_fail: msg += "\nबैकटेस्ट में फ़ेल, अलर्ट नहीं भेजा:\n" + "\n".join(bt_fail)
        S.send(msg)

if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        if S.MANUAL: S.send("RSI स्कैनर नहीं चल पाया: %s" % str(ex)[:200])
        raise
