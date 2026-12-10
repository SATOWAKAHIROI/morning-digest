"""AI関係で話題の YouTube 動画を集めて data/youtube/<日付>.json に保存する。

GitHub Actions で毎晩、原稿づくり（クラウドの Claude）より前に動かす。
- YouTube Data API v3 で直近48時間の動画を検索し、再生回数の多い順に並べる（要 YOUTUBE_API_KEY）
- 上位の動画は字幕も取得を試みる。取れなくても続ける（クラウドからは止められやすい）
失敗しても終了コードは 0 にし、理由を JSON に書く（朝刊自体は止めない）。
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "youtube"
KEEP_DAYS = 3
QUERY = "生成AI|ChatGPT|Claude|Gemini|AIエージェント|画像生成AI"
TOP_N = 10            # 保存する動画の数
TRANSCRIPT_N = 3      # 字幕を試す動画の数
TRANSCRIPT_CHARS = 3000
JST = dt.timezone(dt.timedelta(hours=9))
API = "https://www.googleapis.com/youtube/v3/"


def api(path: str, **params) -> dict:
    params["key"] = os.environ["YOUTUBE_API_KEY"]
    url = API + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def transcript(video_id: str) -> tuple[str | None, str | None]:
    """字幕を取る。(本文, 失敗の理由) を返す"""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return None, "youtube-transcript-api が入っていません"
    try:
        api_ = YouTubeTranscriptApi()
        if hasattr(api_, "fetch"):
            parts = [s.text for s in api_.fetch(video_id, languages=["ja", "en"])]
        else:  # 古い版
            parts = [s["text"] for s in YouTubeTranscriptApi.get_transcript(video_id, languages=["ja", "en"])]
    except Exception as ex:  # noqa: BLE001 ボット判定・字幕なしなど、理由は様々
        return None, f"{type(ex).__name__}"
    text = re.sub(r"\s+", " ", " ".join(parts)).strip()
    return (text[:TRANSCRIPT_CHARS] or None), (None if text else "字幕が空でした")


def collect() -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    after = (now - dt.timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = api("search", part="id", q=QUERY, type="video", order="viewCount", publishedAfter=after,
                regionCode="JP", relevanceLanguage="ja", maxResults=30)
    ids = [i["id"]["videoId"] for i in found.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return {"ok": True, "videos": []}
    info = api("videos", part="snippet,statistics,contentDetails", id=",".join(ids))
    videos = []
    for v in info.get("items", []):
        sn, st = v["snippet"], v.get("statistics", {})
        secs = seconds(v.get("contentDetails", {}).get("duration", ""))
        if secs <= 60 or sn.get("liveBroadcastContent") != "none":
            continue  # ショート動画と配信中・配信予定は除く
        videos.append({
            "id": v["id"],
            "url": f"https://www.youtube.com/watch?v={v['id']}",
            "title": sn["title"],
            "channel": sn["channelTitle"],
            "published": sn["publishedAt"],
            "minutes": round(secs / 60),
            "views": int(st.get("viewCount", 0)),
            "likes": int(st.get("likeCount", 0)) if "likeCount" in st else None,
            "description": re.sub(r"\s+", " ", sn.get("description", ""))[:600],
        })
    videos.sort(key=lambda x: x["views"], reverse=True)
    videos = videos[:TOP_N]
    for v in videos[:TRANSCRIPT_N]:
        v["transcript"], v["transcript_error"] = transcript(v["id"])
    return {"ok": True, "videos": videos}


def main() -> None:
    date = dt.datetime.now(JST).date().isoformat()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    result = {"date": date, "fetched_at": dt.datetime.now(JST).isoformat(timespec="minutes"), "query": QUERY}
    if not os.environ.get("YOUTUBE_API_KEY"):
        result.update(ok=False, error="YOUTUBE_API_KEY が設定されていません", videos=[])
    else:
        try:
            result.update(collect())
        except Exception as ex:  # noqa: BLE001 キーの不備・上限超えなど
            msg = str(ex).replace(os.environ["YOUTUBE_API_KEY"], "***")
            result.update(ok=False, error=f"{type(ex).__name__}: {msg[:200]}", videos=[])
    (OUT_DIR / f"{date}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for old in sorted(OUT_DIR.glob("*.json"))[:-KEEP_DAYS]:
        old.unlink()
    got = sum(1 for v in result["videos"] if v.get("transcript"))
    print(f"{date}: ok={result['ok']} 動画{len(result['videos'])}本 字幕{got}本 {result.get('error', '')}")


if __name__ == "__main__":
    sys.exit(main())
