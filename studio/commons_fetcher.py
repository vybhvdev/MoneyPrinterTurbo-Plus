#!/usr/bin/env python3
"""
================================================================================
COMMONS FETCHER: Automated Copyright-Safe Historical Media Downloader
================================================================================
Fetches public-domain and Creative Commons historical imagery and footage
from Wikimedia Commons (and public archives) for @SketchyTimeline shorts.

Features:
- Strict copyright verification: Only allows Public Domain (PD, PD-US, PD-old-70,
  PD-old-100, PD-Art, PD-Gov, CC0) and commercial-safe Creative Commons (CC-BY, CC-BY-SA).
- Rejects all Non-Commercial (NC) and No-Derivatives (ND) licenses.
- Auto-extracts pre-scaled high-resolution CDN thumbnails (1080px/1920px).
- Generates 24 FPS Ken Burns motion video clips (.mp4) for map/footage backgrounds.
- Maintains a copyright ledger in `assets/ATTRIBUTIONS.md` & `assets/licenses.json`.
- Integrates seamlessly with `sketchy_studio.py` for fully automated future videos.
================================================================================
"""

import os
import sys
import json
import re
import urllib.parse
import subprocess
import requests

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "SketchyStudio/1.0 (https://github.com/sketchy-studio; historical-video-bot; contact@termux.org)"
DEFAULT_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
BACKGROUNDS_DIR = os.path.join(DEFAULT_ASSETS_DIR, "backgrounds")
ATTRIBUTIONS_MD = os.path.join(DEFAULT_ASSETS_DIR, "ATTRIBUTIONS.md")
LICENSES_JSON = os.path.join(DEFAULT_ASSETS_DIR, "licenses.json")

# Permitted copyright-safe licenses for commercial video usage
SAFE_LICENSE_KEYWORDS = [
    "public domain", "pd", "pd-us", "pd-old", "pd-art", "pd-gov", "pd-author",
    "cc0", "no restrictions", "no known copyright restrictions",
    "cc-by", "cc-by-sa", "cc by", "cc by-sa", "attribution"
]

RESTRICTED_KEYWORDS = ["-nc", "noncommercial", "non-commercial", "-nd", "noderivs", "all rights reserved"]


def is_license_safe(license_name, usage_terms="", license_url=""):
    """Validates whether a media license is safe for YouTube video monetization."""
    text = f"{license_name} {usage_terms} {license_url}".lower()
    for rest in RESTRICTED_KEYWORDS:
        if rest in text:
            return False, f"Restricted license: {license_name}"
    for safe in SAFE_LICENSE_KEYWORDS:
        if safe in text:
            return True, license_name or "Public domain"
    return False, f"Unverified license: {license_name}"


