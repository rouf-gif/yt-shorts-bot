import argparse
import asyncio
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

import edge_tts
import requests
from faster_whisper import WhisperModel
from google import genai
from google.auth.transport.requests import Request
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
MODEL_CANDIDATES = ["gemini-3.8-flash", "gemini-2.5-flash"]
USER_AGENT = "YTShortsBot/1.0 (https://github.com/rouf-gif/yt-shorts-bot)"

CHANNEL_CONFIG = {
    "science": {
        "niche": "bizarre, unhinged, hilarious true science facts",
        "roast_angle": "playfully roast humanity's pathetic survival design, absurd laws of nature, and things people confidently get wrong",
        "voice": "en-US-ChristopherNeural",
        "rate": "+14%",
        "pitch": "+3Hz",
        "category_id": "28",
        "fallback_queries": ["explosion fire", "lightning storm", "space earth", "ocean waves"],
    },
    "psychology": {
        "niche": "hilariously weird human brain glitches, petty biases, and chaotic social psychology",
        "roast_angle": "directly roast the viewer's overthinking, toxic brain habits, awkward social instincts, and main-character delusions",
        "voice": "en-US-AriaNeural",
        "rate": "+14%",
        "pitch": "+3Hz",
        "category_id": "27",
        "fallback_queries": ["city crowd", "laughing face", "traffic jam", "night street"],
    },
    "tech": {
        "niche": "absurd tech fails, bizarre hidden engineering hacks, and crazy things inside everyday gadgets",
        "roast_angle": "playfully roast the viewer's screen addiction, lazy billion-dollar engineering shortcuts, and how smart devices outsmart humans",
        "voice": "en-US-AndrewNeural",
        "rate": "+14%",
        "pitch": "+3Hz",
        "category_id": "28",
        "fallback_queries": ["robot machine", "rocket launch", "computer circuit", "laser light"],
    },
}


