"""ntfy でiPhoneに通知する。日本時間6:30より前なら6:30に届くよう予約する。

使い方: python tools/notify.py <ntfyトピック名> <ページURL> [見出し]
"""
import datetime as dt
import json
import sys
import urllib.request

JST = dt.timezone(dt.timedelta(hours=9))
SEND_AT = dt.time(6, 30)


def main(topic: str, url: str, headline: str = "") -> None:
    now = dt.datetime.now(JST)
    when = dt.datetime.combine(now.date(), SEND_AT, JST)
    body = {
        "topic": topic,
        "title": f"☀️ {now.month}/{now.day} 朝刊ラジオが届きました",
        "message": headline or "タップしてラジオを聞く・朝刊を読む",
        "click": url,
        "tags": ["radio"],
        "priority": 4,
    }
    if when > now:
        body["delay"] = str(int(when.timestamp()))  # 予約配信（UNIX時刻）
    req = urllib.request.Request(
        "https://ntfy.sh/", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print(r.status, r.read().decode()[:200])


if __name__ == "__main__":
    main(*sys.argv[1:])
