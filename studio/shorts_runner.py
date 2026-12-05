#!/usr/bin/env python3
"""
FFmpeg-first Shorts generator for MoneyPrinterTurbo-Plus.

Features:
- Multi-voice Edge-TTS narration with automatic fallback.
- FFmpeg silencedetect phrase alignment and ASS top-safe-zone subtitles.
- Hybrid Pixabay + Coverr 720p clip fetching with global clip deduplication.
- Direct FFmpeg subclip/concat/burn pipeline (avoids MoviePy OOM on mobile/low-RAM hosts).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import requests

REPO_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_DIR / "storage" / "cache_videos"
FONTS_DIR = REPO_DIR / "resource" / "fonts"
SONGS_DIR = REPO_DIR / "resource" / "songs"
DEFAULT_OUTPUT_DIR = Path(
    os.environ.get("MPT_OUTPUT_DIR", str(REPO_DIR / "storage" / "output"))
)

PIXABAY_KEY = os.environ.get("PIXABAY_API_KEY", "")
COVERR_KEY = os.environ.get("COVERR_API_KEY", "")
USED_CLIP_IDS: set[str] = set()


def format_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = min(99, int(round((sec - int(sec)) * 100)))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def wrap_text_line(text: str, max_chars: int = 34) -> str:
    words = text.replace("\n", " ").split()
    lines, curr, curr_len = [], [], 0
    for w in words:
        sep = 1 if curr else 0
        if curr_len + len(w) + sep <= max_chars:
            curr.append(w)
            curr_len += len(w) + sep
        else:
            lines.append(" ".join(curr))
            curr = [w]
            curr_len = len(w)
    if curr:
        lines.append(" ".join(curr))
    return r"\N".join(lines)


def detect_speech_segments(
    audio_path: str,
    total_duration: float,
    min_silence: float = 0.22,
    noise_db: int = -30,
) -> list[tuple[float, float]]:
    cmd = [
        "ffmpeg",
        "-i",
        audio_path,
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)

    silence_starts, silence_ends = [], []
    for line in res.stderr.splitlines():
        if "silence_start:" in line:
            m = re.search(r"silence_start:\s*([\d\.]+)", line)
            if m:
                silence_starts.append(float(m.group(1)))
        elif "silence_end:" in line:
            m = re.search(r"silence_end:\s*([\d\.]+)", line)
            if m:
                silence_ends.append(float(m.group(1)))

    segments = []
    cur_start = 0.0
    for s_start, s_end in zip(silence_starts, silence_ends):
        if s_start - cur_start > 0.15:
            segments.append((cur_start, s_start))
        cur_start = s_end
    if total_duration - cur_start > 0.15:
        segments.append((cur_start, total_duration))
    return segments or [(0.0, total_duration)]


def generate_subtitles_from_phrases(
    phrases: list[str],
    segments: list[tuple[float, float]],
    ass_path: str,
    title: str = "Subtitles",
) -> None:
    total_chars = sum(len(p) for p in phrases) or 1
    audio_start = segments[0][0]
    audio_end = segments[-1][1]
    span = max(0.5, audio_end - audio_start)

    header = f"""[Script Info]
Title: {title}
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,8,60,60,200,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    cursor = audio_start
    for phrase in phrases:
        frac = len(phrase) / total_chars
        dur = max(0.6, span * frac)
        start = cursor
        end = min(audio_end, start + dur)
        cursor = end
        wrapped = wrap_text_line(phrase)
        events.append(
            f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},Default,,0,0,0,,{wrapped}"
        )

    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")


def get_media_duration(file_path: str) -> float:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            file_path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


def generate_tts_with_retry(
    text: str, output_path: str, preferred_voice: str | None = None
) -> str:
    candidate_voices = [
        "en-US-AndrewNeural",
        "en-US-BrianNeural",
        "en-US-GuyNeural",
        "en-GB-RyanNeural",
    ]
    if preferred_voice:
        candidate_voices = [preferred_voice] + [
            v for v in candidate_voices if v != preferred_voice
        ]

    for voice in candidate_voices:
        for _ in range(2):
            res = subprocess.run(
                [
                    "edge-tts",
                    "--voice",
                    voice,
                    "--text",
                    text,
                    "--write-media",
                    output_path,
                ],
                capture_output=True,
                text=True,
            )
            if (
                res.returncode == 0
                and os.path.exists(output_path)
                and os.path.getsize(output_path) > 1000
            ):
                return voice
            time.sleep(1.0)
    raise RuntimeError("Failed to generate TTS audio across all available voices.")