def record_attribution(entry, attributions_md=ATTRIBUTIONS_MD, licenses_json=LICENSES_JSON):
    """Logs asset attribution in Markdown and JSON ledgers for full copyright compliance."""
    os.makedirs(os.path.dirname(attributions_md), exist_ok=True)
    
    # Update JSON registry
    registry = []
    if os.path.exists(licenses_json):
        try:
            with open(licenses_json, "r", encoding="utf-8") as f:
                registry = json.load(f)
        except Exception:
            registry = []
    
    # Avoid duplicate paths
    registry = [r for r in registry if r.get("local_file") != entry.get("local_file")]
    registry.append(entry)
    with open(licenses_json, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)

    # Regenerate ATTRIBUTIONS.md
    lines = [
        "# Historical Media Copyright & Attribution Ledger",
        "",
        "All historical background media used in `@SketchyTimeline` videos are verified for commercial-safe public domain or Creative Commons usage.",
        "",
        "| Local Asset | Title / Source | License | Artist / Author | Date |",
        "| :--- | :--- | :--- | :--- | :--- |"
    ]
    for r in registry:
        loc = os.path.basename(r.get("local_file", ""))
        title = r.get("title", "").replace("File:", "")
        url = r.get("commons_url", "")
        title_link = f"[{title[:35]}]({url})" if url else title[:35]
        lic = r.get("license", "Public domain")
        artist = re.sub(r'<[^>]+>', '', r.get("artist", "Unknown"))[:30]
        date = r.get("date", "Historical")[:15]
        lines.append(f"| `{loc}` | {title_link} | {lic} | {artist} | {date} |")

    lines.append("\n*Generated automatically by `commons_fetcher.py`*\n")
    with open(attributions_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


class CommonsFetcher:
    """Intelligent client for searching and downloading copyright-safe media from Wikimedia Commons."""

    def __init__(self, output_dir=BACKGROUNDS_DIR):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self.headers = {"User-Agent": USER_AGENT}

    def search_commons(self, query, media_type="image", limit=8):
        """
        Searches Wikimedia Commons for copyright-safe files.
        media_type: 'image' or 'video'
        """
        search_query = query
        if media_type == "image" and "filetype:" not in query.lower():
            search_query += " filetype:bitmap"
        elif media_type == "video" and "filetype:" not in query.lower():
            search_query += " filetype:video"

        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": search_query,
            "gsrnamespace": 6,  # File namespace
            "gsrlimit": limit,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata|dimensions",
            "iiurlwidth": 1920 if media_type == "video" else 1080,
            "format": "json"
        }

        try:
            r = requests.get(COMMONS_API, params=params, headers=self.headers, timeout=12)
            data = r.json()
        except Exception as e:
            print(f"⚠️ Commons API query failed for '{query}': {e}")
            return []

        pages = data.get("query", {}).get("pages", {})
        candidates = []

        for pid, p in pages.items():
            title = p.get("title", "")
            imageinfo = p.get("imageinfo", [])
            if not imageinfo:
                continue
            info = imageinfo[0]
            meta = info.get("extmetadata", {})
            lic_name = meta.get("LicenseShortName", {}).get("value", "")
            usage = meta.get("UsageTerms", {}).get("value", "")
            lic_url = meta.get("LicenseUrl", {}).get("value", "")

            safe, verified_lic = is_license_safe(lic_name, usage, lic_url)
            if not safe:
                continue

            artist = meta.get("Artist", {}).get("value", "Historical Archive")
            date_val = meta.get("DateTimeOriginal", {}).get("value") or meta.get("DateTime", {}).get("value", "")
            desc = meta.get("ImageDescription", {}).get("value", "")

            mime = info.get("mime", "")
            raw_url = info.get("url")
            thumb_url = info.get("thumburl", raw_url)
            width = info.get("width", 0)
            height = info.get("height", 0)

            candidates.append({
                "title": title,
                "license": verified_lic,
                "url": raw_url,
                "thumb_url": thumb_url,
                "mime": mime,
                "width": width,
                "height": height,
                "artist": artist,
                "date": date_val,
                "description": desc,
                "commons_url": f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
            })

        return candidates

    def download_file(self, url, dest_path):
        """Downloads a file stream to local destination."""
        temp_dest = dest_path + ".tmp"
        try:
            with requests.get(url, headers=self.headers, stream=True, timeout=20) as r:
                r.raise_for_status()
                with open(temp_dest, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
            if os.path.exists(dest_path):
                os.remove(dest_path)
            os.rename(temp_dest, dest_path)
            return True
        except Exception as e:
            if os.path.exists(temp_dest):
                try:
                    os.remove(temp_dest)
                except Exception:
                    pass
            print(f"⚠️ Error downloading from '{url}': {e}")
            return False

    def create_motion_clip_from_image(self, img_path, out_mp4, duration=5.0, fps=24, w=1080, h=1920):
        """Creates a smooth Ken Burns pan-and-zoom motion clip from an authentic historical map or photo."""
        print(f"   🎬 [Motion Generator] Rendering 24 FPS motion clip: {os.path.basename(out_mp4)} ({duration}s)...")
        # FFmpeg Ken Burns filter: subtle zoom and slow pan
        cmd = [
            "ffmpeg", "-y", "-loop", "1", "-i", img_path,
            "-t", str(duration),
            "-vf", (
                f"scale=1200:2134:force_original_aspect_ratio=increase,crop=1200:2134,"
                f"zoompan=z='min(zoom+0.0010,1.15)':x='iw/2-(iw/zoom/2)+sin(on/30)*20':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps},"
                f"boxblur=2:1,eq=brightness=-0.12:contrast=0.90"
            ),
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-threads", "4",
            "-pix_fmt", "yuv420p", "-crf", "23",
            out_mp4
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 1000
        except Exception as e:
            print(f"⚠️ Failed to render motion clip: {e}")
            return False

    def ensure_asset(self, filename, query=None, media_type=None):
        """
        Ensures a background asset exists locally.
        If missing, searches Wikimedia Commons, verifies copyright, downloads,
        and logs attribution.
        """
        dest_path = os.path.join(self.output_dir, filename)
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 1000:
            return dest_path

        base_no_ext, ext = os.path.splitext(filename)
        ext = ext.lower()
        is_video = ext in (".mp4", ".webm", ".ogv", ".mov") or media_type == "video"

        # Determine best search query
        clean_query = query
        if not clean_query:
            clean_query = re.sub(r'[_\-]+', ' ', base_no_ext)
            clean_query = re.sub(r'\b(vintage|motion|loop|bg|background)\b', '', clean_query, flags=re.I).strip()
            # If year present like 1820s, clean up
            clean_query = re.sub(r'(\d{4})s', r'\1', clean_query)

        print(f"🌐 [Commons Fetcher] Finding copyright-safe media for '{filename}' (Query: '{clean_query}')...")

        # 1. If video requested, attempt finding an authentic video first
        if is_video:
            video_candidates = self.search_commons(clean_query, media_type="video", limit=4)
            for c in video_candidates:
                v_url = c["url"]
                v_ext = os.path.splitext(v_url.split("?")[0])[1].lower()
                temp_video = dest_path if v_ext in (".mp4", ".webm") else os.path.join(self.output_dir, f"{base_no_ext}{v_ext}")
                print(f"   ⬇️ Downloading Commons footage: {c['title']} ({c['license']})...")
                if self.download_file(v_url, temp_video):
                    # Transcode to mp4 if needed
                    if temp_video != dest_path:
                        subprocess.run(["ffmpeg", "-y", "-i", temp_video, "-c:v", "libx264", "-preset", "ultrafast", dest_path],
                                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    record_attribution({
                        "local_file": dest_path,
                        "title": c["title"],
                        "commons_url": c["commons_url"],
                        "license": c["license"],
                        "artist": c["artist"],
                        "date": c["date"]
                    })
                    print(f"   ✅ Saved copyright-safe video background: {os.path.basename(dest_path)}")
                    return dest_path

        # 2. Search for high-res authentic historical image
        img_candidates = self.search_commons(clean_query, media_type="image", limit=5)
        if not img_candidates:
            # Fallback search without year constraints
            relaxed_q = re.sub(r'\b\d{4}\b', '', clean_query).strip()
            if relaxed_q and relaxed_q != clean_query:
                img_candidates = self.search_commons(relaxed_q, media_type="image", limit=5)

        if img_candidates:
            selected = img_candidates[0]
            dl_url = selected.get("thumb_url") or selected.get("url")
            print(f"   ⬇️ Selected Commons asset: {selected['title']} ({selected['license']})")
            
            if is_video:
                # Download image to intermediate file, then generate smooth motion clip
                interm_img = os.path.join(self.output_dir, f"{base_no_ext}_source.jpg")
                if self.download_file(dl_url, interm_img):
                    self.create_motion_clip_from_image(interm_img, dest_path, duration=6.0)
                    record_attribution({
                        "local_file": dest_path,
                        "title": f"Motion clip from {selected['title']}",
                        "commons_url": selected["commons_url"],
                        "license": selected["license"],
                        "artist": selected["artist"],
                        "date": selected["date"]
                    })
                    print(f"   ✅ Rendered dynamic motion background: {os.path.basename(dest_path)}")
                    return dest_path
            else:
                if self.download_file(dl_url, dest_path):
                    record_attribution({
                        "local_file": dest_path,
                        "title": selected["title"],
                        "commons_url": selected["commons_url"],
                        "license": selected["license"],
                        "artist": selected["artist"],
                        "date": selected["date"]
                    })
                    print(f"   ✅ Saved copyright-safe image background: {os.path.basename(dest_path)}")
                    return dest_path

        print(f"   ⚠️ No suitable Commons asset found for '{filename}'.")
        return None


def fetch_script_backgrounds(script_path, backgrounds_dir=BACKGROUNDS_DIR):
    """Parses script.json and automatically fetches all missing background assets."""
    if not os.path.exists(script_path):
        print(f"Script not found: {script_path}")
        return

    with open(script_path, "r", encoding="utf-8") as f:
        scenes = json.load(f)

    fetcher = CommonsFetcher(backgrounds_dir)
    print(f"\n🌍 [Commons Fetcher] Checking {len(scenes)} scenes for missing background assets...")

    seen_bg = set()
    for sc in scenes:
        bg_name = sc.get("bg")
        if not bg_name or bg_name in seen_bg:
            continue
        seen_bg.add(bg_name)
        
        bg_query = sc.get("bg_query")
        bg_type = sc.get("bg_type")
        fetcher.ensure_asset(bg_name, query=bg_query, media_type=bg_type)

    print("✨ [Commons Fetcher] Asset verification completed!\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Wikimedia Commons Copyright-Safe Asset Downloader")
    parser.add_argument("--query", "-q", help="Search query on Wikimedia Commons")
    parser.add_argument("--output", "-o", help="Target output file path")
    parser.add_argument("--type", choices=["image", "video"], default="image", help="Media type")
    parser.add_argument("--script", "-s", help="Auto-fetch all missing backgrounds in a script.json")
    args = parser.parse_args()

    if args.script:
        fetch_script_backgrounds(args.script)
    elif args.query and args.output:
        fetcher = CommonsFetcher(os.path.dirname(os.path.abspath(args.output)))
        fetcher.ensure_asset(os.path.basename(args.output), query=args.query, media_type=args.type)
    else:
        parser.print_help()
