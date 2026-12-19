# Delta India breakout scanner -> Telegram. Signals only, places no trades.
import json, os, sys, time, urllib.request, urllib.parse

DELTA = "https://api.india.delta.exchange"
TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
RISK_INR = float(os.environ.get("RISK_INR", "80"))
USD_INR = float(os.environ.get("USD_INR", "85"))
ATR_MULT = float(os.environ.get("ATR_MULT", "2"))
MIN_VOL = float(os.environ.get("MIN_VOL_MUSD", "2")) * 1e6
MANUAL = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
STEP = {"1d": 86400, "15m": 900}

def get(url):
    for a in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "delta-scanner"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2 + a * 3)
    raise err

def send(text):
    print(text)
    if not (TOKEN and CHAT):
        print("Telegram secrets missing"); return
    data = urllib.parse.urlencode({"chat_id": CHAT, "text": text}).encode()
    urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % TOKEN, data, timeout=20)

def candles(sym, tf, n):
    end = int(time.time()); start = end - n * STEP[tf]
    j = get("%s/v2/history/candles?resolution=%s&symbol=%s&start=%d&end=%d" % (DELTA, tf, urllib.parse.quote(sym), start, end))
    rows = [dict(t=int(x["time"]), h=float(x["high"]), l=float(x["low"]), c=float(x["close"]), v=float(x.get("volume") or 0)) for x in j.get("result") or []]
    rows = [r for r in rows if r["t"] + STEP[tf] <= end]  # closed candles only
    return sorted(rows, key=lambda r: r["t"])

def atr(c, n=14):
    if len(c) <= n: return None
    tr = lambda i: max(c[i]["h"] - c[i]["l"], abs(c[i]["h"] - c[i-1]["c"]), abs(c[i]["l"] - c[i-1]["c"]))
    a = sum(tr(i) for i in range(1, n + 1)) / n
    for i in range(n + 1, len(c)): a = (a * (n - 1) + tr(i)) / n
    return a

def ema(vals, n=20):
    k = 2 / (n + 1); out = []; e = None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k); out.append(e)
    return out

def tick_round(v, tick):
    if tick and tick > 0:
        n = -(-v // tick) * tick
        dec = max(0, len(("%.12f" % tick).rstrip("0").split(".")[1]))
        return round(n, dec)
    return float("%.3g" % v)

def daily_signal(d):
    n = len(d)
    for back in range(3):
        i = n - 1 - back
        if i < 21: break
        prior = d[i-20:i]
        hi = max(x["h"] for x in prior); lo = min(x["l"] for x in prior)
        av = sum(x["v"] for x in prior) / 20 or 1e-12
        vx = d[i]["v"] / av
        side = "L" if d[i]["c"] > hi and vx >= 1.5 else "S" if d[i]["c"] < lo and vx >= 1.5 else None
        if side: return dict(side=side, lvl=hi if side == "L" else lo, vx=vx, back=back, bt=d[i]["t"] + 86400)
    return None

def entry(sig, b):
    L = sig["side"] == "L"; A = atr(b)
    if not A or len(b) < 25: return None
    E = ema([x["c"] for x in b])
    start = next((k for k, y in enumerate(b) if y["t"] >= sig["bt"]), None)
    if start is None: return None
    pb, ext = -1, None
    for i in range(start, len(b)):
        y = b[i]
        if (y["c"] < sig["lvl"]) if L else (y["c"] > sig["lvl"]): return None  # setup broken
        if pb >= 0 and ((y["c"] > b[i-1]["h"]) if L else (y["c"] < b[i-1]["l"])):
            if i != len(b) - 1: return None  # entry already happened earlier, alerted then
            stop = ext - 0.2 * A if L else ext + 0.2 * A
            return dict(en=y["c"], stop=stop, A=A)
        zone = max(sig["lvl"], E[i]) * 1.003 if L else min(sig["lvl"], E[i]) * 0.997
        if (y["l"] <= zone) if L else (y["h"] >= zone):
            pb = i
            v = y["l"] if L else y["h"]
            ext = v if ext is None else (min(ext, v) if L else max(ext, v))
    return None

def fp(v):
    return ("%.6g" % v)

def main():
    prods = {}
    try:
        for p in get(DELTA + "/v2/products?contract_types=perpetual_futures&page_size=1000").get("result") or []:
            prods[p["symbol"]] = (float(p.get("tick_size") or 0), float(p.get("contract_value") or 0))
    except Exception as e:
        print("products failed", e)
    tick = get(DELTA + "/v2/tickers?contract_types=perpetual_futures").get("result") or []
    coins = [x for x in tick if float(x.get("turnover_usd") or 0) >= MIN_VOL]
    now = int(time.time())
    new_day = now % 86400 < 20 * 60  # first run after the daily close (05:30 IST)
    alerts, sigs, errs, names = [], 0, 0, []
    for x in coins:
        sym = x["symbol"]
        try:
            d = candles(sym, "1d", 60)
            sig = daily_signal(d)
            if not sig: continue
            sigs += 1
            side = "लॉन्ग" if sig["side"] == "L" else "शॉर्ट"
            names.append("%s %s (लेवल %s)" % (sym, side, fp(sig["lvl"])))
            if new_day and sig["back"] == 0:
                alerts.append("नया डेली ब्रेकआउट: %s %s\nतोड़ा लेवल %s, वॉल्यूम %.1f गुना\nएंट्री के लिए 15 मिनट पर पुलबैक का इंतज़ार करें।" % (sym, side, fp(sig["lvl"]), sig["vx"]))
            b = candles(sym, "15m", 300)
            e = entry(sig, b)
            if not e: continue
            tk, cv = prods.get(sym, (0, 0))
            amt = tick_round(ATR_MULT * e["A"], tk)
            dist = max(abs(e["en"] - e["stop"]), amt)
            risk_usd = RISK_INR / USD_INR
            pos_usd = risk_usd / (dist / e["en"])
            L = sig["side"] == "L"
            tgt = e["en"] + 2.5 * dist if L else e["en"] - 2.5 * dist
            ct = int(pos_usd / e["en"] / cv) if cv else None
            msg = ("ट्रेड मिला: %s %s\nएंट्री लगभग %s (15 मिनट कैंडल बंद)\nशुरुआती स्टॉप %s\nडेल्टा ट्रेल अमाउंट %s\nलक्ष्य इससे आगे %s\n₹%d जोखिम पर पोज़िशन $%.2f" %
                   (sym, side, fp(e["en"]), fp(e["stop"]), fp(amt), fp(tgt), RISK_INR, pos_usd))
            if ct is not None: msg += (", करीब %d कॉन्ट्रैक्ट" % ct) if ct >= 1 else ", 1 कॉन्ट्रैक्ट से कम"
            msg += "\nये सिर्फ़ सिग्नल है, फ़ैसला आपका।"
            alerts.append(msg)
        except Exception as ex:
            errs += 1; print(sym, ex)
        time.sleep(0.15)
    for a in alerts: send(a)
    if MANUAL:
        msg = "स्कैनर ठीक चल रहा है। %d कॉइन देखे, %d पर डेली सिग्नल, %d अलर्ट, %d पढ़ नहीं पाए।" % (len(coins), sigs, len(alerts), errs)
        if names: msg += "\nडेली सिग्नल वाले कॉइन:\n" + "\n".join(names)
        send(msg)

if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        if MANUAL: send("स्कैनर नहीं चल पाया: %s" % str(ex)[:200])
        raise