def call_gemini_json(prompt: str) -> dict:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    last_err = None
    for model_id in MODEL_CANDIDATES:
        for attempt in range(1, 4):
            try:
                resp = client.models.generate_content(
                    model=model_id,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                return json.loads(resp.text)
            except Exception as e:
                last_err = e
                wait = 15 * attempt
                print(f"[Gemini] {model_id} attempt {attempt}/3 failed: {e}")
                if attempt < 3:
                    print(f"[Gemini] Waiting {wait}s before retry...")
                    time.sleep(wait)
        print(f"[Gemini] Switching to fallback model after {model_id} failed...")
    raise RuntimeError(f"All Gemini models failed after retries: {last_err}")


def load_topics_data() -> dict:
    path = Path("topics.json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_topics_data(data: dict) -> None:
    Path("topics.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def refill_topics(channel: str, cfg: dict, used_topics: list[str]) -> list[str]:
    avoid_list = "\n".join(f"- {t}" for t in used_topics[-60:]) if used_topics else "None yet"
    prompt = f"""
    Generate 15 wild, hilarious, roast-worthy YouTube Shorts topic ideas for a channel about {cfg["niche"]}.
    Roast angle: {cfg["roast_angle"]}.
    Rules:
    - Each topic must be 100% real and factually true, yet sound ridiculous, embarrassing, or unhinged.
    - Frame each topic as a punchy, provocative premise under 14 words that begs for a savage comedic breakdown.
    - Focus on concrete, visual, relatable things that pair well with real-world video footage.
    - Do NOT repeat or closely paraphrase any of these already-used topics:
    {avoid_list}

    Return ONLY valid JSON with this exact key:
    - "topics": list of 15 topic strings
    """
    new_topics = call_gemini_json(prompt).get("topics", [])
    used_lower = {t.strip().lower() for t in used_topics}
    return [t.strip() for t in new_topics if isinstance(t, str) and t.strip().lower() not in used_lower]


def get_next_topic(channel: str, cfg: dict) -> str:
    data = load_topics_data()
    queue = data.get(channel, [])
    used = data.setdefault("used", {}).setdefault(channel, [])

    if not queue:
        print(f"[{channel}] Queue empty — asking Gemini for 15 roast-worthy fresh topics...")
        queue = refill_topics(channel, cfg, used)
        if not queue:
            raise RuntimeError(f"Gemini failed to generate fresh topics for {channel}")
        data[channel] = queue
        save_topics_data(data)

    return queue[0]


def consume_topic(channel: str, topic: str) -> None:
    data = load_topics_data()
    queue = data.get(channel, [])
    if queue:
        queue.pop(0)
    data[channel] = queue

    used = data.setdefault("used", {}).setdefault(channel, [])
    if topic not in used:
        used.append(topic)
    save_topics_data(data)


def generate_script(topic: str, cfg: dict) -> dict:
    prompt = f"""
    Write a brutally funny, fast-paced 35-second YouTube Short for a channel about {cfg["niche"]}.
    Roast angle: {cfg["roast_angle"]}.
    Topic: "{topic}"

    Mandatory Structure & Comedy Rules:
    1. THE HOOK (Sentence 1, under 12 words): Open with an instant, aggressive-funny callout or roast aimed directly at the viewer or subject so they cannot scroll away (e.g., calling out their brain, habits, or false confidence). NEVER use "Did you know", "Have you ever", or boring intros.
    2. ROASTING MANNER: Deliver the entire script like a sharp, sarcastic stand-up comic or a ruthless best friend roasting you while dropping mind-blowing real facts. Use witty insults, ridiculous comparisons, and petty side-comments. Keep it hilariously savage and relatable without using slurs or hate speech.
    3. THE MIC-DROP CLOSER: End the final sentence with one last devastating, laugh-out-loud roast or twist punchline that makes viewers comment or rewatch.
    4. ACCURACY & FORMAT: Every underlying fact must be 100% real. Spoken narration ONLY: 85 to 105 words, punchy short sentences, NO stage directions, NO hashtags in script, NO emojis.

    Return ONLY valid JSON with these exact keys:
    - "title": savage, hilarious, click-worthy title under 65 characters
    - "description": 2 sarcastic short sentences + #Shorts
    - "tags": list of 6 relevant tags
    - "script": the spoken narration
    - "video_queries": list of 8 simple 1-to-2 word concrete filmable video search phrases matching the wild visuals in the script (e.g. "rocket explosion", "angry monkey", "lightning strike", "spinning earth", "robot arm"; avoid abstract words)
    """
    return call_gemini_json(prompt)


async def make_voiceover(text: str, cfg: dict, out_mp3: str) -> None:
    communicate = edge_tts.Communicate(
        text,
        cfg["voice"],
        rate=cfg.get("rate", "+14%"),
        pitch=cfg.get("pitch", "+3Hz"),
    )
    await communicate.save(out_mp3)


def fmt_ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def make_captions(audio_path: str, out_srt: str) -> None:
    model = WhisperModel("tiny", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_path, word_timestamps=True)
    words = [w for seg in segments if seg.words for w in seg.words]

    lines = []
    idx = 1
    for i in range(0, len(words), 2):
        chunk = words[i : i + 2]
        text = " ".join(w.word.strip() for w in chunk).upper()
        lines.append(f"{idx}\n{fmt_ts(chunk[0].start)} --> {fmt_ts(chunk[-1].end)}\n{text}\n")
        idx += 1

    Path(out_srt).write_text("\n".join(lines), encoding="utf-8")


def get_duration(media_path: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", media_path,
    ]).decode().strip()
    return float(out)


def is_valid_video(path: str) -> bool:
    try:
        if Path(path).stat().st_size < 100_000:
            return False
        codec = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_type", "-of", "csv=p=0", path,
        ]).decode().strip()
        return codec == "video" and get_duration(path) >= 3.0
    except Exception:
        return False


def download_file(url: str, out_path: str) -> bool:
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=45) as r:
            if r.status_code != 200:
                return False
            total = 0
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        total += len(chunk)
                        if total > 40_000_000:
                            break
        if is_valid_video(out_path):
            return True
    except Exception:
        pass
    Path(out_path).unlink(missing_ok=True)
    return False


