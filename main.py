import argparse
import asyncio
import html
import json
import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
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
MODEL_CANDIDATES = ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"]
USER_AGENT = "YTShortsBot/1.0 (https://github.com/rouf-gif/yt-shorts-bot)"

# Strict metadata blocklist to reject nudity, adult, swimwear, medical, anatomical, or art-nude clips
UNSAFE_METADATA_PATTERN = re.compile(
    r"\b("
    r"nude|nudity|naked|sex|sexual|erotic|porn|pornograph\w*|nsfw|adult|xxx|fetish|bdsm|"
    r"breast\w*|nipple\w*|genital\w*|vulva|vagina|penis|butt\w*|crotch|groin|topless|bare|"
    r"bikini|lingerie|underwear|swimsuit|swimwear|undress\w*|strip\w*|bath\w*|shower\w*|beach|"
    r"anatom\w*|medical|surg\w*|autopsy|corpse|cadaver|blood|gore|wound|injury|childbirth|"
    r"birth|pregnan\w*|massage|sensual|kiss\w*|intimate|boudoir|playboy|pinup|burlesque|"
    r"statue|sculpture|venus|painting|torso|belly|dancer|model|fashion|bedroom|bed|skin|"
    r"violen\w*|weapon\w*|gun\w*|suicide|self-harm|drug\w*|cocaine|heroin"
    r")\b",
    re.IGNORECASE,
)

# Filter out tragedies, crime, war, or politics from live trend feeds before scripting comedy
UNSAFE_TREND_PATTERN = re.compile(
    r"\b("
    r"murder|killed|killing|dead|death|died|shooting|shooter|massacre|terror\w*|bomb\w*|"
    r"war|invasion|airstrike|missile|earthquake|tsunami|crash|disaster|casualt\w*|victim\w*|"
    r"rape|assault|abuse|arrest\w*|prison|murderer|traffick\w*|overdose|cancer|disease|"
    r"election|trump|biden|parliament|senate|congress|protest|riot|scandal|lawsuit"
    r")\b",
    re.IGNORECASE,
)

