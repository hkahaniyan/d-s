# GFS RSI scanner (Month / Week / Day RSI14 + 30m RSI14) on Delta India perpetuals -> Telegram.
# Long: month, week, day RSI > 60 and 30m RSI <= 40. Short: all three < 40 and 30m RSI >= 60.
# Stop: 2x ATR14(30m) trailing. Signals only, places no trades.
import time, datetime
import scan as S

S.STEP["30m"] = 1800
UP, DN, SON_L, SON_S = 60.0, 40.0, 40.0, 60.0

def rsi(closes, n=14):
    if len(closes) <= n: return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i-1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i-1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)

def group(daily, key):
    out, cur = [], None
    for c in daily:
        k = key(datetime.datetime.utcfromtimestamp(c["t"]))
        if k != cur: out.append(c["c"]); cur = k
        else: out[-1] = c["c"]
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
    alerts, bias, short_hist, errs = [], [], 0, 0
    for x in coins:
        sym = x["symbol"]
        try:
            d = S.candles(sym, "1d", 500)
            mo = group(d, lambda t: (t.year, t.month))
            wk = group(d, lambda t: t.isocalendar()[:2])
            if len(mo) < 15: short_hist += 1; continue
            rm, rw, rd = rsi(mo), rsi(wk), rsi([c["c"] for c in d])
            if None in (rm, rw, rd): continue
            side = "L" if min(rm, rw, rd) > UP else "S" if max(rm, rw, rd) < DN else None
            if not side: continue
            b = S.candles(sym, "30m", 200)
            closes = [c["c"] for c in b]
            r_now, r_prev = rsi(closes), rsi(closes[:-1])
            if r_now is None or r_prev is None: continue
            name = "लॉन्ग" if side == "L" else "शॉर्ट"
            bias.append("%s %s (M %.0f, W %.0f, D %.0f, 30m %.0f)" % (sym, name, rm, rw, rd, r_now))
            ok = (lambda r: r <= SON_L) if side == "L" else (lambda r: r >= SON_S)
            if not (ok(r_now) and not ok(r_prev)): continue  # alert only when the son just crossed
            A = S.atr(b)
            if not A: continue
            en = b[-1]["c"]; tk, cv = prods.get(sym, (0, 0))
            amt = S.tick_round(S.ATR_MULT * A, tk)
            stop = en - amt if side == "L" else en + amt
            pos_usd = (S.RISK_INR / S.USD_INR) / (amt / en)
            tgt = en + 2.5 * amt if side == "L" else en - 2.5 * amt
            ct = int(pos_usd / en / cv) if cv else None
            msg = ("GFS ट्रेड मिला: %s %s\nRSI महीना %.0f, हफ़्ता %.0f, दिन %.0f, 30 मिनट %.0f\nएंट्री लगभग %s (30 मिनट कैंडल बंद)\nशुरुआती स्टॉप %s\nडेल्टा ट्रेल अमाउंट %s\nलक्ष्य इससे आगे %s\n₹%d जोखिम पर पोज़िशन $%.2f" %
                   (sym, name, rm, rw, rd, r_now, S.fp(en), S.fp(stop), S.fp(amt), S.fp(tgt), S.RISK_INR, pos_usd))
            if ct is not None: msg += (", करीब %d कॉन्ट्रैक्ट" % ct) if ct >= 1 else ", 1 कॉन्ट्रैक्ट से कम"
            msg += "\nये सिर्फ़ सिग्नल है, फ़ैसला आपका।"
            alerts.append(msg)
        except Exception as ex:
            errs += 1; print(sym, ex)
        time.sleep(0.15)
    for a in alerts: S.send(a)
    if S.MANUAL:
        msg = "GFS स्कैनर ठीक चल रहा है। %d कॉइन देखे, %d का डेटा सवा साल से कम, %d पर बड़े टाइमफ़्रेम एक दिशा में, %d अलर्ट, %d पढ़ नहीं पाए।" % (len(coins), short_hist, len(bias), len(alerts), errs)
        if bias: msg += "\nएक दिशा वाले कॉइन:\n" + "\n".join(bias)
        S.send(msg)

if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        if S.MANUAL: S.send("GFS स्कैनर नहीं चल पाया: %s" % str(ex)[:200])
        raise