def pick_best_720p_rendition(vdict: dict) -> tuple | None:
    candidates = []
    for q_name, q_data in vdict.items():
        if not isinstance(q_data, dict) or not q_data.get("url"):
            continue
        w = q_data.get("width", 0)
        h = q_data.get("height", 0)
        size_bytes = q_data.get("size", 0)
        short_side = min(w, h)
        if short_side == 0:
            continue
        candidates.append(
            (abs(short_side - 720), size_bytes / (1024 * 1024), q_name, q_data)
        )
    candidates.sort(key=lambda c: (c[0], c[1]))
    return candidates[0] if candidates else None


def download_coverr_720p_clip(
    query: str, dest_path: str, min_duration: float = 4.0
) -> bool:
    if not COVERR_KEY:
        return False
    headers = {"Authorization": f"Bearer {COVERR_KEY}"}
    base = f"https://api.coverr.co/videos?query={requests.utils.quote(query)}&page_size=15&urls=true&sort=popular"
    try:
        hits = requests.get(
            f"{base}&filter=is_vertical:true", headers=headers, timeout=12
        ).json().get("hits", [])
        if not hits:
            hits = requests.get(base, headers=headers, timeout=12).json().get(
                "hits", []
            )
        for h in hits:
            vid_id = f"coverr_{h.get('id', '')}"
            if vid_id in USED_CLIP_IDS:
                continue
            duration = float(h.get("duration", 0) or 0)
            if duration < min_duration:
                continue
            urls = h.get("urls", {})
            mp4_url = urls.get("mp4_download") or urls.get("mp4")
            if not mp4_url:
                continue
            target_url = mp4_url.replace("/1080p.mp4", "/720p.mp4")
            resp = requests.get(target_url, stream=True, timeout=20)
            if resp.status_code != 200:
                resp = requests.get(mp4_url, stream=True, timeout=20)
            if resp.status_code == 200:
                with open(dest_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                if os.path.exists(dest_path) and os.path.getsize(dest_path) > 10000:
                    USED_CLIP_IDS.add(vid_id)
                    return True
    except Exception as exc:
        print(f"  [Coverr Error] '{query}': {exc}")
    return False


def download_pixabay_720p_clip(
    query: str, dest_path: str, min_duration: float = 4.0
) -> bool:
    if not PIXABAY_KEY:
        return False
    url = (
        f"https://pixabay.com/api/videos/?key={PIXABAY_KEY}"
        f"&q={requests.utils.quote(query)}&per_page=15&order=popular"
    )
    try:
        hits = requests.get(url, timeout=12).json().get("hits", [])
        hits = sorted(hits, key=lambda x: x.get("views", 0), reverse=True)
        for h in hits:
            vid_id = f"pixabay_{h.get('id', '')}"
            if vid_id in USED_CLIP_IDS:
                continue
            if h.get("duration", 0) < min_duration:
                continue
            best = pick_best_720p_rendition(h.get("videos", {}))
            if not best:
                continue
            resp = requests.get(best[3]["url"], stream=True, timeout=20)
            if resp.status_code == 200:
                with open(dest_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                if os.path.exists(dest_path) and os.path.getsize(dest_path) > 10000:
                    USED_CLIP_IDS.add(vid_id)
                    return True
    except Exception as exc:
        print(f"  [Pixabay Error] '{query}': {exc}")
    return False


def download_hybrid_720p_short_clip(
    query: str, dest_path: str, clip_idx: int = 0, min_duration: float = 4.0
) -> bool:
    providers = (
        [download_coverr_720p_clip, download_pixabay_720p_clip]
        if clip_idx % 2 == 0
        else [download_pixabay_720p_clip, download_coverr_720p_clip]
    )
    for downloader in providers:
        if downloader(query, dest_path, min_duration=min_duration):
            return True
    return False


def generate_short(
    slug: str,
    phrases: list[str],
    clip_plan: list[dict],
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    song_name: str | None = None,
    voice: str | None = None,
) -> Path:
    task_dir = REPO_DIR / "storage" / "tasks" / slug
    task_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    audio_file = str(task_dir / "audio.mp3")
    ass_file = str(task_dir / "subtitle_top.ass")
    mixed_audio_file = str(task_dir / "mixed_audio.aac")
    combined_video = str(task_dir / "combined.mp4")
    final_video = str(task_dir / "final.mp4")

    generate_tts_with_retry(" ".join(phrases), audio_file, preferred_voice=voice)
    audio_dur = get_media_duration(audio_file)
    target_dur = round(audio_dur + 2.0, 2)

    segments = detect_speech_segments(audio_file, audio_dur)
    generate_subtitles_from_phrases(phrases, segments, ass_file, title=slug)

    song_path = SONGS_DIR / song_name if song_name else None
    if song_path and song_path.exists():
        fade_start = round(audio_dur + 0.1, 2)
        fade_dur = max(1.0, round(target_dur - fade_start, 2))
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                audio_file,
                "-i",
                str(song_path),
                "-filter_complex",
                f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,aloop=loop=-1:size=2e+09,volume=0.25,atrim=0:{target_dur},afade=t=out:st={fade_start}:d={fade_dur}[bgm]; "
                f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=1.0,apad=whole_dur={target_dur}[voice]; "
                f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                "-map",
                "[aout]",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-t",
                str(target_dur),
                mixed_audio_file,
            ],
            check=True,
        )
    else:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                audio_file,
                "-af",
                f"apad=whole_dur={target_dur}",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-t",
                str(target_dur),
                mixed_audio_file,
            ],
            check=True,
        )

    subclip_dur = round(target_dur / max(1, len(clip_plan)) + 0.4, 2)
    part_files = []
    for idx, citem in enumerate(clip_plan):
        part_path = str(task_dir / f"part_{idx}.mp4")
        temp_dl_path = str(task_dir / f"raw_{idx}.mp4")
        offset = citem.get("offset", 0.0)
        src_path = None

        if citem.get("type") in {"pixabay", "coverr", "hybrid"}:
            if download_hybrid_720p_short_clip(
                citem["query"], temp_dl_path, clip_idx=idx
            ):
                src_path = temp_dl_path
        elif citem.get("type") == "local" and citem.get("path"):
            src_path = citem["path"]
        elif citem.get("filename"):
            src_path = str(CACHE_DIR / citem["filename"])

        if not src_path or not os.path.exists(src_path):
            raise FileNotFoundError(
                f"Missing clip source for item {idx}: {citem}"
            )

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                str(offset),
                "-t",
                str(subclip_dur),
                "-i",
                src_path,
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "20",
                "-r",
                "30",
                "-an",
                part_path,
            ],
            check=True,
        )
        part_files.append(part_path)
        if os.path.exists(temp_dl_path):
            os.remove(temp_dl_path)

    concat_txt = str(task_dir / "concat.txt")
    with open(concat_txt, "w", encoding="utf-8") as f:
        for pf in part_files:
            f.write(f"file '{pf}'\n")

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_txt,
            "-c",
            "copy",
            combined_video,
        ],
        check=True,
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            combined_video,
            "-i",
            mixed_audio_file,
            "-vf",
            f"subtitles={ass_file}:fontsdir={FONTS_DIR}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-t",
            str(target_dur),
            final_video,
        ],
        check=True,
    )

    out_mp4 = output_dir / f"{slug}.mp4"
    shutil.copyfile(final_video, out_mp4)
    shutil.rmtree(task_dir, ignore_errors=True)
    return out_mp4


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate 9:16 Shorts using MoneyPrinterTurbo-Plus FFmpeg pipeline."
    )
    parser.add_argument(
        "--plan",
        required=True,
        help="Path to JSON plan with keys: slug, phrases (list[str]), clip_plan (list[dict]), optional voice/song_name.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory to write the final MP4.",
    )
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    out = generate_short(
        slug=plan["slug"],
        phrases=plan["phrases"],
        clip_plan=plan["clip_plan"],
        output_dir=Path(args.output_dir),
        song_name=plan.get("song_name"),
        voice=plan.get("voice"),
    )
    print(f"Generated: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