CHANNEL_CONFIG = {
    "science": {
        "brand_handle": "@retrorelieved-o8o",
        "series_name": "Weird Science",
        "niche": "mind-blowing, hilarious, 100% family-friendly science, space, and nature discoveries",
        "roast_angle": "playfully roast how ridiculous nature, space, and physics are using super simple analogies",
        "voice": "en-US-ChristopherNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-US&gl=US&ceid=US:en",
            "https://trends.google.com/trending/rss?geo=US",
        ],
        "fallback_queries": ["earth from space", "solar flare", "mars rover", "aurora borealis", "ocean waves", "lightning storm"],
    },
    "tech": {
        "brand_handle": "@CircuitPulse",
        "series_name": "Tech Secret",
        "niche": "jaw-dropping, hilarious, 100% family-friendly AI, gadget, app, and engineering breakthroughs",
        "roast_angle": "playfully roast our everyday phone habits and wild engineering tricks hidden in modern tech using plain English",
        "voice": "en-US-AndrewNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en",
            "https://trends.google.com/trending/rss?geo=US",
        ],
        "fallback_queries": ["rocket launch", "satellite orbit", "mars rover", "space station", "computer circuit", "earth from space"],
    },
    "doomsday": {
        "brand_handle": "@DoomsdayOops",
        "series_name": "What If Disaster",
        "niche": "wild, hilarious, 100% family-friendly hypothetical cosmic and Earth disaster what-if scenarios",
        "roast_angle": "playfully narrate absurd science-backed what-if disasters using simple everyday comparisons",
        "voice": "en-US-ChristopherNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [],
        "fallback_queries": ["earth from space", "solar flare", "asteroid space", "lightning storm", "volcano lava", "ocean waves"],
    },
    "yelpaliens": {
        "brand_handle": "@YelpForAliens",
        "series_name": "Planet Review",
        "niche": "hilarious, 100% family-friendly 1-star vacation reviews of real extreme exoplanets and moons",
        "roast_angle": "roast real exoplanets like an angry tourist leaving a 1-star review about terrible weather and gravity",
        "voice": "en-US-GuyNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/search?q=exoplanet+OR+NASA+planet+discovery&hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["space nebula", "mars rover", "solar flare", "earth from space", "night sky", "satellite orbit"],
    },
    "thalasso": {
        "brand_handle": "@ThalassoFreak",
        "series_name": "Deep Sea Log",
        "niche": "jaw-dropping, funny, 100% family-friendly mysteries of the deep ocean abyss and bizarre marine physics",
        "roast_angle": "playfully roast how terrifying and unhinged deep ocean creatures and water pressure are",
        "voice": "en-US-EricNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [],
        "fallback_queries": ["ocean waves", "underwater ocean", "coral reef", "earth timelapse", "clouds timelapse", "lightning storm"],
    },
    "skybroke": {
        "brand_handle": "@SkyBrokeAgain",
        "series_name": "Sky Glitch",
        "niche": "wild, hilarious, 100% family-friendly extreme weather events and bizarre real atmospheric phenomena",
        "roast_angle": "roast extreme real weather like Earth's sky engine is buggy and needs a software patch",
        "voice": "en-US-AndrewNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/search?q=rare+weather+phenomenon+OR+aurora+OR+solar+storm&hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["lightning storm", "aurora borealis", "clouds timelapse", "solar flare", "ocean waves", "earth from space"],
    },
    "secrettap": {
        "brand_handle": "@SecretTapClub",
        "series_name": "Hidden Setting",
        "niche": "useful, hilarious, 100% family-friendly hidden smartphone, Android, iPhone, and OS tricks",
        "roast_angle": "playfully roast how people miss obvious phone settings that save battery, storage, and time",
        "voice": "en-US-AndrewNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["computer circuit", "neon lights", "city lights night", "server room", "digital clock", "satellite orbit"],
    },
    "botjob": {
        "brand_handle": "@BotTookMyJob-p9x",
        "series_name": "AI Takeover",
        "niche": "jaw-dropping, hilarious, 100% family-friendly AI tools, robotics, and future tech breakthroughs",
        "roast_angle": "playfully joke about robots outperforming humans at everyday chores and office work",
        "voice": "en-US-BrianNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/search?q=artificial+intelligence+OR+robotics&hl=en-US&gl=US&ceid=US:en",
            "https://trends.google.com/trending/rss?geo=US",
        ],
        "fallback_queries": ["robot arm", "rocket launch", "space station", "computer circuit", "mars rover", "satellite orbit"],
    },
    "nottodayscammer": {
        "brand_handle": "@NotTodayScammer-t1t",
        "series_name": "Scam Alert",
        "niche": "fast, clear, 100% family-friendly digital privacy tips and how to spot everyday online scams",
        "roast_angle": "roast sneaky digital traps and show the exact dead giveaway that exposes them in 2 seconds",
        "voice": "en-US-EricNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "28",
        "trend_feeds": [
            "https://news.google.com/rss/search?q=cybersecurity+OR+phishing+scam&hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["city lights night", "computer circuit", "satellite orbit", "earth from space", "server room", "city traffic"],
    },
    "timewarp": {
        "brand_handle": "@TimeWarpChaos-k7y",
        "series_name": "Absurd History",
        "niche": "wild, hilarious, 100% family-friendly true historical blunders and bizarre real events",
        "roast_angle": "narrate absurd real historical mistakes like gossip about people who had zero common sense",
        "voice": "en-GB-RyanNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [
            "https://news.google.com/rss/search?q=archaeology+OR+ancient+discovery&hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["clock gears", "clouds timelapse", "ocean waves", "earth timelapse", "mountain landscape", "night sky"],
    },
    "mapglitch": {
        "brand_handle": "@GlitchW-x9f",
        "series_name": "Map Glitch",
        "niche": "mind-bending, funny, 100% family-friendly strange international borders, islands, and geography quirks",
        "roast_angle": "playfully roast whoever drew the world map while explaining wild real geography facts",
        "voice": "en-US-GuyNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [],
        "fallback_queries": ["earth from space", "earth timelapse", "ocean waves", "mountain landscape", "city traffic", "clouds timelapse"],
    },
    "oopsinvent": {
        "brand_handle": "@OopsIInvented",
        "series_name": "Accidental Genius",
        "niche": "hilarious, 100% family-friendly stories of famous everyday inventions created purely by mistake",
        "roast_angle": "playfully celebrate clumsy accidents that accidentally made inventors rich and changed the world",
        "voice": "en-US-JennyNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [],
        "fallback_queries": ["clock gears", "computer circuit", "rocket launch", "aurora borealis", "solar flare", "city lights night"],
    },
    "illegalwhy": {
        "brand_handle": "@ButWhy-w9x",
        "series_name": "Weird Law",
        "niche": "funny, lighthearted, 100% family-friendly bizarre real laws and quirky local rules around the world",
        "roast_angle": "playfully joke about the absurd backstory behind harmless, weird real laws still on the books",
        "voice": "en-US-AriaNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "23",
        "trend_feeds": [],
        "fallback_queries": ["city traffic", "city lights night", "clock gears", "earth timelapse", "clouds timelapse", "ocean waves"],
    },
    "carthypnosis": {
        "brand_handle": "@CartHypnosis",
        "series_name": "Store Trap",
        "niche": "clever, hilarious, 100% family-friendly supermarket layouts, pricing psychology, and everyday shopping tricks",
        "roast_angle": "playfully expose how stores trick shoppers into buying extra snacks without noticing",
        "voice": "en-US-SteffanNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["city traffic", "city lights night", "clock gears", "clouds timelapse", "earth timelapse", "neon lights"],
    },
    "sneakybillions": {
        "brand_handle": "@SneakyBillions-g1u",
        "series_name": "Profit Secret",
        "niche": "eye-opening, funny, 100% family-friendly explanations of how famous business models actually make money",
        "roast_angle": "break down sneaky pricing and business models with sharp, simple everyday analogies",
        "voice": "en-US-AndrewNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["city lights night", "earth from space", "rocket launch", "clock gears", "city traffic", "satellite orbit"],
    },
    "fumbled": {
        "brand_handle": "@FumbledTheBagHQ",
        "series_name": "Billion Oops",
        "niche": "hilarious, 100% family-friendly stories of famous companies rejecting deals later worth billions",
        "roast_angle": "playfully roast the worst business decisions in history like a sports commentator watching a fumble",
        "voice": "en-US-ChristopherNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [
            "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en",
        ],
        "fallback_queries": ["city traffic", "clock gears", "lightning storm", "city lights night", "rocket launch", "clouds timelapse"],
    },
    "pricetagroast": {
        "brand_handle": "@PriceTagRoast",
        "series_name": "Markup Check",
        "niche": "funny, eye-opening, 100% family-friendly comparisons of luxury markups versus everyday items",
        "roast_angle": "playfully roast ridiculous designer markups and explain what you actually pay for",
        "voice": "en-US-MichelleNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [],
        "fallback_queries": ["city lights night", "clock gears", "earth timelapse", "aurora borealis", "ocean waves", "clouds timelapse"],
    },
    "iqtrapdoor": {
        "brand_handle": "@IQTrapDoor",
        "series_name": "30-Sec Riddle",
        "niche": "fast, hilarious, 100% family-friendly lateral-thinking logic riddles with a twist answer at the end",
        "roast_angle": "tease viewers who blurt out the obvious wrong answer before dropping the clever solution",
        "voice": "en-US-RogerNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "24",
        "trend_feeds": [],
        "fallback_queries": ["clock gears", "lightning storm", "aurora borealis", "night sky", "earth from space", "city lights night"],
    },
    "brainmeltmath": {
        "brand_handle": "@BrainMeltMath",
        "series_name": "Math Paradox",
        "niche": "mind-bending, funny, 100% family-friendly probability paradoxes and everyday number illusions",
        "roast_angle": "playfully roast how badly human intuition fails at simple math puzzles using fun examples",
        "voice": "en-US-BrianNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [],
        "fallback_queries": ["earth from space", "clock gears", "solar flare", "aurora borealis", "satellite orbit", "night sky"],
    },
    "liesbelieved": {
        "brand_handle": "@Lies-l2l",
        "series_name": "Myth Busted",
        "niche": "funny, relatable, 100% family-friendly everyday childhood and internet myths debunked fast",
        "roast_angle": "playfully roast the fake facts everyone confidently repeats without ever checking",
        "voice": "en-US-JennyNeural",
        "rate": "+7%",
        "pitch": "+0Hz",
        "category_id": "27",
        "trend_feeds": [],
        "fallback_queries": ["ocean waves", "lightning storm", "earth from space", "clouds timelapse", "clock gears", "mars rover"],
    },
    "viralalarm": {
        "brand_handle": "@ViralAlarm-d2s",
        "series_name": "Trend Watch",
        "niche": "hilarious, clean, 100% family-friendly 30-second comedy breakdowns of today's biggest safe viral trends",
        "roast_angle": "react to today's cleanest trending search spike like a witty friend explaining why everyone is talking about it",
        "voice": "en-US-GuyNeural",
        "rate": "+8%",
        "pitch": "+0Hz",
        "category_id": "24",
        "trend_feeds": [
            "https://trends.google.com/trending/rss?geo=US",
            "https://trends.google.com/trending/rss?geo=IN",
        ],
        "fallback_queries": ["city lights night", "rocket launch", "lightning storm", "earth from space", "aurora borealis", "city traffic"],
    },
}


