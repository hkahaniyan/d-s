#!/usr/bin/env python3
"""Roz subah aaj ke 3 bhakti Shorts prompts Telegram pe bhejta hai (3 alag message).

Prompts bhakti_prompts.json se aate hain (isi folder me). Din IST tareekh se chunta hai,
isliye dobara chalane se koi din chhootta nahi. Aakhri din ke baad chupchap ruk jaata hai.

Telegram: TELEGRAM_TOKEN aur TELEGRAM_CHAT_ID (wahi jo scan.py use karta hai).
Agar ye env me nahi hain to isi folder ki .env file se padh leta hai.

Test:   python3 bhakti_prompts.py --dry              (sirf screen pe dikhata hai)
        python3 bhakti_prompts.py --date 2027-08-26  (us din ke prompts bhejta hai)
"""
import datetime as dt, json, os, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def load_env():
    path = os.path.join(HERE, ".env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().replace("export ", "")
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k, v)


def send(token, chat, text):
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    for attempt in range(3):
        try:
            urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, data, timeout=20)
            return True
        except Exception as e:
            print("Telegram error:", e)
            time.sleep(5)
    return False


def main():
    args = sys.argv[1:]
    dry = "--dry" in args
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)).date().isoformat()
    if "--date" in args:
        today = args[args.index("--date") + 1]

    data = json.load(open(os.path.join(HERE, "bhakti_prompts.json"), encoding="utf-8"))
    day = next((d for d in data["days"] if d["date"] == today), None)
    if not day:
        print("Aaj (%s) ke liye koi prompt nahi. Kuch nahi bheja." % today)
        return

    nice = dt.date.fromisoformat(today).strftime("%d %b %Y")
    msgs = []
    for i, p in enumerate(day["prompts"], 1):
        head = "🙏 %s | Prompt %d/3" % (nice, i)
        if day.get("festival"):
            head += " | %s" % day["festival"]
        msgs.append("%s\n%s\n\n%s\n\nScreen text: %s\nCaption: %s" % (
            head, p["title"], p["prompt"], p["text_on_screen"], p["caption"]))

    if dry:
        print("\n\n----------\n\n".join(msgs))
        return

    load_env()
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID nahi mila (.env check karo).")
        sys.exit(1)
    for m in msgs:
        send(token, chat, m)
        time.sleep(1)
    print("Bhej diye: %s, 3 prompts" % today)


if __name__ == "__main__":
    main()
