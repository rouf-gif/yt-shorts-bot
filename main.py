import argparse
import asyncio
import json
import os
import subprocess
from pathlib import Path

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
MODEL_ID = "gemini-3.8-flash"

CHANNEL_CONFIG = {
    "science": {
        "niche": "mind-blowing everyday science facts",
        "voice": "en-US-ChristopherNeural",
        "category_id": "28",
        "fallback_query": "science laboratory space",
        "default_topic": "One surprising everyday science fact most people overlook",
    },
    "psychology": {
        "niche": "fascinating human psychology and brain habits",
        "voice": "en-US-AriaNeural",
        "category_id": "27",
        "fallback_query": "human brain silhouette moody",
        "default_topic": "One hidden psychological bias that shapes daily decisions",
    },
    "tech": {
        "niche": "surprising everyday technology and how devices really work",
        "voice": "en-US-AndrewNeural",
        "category_id": "28",
        "fallback_query": "circuit board technology dark",
        "default_topic": "One hidden feature inside modern smartphones most people miss",
    },
}


def peek_topic(channel: str) -> str:
    path = Path("topics.json")
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    queue = data.get(channel, [])
    return queue[0] if queue else CHANNEL_CONFIG[channel]["default_topic"]


def consume_topic(channel: str) -> None:
    path = Path("topics.json")
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    queue = data.get(channel, [])
    if queue:
        queue.pop(0)
        data[channel] = queue
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def generate_script(topic: str, cfg: dict) -> dict:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = f"""
    Write a punchy 40-second YouTube Short for a channel about {cfg["niche"]}.
    Topic: "{topic}"
    Return ONLY valid JSON with these exact keys:
    - "title": catchy title under 65 characters
    - "description": 2 short sentences + #Shorts
    - "tags": list of 6 relevant tags
    - "script": spoken narration only (85 to 105 words, strong hook in sentence 1, no stage directions, no emojis)
    - "image_queries": list of 4 short 2-word photo search phrases matching the script
    """
    resp = client.models.generate_content(
        model=MODEL_ID,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return json.loads(resp.text)


async def make_voiceover(text: str, voice: str, out_mp3: str) -> None:
    communicate = edge_tts.Communicate(text, voice, rate="+5%")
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
    for i in range(0, len(words), 3):
        chunk = words[i : i + 3]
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


def download_openverse_image(query: str, fallback_query: str, out_stem: str, used_urls: set) -> str | None:
    headers = {"User-Agent": "YTShortsBot/1.0 (https://github.com)"}
    attempts = [
        {"q": query, "license": "cc0,pdm", "page_size": 8},
        {"q": query, "license_type": "commercial", "page_size": 8},
        {"q": fallback_query, "license": "cc0,pdm", "page_size": 8},
    ]
    for params in attempts:
        try:
            r = requests.get(
                "https://api.openverse.org/v1/images/",
                headers=headers,
                params=params,
                timeout=25,
            )
            if r.status_code != 200:
                continue
        except requests.RequestException:
            continue

        for item in r.json().get("results", []):
            url = item.get("url", "")
            clean_url = url.split("?")[0].lower()
            if not url or url in used_urls:
                continue
            ext = next((e for e in (".jpg", ".jpeg", ".png", ".webp") if clean_url.endswith(e)), None)
            if not ext:
                continue
            try:
                img = requests.get(url, headers=headers, timeout=25)
                if img.status_code == 200 and len(img.content) > 20_000:
                    out_path = f"{out_stem}{ext}"
                    Path(out_path).write_bytes(img.content)
                    used_urls.add(url)
                    return out_path
            except requests.RequestException:
                continue
    return None


def render_short(queries: list[str], fallback_query: str, audio_mp3: str, captions_srt: str, out_mp4: str) -> None:
    total_dur = get_duration(audio_mp3) + 0.4
    clip_dur = total_dur / len(queries)
    frames = max(30, int(round(clip_dur * 30)))
    used_urls = set()
    norm_files = []

    for i, q in enumerate(queries):
        norm = f"norm_{i}.mp4"
        img_file = download_openverse_image(q, fallback_query, f"scene_{i}", used_urls)

        if img_file:
            vf = (
                "scale=2160:3840:force_original_aspect_ratio=increase,"
                "crop=2160:3840,"
                f"zoompan=z='min(zoom+0.0008,1.15)':d={frames}:"
                "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30"
            )
            subprocess.run([
                "ffmpeg", "-y", "-i", img_file,
                "-vf", vf, "-t", f"{clip_dur:.2f}",
                "-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", norm,
            ], check=True)
        else:
            subprocess.run([
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"color=c=#0f172a:s=1080x1920:r=30:d={clip_dur:.2f}",
                "-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", norm,
            ], check=True)

        norm_files.append(norm)

    Path("concat.txt").write_text(
        "\n".join(f"file '{f}'" for f in norm_files), encoding="utf-8"
    )
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt", "-c", "copy", "visual.mp4",
    ], check=True)

    style = (
        "FontName=DejaVu Sans,FontSize=18,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=70"
    )
    subprocess.run([
        "ffmpeg", "-y", "-i", "visual.mp4", "-i", audio_mp3,
        "-vf", f"subtitles={captions_srt}:force_style='{style}'",
        "-map", "0:v:0", "-map", "1:a:0",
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
            "privacyStatus": "unlisted",  # Switch to "public" after reviewing your first uploads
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
    topic = peek_topic(args.channel)
    print(f"[{args.channel}] Topic: {topic}")

    meta = generate_script(topic, cfg)
    print(f"[{args.channel}] Title: {meta['title']}")

    asyncio.run(make_voiceover(meta["script"], cfg["voice"], "voice.mp3"))
    make_captions("voice.mp3", "captions.srt")
    render_short(meta["image_queries"][:4], cfg["fallback_query"], "voice.mp3", "captions.srt", "output.mp4")

    video_id = upload_youtube("output.mp4", meta, cfg["category_id"])
    consume_topic(args.channel)
    print(f"[{args.channel}] Uploaded Unlisted: https://youtube.com/shorts/{video_id}")


if __name__ == "__main__":
    main()