def parse_json_response(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object from Gemini")
    return data


def call_gemini_json(prompt: str, required_keys: list[str]) -> dict:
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
                data = parse_json_response(resp.text)
                missing = [k for k in required_keys if k not in data or data.get(k) in (None, "", [])]
                if missing:
                    raise ValueError(f"Missing required keys: {missing}")
                return data
            except Exception as e:
                last_err = e
                wait = 15 * attempt
                print(f"[Gemini] {model_id} attempt {attempt}/3 failed: {e}")
                if attempt < 3:
                    print(f"[Gemini] Waiting {wait}s before retry...")
                    time.sleep(wait)
        print(f"[Gemini] Switching to fallback model after {model_id} failed...")
    raise RuntimeError(f"All Gemini models failed after retries: {last_err}")


def clean_html_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_live_trend_candidates(feed_urls: list[str], limit: int = 24) -> list[str]:
    candidates = []
    seen = set()
    for url in feed_urls:
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.content)
        except Exception as e:
            print(f"[Trends] Could not fetch {url}: {e}")
            continue

        for item in root.findall(".//item"):
            title = clean_html_text(item.findtext("title") or "")
            if not title:
                continue
            extra_bits = []
            for child in item.iter():
                tag = child.tag.lower()
                if tag.endswith("approx_traffic") and child.text:
                    extra_bits.append(f"Search Volume: {child.text.strip()}")
                elif tag.endswith("news_item_title") and child.text:
                    extra_bits.append(clean_html_text(child.text))
            desc = clean_html_text(item.findtext("description") or "")
            if desc and desc.lower() not in title.lower():
                extra_bits.append(desc[:180])

            entry = f"{title} — {' | '.join(extra_bits[:2])}" if extra_bits else title
            if UNSAFE_METADATA_PATTERN.search(entry) or UNSAFE_TREND_PATTERN.search(entry):
                continue
            key = title.lower()
            if key not in seen:
                seen.add(key)
                candidates.append(entry[:260])
            if len(candidates) >= limit:
                return candidates
    return candidates


