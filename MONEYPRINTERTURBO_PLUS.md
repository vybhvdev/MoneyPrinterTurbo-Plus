# MoneyPrinterTurbo-Plus

Enhanced fork of [`harry0703/MoneyPrinterTurbo`](https://github.com/harry0703/MoneyPrinterTurbo) optimized for low-RAM / Android Termux environments, faster FFmpeg rendering, and automated Shorts/What-If studio workflows.

## Key Improvements

### 1. Termux & Lightweight Environment Compatibility
- **`app/config/config.py`**: Falls back safely to exclusive `os.rename` when `os.link` is unavailable or blocked by Android SELinux (`PermissionError`).
- **`app/services/llm.py`, `app/services/voice.py`, `app/services/utils/subtitle_shaping.py`**: Graceful optional-dependency fallbacks (`openai`, `khatt`) so core pipelines run without heavy native wheels, plus direct `edge_tts` `stream_sync()` iteration.

### 2. Bandwidth & Memory Optimizations
- **`app/services/material.py`**: Prefers 720p Coverr streams over 1080p when available and auto-downscales `>1080p` downloaded clips via `ffprobe` + `ffmpeg` (`ultrafast`, `crf 20`) while preserving orientation.
- **`app/services/video.py`**:
  - Adds a native FFmpeg subclipping fast-path for `cover` mode at `1.0x` speed with no transitions (avoids MoviePy memory spikes).
  - Defaults `write_videofile` preset to `ultrafast`.
  - Moves `top` subtitle positioning from `5%` to `10%` height so captions clear YouTube Shorts / Reels UI overlays.

### 3. Studio Runners (`studio/`)
- **`studio/commons_fetcher.py`**: Automated Wikimedia Commons media fetcher that filters for commercial-safe Public Domain / CC0 / CC-BY / CC-BY-SA licenses and generates Ken Burns clips + attribution ledgers.
- **`studio/whatif_studio.py`**: Standalone 1080p scratchboard silhouette & kinetic-subtitle video engine (configure `GEMINI_API_KEY` via environment variable).
- **`studio/shorts_runner.py`**: FFmpeg-first 9:16 Shorts generator with `silencedetect` phrase alignment, ASS top-safe-zone subtitles, and Coverr/Pixabay clip deduplication (configure `PIXABAY_API_KEY` and `COVERR_API_KEY` via environment variables).