def fetch_wikimedia_video(query: str, out_stem: str, used_ids: set) -> str | None:
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            headers={"User-Agent": USER_AGENT},
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": f"{query} filetype:video",
                "gsrlimit": 8,
                "prop": "imageinfo",
                "iiprop": "url|size|mime",
            },
            timeout=25,
        )
        if r.status_code != 200:
            return None
    except requests.RequestException:
        return None

    pages = r.json().get("query", {}).get("pages", {})
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("url", "")
        mime = info.get("mime", "")
        size = info.get("size", 0)
        if not url or url in used_ids or "video" not in mime:
            continue
        if not (100_000 <= size <= 35_000_000):
            continue
        ext = ".webm" if "webm" in mime or url.lower().endswith(".webm") else ".ogv"
        out_path = f"{out_stem}{ext}"
        if download_file(url, out_path):
            used_ids.add(url)
            return out_path
    return None


def fetch_nasa_video(query: str, out_stem: str, used_ids: set) -> str | None:
    try:
        r = requests.get(
            "https://images-api.nasa.gov/search",
            headers={"User-Agent": USER_AGENT},
            params={"q": query, "media_type": "video", "page_size": 6},
            timeout=25,
        )
        if r.status_code != 200:
            return None
    except requests.RequestException:
        return None

    for item in r.json().get("collection", {}).get("items", []):
        nasa_id = (item.get("data") or [{}])[0].get("nasa_id")
        manifest_url = item.get("href")
        if not nasa_id or nasa_id in used_ids or not manifest_url:
            continue
        try:
            assets = requests.get(manifest_url, headers={"User-Agent": USER_AGENT}, timeout=20).json()
        except Exception:
            continue
        mp4s = [u for u in assets if isinstance(u, str) and u.lower().endswith(".mp4")]
        pick = next((u for u in mp4s if "~medium.mp4" in u or "~mobile.mp4" in u), mp4s[0] if mp4s else None)
        if not pick:
            continue
        out_path = f"{out_stem}.mp4"
        if download_file(pick, out_path):
            used_ids.add(nasa_id)
            return out_path
    return None


def fetch_archive_video(query: str, out_stem: str, used_ids: set) -> str | None:
    try:
        q = f'({query}) AND mediatype:movies AND (collection:prelinger OR collection:nasa OR licenseurl:*publicdomain* OR licenseurl:*creativecommons*)'
        r = requests.get(
            "https://archive.org/advancedsearch.php",
            headers={"User-Agent": USER_AGENT},
            params={"q": q, "fl[]": "identifier", "rows": 6, "output": "json"},
            timeout=25,
        )
        if r.status_code != 200:
            return None
    except requests.RequestException:
        return None

    for doc in r.json().get("response", {}).get("docs", []):
        ident = doc.get("identifier")
        if not ident or ident in used_ids:
            continue
        try:
            meta = requests.get(
                f"https://archive.org/metadata/{ident}/files",
                headers={"User-Agent": USER_AGENT},
                timeout=20,
            ).json()
        except Exception:
            continue
        for f in meta.get("result", []):
            name = f.get("name", "")
            size = int(f.get("size") or 0)
            if not name.lower().endswith(".mp4") or not (200_000 <= size <= 35_000_000):
                continue
            url = f"https://archive.org/download/{ident}/{quote(name)}"
            out_path = f"{out_stem}.mp4"
            if download_file(url, out_path):
                used_ids.add(ident)
                return out_path
    return None


def fetch_broll_clip(query: str, fallbacks: list[str], out_stem: str, used_ids: set) -> str | None:
    candidates = [query]
    if " " in query.strip():
        candidates.append(query.strip().split()[0])
    candidates.extend(fallbacks)

    fetchers = [
        ("Wikimedia", fetch_wikimedia_video),
        ("NASA", fetch_nasa_video),
        ("Archive", fetch_archive_video),
    ]
    for q in candidates:
        for label, fn in fetchers:
            path = fn(q, out_stem, used_ids)
            if path:
                print(f"  [{label}] {q} -> {path}")
                return path
    return None


