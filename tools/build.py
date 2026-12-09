"""1日分のJSONから朝刊ページとラジオMP3を作る。

使い方: python tools/build.py archive/2026-12-10/day.json

day.json の形式は TASK.md を参照。
出力:
  archive/<date>/index.html, archive/<date>/radio.mp3  … その日の版
  index.html                                          … 最新版（毎日同じURL）
古い版は KEEP_DAYS 日分だけ残す。
"""
import asyncio
import datetime as dt
import html
import json
import pathlib
import shutil
import sys

import edge_tts

ROOT = pathlib.Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "archive"
KEEP_DAYS = 7
VOICES = {"N": "ja-JP-NanamiNeural", "K": "ja-JP-KeitaNeural"}
WEEK = "月火水木金土日"
e = html.escape


# ---------- 音声 ----------
async def _synth(text: str, voice: str) -> bytes:
    buf = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate="+5%").stream():
        if chunk["type"] == "audio":
            buf.extend(chunk["data"])
    return bytes(buf)


async def make_audio(script: list, dst: pathlib.Path) -> float:
    sem = asyncio.Semaphore(4)

    async def one(s, t):
        async with sem:
            for attempt in range(3):
                try:
                    return await _synth(t, VOICES[s])
                except Exception:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2)

    parts = await asyncio.gather(*(one(s, t) for s, t in script))
    data = b"".join(parts)  # edge-tts は同一形式のMP3なので連結できる
    dst.write_bytes(data)
    return len(data) * 8 / 48000  # 48kbps 想定の概算秒数


# ---------- ページ ----------
def render(day: dict, audio_src: str, minutes: int, past: list) -> str:
    d = dt.date.fromisoformat(day["date"])
    label = f"{d.year}年{d.month}月{d.day}日（{WEEK[d.weekday()]}）"
    short = f"{d.month}月{d.day}日"
    sections = []
    for i, a in enumerate(day["articles"]):
        subs = "".join(f"<h3>{e(s['title'])}</h3><p>{e(s['body'])}</p>" for s in a.get("subs", []))
        srcs = "、".join(f'<a href="{e(x["url"])}">{e(x["name"])}</a>' for x in a.get("sources", []))
        sections.append(
            f'<section class="section{" top" if i == 0 else ""}">'
            f'<span class="kicker">{e(a["category"])}</span>'
            f'<h2>{e(a["headline"])}</h2><p>{e(a["summary"])}</p>{subs}'
            f'<p class="src">出典：{srcs}</p></section>'
        )
    def meta(v):
        """チャンネル・再生回数・要約のもと。形が崩れていても落ちない"""
        parts = [e(str(v.get("channel") or ""))]
        try:
            parts.append(f'{int(v.get("views")):,}回視聴')
        except (TypeError, ValueError):
            pass
        if v.get("basis"):
            parts.append(e(str(v["basis"])) + "から要約")
        return "・".join(x for x in parts if x)

    # 原稿の形が崩れていても紙面は作る。リンクは YouTube のものだけにする
    vids = [v for v in (day.get("videos") or [])
            if isinstance(v, dict) and str(v.get("url", "")).startswith("https://www.youtube.com/") and v.get("title")]
    if vids:
        items = "".join(
            f'<h3><a href="{e(v["url"])}">{e(str(v["title"]))}</a></h3>'
            f'<p>{e(str(v.get("summary") or ""))}</p><p class="src">{meta(v)}</p>'
            for v in vids)
        sections.append(f'<section class="section"><span class="kicker">AI動画</span>'
                        f'<h2>話題のAI動画</h2>{items}</section>')
    past_links = "".join(f'<a href="archive/{p}/">{p[5:].replace("-", "/")}</a>' for p in past)
    return TEMPLATE.format(
        title=f"モーニング・ダイジェスト {short}",
        label=label,
        cats="・".join(dict.fromkeys(a["category"] for a in day["articles"])),
        audio=audio_src,
        minutes=minutes,
        short=short,
        body="<hr>".join(sections),
        past=past_links or "まだありません",
    )


def main(src: str) -> None:
    src_path = pathlib.Path(src).resolve()
    day = json.loads(src_path.read_text(encoding="utf-8"))
    date = day["date"]
    out = ARCHIVE / date
    out.mkdir(parents=True, exist_ok=True)
    if src_path != out / "day.json":
        shutil.copy(src_path, out / "day.json")

    secs = asyncio.run(make_audio(day["script"], out / "radio.mp3"))
    minutes = max(1, round(secs / 60))

    # 古い版を削除
    days = sorted(p.name for p in ARCHIVE.iterdir() if p.is_dir())
    for old in days[:-KEEP_DAYS]:
        shutil.rmtree(ARCHIVE / old)
    past = sorted((p.name for p in ARCHIVE.iterdir() if p.is_dir() and p.name != date), reverse=True)

    # その日の版（archive/<date>/ 内から見た相対パス）と最新版
    (out / "index.html").write_text(
        render(day, "radio.mp3", minutes, []).replace('href="archive/', 'href="../'), encoding="utf-8")
    (ROOT / "index.html").write_text(
        render(day, f"archive/{date}/radio.mp3", minutes, past), encoding="utf-8")
    print(f"built {date}: 約{minutes}分 ({secs:.0f}秒), 記事{len(day['articles'])}本")


TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f4efe4">
<meta name="robots" content="noindex, nofollow">
<title>{title}</title>
<style>
  :root {{ --paper:#f4efe4; --ink:#1d1b17; --sub:#6b6457; --rule:#1d1b17; --accent:#b3261e; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--paper); color:var(--ink);
    font-family:"Hiragino Mincho ProN","Yu Mincho","Noto Serif JP",serif; line-height:1.75; }}
  .wrap {{ max-width:680px; margin:0 auto; padding:16px 18px 48px; padding-top:max(16px, env(safe-area-inset-top)); }}
  header {{ text-align:center; border-bottom:3px double var(--rule); padding-bottom:8px; }}
  .masthead {{ font-size:34px; font-weight:800; letter-spacing:.08em; margin:4px 0 0; }}
  .dateline {{ display:flex; justify-content:space-between; gap:8px; font-size:12px; color:var(--sub);
    border-top:1px solid var(--rule); margin-top:6px; padding-top:4px;
    font-family:-apple-system,"Hiragino Sans",sans-serif; }}
  .radio {{ position:sticky; top:0; z-index:2; background:var(--ink); color:var(--paper);
    border-radius:14px; padding:14px 16px; margin:16px 0 20px;
    font-family:-apple-system,"Hiragino Sans",sans-serif; box-shadow:0 6px 18px rgba(0,0,0,.18); }}
  .radio-row {{ display:flex; align-items:center; gap:14px; }}
  .play {{ width:56px; height:56px; border-radius:50%; border:0; background:var(--accent); color:#fff;
    font-size:22px; flex:none; cursor:pointer; }}
  .radio-title {{ font-weight:700; font-size:16px; }}
  .radio-sub {{ font-size:12px; opacity:.75; }}
  .bar {{ height:6px; background:rgba(255,255,255,.2); border-radius:3px; margin-top:12px; overflow:hidden; }}
  .bar i {{ display:block; height:100%; width:0; background:var(--accent); }}
  .speed {{ margin-left:auto; background:none; border:1px solid rgba(255,255,255,.4); color:inherit;
    border-radius:999px; padding:6px 12px; font-size:13px; }}
  .section {{ margin-top:26px; }}
  .kicker {{ display:inline-block; background:var(--ink); color:var(--paper); font-size:12px; padding:2px 10px;
    font-family:-apple-system,"Hiragino Sans",sans-serif; letter-spacing:.1em; }}
  h2 {{ font-size:22px; line-height:1.4; margin:8px 0 6px; }}
  h3 a {{ color:inherit; }}
  h3 {{ font-size:17px; line-height:1.45; margin:16px 0 4px; border-left:4px solid var(--accent); padding-left:8px; }}
  p {{ margin:4px 0 8px; font-size:15.5px; }}
  .top h2 {{ font-size:26px; }}
  hr {{ border:0; border-top:1px solid var(--rule); margin:22px 0 0; }}
  .src {{ font-size:11.5px; color:var(--sub); font-family:-apple-system,"Hiragino Sans",sans-serif; }}
  .src a, .past a {{ color:var(--sub); }}
  .past {{ display:flex; flex-wrap:wrap; gap:6px 14px; font-size:13px; }}
  footer {{ margin-top:32px; font-size:11.5px; color:var(--sub); border-top:3px double var(--rule); padding-top:8px;
    font-family:-apple-system,"Hiragino Sans",sans-serif; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="masthead">朝刊ダイジェスト</div>
    <div class="dateline"><span>{label}</span><span>{cats}</span></div>
  </header>
  <div class="radio">
    <div class="radio-row">
      <button class="play" id="play" aria-label="再生">▶</button>
      <div>
        <div class="radio-title">モーニング・ダイジェスト</div>
        <div class="radio-sub" id="time">ナナミ＆ケイタ ・ 約{minutes}分</div>
      </div>
      <button class="speed" id="speed">1.0x</button>
    </div>
    <div class="bar"><i id="prog"></i></div>
    <audio id="audio" src="{audio}" preload="metadata"></audio>
  </div>
  {body}
  <footer>
    <div class="past">過去の版：{past}</div>
    <p>Claudeが夜間に収集・要約し、自動で作成しています。内容は必ず出典で確認してください。</p>
  </footer>
</div>
<script>
{{
  const a = document.getElementById('audio'), btn = document.getElementById('play'),
        prog = document.getElementById('prog'), time = document.getElementById('time'),
        speed = document.getElementById('speed');
  const fmt = s => `${{Math.floor(s/60)}}:${{String(Math.floor(s%60)).padStart(2,'0')}}`;
  btn.onclick = () => a.paused ? a.play() : a.pause();
  a.onplay = () => btn.textContent = '❚❚';
  a.onpause = () => btn.textContent = '▶';
  a.ontimeupdate = () => {{
    if (!a.duration) return;
    prog.style.width = (a.currentTime / a.duration * 100) + '%';
    time.textContent = `${{fmt(a.currentTime)}} / ${{fmt(a.duration)}}`;
  }};
  const rates = [1, 1.25, 1.5, 0.9];
  speed.onclick = () => {{ const r = rates[(rates.indexOf(a.playbackRate) + 1) % rates.length];
    a.playbackRate = r; speed.textContent = r + 'x'; }};
  if ('mediaSession' in navigator) navigator.mediaSession.metadata =
    new MediaMetadata({{ title: '{title}', artist: 'ナナミ＆ケイタ' }});
}}
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main(sys.argv[1])