def pick_live_trend_topic(channel: str, cfg: dict, used_topics: list[str]) -> tuple[str | None, str]:
    feeds = cfg.get("trend_feeds") or []
    if not feeds:
        return None, ""
    candidates = fetch_live_trend_candidates(feeds)
    if not candidates:
        return None, ""

    headlines_blob = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(candidates))
    avoid_list = "\n".join(f"- {t}" for t in used_topics[-60:]) if used_topics else "None yet"

    prompt = f"""
    You are a viral YouTube Shorts producer for {cfg["brand_handle"]} ({cfg["niche"]}).
    Review today's live trending topics and news headlines below:
    {headlines_blob}

    Already covered (do NOT repeat):
    {avoid_list}

    Task:
    - Pick the SINGLE best, genuinely relevant headline that fits {cfg["niche"]}, is 100% G/PG family-safe (no tragedies, politics, crime, medical/body topics, or celebrity drama), and can be turned into a hilarious, crystal-clear 30-second Short with massive viral appeal.
    - If NONE of the headlines clearly fit this niche safely, set "found": false.

    Return ONLY valid JSON:
    - "found": true or false
    - "topic": punchy curiosity-gap episode angle under 14 words based strictly on the chosen headline (or "none" if found is false)
    - "trend_context": 2 short factual sentences summarizing ONLY what the headline states so the script stays accurate (or "none" if found is false)
    """
    try:
        res = call_gemini_json(prompt, ["topic", "trend_context"])
        if res.get("found") is True and res.get("topic", "").lower() != "none":
            return res["topic"].strip(), res["trend_context"].strip()
    except Exception as e:
        print(f"[Trends] Trend selection skipped, falling back to evergreen queue: {e}")
    return None, ""


def extract_sample_frames(video_path: str, timestamps: list[float]) -> list[bytes]:
    frames = []
    for idx, ts in enumerate(timestamps):
        tmp_jpg = f"safety_frame_{os.getpid()}_{idx}.jpg"
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-ss", f"{max(0.0, ts):.2f}", "-i", video_path,
                    "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "4", tmp_jpg,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            p = Path(tmp_jpg)
            if p.exists() and p.stat().st_size > 500:
                frames.append(p.read_bytes())
        except Exception:
            pass
        finally:
            Path(tmp_jpg).unlink(missing_ok=True)
    return frames