def render_short(queries: list[str], fallbacks: list[str], audio_mp3: str, captions_srt: str, out_mp4: str) -> None:
    total_dur = get_duration(audio_mp3) + 0.35
    used_ids = set()

    raw_clips = [fetch_broll_clip(q, fallbacks, f"raw_{i}", used_ids) for i, q in enumerate(queries)]
    valid_clips = [c for c in raw_clips if c]
    if not valid_clips:
        raise RuntimeError("No video clips downloaded — aborting instead of uploading a blank video.")

    segment_count = max(10, len(queries))
    clip_dur = total_dur / segment_count

    norm_files = []
    for i in range(segment_count):
        clip = raw_clips[i] if i < len(raw_clips) and raw_clips[i] else None
        src = clip if clip else valid_clips[i % len(valid_clips)]
        dur = get_duration(src)
        norm = f"norm_{i}.mp4"

        if clip:
            offset = 4.0 if dur > clip_dur + 6.0 else 0.0
        else:
            offset = min(max(0.0, dur - clip_dur - 1.0), 4.0 + (i + 1) * 3.0)

        if dur >= offset + clip_dur + 0.5:
            input_args = ["-ss", f"{offset:.1f}", "-i", src, "-t", f"{clip_dur:.2f}"]
        else:
            input_args = ["-stream_loop", "-1", "-i", src, "-t", f"{clip_dur:.2f}"]

        if i % 2 == 1:
            scale_expr = "scale=1242:2208:force_original_aspect_ratio=increase,crop=1080:1920"
        else:
            scale_expr = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"

        vf = f"{scale_expr},eq=contrast=1.08:saturation=1.22,fps=30,setsar=1"

        subprocess.run([
            "ffmpeg", "-y", *input_args,
            "-vf", vf,
            "-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-video_track_timescale", "30000", norm,
        ], check=True)
        norm_files.append(norm)

    style = (
        "FontName=DejaVu Sans,FontSize=24,Bold=1,"
        "PrimaryColour=&H0000FFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=3,Shadow=2,Alignment=2,MarginV=110"
    )
    inputs = []
    for f in norm_files:
        inputs.extend(["-i", f])
    inputs.extend(["-i", audio_mp3])

    audio_idx = len(norm_files)
    concat_inputs = "".join(f"[{i}:v]" for i in range(len(norm_files)))
    filter_complex = (
        f"{concat_inputs}concat=n={len(norm_files)}:v=1:a=0[vcat];"
        f"[vcat]subtitles={captions_srt}:force_style='{style}'[vout]"
    )

    subprocess.run([
        "ffmpeg", "-y", *inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", f"{audio_idx}:a:0",
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4,
    ], check=True)


def upload_youtube(video_path: str, meta: dict, category_id: str) -> str:
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta["description"],
            "tags": meta.get("tags", []),
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    req = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(video_path, chunksize=-1, resumable=True),
    )
    response = None
    while response is None:
        _, response = req.next_chunk()
    return response["id"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=CHANNEL_CONFIG.keys(), default="science")
    args = parser.parse_args()

    cfg = CHANNEL_CONFIG[args.channel]
    topic = get_next_topic(args.channel, cfg)
    print(f"[{args.channel}] Topic: {topic}")

    meta = generate_script(topic, cfg)
    print(f"[{args.channel}] Title: {meta['title']}")

    asyncio.run(make_voiceover(meta["script"], cfg, "voice.mp3"))
    make_captions("voice.mp3", "captions.srt")
    queries = meta.get("video_queries", meta.get("image_queries", []))[:8]
    render_short(queries, cfg["fallback_queries"], "voice.mp3", "captions.srt", "output.mp4")

    video_id = upload_youtube("output.mp4", meta, cfg["category_id"])
    consume_topic(args.channel, topic)
    print(f"[{args.channel}] Uploaded Public: https://youtube.com/shorts/{video_id}")


if __name__ == "__main__":
    main()