def check_youtube_policy_safety(frames: list[bytes], text_context: str = "") -> tuple[bool, str]:
    """Fail-closed Gemini Vision safety gate enforcing strict YouTube Community Guidelines."""
    if not frames:
        return False, "No video frames could be extracted for safety verification"

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = f"""
    You are an ultra-strict YouTube Community Guidelines and Advertiser-Friendly safety moderator.
    Inspect EVERY provided video frame (and any text below) carefully.

    Set "safe": false if ANY frame or text contains or even slightly hints at:
    - Any nudity, partial nudity, bare torsos/chests, exposed skin, underwear, lingerie, swimwear/bikinis, or suggestive poses (including nude statues, paintings, or vintage footage)
    - Medical, surgical, anatomical, graphic, or disturbing body imagery
    - Sexual, romantic, or adult themes, or anything that could trigger a YouTube strike or 18+ age-restriction
    - Gore, blood, violence, weapons, self-harm, illegal drugs, hate symbols, harassment, or profanity

    Set "safe": true ONLY if EVERY frame and all text are 100% G/PG rated, completely clean, and safe for all ages on YouTube.

    {text_context}

    Return ONLY valid JSON:
    {{"safe": true or false, "reason": "short explanation"}}
    """
    parts = [prompt] + [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in frames]

    for model_id in MODEL_CANDIDATES:
        for attempt in range(1, 3):
            try:
                resp = client.models.generate_content(
                    model=model_id,
                    contents=parts,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                if not resp.text:
                    return False, "Blocked by Gemini safety filter (empty response)"
                data = parse_json_response(resp.text)
                is_safe = data.get("safe") is True
                reason = str(data.get("reason", "No reason provided"))
                return is_safe, reason
            except Exception as e:
                msg = str(e).lower()
                if any(k in msg for k in ("safety", "blocked", "prohibited", "harm")):
                    return False, f"Blocked by safety filter: {e}"
                print(f"[SafetyGate] {model_id} attempt {attempt}/2 error: {e}")
                if attempt < 2:
                    time.sleep(8)
    return False, "Safety check could not be completed (failing closed)"


def is_clip_youtube_safe(video_path: str, sample_count: int = 5) -> bool:
    try:
        dur = get_duration(video_path)
    except Exception:
        return False
    timestamps = [(i + 0.5) / sample_count * dur for i in range(sample_count)]
    frames = extract_sample_frames(video_path, timestamps)
    safe, reason = check_youtube_policy_safety(frames)
    if not safe:
        print(f"  [REJECTED CLIP] {video_path}: {reason}")
    return safe


def audit_final_video_safety(video_path: str, meta: dict) -> None:
    dur = get_duration(video_path)
    timestamps = [(i + 0.5) / 12.0 * dur for i in range(12)]
    frames = extract_sample_frames(video_path, timestamps)
    text_context = (
        f"Title: {meta.get('title', '')}\n"
        f"Hook Banner: {meta.get('hook_banner', '')}\n"
        f"Description: {meta.get('description', '')}\n"
        f"Pinned Comment: {meta.get('pinned_comment', '')}\n"
        f"Script: {meta.get('script', '')}"
    )
    safe, reason = check_youtube_policy_safety(frames, text_context)
    if not safe:
        raise RuntimeError(f"UPLOAD ABORTED — Final YouTube Policy Safety Gate rejected video: {reason}")
    print(f"[SafetyGate] Final video PASSED YouTube policy audit: {reason}")


def load_topics_data() -> dict:
    path = Path("topics.json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_topics_data(data: dict) -> None:
    Path("topics.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_episode_number(channel: str) -> int:
    data = load_topics_data()
    counts = data.get("episode_counts", {})
    if channel in counts:
        return int(counts[channel])
    used = data.get("used", {}).get(channel, [])
    return len(used) + 1


def refill_topics(channel: str, cfg: dict, used_topics: list[str]) -> list[str]:
    avoid_list = "\n".join(f"- {t}" for t in used_topics[-60:]) if used_topics else "None yet"
    prompt = f"""
    Generate 15 binge-worthy, hilarious, mass-appeal, 100% YouTube-safe Shorts episode ideas for "{cfg["series_name"]}" ({cfg["niche"]}).
    Comedy style: {cfg["roast_angle"]}.

    RULES:
    - Broad mass appeal: everyday topics millions instantly relate to.
    - Strictly G/PG and Advertiser-Friendly: NO sexual, romantic, anatomical, medical, body-part, violence, self-harm, drug, or political topics.
    - Instantly understandable in 2 seconds. Zero jargon.
    - Each topic must be 1 curiosity-gap sentence under 12 words.
    - Do NOT repeat or closely paraphrase any of these already-used topics:
    {avoid_list}

    Return ONLY valid JSON with this exact key:
    - "topics": list of 15 topic strings
    """
    new_topics = call_gemini_json(prompt, ["topics"]).get("topics", [])
    used_lower = {t.strip().lower() for t in used_topics}
    return [t.strip() for t in new_topics if isinstance(t, str) and t.strip() and t.strip().lower() not in used_lower]


def get_next_topic(channel: str, cfg: dict) -> tuple[str, str, bool]:
    """Returns (topic, trend_context, used_evergreen_queue)."""
    data = load_topics_data()
    used = data.setdefault("used", {}).setdefault(channel, [])

    trend_topic, trend_context = pick_live_trend_topic(channel, cfg, used)
    if trend_topic:
        print(f"[{channel}] Live Trend Selected: {trend_topic}")
        return trend_topic, trend_context, False

    queue = data.get(channel, [])
    if not queue:
        print(f"[{channel}] No live trend matched — refilling evergreen topics...")
        queue = refill_topics(channel, cfg, used)
        if not queue:
            raise RuntimeError(f"Gemini failed to generate fresh topics for {channel}")
        data[channel] = queue
        save_topics_data(data)

    return queue[0], "", True


def consume_topic(channel: str, topic: str, episode_num: int, used_queue: bool) -> None:
    data = load_topics_data()
    if used_queue:
        queue = data.get(channel, [])
        if queue:
            queue.pop(0)
        data[channel] = queue

    used = data.setdefault("used", {}).setdefault(channel, [])
    if topic not in used:
        used.append(topic)

    data.setdefault("episode_counts", {})[channel] = episode_num + 1
    save_topics_data(data)


def generate_script(topic: str, trend_context: str, cfg: dict, episode_num: int) -> dict:
    context_block = (
        f"Verified Live Trend Context (stick strictly to these facts—do NOT invent fake breaking news):\n{trend_context}\n"
        if trend_context
        else ""
    )
    prompt = f"""
    Write a viral, hilarious, crystal-clear 30-second YouTube Short for "{cfg["series_name"]} #{episode_num}" on {cfg["brand_handle"]} ({cfg["niche"]}).
    Comedy style: {cfg["roast_angle"]}.
    Topic: "{topic}"
    {context_block}

    VIRAL RETENTION, SUBSCRIBER CTA & YOUTUBE SAFETY RULES:
    1. 100% YOUTUBE SAFE: Strictly G/PG and Advertiser-Friendly. ZERO profanity, ZERO sexual or body-part jokes, ZERO medical claims, ZERO hate speech or mean harassment.
    2. 1.5-SECOND SCROLL-STOP HOOK (Sentence 1, max 9 words): Open with a bold, funny, crystal-clear callout or trend hook so nobody swipes away. Never start with "Did you know", "Have you ever", or "Here is".
    3. SUPER EASY TO UNDERSTAND: Simple 6th-grade English, zero jargon, one crystal-clear story. Escalate every 2 sentences with a sharp joke or absurd everyday comparison.
    4. CREATOR-STYLE SPOKEN SUBSCRIBE CTA + PUNCHLINE: In the final 2 sentences, weave ONE fast, funny, non-needy 1-second subscribe roast (like "Hit subscribe before your brain deletes this" or "Subscribe so you sound smarter than your group chat tomorrow") followed immediately by a killer closing punchline that ties back to the hook. Never say boring phrases like "please like, share, and subscribe".
    5. SWEET-SPOT LENGTH: Spoken narration ONLY. Strictly 80 to 95 words total (~30 seconds). Short, clean sentences with periods. NO stage directions, NO hashtags, NO emojis.
    6. HOOK BANNER: Punchy 3-to-5 word ALL-CAPS headline for the first 3 seconds.
    7. COMMENT BAIT: 1 funny debate/confession question for "pinned_comment" that sparks replies.
    8. ULTRA-CLEAN VIDEO QUERIES: ONLY use 2-word phrases for space, nature, weather, landscapes, machines, cities, clocks, or electronics (e.g. "earth space", "rocket launch", "ocean waves", "city traffic", "lightning storm", "clock gears", "computer circuit"). NEVER query people, human bodies, faces, art, statues, bedrooms, bathrooms, beaches, swimwear, or medical scenes.

    Return ONLY valid JSON with these exact keys:
    - "title": curiosity-gap, funny, family-safe title under 46 characters (do not include episode number)
    - "hook_banner": 3-to-5 word ALL-CAPS hook text for the first 3 seconds
    - "pinned_comment": 1 funny, debate-starting question to pin in comments
    - "description": 2 witty family-safe sentences + 1 fun line inviting viewers to subscribe for tomorrow's episode + 3 relevant hashtags including #Shorts
    - "tags": list of 8 high-search relevant tags
    - "script": the spoken narration
    - "video_queries": list of 8 safe 2-word filmable scenery/space/object/tech video search phrases
    """
    return call_gemini_json(
        prompt,
        ["title", "hook_banner", "pinned_comment", "description", "script", "video_queries"],
    )


def get_duration(media_path: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", media_path,
    ]).decode().strip()
    return float(out)


async def make_voiceover(text: str, cfg: dict, out_mp3: str) -> None:
    raw_mp3 = "raw_voice.mp3"
    last_err = None
    for attempt in range(1, 4):
        try:
            communicate = edge_tts.Communicate(
                text,
                cfg["voice"],
                rate=cfg.get("rate", "+7%"),
                pitch=cfg.get("pitch", "+0Hz"),
            )
            await communicate.save(raw_mp3)
            if Path(raw_mp3).exists() and Path(raw_mp3).stat().st_size > 10_000:
                break
            raise RuntimeError("Generated voiceover file was empty")
        except Exception as e:
            last_err = e
            print(f"[TTS] Attempt {attempt}/3 failed: {e}")
            if attempt < 3:
                await asyncio.sleep(5 * attempt)
    else:
        raise RuntimeError(f"Edge-TTS failed after 3 attempts: {last_err}")

    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", raw_mp3,
                "-af", (
                    "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB:"
                    "stop_periods=-1:stop_duration=0.30:stop_threshold=-45dB,"
                    "acompressor=threshold=-18dB:ratio=3:attack=10:release=100,"
                    "loudnorm=I=-14:TP=-1.5:LRA=11"
                ),
                "-c:a", "libmp3lame", "-b:a", "192k", out_mp3,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        if not Path(out_mp3).exists() or get_duration(out_mp3) < 8.0:
            shutil.copyfile(raw_mp3, out_mp3)
    except Exception:
        shutil.copyfile(raw_mp3, out_mp3)


def fmt_ass_ts(sec: float) -> str:
    cs = max(0, int(round(sec * 100)))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def make_viral_captions(
    audio_path: str,
    hook_banner: str,
    brand_handle: str,
    episode_num: int,
    out_ass: str,
) -> None:
    audio_dur = get_duration(audio_path)
    model = WhisperModel("tiny", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_path, word_timestamps=True)
    words = [w for seg in segments if seg.words for w in seg.words]
    if not words:
        raise RuntimeError("Whisper produced no words from voiceover")

    chunks = []
    current = []
    for w in words:
        current.append(w)
        token = w.word.strip()
        if len(current) >= 3 or token.endswith((".", "?", "!", ",")):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)

    # Sync the red Subscribe pill to the exact spoken "subscribe" cue if detected
    sub_trigger = max(3.5, audio_dur - 4.0)
    for w in words:
        if "subscrib" in w.word.lower():
            sub_trigger = max(3.5, float(w.start) - 0.15)
            break

    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,DejaVu Sans,74,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,2,70,70,520,1
Style: Hook,DejaVu Sans,64,&H00FFFFFF,&H00FFFFFF,&H002020E0,&H002020E0,-1,0,0,0,100,100,1,0,3,18,0,8,90,90,245,1
Style: Brand,DejaVu Sans,34,&H28FFFFFF,&H28FFFFFF,&H60000000,&H80000000,-1,0,0,0,100,100,2,0,1,4,0,8,70,70,150,1
Style: SubCTA,DejaVu Sans,42,&H00FFFFFF,&H00FFFFFF,&H001818D8,&H001818D8,-1,0,0,0,100,100,1,0,3,14,0,2,90,90,370,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    end_ts = fmt_ass_ts(audio_dur + 0.15)

    brand_label = ass_escape(f"{brand_handle}  •  EP #{episode_num}").upper()
    events.append(f"Dialogue: 1,0:00:00.00,{end_ts},Brand,,0,0,0,,{brand_label}")

    banner_clean = ass_escape(hook_banner).upper()[:42]
    if banner_clean:
        events.append(f"Dialogue: 2,0:00:00.00,0:00:03.20,Hook,,0,0,0,,{banner_clean}")

    cta_label = ass_escape(f"SUBSCRIBE FOR EP #{episode_num + 1}")
    events.append(f"Dialogue: 2,{fmt_ass_ts(sub_trigger)},{end_ts},SubCTA,,0,0,0,,{cta_label}")

    for c_idx, chunk in enumerate(chunks):
        next_chunk_start = chunks[c_idx + 1][0].start if c_idx + 1 < len(chunks) else None
        tokens = [ass_escape(w.word).upper() for w in chunk]

        for w_idx, w in enumerate(chunk):
            start = max(0.0, float(w.start))
            if w_idx + 1 < len(chunk):
                end = float(chunk[w_idx + 1].start)
            else:
                end = float(w.end)
                if next_chunk_start is not None and end > next_chunk_start:
                    end = float(next_chunk_start)

            if end <= start + 0.04:
                end = start + 0.08

            styled_parts = []
            for j, tok in enumerate(tokens):
                if j == w_idx:
                    styled_parts.append(r"{\c&H0000FFFF&\fscx108\fscy108}" + tok + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    styled_parts.append(tok)

            line_text = " ".join(styled_parts)
            events.append(f"Dialogue: 0,{fmt_ass_ts(start)},{fmt_ass_ts(end)},Caption,,0,0,0,,{line_text}")

    Path(out_ass).write_text(header + "\n".join(events) + "\n", encoding="utf-8")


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
        meta_item = (item.get("data") or [{}])[0]
        nasa_id = meta_item.get("nasa_id")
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
            if is_clip_youtube_safe(out_path, sample_count=3):
                return out_path
            Path(out_path).unlink(missing_ok=True)
    return None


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
                "gsrlimit": 10,
                "prop": "imageinfo|categories",
                "cllimit": 30,
                "iiprop": "url|size|mime|extmetadata",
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

        extmeta = info.get("extmetadata") or {}
        cats = " ".join(c.get("title", "") for c in page.get("categories", []))
        desc = str((extmeta.get("ImageDescription") or {}).get("value", ""))
        meta_blob = f"{page.get('title', '')} {url} {cats} {desc}"
        if UNSAFE_METADATA_PATTERN.search(meta_blob):
            print(f"  [BLOCKED METADATA] {page.get('title', url)}")
            used_ids.add(url)
            continue

        ext = ".webm" if "webm" in mime or url.lower().endswith(".webm") else ".ogv"
        out_path = f"{out_stem}{ext}"
        if download_file(url, out_path):
            used_ids.add(url)
            if is_clip_youtube_safe(out_path, sample_count=5):
                return out_path
            Path(out_path).unlink(missing_ok=True)
    return None


def fetch_broll_clip(query: str, fallbacks: list[str], out_stem: str, used_ids: set) -> str | None:
    candidates = []
    if query and not UNSAFE_METADATA_PATTERN.search(query):
        candidates.append(query.strip())
    candidates.extend(fallbacks)

    fetchers = [
        ("NASA", fetch_nasa_video),
        ("Wikimedia", fetch_wikimedia_video),
    ]
    for q in candidates:
        for label, fn in fetchers:
            path = fn(q, out_stem, used_ids)
            if path:
                print(f"  [{label} SAFE] {q} -> {path}")
                return path
    return None


def render_short(queries: list[str], fallbacks: list[str], audio_mp3: str, captions_ass: str, out_mp4: str) -> None:
    total_dur = get_duration(audio_mp3) + 0.15
    used_ids = set()

    search_list = (queries if queries else fallbacks)[:8]
    raw_clips = [fetch_broll_clip(q, fallbacks, f"raw_{i}", used_ids) for i, q in enumerate(search_list)]
    valid_clips = [c for c in raw_clips if c]
    if not valid_clips:
        raise RuntimeError("No verified YouTube-safe video clips downloaded — aborting upload.")

    segment_count = max(8, len(search_list))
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
            scale_expr = "scale=1188:2112:force_original_aspect_ratio=increase,crop=1080:1920"
        else:
            scale_expr = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"

        vf = f"{scale_expr},eq=contrast=1.08:saturation=1.18:brightness=-0.03,vignette=PI/5,fps=30,setsar=1"

        subprocess.run([
            "ffmpeg", "-y", *input_args,
            "-vf", vf,
            "-an", "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-video_track_timescale", "30000", norm,
        ], check=True)
        norm_files.append(norm)

    inputs = []
    for f in norm_files:
        inputs.extend(["-i", f])
    inputs.extend(["-i", audio_mp3])

    audio_idx = len(norm_files)
    concat_inputs = "".join(f"[{i}:v]" for i in range(len(norm_files)))
    filter_parts = [
        f"{concat_inputs}concat=n={len(norm_files)}:v=1:a=0[vcat]",
        f"[vcat]ass={captions_ass}[vout]",
    ]

    bgm_path = Path("bgm.mp3")
    if bgm_path.exists() and bgm_path.stat().st_size > 10_000:
        bgm_idx = audio_idx + 1
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        filter_parts.append(f"[{bgm_idx}:a]volume=0.10[bgm]")
        filter_parts.append(f"[{audio_idx}:a][bgm]amix=inputs=2:duration=first:dropout_transition=1[aout]")
        audio_map = "[aout]"
    else:
        audio_map = f"{audio_idx}:a:0"

    subprocess.run([
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]", "-map", audio_map,
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", out_mp4,
    ], check=True)


def upload_youtube(video_path: str, meta: dict, cfg: dict, episode_num: int) -> str:
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    series_tag = f"({cfg['series_name']} #{episode_num})"
    base_title = meta["title"].strip()
    full_title = f"{base_title} {series_tag}" if series_tag.lower() not in base_title.lower() else base_title

    pinned_q = meta.get("pinned_comment", "").strip()
    full_description = meta["description"].strip()
    if pinned_q and pinned_q not in full_description:
        full_description = f"{full_description}\n\n{pinned_q}"

    body = {
        "snippet": {
            "title": full_title[:100],
            "description": full_description,
            "tags": meta.get("tags", []),
            "categoryId": cfg["category_id"],
        },
        "status": {
            "privacyStatus": "unlisted",
            "selfDeclaredMadeForKids": False,
        },
    }

    last_err = None
    for attempt in range(1, 4):
        try:
            req = youtube.videos().insert(
                part="snippet,status",
                body=body,
                media_body=MediaFileUpload(video_path, chunksize=-1, resumable=True),
            )
            response = None
            while response is None:
                _, response = req.next_chunk()
            return response["id"]
        except Exception as e:
            last_err = e
            print(f"[YouTube] Upload attempt {attempt}/3 failed: {e}")
            if attempt < 3:
                time.sleep(15 * attempt)
    raise RuntimeError(f"YouTube upload failed after 3 attempts: {last_err}")


def cleanup_temp_files() -> None:
    patterns = ["raw_*", "norm_*.mp4", "safety_frame_*.jpg", "raw_voice.mp3", "voice.mp3", "captions.ass", "output.mp4"]
    for pat in patterns:
        for p in Path(".").glob(pat):
            p.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=CHANNEL_CONFIG.keys(), default="science")
    args = parser.parse_args()

    cfg = CHANNEL_CONFIG[args.channel]
    try:
        episode_num = get_episode_number(args.channel)
        topic, trend_context, used_queue = get_next_topic(args.channel, cfg)
        print(f"[{args.channel}] {cfg['series_name']} #{episode_num} — Topic: {topic}")

        meta = generate_script(topic, trend_context, cfg, episode_num)
        print(f"[{args.channel}] Title: {meta['title']} ({cfg['series_name']} #{episode_num})")
        print(f"[{args.channel}] Hook Banner: {meta['hook_banner']}")
        print(f"[{args.channel}] Ready-to-Pin Comment: {meta['pinned_comment']}")

        asyncio.run(make_voiceover(meta["script"], cfg, "voice.mp3"))
        make_viral_captions(
            "voice.mp3",
            meta["hook_banner"],
            cfg["brand_handle"],
            episode_num,
            "captions.ass",
        )
        queries = meta.get("video_queries", [])[:8]
        render_short(queries, cfg["fallback_queries"], "voice.mp3", "captions.ass", "output.mp4")

        # Mandatory final YouTube Community Guidelines check BEFORE uploading
        audit_final_video_safety("output.mp4", meta)

        video_id = upload_youtube("output.mp4", meta, cfg, episode_num)
        consume_topic(args.channel, topic, episode_num, used_queue)
        print(f"[{args.channel}] Uploaded Unlisted: https://youtube.com/shorts/{video_id}")
    finally:
        cleanup_temp_files()


if __name__ == "__main__":
    main()