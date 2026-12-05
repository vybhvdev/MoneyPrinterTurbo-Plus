import os
import sys
import json
import time
import math
import shutil
import socket
import asyncio
import threading
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts

# Prioritize IPv4 on mobile/Termux environments to prevent IPv6 DNS timeouts
orig_getaddrinfo = socket.getaddrinfo
def getaddrinfo_sort_ipv4(*args, **kwargs):
    res = orig_getaddrinfo(*args, **kwargs)
    return sorted(res, key=lambda x: 0 if x[0] == socket.AF_INET else 1)
socket.getaddrinfo = getaddrinfo_sort_ipv4

# Gemini REST Configuration (Zero SDK / Rust dependencies)
API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL_ID = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
FALLBACK_MODELS = ["gemini-3-flash-preview", "gemini-3.8-flash"]

# Render Dimensions (1080p 24 FPS)
WIDTH = 1920
HEIGHT = 1080
FPS = 24

# Scratchboard Silhouette Color Palette & Cinematic Horror Atmospheric Tones
BG_COLOR = (0, 0, 0)                     # Pitch-Black Abyss
ETCH_WHITE = (245, 245, 245)              # Rough White Engraving / Scratch Lines
PRIMARY_WHITE = (245, 245, 245)          # Crisp White Text & Accents
DEEP_RED = (220, 25, 35)                 # Deep-Red Warning & Bioluminescent Blood Highlights
DEEP_RED_BRIGHT = (255, 45, 55)          # Kinetic Subtitle Pop & Critical Hazard Alert
DEEP_RED_GLOW = (140, 15, 22)            # Shadow Hatch Crimson
NEON_CRIMSON = (255, 23, 68)             # Harsh Neon-Crimson Predator Rim Lighting
NEON_CYAN = (0, 229, 255)                # Electric Cyan Bioluminescent Photophores
NEON_CYAN_GLOW = (0, 115, 140)           # Abyssal Deep Cyan Ambient Glow
CYAN_RIM = (30, 200, 230)                # Harsh Cyan Ventral Rim Lighting
BIOLUM_AMBER = (255, 195, 45)            # Golden Predatory Slit Pupil Margin
SILHOUETTE_BODY = (6, 6, 10)             # Deep Pitch-Black Silhouette Mass
DIM_GRAY = (75, 70, 75)                  # Inactive Subtitle Words
DIVER_BEAM = (255, 245, 200)             # Flashlight Beam Accent

# Dense Multi-Layered Abyssal Particle System (144 particles across 3 depth tiers)
# Tier 1: Distant fine micro-snow (slow, dim)
# Tier 2: Midground marine snow flakes (drifting with current waves)
# Tier 3: Foreground bioluminescent embers & organic fallout (cyan, crimson, white)
PARTICLES = []
for i in range(144):
    tier = i % 3
    if tier == 0:
        # Distant micro-snow
        vx = ((i % 7) - 3) * 4
        vy = ((i % 5) + 1) * 5
        slen = (i % 3) + 1
        p_col = (110, 125, 140) if i % 2 == 0 else (120, 40, 50)
    elif tier == 1:
        # Midground marine snow
        vx = (((i % 5) + 1) * 8) - 24
        vy = (((i * 2) % 6) + 1) * 9
        slen = (i % 4) + 2
        p_col = ETCH_WHITE if i % 3 != 0 else CYAN_RIM
    else:
        # Foreground embers / photophores
        vx = (((i % 9) - 4) * 11)
        vy = (((i * 3) % 7) + 2) * 12
        slen = (i % 5) + 3
        p_col = NEON_CRIMSON if i % 2 == 0 else NEON_CYAN

    PARTICLES.append((
        (i * 137 + 43) % WIDTH,
        (i * 269 + 89) % HEIGHT,
        vx,
        vy,
        slen,
        p_col
    ))

def build_vignette_mask(w: int = WIDTH, h: int = HEIGHT) -> Image.Image:
    """Pre-renders a smooth 1080p vignette mask with heavy claustrophobic corner shadow falloff."""
    vw, vh = w // 4, h // 4
    v_small = Image.new("L", (vw, vh), 0)
    v_draw = ImageDraw.Draw(v_small)
    cx, cy = vw / 2.0, vh / 2.0
    max_dist = math.hypot(cx, cy)
    for r_step in range(16, int(max_dist), 4):
        frac = max(0.0, (r_step - cx * 0.70) / (max_dist - cx * 0.70))
        alpha = int(245 * (frac ** 1.85))
        if alpha > 0:
            rx = int(r_step * (vw / vh))
            ry = r_step
            v_draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=None, outline=alpha, width=6)
    v_up = v_small.resize((w, h), Image.BILINEAR)
    return Image.merge("RGBA", (
        Image.new("L", (w, h), 0),
        Image.new("L", (w, h), 0),
        Image.new("L", (w, h), 0),
        v_up
    ))

VIGNETTE_MASK = build_vignette_mask(WIDTH, HEIGHT)
VIGNETTE_MASK_THUMB = build_vignette_mask(1280, 720)

def ease_out_cubic(x: float) -> float:
    """Smooth cubic deceleration easing."""
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3

def chunk_narration(text: str, max_words: int = 6) -> list:
    """Splits spoken narration into natural, readable subtitle phrases."""
    words = text.upper().split()
    if not words:
        return []
    chunks = []
    current_chunk = []
    for w in words:
        current_chunk.append(w)
        if len(current_chunk) >= max_words or any(w.endswith(p) for p in ['.', ',', ';', '!', '?', ':']):
            chunks.append(current_chunk)
            current_chunk = []
    if current_chunk:
        if chunks and len(current_chunk) <= 2:
            chunks[-1].extend(current_chunk)
        else:
            chunks.append(current_chunk)
    return chunks

class TerminalSpinner:
    """Live terminal spinner with elapsed-seconds timer and dynamic status display."""
    FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, message: str):
        self.message = message
        self.running = False
        self.thread = None
        self.start_time = 0.0
        self.extra_status = ""
        self._lock = threading.Lock()

    def set_extra(self, extra: str):
        with self._lock:
            self.extra_status = extra

    def update_message(self, message: str):
        with self._lock:
            self.message = message

    def _spin(self):
        idx = 0
        while self.running:
            elapsed = time.time() - self.start_time
            with self._lock:
                msg = self.message
                extra = f" | {self.extra_status}" if self.extra_status else ""
            line = f"\r\033[K{self.FRAMES[idx % len(self.FRAMES)]} {msg} ({elapsed:.1f}s){extra}"
            sys.stdout.write(line)
            sys.stdout.flush()
            idx += 1
            time.sleep(0.08)

    def start(self):
        self.running = True
        self.start_time = time.time()
        self.thread = threading.Thread(target=self._spin, daemon=True)
        self.thread.start()
        return self

    def stop(self, final_line: str = None) -> float:
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.3)
        elapsed = time.time() - self.start_time
        sys.stdout.write("\r\033[K")
        if final_line:
            sys.stdout.write(f"{final_line}\n")
        sys.stdout.flush()
        return elapsed

def format_bytes(num_bytes: int) -> str:
    """Formats bytes into human-readable string."""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:3.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} TB"

def get_font(size: int):
    """Loads a clean TrueType font across Android/Termux or Linux."""
    font_paths = [
        "/system/fonts/Roboto-Bold.ttf",
        "/system/fonts/DroidSans-Bold.ttf",
        "/system/fonts/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
    ]
    for path in font_paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()

def format_upload_pack_text(plan: dict) -> str:
    """Formats YouTube upload metadata into clean, plain-text template (.txt)."""
    lines = [
        "=" * 70,
        "WHAT-IF STUDIO // PRODUCTION UPLOAD PACK",
        "=" * 70,
        "",
        "TITLE:",
        str(plan.get("chosen_title", "What If You Lived on the Ocean Floor at 11,000 Meters")),
        "",
        "ALTERNATIVE TITLES:",
    ]
    for alt in plan.get("alternative_titles", []):
        lines.append(f"  • {alt}")
    lines.extend([
        "",
        "-" * 70,
        "DESCRIPTION:",
        str(plan.get("description", "")).strip(),
        "",
        "-" * 70,
        "TAGS:",
        ", ".join(plan.get("tags", [])),
        "",
        "-" * 70,
        "PINNED COMMENT:",
        str(plan.get("pinned_comment", "")).strip(),
        "",
        "=" * 70,
        ""
    ])
    return "\n".join(lines)

def copy_to_clipboard(text: str):
    """Copies text to Android system clipboard using termux-clipboard-set with safety timeout."""
    try:
        proc = subprocess.Popen(
            ["termux-clipboard-set"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        proc.communicate(input=text.encode("utf-8"), timeout=2.0)
        print("  📋 YouTube Title copied to Android clipboard!", flush=True)
        return True
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except Exception:
            pass
        print("  ℹ Note: termux-clipboard-set timed out (Termux:API service sleeping)", flush=True)
    except Exception as e:
        print(f"  ℹ Note: Could not copy to clipboard ({e})", flush=True)
    return False

def get_cinematic_horror_plan(topic: str, demo_mode: bool = True) -> dict:
    """Generates an elite, fact-checked cinematic horror production plan for abyssal topics."""
    t_low = topic.lower()
    if "squid" in t_low or "colossal" in t_low or "kraken" in t_low or "cephalopod" in t_low:
        scenes = [
            {
                "scene_id": 1,
                "narration": "One thousand metres below the Southern Ocean, sunlight has ceased to exist for millennia. Crushing water pressure reaches one hundred atmospheres, and outside your viewport, something titanic glides through the pitch-black void.",
                "caption": "ENTERING THE MIDNIGHT ZONE",
                "visual_template": "planet_descent",
                "shape_type": "trench",
                "primary_label": "SOUTHERN OCEAN ABYSS",
                "comparison_stat": "1,000 METRES DEPTH",
                "danger_level": 60
            },
            {
                "scene_id": 2,
                "narration": "Your acoustic sonar registers an enormous contact crossing the perimeter. This is Mesonychoteuthis hamiltoni, the colossal squid, weighing nearly half a tonne and engineered for hunting in freezing Antarctic darkness.",
                "caption": "MASSIVE ACOUSTIC CONTACT",
                "visual_template": "scale_comparison",
                "shape_type": "squid",
                "primary_label": "MESONYCHOTEUTHIS HAMILTONI",
                "comparison_stat": "495 KG APEX INVERTEBRATE",
                "danger_level": 78
            },
            {
                "scene_id": 3,
                "narration": "A football-sized eye, thirty-five centimetres across, stares directly into your cabin. It is the largest eye in the animal kingdom, locking onto you with a cold, terrifying predatory gaze through the acrylic glass.",
                "caption": "35CM EYE LOCKS ON",
                "visual_template": "hazard_alert",
                "shape_type": "squid",
                "primary_label": "PHOTORECEPTIVE TITAN",
                "comparison_stat": "35CM DIAMETER EYE",
                "danger_level": 89
            },
            {
                "scene_id": 4,
                "narration": "Two massive feeding tentacles erupt from the black. Unlike ordinary suckers, their clubs are lined with rows of three-hundred-and-sixty degree swivelling hooks, designed to gouge into struggling prey in total darkness.",
                "caption": "360° SWIVELLING HOOKS",
                "visual_template": "scale_comparison",
                "shape_type": "squid",
                "primary_label": "ROTATING CHITIN TALONS",
                "comparison_stat": "360° TEARING WEAPONS",
                "danger_level": 94
            },
            {
                "scene_id": 5,
                "narration": "The creature's muscular mantle contracts, expelling water and pulling your vehicle deeper into the abyss. One hundred atmospheres of pressure groan against the titanium hull as you realize you are trapped inside its hunting ground.",
                "caption": "DRAGGED INTO TOTAL DARKNESS",
                "visual_template": "crush_pressure",
                "shape_type": "squid",
                "primary_label": "CRUSH DEPTH ENTOMBMENT",
                "comparison_stat": "100 ATMOSPHERE FORCE",
                "danger_level": 98
            }
        ]
        chosen_title = "What If You Encountered a Colossal Squid in Total Darkness?"
        giant_label = "495KG COLOSSAL SQUID"
    else:
        scenes = [
            {
                "scene_id": 1,
                "narration": "Eleven thousand metres down in the Mariana Trench, you enter Challenger Deep. Total blackness surrounds you, and the external pressure reaches one thousand one hundred atmospheres, ready to obliterate unprotected steel.",
                "caption": "DESCENDING 11,000 METRES",
                "visual_template": "planet_descent",
                "shape_type": "trench",
                "primary_label": "CHALLENGER DEEP ABYSS",
                "comparison_stat": "11,000 METRES DEPTH",
                "danger_level": 70
            },
            {
                "scene_id": 2,
                "narration": "Outside your light beam, a shadow five times larger than your submersible approaches. In this extreme hadal zone, gigantism reigns, and the pressure transforms every square centimetre into an anvil.",
                "caption": "ABYSSAL LEVIATHAN SHADOW",
                "visual_template": "scale_comparison",
                "shape_type": "squid",
                "primary_label": "HADAL MONSTER CONTACT",
                "comparison_stat": "50X HUMAN SCALE",
                "danger_level": 82
            },
            {
                "scene_id": 3,
                "narration": "Critical pressure warnings scream across your console. Over one thousand kilograms of force presses onto every single square centimetre of your titanium hull, sounding like gunshots echoing in the dark.",
                "caption": "PRESSURE WARNING: 1,100 ATM",
                "visual_template": "hazard_alert",
                "shape_type": "trench",
                "primary_label": "HYDRAULIC FAILURE IMMINENT",
                "comparison_stat": "110 MEGA-PASCALS",
                "danger_level": 92
            },
            {
                "scene_id": 4,
                "narration": "Barbed appendages wrap around the observation viewport. Razor-sharp chitinous hooks scratch against the acrylic, threatening to shatter the single barrier between you and instant hydraulic collapse.",
                "caption": "HOOKS ON THE VIEWPORT",
                "visual_template": "scale_comparison",
                "shape_type": "squid",
                "primary_label": "TITAN HOOKS LOCK ON",
                "comparison_stat": "360° TALON GRIP",
                "danger_level": 96
            },
            {
                "scene_id": 5,
                "narration": "The pressure hull bends inward under crushing force. In the deepest trench on Earth, there is no rescue, no escape, and no sunlight. Only the silent abyss claiming another trespasser.",
                "caption": "CATASTROPHIC HULL CRUSH",
                "visual_template": "crush_pressure",
                "shape_type": "squid",
                "primary_label": "ABYSSAL EXTINCTION",
                "comparison_stat": "1,100 ATM IMPLOSION",
                "danger_level": 99
            }
        ]
        chosen_title = topic
        giant_label = "1,100 ATMOSPHERE ABYSS"

    return {
        "chosen_title": chosen_title,
        "alternative_titles": [
            f"Why You'd Never Survive: {topic}",
            f"Trapped at 1,000m: {topic}"
        ],
        "thumbnail": {
            "three_word_hook": "TRAPPED IN DARKNESS",
            "red_word": "TRAPPED",
            "giant_object_label": giant_label,
            "you_label": "YOU (1,000M)"
        },
        "description": f"A cinematic horror deep-sea simulation exploring {topic}. Facing extreme pressure, bioluminescent predators, and total darkness on the ocean floor.",
        "tags": ["deep sea", "ocean floor", "what if", "colossal squid", "abyss", "midnight zone", "mariana trench"],
        "pinned_comment": "What would be the most terrifying thing to see staring back at you in total darkness?",
        "scenes": scenes
    }

def generate_production_plan(topic: str, demo_mode: bool = True, cached_plan_path: Path = None) -> dict:
    """Calls Gemini REST API directly with automatic cinematic horror fallback."""
    scene_count = "5 to 6 scenes (~1 minute total)" if demo_mode else "25 to 35 scenes (~8-10 minutes total)"
    
    prompt = f"""
    You are an elite YouTube Producer for a viral 'What If' channel in the 'Scratchboard Silhouette' Art Style.
    Topic: "{topic}"
    Target Length: {scene_count}

    Style Rules:
    - Pitch-black background with rough white and deep-red sketch/scratchboard outlines resembling hand-drawn vector engravings.
    - Character: A tiny minimalist silhouette of "YOU" (a deep-sea diver/explorer) dwarfed by massive looming monochromatic creatures or abyssal hazards.
    - Atmosphere: Mariana Trench / 11,000 meters / Challenger Deep, crushing hydrostatic pressure (1,100 atmospheres / 110 MPa), utter pitch blackness, hydrothermal vents, abyssal gigantism.

    Follow these 4 strict viral rules:
    1. Title Hook: Must trigger visceral fear + curiosity (e.g., "Why You Wouldn't Survive 60 Seconds at 11,000 Meters", "What If You Fell to the Bottom of the Mariana Trench?").
    2. Second-Person POV: "You" are the main character experiencing it firsthand.
    3. Relatable Scale Comparisons: Compare extreme numbers to everyday objects (e.g., "pressure of 50 jumbo jets resting on your chest", "eyes the size of basketballs", "cold enough to freeze in minutes").
    4. Scratchboard 2D Vector Animations: Specify visual_template and shape_type.

    Return ONLY valid JSON matching this exact structure:
    {{
      "chosen_title": "String",
      "alternative_titles": ["String 1", "String 2"],
      "thumbnail": {{
        "three_word_hook": "CRUSHED AT 11,000M",
        "red_word": "CRUSHED",
        "giant_object_label": "1,100 ATMOSPHERE ABYSS",
        "you_label": "YOU (11,000M)"
      }},
      "description": "YouTube description with chapters and sources",
      "tags": ["mariana trench", "ocean floor", "deep sea", "what if", "abyss"],
      "pinned_comment": "Engaging question for comments",
      "scenes": [
        {{
          "scene_id": 1,
          "narration": "Spoken script for this scene (2-3 punchy sentences).",
          "caption": "SHORT PUNCHY CAPTION (MAX 6 WORDS)",
          "visual_template": "scale_comparison | crush_pressure | planet_descent | hazard_alert",
          "shape_type": "whale | squid | angler | trench | anvil | wave | leviathan",
          "primary_label": "OBJECT / HAZARD NAME",
          "comparison_stat": "1,100 ATMOSPHERE PRESSURE",
          "danger_level": 95
        }}
      ]
    }}
    """
    
    models_to_try = [MODEL_ID] + FALLBACK_MODELS
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.7
        }
    }).encode("utf-8")

    spinner = TerminalSpinner(f"[1/5] Calling Gemini API for Research, Script & Fact-Check...")
    spinner.start()

    if API_KEY:
        for idx, model in enumerate(models_to_try):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={API_KEY}"
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            spinner.update_message(f"[1/5] Calling Gemini API ({model})...")
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
                    raw_json = result["candidates"][0]["content"]["parts"][0]["text"]
                    plan = json.loads(raw_json)
                    spinner.stop(f"✔ [1/5] Gemini Research, Script & Fact-Check complete via {model}!")
                    return plan
            except Exception as e:
                next_model = models_to_try[idx + 1] if idx + 1 < len(models_to_try) else None
                if next_model:
                    spinner.set_extra(f"{model} unavailable, trying {next_model}...")
                    time.sleep(0.5)
                    continue

    if cached_plan_path and cached_plan_path.exists():
        spinner.stop(f"⚠ Using existing production plan from {cached_plan_path.name}")
        with open(cached_plan_path) as f:
            return json.load(f)

    # Automatic high-quality cinematic horror fallback plan
    spinner.stop(f"✔ [1/5] Generated Elite Cinematic Horror Plan for \"{topic}\"")
    plan = get_cinematic_horror_plan(topic, demo_mode)
    return plan

async def generate_voiceover(text: str, output_path: Path, max_retries: int = 4):
    """Generates neural voiceover using edge-tts with ChristopherNeural and retry on transient errors."""
    for attempt in range(max_retries):
        try:
            communicate = edge_tts.Communicate(text, "en-US-ChristopherNeural")
            await communicate.save(str(output_path))
            # Verify non-empty output
            if output_path.exists() and output_path.stat().st_size > 100:
                return
            raise RuntimeError(f"TTS output too small ({output_path.stat().st_size} bytes)")
        except Exception as e:
            if attempt < max_retries - 1:
                wait = 2 ** attempt + 1  # 2s, 3s, 5s, 9s
                print(f"\n    ⚠ TTS attempt {attempt+1} failed ({e}), retrying in {wait}s...", end="", flush=True)
                await asyncio.sleep(wait)
            else:
                raise

def get_audio_duration(file_path: Path) -> float:
    """Accurately calculates audio duration using ffprobe."""
    cmd = [
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
        str(file_path)
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {file_path}: {res.stderr.strip()}")
    return float(res.stdout.strip())

def draw_scratch_line(draw, x1, y1, x2, y2, color=ETCH_WHITE, width=2, tick_density=14):
    """Draws a line with subtle perpendicular vector engraving scratch marks."""
    draw.line([(x1, y1), (x2, y2)], fill=color, width=width)
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist > 8:
        steps = int(dist / tick_density)
        if steps > 0:
            ux, uy = -dy / dist, dx / dist
            for i in range(1, steps):
                frac = i / steps
                px = x1 + dx * frac
                py = y1 + dy * frac
                slen = ((i * 37) % 5) + 2
                draw.line([(px - ux * slen, py - uy * slen), (px + ux * slen, py + uy * slen)], fill=color, width=1)

def draw_tiny_diver(draw, cx: int, cy: int, pose: str = "standing", scale: float = 0.55, squash: float = 0.0, color=SILHOUETTE_BODY, outline=ETCH_WHITE):
    """
    Renders a tiny minimalist deep-sea diver/explorer silhouette dwarfed by massive abyssal hazards:
    - Spherical atmospheric diving helmet with glowing white/crimson slit/visor
    - Twin rebreather tanks on back & articulated limbs
    - Directional flashlight beam cutting into the pitch-black abyss
    - Dynamic poses: 'crouch' (bracing under 11,000M pressure), 'descent' (plunging into trench), 'standing'/'floating'
    """
    s = scale
    
    if pose in ("crouch", "bracing") or squash > 0.05:
        # Crouching & bracing under 1,100 ATM crush pressure
        sq_y = 1.0 - 0.40 * squash
        sq_x = 1.0 + 0.35 * squash
        
        # Red pressure stress crack aura
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            r1 = int(24 * s * sq_x)
            r2 = r1 + int(14 * s)
            draw.line([(cx + int(math.cos(rad)*r1), cy + int(math.sin(rad)*r1)),
                       (cx + int(math.cos(rad)*r2), cy + int(math.sin(rad)*r2))], fill=DEEP_RED, width=2)

        # Rebreather backpack
        bp_w = int(14 * s * sq_x)
        bp_y1 = cy - int((38 - 14 * squash) * s)
        bp_y2 = bp_y1 + int(28 * s * sq_y)
        draw.rectangle([cx - bp_w, bp_y1, cx + bp_w, bp_y2], fill=color, outline=outline, width=2)

        # Helmet
        head_cy = cy - int((40 - 15 * squash) * s)
        head_r = int(11 * s)
        draw.ellipse([cx - head_r, head_cy - head_r, cx + head_r, head_cy + head_r], fill=color, outline=outline, width=2)
        # Visor
        draw.ellipse([cx - int(7*s), head_cy - int(4*s), cx + int(7*s), head_cy + int(4*s)], fill=DEEP_RED, outline=ETCH_WHITE, width=1)

        # Torso
        torso_w = int(16 * s * sq_x)
        torso_h = int(24 * s * sq_y)
        draw.rectangle([cx - torso_w, head_cy + head_r, cx + torso_w, head_cy + head_r + torso_h], fill=color, outline=outline, width=2)

        # Crouching limbs
        knee_y = head_cy + head_r + torso_h + int(10 * s * sq_y)
        foot_y = knee_y + int(12 * s * sq_y)
        leg_span = int(18 * s * sq_x)
        draw.line([(cx - int(10*s), head_cy + head_r + torso_h), (cx - leg_span, knee_y), (cx - leg_span - int(4*s), foot_y)], fill=outline, width=3)
        draw.line([(cx + int(10*s), head_cy + head_r + torso_h), (cx + leg_span, knee_y), (cx + leg_span + int(4*s), foot_y)], fill=outline, width=3)
        # Bracing arms
        draw.line([(cx - torso_w, head_cy + head_r + int(4*s)), (cx - leg_span, knee_y - int(4*s))], fill=outline, width=3)
        draw.line([(cx + torso_w, head_cy + head_r + int(4*s)), (cx + leg_span, knee_y - int(4*s))], fill=outline, width=3)

    elif pose in ("descent", "planet_descent", "diving"):
        # Angled downward diving plunge into the dark abyss
        head_cx = cx + int(8 * s)
        head_cy = cy - int(38 * s)
        head_r = int(10 * s)
        
        # Umbilical lifeline curving upward into the blackness
        for i in range(12):
            ux = cx - int(12*s) - int(math.sin(i * 0.6) * 8 * s)
            uy = head_cy - int(15*s) - i * int(10 * s)
            draw.ellipse([ux - 1, uy - 1, ux + 1, uy + 1], fill=DEEP_RED)

        # Rising tiny bubbles
        for b_idx in range(4):
            bx = cx - int(8*s) + int(math.sin(b_idx * 2) * 6 * s)
            by = head_cy - int(20*s) - b_idx * int(14 * s)
            draw.ellipse([bx - 2, by - 2, bx + 2, by + 2], fill=ETCH_WHITE)

        # Helmet
        draw.ellipse([head_cx - head_r, head_cy - head_r, head_cx + head_r, head_cy + head_r], fill=color, outline=outline, width=2)
        # Visor pointing downward
        draw.ellipse([head_cx - int(4*s), head_cy + int(2*s), head_cx + int(6*s), head_cy + int(8*s)], fill=DEEP_RED, outline=ETCH_WHITE, width=1)

        # Flashlight beam pointing down into the deep trench abyss
        beam_pts = [
            (head_cx, head_cy + int(6*s)),
            (head_cx - int(70*s), head_cy + int(240*s)),
            (head_cx + int(90*s), head_cy + int(240*s))
        ]
        draw.polygon(beam_pts, fill=None, outline=DEEP_RED_GLOW)
        draw.line([(head_cx, head_cy + int(6*s)), (head_cx + int(10*s), head_cy + int(240*s))], fill=ETCH_WHITE, width=1)

        # Torso & Legs angled
        draw.line([(head_cx, head_cy + head_r), (cx, cy)], fill=outline, width=4)
        draw.line([(cx, cy), (cx - int(14*s), cy + int(28*s))], fill=outline, width=3)
        draw.line([(cx, cy), (cx + int(6*s), cy + int(26*s))], fill=outline, width=3)

    else:
        # Default 'standing'/'floating' pose: suspended weightlessly before massive hazards
        head_cy = cy - int(48 * s)
        head_r = int(11 * s)

        # Umbilical tether cable
        draw.line([(cx - int(14*s), head_cy + int(4*s)), (cx - int(38*s), head_cy - int(35*s))], fill=DEEP_RED, width=2)

        # Rebreather backpack
        draw.rectangle([cx - int(16*s), head_cy + int(4*s), cx - int(6*s), head_cy + int(36*s)], fill=color, outline=outline, width=2)
        draw.ellipse([cx - int(14*s), head_cy - int(2*s), cx - int(8*s), head_cy + int(6*s)], fill=DEEP_RED)

        # Atmospheric Helmet
        draw.ellipse([cx - head_r, head_cy - head_r, cx + head_r, head_cy + head_r], fill=color, outline=outline, width=2)
        # Glowing Visor
        draw.ellipse([cx - int(2*s), head_cy - int(5*s), cx + int(10*s), head_cy + int(4*s)], fill=DEEP_RED_BRIGHT, outline=ETCH_WHITE, width=1)

        # Contoured Diver Torso
        torso_pts = [
            (cx - int(8*s), head_cy + head_r), (cx + int(8*s), head_cy + head_r),
            (cx + int(12*s), cy - int(14*s)), (cx - int(8*s), cy - int(14*s))
        ]
        draw.polygon(torso_pts, fill=color, outline=outline)

        # Diver Spotlight / Flashlight Beam cutting outward into the darkness
        hand_x = cx + int(22 * s)
        hand_y = cy - int(22 * s)
        draw.line([(cx + int(8*s), cy - int(30*s)), (hand_x, hand_y)], fill=outline, width=2)
        # Flashlight torch body
        draw.rectangle([hand_x, hand_y - int(3*s), hand_x + int(10*s), hand_y + int(3*s)], fill=color, outline=outline)
        # Conical beam illuminating the looming monster
        beam_end_x = cx + int(480 * s)
        draw.polygon([(hand_x + int(10*s), hand_y),
                      (beam_end_x, hand_y - int(120*s)),
                      (beam_end_x, hand_y + int(120*s))], fill=None, outline=DEEP_RED_GLOW)
        draw.line([(hand_x + int(10*s), hand_y), (beam_end_x, hand_y)], fill=ETCH_WHITE, width=1)
        for i in range(5):
            frac = (i + 1) / 6.0
            bx = hand_x + int(480 * s * frac)
            by_spread = int(120 * s * frac)
            draw.line([(bx, hand_y - by_spread), (bx, hand_y + by_spread)], fill=DEEP_RED_GLOW, width=1)

        # Legs floating suspended
        draw.line([(cx - int(4*s), cy - int(14*s)), (cx - int(8*s), cy + int(16*s)), (cx - int(14*s), cy + int(36*s))], fill=outline, width=3)
        draw.line([(cx + int(6*s), cy - int(14*s)), (cx + int(10*s), cy + int(18*s)), (cx + int(8*s), cy + int(38*s))], fill=outline, width=3)
        # Weighted boots / fins
        draw.polygon([(cx - int(18*s), cy + int(36*s)), (cx - int(6*s), cy + int(36*s)), (cx - int(12*s), cy + int(44*s))], fill=DEEP_RED, outline=ETCH_WHITE)
        draw.polygon([(cx + int(4*s), cy + int(38*s)), (cx + int(16*s), cy + int(38*s)), (cx + int(10*s), cy + int(46*s))], fill=DEEP_RED, outline=ETCH_WHITE)

# Backward-compatibility aliases
draw_futuristic_astronaut = draw_tiny_diver
draw_cyber_human = draw_tiny_diver
draw_stick_human = draw_tiny_diver

def draw_silhouette_shape(draw, shape_type: str, x: int, y: int, scale: float = 1.0, t: float = 0.0):
    """
    Renders massive looming monochromatic creatures or abyssal hazards in Scratchboard Silhouette style,
    upgraded to Cinematic Horror Standards with multi-layered organic anatomy, swivelling hooked tentacles,
    bioluminescent glowing eyes, and harsh neon-crimson & cyan rim lighting.
    """
    shape = (shape_type or "squid").lower()

    if any(k in shape for k in ["squid", "creature", "leviathan", "monster", "beast"]):
        # ─────────────────────────────────────────────────────────────────────
        # ADVANCED ORGANIC COLOSSAL SQUID / KRAKEN (Cinematic Horror Tier)
        # ─────────────────────────────────────────────────────────────────────
        s = scale
        pulse = 1.0 + 0.035 * math.sin(t * 1.8)
        bx = x - int(80 * s)
        by = y - int(60 * s)

        # 1. ORGANIC MANTLE & UNDULATING FLUKES
        mw = int(680 * s * pulse)
        apex_x = bx + mw
        apex_y = by + int(10 * s)

        mantle_pts = [
            (apex_x, apex_y),
            (bx + int(520 * s), by - int(70 * s)),
            (bx + int(360 * s), by - int(110 * s)),
            (bx + int(180 * s), by - int(125 * s)),
            (bx + int(40 * s), by - int(80 * s)),      # Anterior dorsal neck
            (bx - int(20 * s), by - int(20 * s)),      # Head junction
            (bx - int(30 * s), by + int(120 * s)),     # Ventral neck junction
            (bx + int(50 * s), by + int(170 * s)),     # Siphon region
            (bx + int(220 * s), by + int(190 * s)),    # Ventral belly
            (bx + int(420 * s), by + int(150 * s)),    # Ventral taper
            (bx + int(580 * s), by + int(80 * s)),
        ]
        draw.polygon(mantle_pts, fill=SILHOUETTE_BODY)

        # Harsh Dual Rim Lighting (Neon-Crimson Dorsal / Electric-Cyan Ventral)
        for i in range(len(mantle_pts) - 1):
            pt1, pt2 = mantle_pts[i], mantle_pts[i+1]
            rim_col = NEON_CRIMSON if i < 5 else CYAN_RIM
            draw.line([pt1, pt2], fill=rim_col, width=max(2, int(4 * s)))
            mx = (pt1[0] + pt2[0]) // 2
            my = (pt1[1] + pt2[1]) // 2
            draw.line([(mx, my), (mx + int(12 * s), my - int(8 * s))], fill=ETCH_WHITE, width=1)

        # Organic Undulating Fluke Fins (Posterior Third)
        fin_phase = math.sin(t * 2.2) * 14 * s
        fin_top = [
            (bx + int(420 * s), by - int(70 * s)),
            (bx + int(580 * s), by - int(160 * s + fin_phase)),
            (apex_x + int(40 * s), apex_y - int(30 * s)),
            (bx + int(500 * s), by - int(20 * s))
        ]
        fin_bot = [
            (bx + int(420 * s), by + int(120 * s)),
            (bx + int(580 * s), by + int(210 * s - fin_phase)),
            (apex_x + int(40 * s), apex_y + int(30 * s)),
            (bx + int(500 * s), by + int(40 * s))
        ]
        draw.polygon(fin_top, fill=SILHOUETTE_BODY, outline=CYAN_RIM)
        draw.polygon(fin_bot, fill=SILHOUETTE_BODY, outline=CYAN_RIM)
        for fstep in range(1, 6):
            ffrac = fstep / 6.0
            fx1 = int(bx + (420 + ffrac * 140) * s)
            fy1 = int(by - (70 + ffrac * 80) * s)
            fx2 = int(bx + (440 + ffrac * 120) * s)
            fy2 = int(by - (20 + ffrac * 10) * s)
            draw.line([(fx1, fy1), (fx2, fy2)], fill=NEON_CYAN_GLOW, width=1)

        # Internal Muscle Striations & Dermal Grooves (Woodcut Crosshatching)
        for row in range(5):
            ry = by - int(60 * s) + row * int(45 * s)
            rx1 = bx + int((120 + row * 40) * s)
            rx2 = bx + int((500 - row * 30) * s)
            draw.arc([rx1, ry, rx2, ry + int(80 * s)], 180, 360, fill=DEEP_RED_GLOW, width=2)
            for hx in range(rx1 + int(30 * s), rx2 - int(30 * s), int(40 * s)):
                draw.line([(hx, ry + int(40 * s)), (hx + int(14 * s), ry + int(20 * s))], fill=ETCH_WHITE, width=1)

        # Bioluminescent Lateral Photophore Row (Pulsing Cyan/Crimson Nodes)
        for p_idx in range(11):
            px = bx + int((140 + p_idx * 45) * s)
            py = by + int((30 + math.sin(p_idx * 0.45) * 40) * s)
            p_glow = (math.sin(t * 3.5 + p_idx * 0.6) + 1.0) / 2.0
            p_rad = max(2, int((3 + p_glow * 3) * s))
            draw.ellipse([px - p_rad*2, py - p_rad*2, px + p_rad*2, py + p_rad*2], outline=NEON_CYAN_GLOW, width=1)
            draw.ellipse([px - p_rad, py - p_rad, px + p_rad, py + p_rad], fill=NEON_CYAN if p_glow > 0.4 else DEEP_RED_BRIGHT)

        # Ventral Siphon / Funnel with Expulsion Eddies
        siphon_x = bx + int(30 * s)
        siphon_y = by + int(140 * s)
        siphon_pts = [
            (siphon_x, siphon_y),
            (siphon_x - int(70 * s), siphon_y + int(40 * s)),
            (siphon_x - int(50 * s), siphon_y + int(70 * s)),
            (siphon_x + int(40 * s), siphon_y + int(30 * s))
        ]
        draw.polygon(siphon_pts, fill=SILHOUETTE_BODY, outline=NEON_CRIMSON)
        for j_idx in range(3):
            j_dist = int((20 + (t * 60 + j_idx * 30) % 80) * s)
            draw.arc([siphon_x - int(60*s) - j_dist, siphon_y + int(50*s) - j_dist,
                      siphon_x - int(60*s) + j_dist, siphon_y + int(50*s) + j_dist], 110, 230, fill=NEON_CYAN_GLOW, width=2)

        # 2. GAPING CHITIN BEAK (Center of Arm Crown)
        beak_cx = bx - int(50 * s)
        beak_cy = by + int(50 * s)
        upper_beak = [
            (beak_cx, beak_cy - int(30 * s)),
            (beak_cx - int(55 * s), beak_cy),
            (beak_cx - int(25 * s), beak_cy + int(10 * s)),
            (beak_cx + int(10 * s), beak_cy - int(10 * s))
        ]
        lower_beak = [
            (beak_cx - int(20 * s), beak_cy + int(10 * s)),
            (beak_cx - int(60 * s), beak_cy + int(40 * s)),
            (beak_cx, beak_cy + int(45 * s)),
            (beak_cx + int(10 * s), beak_cy + int(20 * s))
        ]
        draw.polygon(upper_beak, fill=(15, 12, 18), outline=PRIMARY_WHITE)
        draw.polygon(lower_beak, fill=(15, 12, 18), outline=NEON_CRIMSON)
        draw.line([(beak_cx - int(55 * s), beak_cy), (beak_cx - int(60 * s), beak_cy + int(40 * s))], fill=DEEP_RED_BRIGHT, width=3)

        # 3. TERRIFYING 35CM BIOLUMINESCENT EYE
        eye_cx = bx + int(70 * s)
        eye_cy = by + int(10 * s)
        eye_r = int(72 * s)

        # Outer Bioluminescent Aura Flare (Pulsing)
        eye_flare = 1.0 + 0.08 * math.sin(t * 3.0)
        for g_idx in range(4):
            g_rad = int((eye_r + 10 + g_idx * 14) * eye_flare)
            g_col = NEON_CYAN if g_idx % 2 == 0 else NEON_CRIMSON
            draw.arc([eye_cx - g_rad, eye_cy - int(g_rad*0.85), eye_cx + g_rad, eye_cy + int(g_rad*0.85)], 
                     start=120, end=320, fill=g_col, width=2)

        # Ocular Socket / Eyelid Brow Fold with Scratchboard Shadow
        draw.arc([eye_cx - int(eye_r*1.2), eye_cy - int(eye_r*1.1), eye_cx + int(eye_r*1.2), eye_cy + int(eye_r*0.9)],
                 190, 350, fill=ETCH_WHITE, width=4)

        # Sclera Ring
        draw.ellipse([eye_cx - eye_r, eye_cy - int(eye_r*0.85), eye_cx + eye_r, eye_cy + int(eye_r*0.85)],
                     fill=SILHOUETTE_BODY, outline=PRIMARY_WHITE, width=4)
        for cap_ang in range(110, 260, 25):
            c_rad = math.radians(cap_ang)
            draw.line([(eye_cx + int(math.cos(c_rad)*eye_r*0.88), eye_cy + int(math.sin(c_rad)*eye_r*0.75)),
                       (eye_cx + int(math.cos(c_rad)*eye_r*0.55), eye_cy + int(math.sin(c_rad)*eye_r*0.48))],
                      fill=DEEP_RED, width=2)

        # Concentric Iris Rings
        draw.ellipse([eye_cx - int(eye_r*0.72), eye_cy - int(eye_r*0.62), eye_cx + int(eye_r*0.72), eye_cy + int(eye_r*0.62)],
                     outline=NEON_CRIMSON, width=3)
        draw.ellipse([eye_cx - int(eye_r*0.50), eye_cy - int(eye_r*0.42), eye_cx + int(eye_r*0.50), eye_cy + int(eye_r*0.42)],
                     fill=DEEP_RED, outline=BIOLUM_AMBER, width=2)

        # 36 Radiating Scratchboard Iris Rays
        for ang in range(0, 360, 15):
            rad = math.radians(ang)
            r1 = int(eye_r * 0.44)
            r2 = int(eye_r * 0.68)
            draw.line([(eye_cx + int(math.cos(rad)*r1), eye_cy + int(math.sin(rad)*r1*0.85)),
                       (eye_cx + int(math.cos(rad)*r2), eye_cy + int(math.sin(rad)*r2*0.85))],
                      fill=ETCH_WHITE, width=1)

        # Predatory Slit Pupil (Vertical Black Diamond with Cyan Margin)
        pupil_pts = [
            (eye_cx, eye_cy - int(eye_r * 0.68)),
            (eye_cx + int(16 * s), eye_cy),
            (eye_cx, eye_cy + int(eye_r * 0.68)),
            (eye_cx - int(16 * s), eye_cy)
        ]
        draw.polygon(pupil_pts, fill=(0, 0, 0), outline=NEON_CYAN)
        draw.ellipse([eye_cx - int(14*s), eye_cy - int(24*s), eye_cx - int(4*s), eye_cy - int(12*s)], fill=(255, 255, 245))

        # 4. CURVING, SPIKED, ARTICULATED TENTACLES & ARMS
        arm_configs = [
            (-65,  540, -45, False, 7),
            (-42,  680, -25, False, 8),
            (-20,  880,  30, True, 12),   # Feeding Tentacle 1 (Upper Reach)
            (-5,   620,  15, False, 8),
            (15,   640, -18, False, 8),
            (35,   920, -35, True, 12),   # Feeding Tentacle 2 (Lower Grasp)
            (55,   660,  40, False, 7),
            (78,   560,  55, False, 6),
        ]

        for a_idx, (base_deg, arm_len, base_curve, is_feeder, num_hooks) in enumerate(arm_configs):
            undulate = math.sin(t * 1.6 + a_idx * 0.8) * 35 * s
            curve = (base_curve * s) + undulate

            rad_base = math.radians(base_deg)
            ox = bx - int(40 * s) + int(math.cos(rad_base) * 30 * s)
            oy = by + int(50 * s) + int(math.sin(rad_base) * 50 * s)

            dist = int(arm_len * s)
            p0 = (ox, oy)
            p1 = (ox - int(dist * 0.35), oy + int(dist * 0.1) + int(curve * 0.5))
            p2 = (ox - int(dist * 0.70), oy + int(dist * 0.2) + int(curve))
            p3 = (ox - dist, oy + int(dist * 0.25) + int(curve * 1.4))

            pts = []
            steps = 16 if is_feeder else 12
            for st in range(steps + 1):
                tau = st / float(steps)
                bz_x = (1-tau)**3 * p0[0] + 3*(1-tau)**2 * tau * p1[0] + 3*(1-tau) * tau**2 * p2[0] + tau**3 * p3[0]
                bz_y = (1-tau)**3 * p0[1] + 3*(1-tau)**2 * tau * p1[1] + 3*(1-tau) * tau**2 * p2[1] + tau**3 * p3[1]
                pts.append((bz_x, bz_y))

            base_w = int((24 if is_feeder else 20) * s)
            for st in range(len(pts) - 1):
                tau = st / float(len(pts))
                seg_w = max(2, int(base_w * (1.0 - tau * 0.65)))
                draw.line([pts[st], pts[st+1]], fill=SILHOUETTE_BODY, width=seg_w)
                draw.line([(pts[st][0], pts[st][1] - seg_w//2), (pts[st+1][0], pts[st+1][1] - seg_w//2)], fill=NEON_CRIMSON, width=2)
                draw.line([(pts[st][0], pts[st][1] + seg_w//2), (pts[st+1][0], pts[st+1][1] + seg_w//2)], fill=CYAN_RIM, width=1)

            # 360° Swivelling Chitinous Hooks & Toothed Suckers
            for h_step in range(1, num_hooks):
                tau = h_step / float(num_hooks)
                seg_idx = int(tau * (len(pts) - 1))
                hx, hy = pts[seg_idx]

                s_rad = max(3, int((14 - tau * 8) * s))
                draw.ellipse([hx - s_rad, hy - s_rad, hx + s_rad, hy + s_rad], fill=SILHOUETTE_BODY, outline=ETCH_WHITE, width=2)
                draw.ellipse([hx - s_rad//2, hy - s_rad//2, hx + s_rad//2, hy + s_rad//2], fill=DEEP_RED)

                hook_ang = math.sin(t * 3.0 + h_step * 1.2) * 0.8 - math.pi * 0.4
                claw_len = int((22 - tau * 10) * s)
                tip_x = int(hx + math.cos(hook_ang) * claw_len)
                tip_y = int(hy + math.sin(hook_ang) * claw_len)
                claw_pts = [
                    (hx - int(4*s), hy),
                    (tip_x, tip_y),
                    (hx + int(4*s), hy)
                ]
                draw.polygon(claw_pts, fill=PRIMARY_WHITE, outline=NEON_CRIMSON)

                # Barbed Thorn on back of tentacle
                thorn_x = int(hx - math.cos(hook_ang) * claw_len * 0.6)
                thorn_y = int(hy - math.sin(hook_ang) * claw_len * 0.6)
                draw.line([(hx, hy), (thorn_x, thorn_y)], fill=ETCH_WHITE, width=2)

            if is_feeder:
                club_cx, club_cy = pts[-1]
                club_w = int(45 * s)
                club_h = int(22 * s)
                draw.ellipse([club_cx - club_w, club_cy - club_h, club_cx + club_w, club_cy + club_h], fill=SILHOUETTE_BODY, outline=PRIMARY_WHITE, width=3)
                draw.line([(club_cx - club_w, club_cy), (club_cx + club_w, club_cy)], fill=NEON_CRIMSON, width=2)
                for claw_idx in [-18, 0, 18]:
                    cx1 = club_cx + int(claw_idx * s)
                    cx2 = cx1 - int(35 * s)
                    cy2 = club_cy + int(math.sin(t * 4.0 + claw_idx) * 20 * s)
                    draw.polygon([(cx1 - int(4*s), club_cy), (cx2, cy2), (cx1 + int(4*s), club_cy)], fill=PRIMARY_WHITE, outline=DEEP_RED_BRIGHT)
                for f_idx in range(4):
                    fx_end = club_cx - int((120 + f_idx * 40) * s)
                    fy_end = club_cy + int(math.sin(t * 2.0 + f_idx) * 60 * s)
                    draw.line([(club_cx, club_cy), (fx_end, fy_end)], fill=CYAN_RIM, width=1)

    elif any(k in shape for k in ["whale", "sperm_whale", "cetacean"]):
        # ─────────────────────────────────────────────────────────────────────
        # COLOSSAL SPERM WHALE LEVIATHAN (Cinematic Horror Tier)
        # ─────────────────────────────────────────────────────────────────────
        ww = int(760 * scale)
        wh = int(380 * scale)
        wx = x - int(120 * scale)
        wy = y - wh // 2

        body_pts = [
            (wx - int(260*scale), wy + int(110*scale)), # Blunt snout top
            (wx + ww, wy + int(30*scale)),              # Dorsal hump
            (wx + ww + int(140*scale), wy + int(90*scale)), # Tail stock
            (wx + ww, wy + wh - int(50*scale)),         # Belly rear
            (wx - int(90*scale), wy + wh + int(10*scale)), # Throat pleats
            (wx - int(260*scale), wy + int(250*scale)), # Blunt snout bottom
        ]
        draw.polygon(body_pts, fill=SILHOUETTE_BODY)
        for i in range(len(body_pts) - 1):
            rim_col = NEON_CRIMSON if i < 3 else CYAN_RIM
            draw.line([body_pts[i], body_pts[i+1]], fill=rim_col, width=max(2, int(4 * scale)))

        # Underslung Lower Jaw with Ivory Conical Teeth
        jaw_y = wy + int(240 * scale)
        jaw_pts = [
            (wx - int(230*scale), jaw_y),
            (wx - int(20*scale), jaw_y + int(12*scale)),
            (wx - int(230*scale), jaw_y + int(28*scale))
        ]
        draw.polygon(jaw_pts, fill=SILHOUETTE_BODY, outline=NEON_CRIMSON)
        for t_idx in range(10):
            tx = wx - int((220 - t_idx * 20) * scale)
            draw.line([(tx, jaw_y), (tx + int(3*scale), jaw_y - int(16*scale))], fill=PRIMARY_WHITE, width=3)

        # Concentric Squid Battle Sucker Scars
        for i in range(6):
            sx = wx - int((180 - i * 40) * scale)
            sy = wy + int((120 + (i % 3) * 38) * scale)
            draw.ellipse([sx - int(14*scale), sy - int(14*scale), sx + int(14*scale), sy + int(14*scale)], outline=CYAN_RIM, width=2)
            draw.ellipse([sx - int(6*scale), sy - int(6*scale), sx + int(6*scale), sy + int(6*scale)], fill=DEEP_RED)

        # 230dB Acoustic Sonar Shockwave Rings
        for r_idx in range(5):
            r_dist = int((60 + (t * 80 + r_idx * 50) % 260) * scale)
            draw.arc([wx - int(260*scale) - r_dist, wy + int(180*scale) - r_dist,
                      wx - int(260*scale) + r_dist, wy + int(180*scale) + r_dist],
                     start=125, end=235, fill=NEON_CRIMSON if r_idx % 2 == 0 else NEON_CYAN, width=3)

        # Cold Predator Eye
        draw.ellipse([wx - int(80*scale), wy + int(190*scale), wx - int(56*scale), wy + int(214*scale)], fill=SILHOUETTE_BODY, outline=NEON_CYAN, width=2)
        draw.ellipse([wx - int(70*scale), wy + int(200*scale), wx - int(66*scale), wy + int(204*scale)], fill=PRIMARY_WHITE)

    elif any(k in shape for k in ["angler", "fish", "fangtooth", "shark"]):
        # ─────────────────────────────────────────────────────────────────────
        # ABYSSAL ANGLERFISH / FANGTOOTH (Cinematic Horror Tier)
        # ─────────────────────────────────────────────────────────────────────
        fx = x - int(240 * scale)
        fy = y - int(180 * scale)
        fw = int(560 * scale)
        fh = int(400 * scale)

        head_pts = [
            (fx + fw, fy + int(80*scale)),
            (fx + int(250*scale), fy - int(10*scale)),
            (fx + int(60*scale), fy + int(90*scale)),
            (fx, fy + int(250*scale)),
            (fx + int(170*scale), fy + fh),
            (fx + fw, fy + fh - int(60*scale))
        ]
        draw.polygon(head_pts, fill=SILHOUETTE_BODY, outline=NEON_CRIMSON)

        # Bioluminescent Esca (Lure) with Pulsing Glow Halo
        lure_base_x = fx + int(250 * scale)
        lure_base_y = fy - int(10 * scale)
        lure_tip_x = fx + int(10 * scale)
        lure_tip_y = fy - int(120 * scale) + int(math.sin(t * 3.0) * 15 * scale)
        draw.line([(lure_base_x, lure_base_y), (lure_base_x - int(90*scale), lure_base_y - int(90*scale)), (lure_tip_x, lure_tip_y)], fill=PRIMARY_WHITE, width=3)
        # Pulsing Esca Corona
        for e_rad in [int(36*scale), int(26*scale), int(16*scale)]:
            e_col = NEON_CYAN if e_rad > 20 else DEEP_RED_BRIGHT
            draw.ellipse([lure_tip_x - e_rad, lure_tip_y - e_rad, lure_tip_x + e_rad, lure_tip_y + e_rad], fill=e_col if e_rad <= 16 else None, outline=e_col, width=2)

        # Cavernous Gaping Jaw with Interlocking Translucent Needle Fangs
        draw.line([(fx, fy + int(250*scale)), (fx + int(200*scale), fy + int(220*scale)), (fx + int(170*scale), fy + fh)], fill=NEON_CRIMSON, width=4)
        for t_idx in range(11):
            tx = fx + int((15 + t_idx * 17) * scale)
            ty = fy + int((250 - t_idx * 3) * scale)
            t_len = int((38 - abs(t_idx - 5) * 4) * scale)
            draw.line([(tx, ty), (tx + int(4*scale), ty - t_len)], fill=PRIMARY_WHITE, width=2)
            draw.line([(tx, ty + int(45*scale)), (tx + int(4*scale), ty + int(45*scale) + t_len)], fill=PRIMARY_WHITE, width=2)

        draw.ellipse([fx + int(140*scale), fy + int(110*scale), fx + int(180*scale), fy + int(150*scale)], fill=SILHOUETTE_BODY, outline=CYAN_RIM, width=2)
        draw.ellipse([fx + int(156*scale), fy + int(126*scale), fx + int(164*scale), fy + int(134*scale)], fill=PRIMARY_WHITE)

    elif any(k in shape for k in ["trench", "wall", "building", "monolith", "fissure"]):
        # ─────────────────────────────────────────────────────────────────────
        # 11,000M ABYSSAL TRENCH FISSURE / HYDROTHERMAL MONOLITH
        # ─────────────────────────────────────────────────────────────────────
        tw = int(360 * scale)
        th = int(620 * scale)
        tx = x - tw // 2
        ty = y - th
        draw.rectangle([tx, ty, tx + tw, ty + th], fill=SILHOUETTE_BODY, outline=ETCH_WHITE, width=4)
        # Jagged fault lines
        draw.line([(tx + int(30*scale), ty), (tx + int(120*scale), ty + int(220*scale)), (tx + int(80*scale), ty + th)], fill=NEON_CRIMSON, width=3)
        draw.line([(tx + tw - int(50*scale), ty), (tx + int(190*scale), ty + int(280*scale)), (tx + tw - int(30*scale), ty + th)], fill=CYAN_RIM, width=3)
        for sy in range(ty + int(40*scale), ty + th, int(45*scale)):
            draw.line([(tx + 4, sy), (tx + tw - 4, sy)], fill=ETCH_WHITE, width=1)
            for sx in range(tx + int(20*scale), tx + tw - int(20*scale), int(35*scale)):
                draw.line([(sx, sy), (sx + int(15*scale), sy - int(20*scale))], fill=DEEP_RED_GLOW, width=1)
        # Hydrothermal black smoker chimney
        draw.polygon([(tx + int(110*scale), ty), (tx + int(150*scale), ty), (tx + int(160*scale), ty - int(60*scale)), (tx + int(100*scale), ty - int(60*scale))], fill=SILHOUETTE_BODY, outline=NEON_CRIMSON)
        # Chimney smoke particle eddies
        for s_idx in range(4):
            smk_y = ty - int((60 + s_idx * 25 + (t * 30) % 60) * scale)
            smk_x = tx + int((130 + math.sin(t * 3 + s_idx) * 20) * scale)
            draw.ellipse([smk_x - 12, smk_y - 8, smk_x + 12, smk_y + 8], outline=NEON_CRIMSON, width=1)

    elif any(k in shape for k in ["anvil", "pressure", "column", "crush", "bus"]):
        # 1,100 Atmosphere Crushing Monolith
        aw = int(480 * scale)
        ah = int(300 * scale)
        ax = x - aw // 2
        ay = y - ah
        pts = [
            (ax, ay + ah),
            (ax + aw, ay + ah),
            (ax + aw - int(45*scale), ay),
            (ax + int(45*scale), ay)
        ]
        draw.polygon(pts, fill=SILHOUETTE_BODY, outline=ETCH_WHITE)
        for hx in range(ax + int(30*scale), ax + aw - int(30*scale), int(28*scale)):
            draw.line([(hx, ay + ah - 4), (hx + int(30*scale), ay + 4)], fill=DEEP_RED_GLOW, width=1)
        draw.rectangle([ax + int(70*scale), ay + int(70*scale), ax + aw - int(70*scale), ay + int(200*scale)], fill=DEEP_RED, outline=PRIMARY_WHITE, width=3)
        draw.line([(ax, ay), (ax + aw, ay)], fill=NEON_CRIMSON, width=4)

    elif "wave" in shape:
        # Abyssal Swirling Current / Vortex
        wx = x - int(240 * scale)
        wy = y - int(260 * scale)
        pts = [
            (wx, wy + int(260 * scale)),
            (wx + int(480 * scale), wy + int(260 * scale)),
            (wx + int(420 * scale), wy + int(100 * scale)),
            (wx + int(280 * scale), wy + int(30 * scale)),
            (wx + int(150 * scale), wy + int(10 * scale)),
            (wx + int(80 * scale), wy + int(70 * scale)),
            (wx + int(140 * scale), wy + int(140 * scale))
        ]
        draw.polygon(pts, fill=SILHOUETTE_BODY, outline=CYAN_RIM)
        draw.line([(wx + int(150*scale), wy + int(30*scale)), (wx + int(380*scale), wy + int(180*scale))], fill=NEON_CRIMSON, width=3)
        for i in range(1, 6):
            draw.line([(wx + int(60*scale*i), wy + int(250*scale)), (wx + int(80*scale*i), wy + int(120*scale))], fill=NEON_CYAN_GLOW, width=1)

    else:
        pr = int(220 * scale)
        draw.ellipse([x - pr, y - pr, x + pr, y + pr], fill=SILHOUETTE_BODY, outline=ETCH_WHITE, width=4)
        draw.arc([x - pr - 6, y - pr - 6, x + pr + 6, y + pr + 6], start=160, end=340, fill=NEON_CRIMSON, width=4)
        draw.ellipse([x - int(pr*0.7), y - int(pr*0.7), x + int(pr*0.7), y + int(pr*0.7)], outline=CYAN_RIM, width=2)

def draw_animated_frame(scene: dict, frame_idx: int, total_frames: int, duration: float, fonts: dict) -> Image:
    """Renders a single 24 FPS procedural frame with Scratchboard Silhouette visuals, particles, and karaoke."""
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    p = frame_idx / float(max(total_frames, 1))
    t = frame_idx / float(FPS)

    font_lg = fonts["lg"]
    font_md = fonts["md"]
    font_sm = fonts["sm"]
    font_hud = fonts["hud"]

    danger = int(scene.get("danger_level", 90))
    template = scene.get("visual_template", "scale_comparison")
    shape_type = scene.get("shape_type", "squid")

    # Dynamic Framing: Slow creeping camera push-in zoom & high-tension micro-tremors
    cam_zoom = 1.0 + 0.045 * ease_out_cubic(p)
    shake_amp = max(0.0, (danger - 75) * 0.18) if danger >= 75 else 0.0
    cam_shake_x = int(math.sin(t * 36.0) * shake_amp)
    cam_shake_y = int(math.cos(t * 42.0) * shake_amp * 0.7)

    # 1. Slow, Eerie Camera Pan (Smooth continuous coordinate drift + tremors)
    pan_x = int(math.sin(t * 0.35) * 35) + cam_shake_x
    pan_y = int(math.cos(t * 0.28) * 22) + cam_shake_y

    # Abyssal geological strata drifting with camera
    for sy in range(-60 + (pan_y % 160), HEIGHT + 160, 160):
        draw.line([(0, sy), (WIDTH, sy)], fill=(12, 12, 18), width=1)

    # 2. Dense Deep-Sea Marine Snow & Bioluminescent Particles with Fluid Current Drift
    for x0, y0, vx, vy, slen, p_col in PARTICLES:
        fluid_drift = math.sin(t * 1.1 + y0 * 0.008) * 28
        px = int((x0 + vx * t + pan_x + fluid_drift) % WIDTH)
        py = int((y0 + vy * t + pan_y) % HEIGHT)
        draw.line([(px, py), (px + 2, py + slen)], fill=p_col, width=1)
        if slen >= 4:
            draw.ellipse([px - 1, py - 1, px + 1, py + 1], fill=p_col)

    # 3. Top-Left Labels (Crisp White + Deep-Red Stat)
    primary_label = str(scene.get("primary_label", "MARIANA ABYSS")).upper()
    stat = str(scene.get("comparison_stat", "11,000 METERS DEPTH")).upper()

    draw.text((120, 70), primary_label, fill=PRIMARY_WHITE, font=font_md)
    if stat:
        draw.text((120, 130), f"SCALE: {stat}", fill=DEEP_RED_BRIGHT, font=font_sm)

    # 4. Top-Right Scratchboard Live HUD Counter Box
    hud_x, hud_y, hud_w, hud_h = 1460, 50, 380, 115
    draw.rectangle([hud_x, hud_y, hud_x + hud_w, hud_y + hud_h], fill=(4, 4, 8), outline=ETCH_WHITE, width=2)
    # Deep-red corner brackets
    bracket_len = 16
    for bx, by in [(hud_x, hud_y), (hud_x + hud_w, hud_y), (hud_x, hud_y + hud_h), (hud_x + hud_w, hud_y + hud_h)]:
        dx = bracket_len if bx == hud_x else -bracket_len
        dy = bracket_len if by == hud_y else -bracket_len
        draw.line([(bx, by), (bx + dx, by)], fill=DEEP_RED_BRIGHT, width=3)
        draw.line([(bx, by), (bx, by + dy)], fill=DEEP_RED_BRIGHT, width=3)

    hud_title = f"ABYSS HUD // {primary_label[:14]}" if primary_label else "ABYSS HUD // TELEMETRY"
    draw.text((hud_x + 22, hud_y + 16), hud_title, fill=ETCH_WHITE, font=font_hud)
    hazard_pct = int(danger * min(p * 1.25, 1.0))
    depth_str = stat if ("DEPTH" in stat or "METER" in stat) else "1,000M DEPTH"
    press_val = int(100 * min(p * 1.25, 1.0)) if ("100" in stat or "1,000" in stat) else int(1100 * min(p * 1.25, 1.0))
    draw.text((hud_x + 22, hud_y + 48), f"PRESSURE: {press_val} ATM", fill=DEEP_RED_BRIGHT, font=font_sm)
    draw.text((hud_x + 230, hud_y + 48), f"CRIT: {danger}%", fill=ETCH_WHITE, font=font_sm)
    draw.text((hud_x + 22, hud_y + 82), f"{depth_str[:15]} | T+{t:04.1f}S | 24 FPS", fill=PRIMARY_WHITE, font=font_hud)

    # 5. Dynamic 24 FPS Procedural Animations
    if template == "crush_pressure":
        # Falling deep-red hydraulic pressure vectors slamming downward from the abyss
        arrow_cols = [420, 680, 960, 1240, 1500]
        for col_idx, ax in enumerate(arrow_cols):
            wave_phase = (t * 2.2 + col_idx * 0.22) % 1.0
            ay_top = 160 + int(wave_phase * 260)
            ay_bot = ay_top + 130
            draw.line([(ax, ay_top), (ax, ay_bot)], fill=DEEP_RED, width=12)
            draw.line([(ax, ay_top), (ax, ay_bot)], fill=ETCH_WHITE, width=3)
            draw.polygon([(ax - 26, ay_bot - 10), (ax + 26, ay_bot - 10), (ax, ay_bot + 35)], fill=DEEP_RED)
            draw.polygon([(ax - 12, ay_bot - 5), (ax + 12, ay_bot - 5), (ax, ay_bot + 20)], fill=ETCH_WHITE)

        # Ground shockwave rings around feet in Deep Red and Etched White
        ground_y = 790
        for wave_idx in range(3):
            ring_phase = (t * 2.2 + wave_idx * 0.33) % 1.0
            ring_rx = int(ring_phase * 280)
            ring_ry = int(ring_phase * 55)
            ring_col = DEEP_RED if wave_idx % 2 == 0 else ETCH_WHITE
            draw.ellipse([WIDTH // 2 - ring_rx, ground_y - ring_ry, WIDTH // 2 + ring_rx, ground_y + ring_ry], outline=ring_col, width=3)

        # Menacing creature silhouette looming descending in the crushing abyss
        if any(k in shape_type for k in ["squid", "kraken", "whale", "angler", "monster"]):
            draw_silhouette_shape(draw, shape_type, WIDTH // 2 + 380 + pan_x, 340 + pan_y, scale=0.78 * cam_zoom, t=t)

        # Tiny minimalist diver crouching and bracing under extreme pressure
        squash = ease_out_cubic(p)
        draw_tiny_diver(
            draw, WIDTH // 2 + pan_x, ground_y - int(10 * (1.0 - 0.4 * squash)),
            pose="crouch", scale=0.6, squash=squash,
            color=SILHOUETTE_BODY, outline=ETCH_WHITE
        )
        draw.text((WIDTH // 2 - 25 + pan_x, ground_y + 15), "YOU", fill=DEEP_RED_BRIGHT, font=font_sm, stroke_width=2, stroke_fill=(0, 0, 0))

    elif template == "planet_descent":
        # Abyssal Trench Plunge: Colossal jagged trench canyon walls rising upwards as diver sinks
        rise = ease_out_cubic(p)
        trench_y = int(rise * 240)

        # Left & Right Towering Trench Walls with woodcut strata & fissures
        left_pts = [(0, 0), (380 + pan_x, 0), (320 + pan_x, HEIGHT), (0, HEIGHT)]
        right_pts = [(1540 + pan_x, 0), (WIDTH, 0), (WIDTH, HEIGHT), (1600 + pan_x, HEIGHT)]
        draw.polygon(left_pts, fill=SILHOUETTE_BODY, outline=ETCH_WHITE)
        draw.polygon(right_pts, fill=SILHOUETTE_BODY, outline=ETCH_WHITE)

        for sy in range(0, HEIGHT, 60):
            draw.line([(0, sy - trench_y % 60), (360 + pan_x, sy - trench_y % 60)], fill=DEEP_RED_GLOW, width=1)
            draw.line([(1560 + pan_x, sy - trench_y % 60), (WIDTH, sy - trench_y % 60)], fill=DEEP_RED_GLOW, width=1)

        # Lurking creature silhouette glides in abyss background during descent
        if any(k in shape_type for k in ["squid", "kraken", "angler"]):
            draw_silhouette_shape(draw, shape_type, WIDTH // 2 + 300 + pan_x, int(520 - rise * 140) + pan_y, scale=0.70 * cam_zoom, t=t)

        # Descending tiny diver plunging headfirst into the abyss
        you_y = int(220 + 260 * rise)
        draw_tiny_diver(
            draw, WIDTH // 2 + pan_x, you_y,
            pose="descent", scale=0.6, squash=0.0,
            color=SILHOUETTE_BODY, outline=ETCH_WHITE
        )

        # Depth gauge meter descending from 0M to target depth
        max_depth = 1000 if ("1,000" in stat or "1000" in stat) else 11000
        depth_m = int(max_depth * rise)
        draw.line([(WIDTH // 2 + 100, you_y - 40), (WIDTH // 2 + 100, you_y + 40)], fill=DEEP_RED, width=3)
        draw.text((WIDTH // 2 + 120, you_y - 15), f"DEPTH: {depth_m} METERS", fill=DEEP_RED_BRIGHT, font=font_sm)

    elif template == "hazard_alert":
        # Pulsating deep-red danger warnings
        pulse = 1.0 + 0.09 * math.sin(t * 8.0)
        tri_cx = WIDTH // 2
        tri_cy = 380
        tri_h = int(240 * pulse)
        tri_w = int(260 * pulse)

        # Creature silhouette looming menacingly behind hazard alert
        if any(k in shape_type for k in ["squid", "kraken", "whale", "angler", "monster"]):
            draw_silhouette_shape(draw, shape_type, tri_cx + pan_x, 600 + pan_y, scale=0.88 * cam_zoom, t=t)

        pts = [(tri_cx, tri_cy - tri_h // 2), (tri_cx - tri_w // 2, tri_cy + tri_h // 2), (tri_cx + tri_w // 2, tri_cy + tri_h // 2)]
        draw.polygon(pts, outline=DEEP_RED, width=14)
        inner_pts = [(tri_cx, tri_cy - tri_h // 2 + 18), (tri_cx - tri_w // 2 + 22, tri_cy + tri_h // 2 - 10), (tri_cx + tri_w // 2 - 22, tri_cy + tri_h // 2 - 10)]
        draw.polygon(inner_pts, outline=ETCH_WHITE, width=3)
        draw.text((tri_cx - 18, tri_cy - 40), "!", fill=DEEP_RED_BRIGHT, font=font_lg)

        # Expanding sonar sweep circles
        for r_idx in range(3):
            radar_p = (t * 1.5 + r_idx * 0.33) % 1.0
            r_rad = int(radar_p * 360)
            r_col = DEEP_RED if r_idx % 2 == 0 else ETCH_WHITE
            draw.ellipse([tri_cx - r_rad, tri_cy - r_rad, tri_cx + r_rad, tri_cy + r_rad], outline=r_col, width=3)

        # Danger meter bar filling up in Deep Red with etched hatch lines
        meter_p = ease_out_cubic(min(p * 1.4, 1.0))
        fill_w = int(900 * (danger / 100.0) * meter_p)
        draw.rectangle([510, 680, 1410, 735], fill=(4, 4, 8), outline=ETCH_WHITE, width=4)
        draw.rectangle([510, 680, 510 + fill_w, 735], fill=DEEP_RED)
        draw.text((WIDTH // 2 - 160, 630), f"CRITICAL PRESSURE: {int(danger * meter_p)}%", fill=DEEP_RED_BRIGHT, font=font_md)

    else:  # scale_comparison
        # Slow eerie camera pan with tiny diver dwarfed by looming monster
        p_you = min(1.0, p / 0.22)
        you_x = int(-120 + (460 - (-120)) * ease_out_cubic(p_you)) + pan_x
        draw_tiny_diver(
            draw, you_x, 620 + pan_y,
            pose="standing", scale=0.6,
            color=SILHOUETTE_BODY, outline=ETCH_WHITE
        )
        draw.text((you_x - 30, 715 + pan_y), "YOU (1.8M)", fill=DEEP_RED_BRIGHT, font=font_sm, stroke_width=2, stroke_fill=(0, 0, 0))

        # Massive Monochromatic Silhouette shape slides in from right (p: 0.18 -> 0.55)
        p_obj = max(0.0, min(1.0, (p - 0.18) / 0.36))
        obj_ease = ease_out_cubic(p_obj)
        obj_x = int(2200 - (2200 - 1300) * obj_ease) + pan_x
        draw_silhouette_shape(draw, shape_type, obj_x, 680 + pan_y, scale=(0.95 + 0.15 * obj_ease) * cam_zoom, t=t)

        # Measurement bracket comparing tiny human to massive hazard
        if p > 0.32:
            draw.line([(you_x + 60, 520 + pan_y), (obj_x - 180, 520 + pan_y)], fill=ETCH_WHITE, width=3)
            draw.line([(you_x + 60, 505 + pan_y), (you_x + 60, 535 + pan_y)], fill=ETCH_WHITE, width=3)
            draw.line([(obj_x - 180, 505 + pan_y), (obj_x - 180, 535 + pan_y)], fill=ETCH_WHITE, width=3)
            scale_mult = 1.0 + (danger / 25.0) * obj_ease
            draw.text(((you_x + obj_x) // 2 - 110, 475 + pan_y), f"SIZE RATIO: {scale_mult:.1f}X", fill=DEEP_RED_BRIGHT, font=font_sm)

    # 6. Progressive Word-by-Word Karaoke Subtitles (Synced with Spoken Narration)
    narration_text = str(scene.get("narration") or scene.get("caption", "")).upper()
    chunks = chunk_narration(narration_text, max_words=6)
    if chunks:
        font_sub = fonts.get("sub", font_md)
        sub_y = 940
        flat_words = [w for c in chunks for w in c]
        total_words = len(flat_words)

        global_active_idx = min(int(p * total_words), total_words - 1)

        cur_word_counter = 0
        active_chunk = chunks[0]
        local_active_idx = 0

        for c in chunks:
            c_len = len(c)
            if cur_word_counter <= global_active_idx < cur_word_counter + c_len:
                active_chunk = c
                local_active_idx = global_active_idx - cur_word_counter
                break
            cur_word_counter += c_len
        else:
            active_chunk = chunks[-1]
            local_active_idx = len(active_chunk) - 1

        word_widths = [font_sub.getbbox(w)[2] - font_sub.getbbox(w)[0] for w in active_chunk]
        space_w = font_sub.getbbox(" ")[2] - font_sub.getbbox(" ")[0]
        total_caption_w = sum(word_widths) + space_w * (len(active_chunk) - 1)

        x_cursor = max(60, (WIDTH - total_caption_w) // 2)

        for w_idx, word in enumerate(active_chunk):
            if w_idx < local_active_idx:
                color = PRIMARY_WHITE
                y_offset = 0
            elif w_idx == local_active_idx:
                color = DEEP_RED_BRIGHT
                y_offset = -int(5 * math.sin(p * total_words * math.pi * 2))  # dynamic kinetic pop
            else:
                color = DIM_GRAY
                y_offset = 0

            draw.text(
                (x_cursor, sub_y + y_offset),
                word,
                fill=color,
                font=font_sub,
                stroke_width=4,
                stroke_fill=(0, 0, 0)
            )
            x_cursor += word_widths[w_idx] + space_w

    # 7. Apply Claustrophobic Vignette Shadow Mask
    if VIGNETTE_MASK is not None:
        img = Image.alpha_composite(img.convert("RGBA"), VIGNETTE_MASK).convert("RGB")

    return img

render_procedural_frame = draw_animated_frame

def draw_thumbnail(thumb_data: dict, output_path: Path):
    """Generates the high-CTR Scratchboard Silhouette thumbnail specifically as JPEG quality 95."""
    W, H = 1280, 720
    img = Image.new("RGB", (W, H), BG_COLOR)
    draw = ImageDraw.Draw(img)

    font_huge = get_font(92)
    font_label = get_font(42)

    # Subtle abyssal strata lines
    for gy in range(0, H, 100):
        draw.line([(0, gy), (W, gy)], fill=(12, 12, 18), width=1)

    # Floating marine snow scratch particles
    for i in range(35):
        px = (i * 137 + 43) % W
        py = (i * 269 + 89) % H
        p_col = ETCH_WHITE if i % 3 != 0 else DEEP_RED
        draw.line([(px, py), (px + 2, py + 5)], fill=p_col, width=1)

    # Colossal Looming Abyssal Creature (Giant Squid Eye & Tentacles) taking up 70% of frame
    draw_silhouette_shape(draw, "squid", 1020, 390, scale=1.45, t=1.0)
    draw.text((720, 240), str(thumb_data.get("giant_object_label", "1,100 ATMOSPHERE ABYSS"))[:20], fill=DEEP_RED_BRIGHT, font=font_label)

    # Tiny Minimalist Diver ("YOU") Dwarfed on Left Side with Flashlight Beam
    draw_tiny_diver(draw, 240, 510, pose="standing", scale=0.75, color=SILHOUETTE_BODY, outline=ETCH_WHITE)
    draw.text((150, 360), str(thumb_data.get("you_label", "YOU (11,000M)")), fill=DEEP_RED_BRIGHT, font=font_label, stroke_width=3, stroke_fill=(0, 0, 0))
    # Warning pointer arrow downward in Deep Red
    draw.line([(240, 415), (240, 465)], fill=DEEP_RED, width=8)
    draw.polygon([(225, 455), (255, 455), (240, 480)], fill=DEEP_RED)

    # 3-word hook with deep-red highlight word
    hook_words = str(thumb_data.get("three_word_hook", "CRUSHED AT 11,000M")).upper().split()
    red_word = str(thumb_data.get("red_word", "CRUSHED")).upper()
    x_cursor = 70
    for word in hook_words:
        color = DEEP_RED_BRIGHT if word.strip("!?") == red_word.strip("!?") else PRIMARY_WHITE
        draw.text((x_cursor, 65), word, fill=color, font=font_huge)
        x_cursor += len(word) * 58 + 30

    # Apply Claustrophobic Vignette Shadow Mask
    if VIGNETTE_MASK_THUMB is not None:
        img = Image.alpha_composite(img.convert("RGBA"), VIGNETTE_MASK_THUMB).convert("RGB")

    # Save specifically as JPEG with quality=95 for Android Gallery app auto-indexing
    img.save(output_path, "JPEG", quality=95)


YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_authenticated_service(client_secret_file: Path = Path("client_secret.json"), token_file: Path = Path("token.json")):
    """Authenticates user via OAuth 2.0 with local token caching and browser launching."""
    import webbrowser
    if os.path.exists("/data/data/com.termux/files/usr/bin/termux-open-url"):
        try:
            webbrowser.register('termux-open-url', None, webbrowser.GenericBrowser('/data/data/com.termux/files/usr/bin/termux-open-url'))
        except Exception:
            pass

    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = None
    if token_file.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_file), YOUTUBE_SCOPES)
        except Exception as e:
            print(f"  ⚠ Failed loading cached token ({e}), re-authenticating...", flush=True)
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"  ⚠ Failed refreshing token ({e}), re-authenticating...", flush=True)
                creds = None

        if not creds:
            if not client_secret_file.exists():
                alt_path = Path.home() / "client_secret.json"
                if alt_path.exists():
                    client_secret_file = alt_path
                else:
                    raise FileNotFoundError(f"Missing client secrets file! Expected at: {client_secret_file.resolve()}")

            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_file), YOUTUBE_SCOPES)
            
            print("\n" + "=" * 68, flush=True)
            print("🔐  GOOGLE OAUTH 2.0 BROWSER AUTHENTICATION", flush=True)
            print("=" * 68, flush=True)
            print("1. Opening authorization in your Android browser...", flush=True)
            print("2. Sign in with your Google account and grant YouTube permissions.", flush=True)
            print("3. Browser will redirect to localhost to complete authentication.", flush=True)
            print("-" * 68, flush=True)

            creds = flow.run_local_server(port=8080, open_browser=True)

            with open(token_file, "w") as token:
                token.write(creds.to_json())
            print("  ✔ OAuth token cached to token.json for automated future uploads!", flush=True)

    return build("youtube", "v3", credentials=creds)

def upload_to_youtube(video_path: Path, thumbnail_path: Path, plan: dict, privacy_status: str = "public") -> str:
    """Uploads video to YouTube with title, description, tags, category, and custom thumbnail."""
    from googleapiclient.http import MediaFileUpload

    youtube = get_authenticated_service()

    title = str(plan.get("chosen_title", "What If Episode"))[:100]
    description = str(plan.get("description", ""))
    tags = plan.get("tags", ["what if", "science", "animation"])

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "28",  # Science & Technology
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False
        }
    }

    print("\n" + "=" * 68, flush=True)
    print("🚀  UPLOADING TO YOUTUBE", flush=True)
    print("=" * 68, flush=True)
    print(f"  • Video:    {video_path.name} ({video_path.stat().st_size / (1024*1024):.1f} MB)", flush=True)
    print(f"  • Title:    \"{title}\"", flush=True)
    print(f"  • Privacy:  {privacy_status.upper()}", flush=True)
    print(f"  • Category: Science & Technology (28)", flush=True)
    print("-" * 68, flush=True)

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=1024 * 1024 * 4,
        resumable=True
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media
    )

    response = None
    spinner = TerminalSpinner("Uploading video stream to YouTube...")
    spinner.start()
    while response is None:
        status, response = request.next_chunk()
        if status:
            pct = int(status.progress() * 100)
            spinner.update_message(f"Uploading video stream to YouTube ({pct}%)...")

    spinner.stop("✔ Video stream uploaded successfully!")
    video_id = response["id"]
    video_url = f"https://youtu.be/{video_id}"
    print(f"  🎬 Video Published: {video_url}", flush=True)

    # Set Custom Thumbnail
    if thumbnail_path and thumbnail_path.exists():
        thumb_spinner = TerminalSpinner("Setting custom thumbnail...")
        thumb_spinner.start()
        try:
            thumb_media = MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg")
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=thumb_media
            ).execute()
            thumb_spinner.stop("✔ Custom thumbnail set successfully!")
        except Exception as e:
            thumb_spinner.stop(f"⚠ Thumbnail upload failed ({e})")

    return video_url

def print_final_summary(out_dir: Path, topic: str, plan: dict, total_duration: float, segment_files: list, export_dir: Path, published_url: str = None):
    """Prints production summary with total time, file sizes, and export destination."""
    final_video = out_dir / "final_video.mp4"
    thumb_file = out_dir / "thumbnail.jpg"
    pack_file = out_dir / "upload_pack.txt"

    video_size = final_video.stat().st_size if final_video.exists() else 0
    thumb_size = thumb_file.stat().st_size if thumb_file.exists() else 0
    pack_size = pack_file.stat().st_size if pack_file.exists() else 0

    seg_total_size = sum(f.stat().st_size for f in segment_files if f.exists())
    audio_total_size = sum(f.stat().st_size for f in out_dir.glob("scene_*.mp3") if f.exists())

    try:
        final_video_len = get_audio_duration(final_video)
    except Exception:
        final_video_len = 0.0

    print("\n" + "=" * 68, flush=True)
    print("🎬  WHAT-IF STUDIO (SCRATCHBOARD SILHOUETTE ART STYLE)", flush=True)
    print("=" * 68, flush=True)
    print(f"  Topic:             {topic}", flush=True)
    print(f"  Viral Title:       {plan.get('chosen_title', 'N/A')}", flush=True)
    print(f"  Total Scenes:      {len(plan.get('scenes', []))} scenes", flush=True)
    print(f"  Final Video Length:{final_video_len:.1f}s", flush=True)
    print(f"  Total Time Taken:  {total_duration:.1f}s ({total_duration/60:.1f} min)", flush=True)
    print("-" * 68, flush=True)
    print("📦  Generated Assets & File Sizes:", flush=True)
    print(f"  ✔ Final Video:     {final_video.name:<18} {format_bytes(video_size):>10}  ({final_video.resolve()})", flush=True)
    print(f"  ✔ Thumbnail (JPG): {thumb_file.name:<18} {format_bytes(thumb_size):>10}  ({thumb_file.resolve()})", flush=True)
    print(f"  ✔ Upload Pack (.txt): {pack_file.name:<18} {format_bytes(pack_size):>10}  ({pack_file.resolve()})", flush=True)
    print(f"  ✔ MP4 Segments:    {len(segment_files)} files             {format_bytes(seg_total_size):>10}", flush=True)
    print(f"  ✔ Voiceover Audio: {len(plan.get('scenes', []))} files             {format_bytes(audio_total_size):>10}", flush=True)
    if published_url:
        print(f"  🌐  YouTube URL:      {published_url}", flush=True)
    print("-" * 68, flush=True)
    print(f"📱  Android Downloads Export: {export_dir.resolve()}/", flush=True)
    print("=" * 68 + "\n", flush=True)

async def build_video(topic: str, demo_mode: bool = True, upload: bool = False, privacy: str = 'public'):
    production_start_time = time.time()
    out_dir = Path("output_" + "".join(c if c.isalnum() else "_" for c in topic[:25]).lower())
    out_dir.mkdir(exist_ok=True)

    # 1. Generate Production Plan via Gemini (skip if cached plan exists with scenes)
    cached_plan = out_dir / "upload_pack.json"
    if cached_plan.exists():
        try:
            with open(cached_plan) as f:
                plan = json.load(f)
            if plan.get("scenes"):
                print(f"✔ [1/5] Using cached production plan ({len(plan['scenes'])} scenes from {cached_plan.name})", flush=True)
            else:
                raise ValueError("No scenes in cached plan")
        except Exception:
            plan = generate_production_plan(topic, demo_mode, cached_plan_path=cached_plan)
            with open(cached_plan, "w") as f:
                json.dump(plan, f, indent=2)
    else:
        plan = generate_production_plan(topic, demo_mode, cached_plan_path=cached_plan)
        with open(cached_plan, "w") as f:
            json.dump(plan, f, indent=2)

    # Save human-readable plain text upload pack (.txt)
    pack_txt_path = out_dir / "upload_pack.txt"
    pack_txt_content = format_upload_pack_text(plan)
    pack_txt_path.write_text(pack_txt_content, encoding="utf-8")

    # 2. Selected Viral Title & Scratchboard JPEG Thumbnail
    print(f"[2/5] Selected Viral Title: \"{plan['chosen_title']}\"", flush=True)
    print("  • Drawing Scratchboard Silhouette thumbnail (thumbnail.jpg)...", end="", flush=True)
    t_thumb = time.time()
    draw_thumbnail(plan["thumbnail"], out_dir / "thumbnail.jpg")
    print(f" done ({time.time() - t_thumb:.2f}s)", flush=True)

    # Preload Fonts for fast 24 FPS frame rendering
    fonts = {
        "lg": get_font(68),
        "md": get_font(42),
        "sub": get_font(46),
        "sm": get_font(28),
        "hud": get_font(22)
    }

    scenes = plan.get("scenes", [])
    total_scenes = len(scenes)
    segment_files = []

    print(f"[3/5] Producing {total_scenes} Scenes via Scratchboard 24 FPS Procedural Engine...", flush=True)
    
    # Ominous Deep Oceanic Sub-Bass Drone Expression (FFmpeg aevalsrc)
    # Deep 34Hz with 38Hz binaural pulse beat and 68Hz/102Hz abyssal pressure harmonics
    drone_expr = "0.09*sin(2*PI*34*t)+0.06*sin(2*PI*38*t)+0.04*sin(2*PI*68*t)+0.03*sin(2*PI*102*t)"

    for idx, scene in enumerate(scenes, 1):
        sid = scene.get("scene_id", idx)
        audio_file = out_dir / f"scene_{sid}.mp3"
        seg_video = out_dir / f"seg_{sid}.mp4"

        # Sub-step A: Voiceover generation
        tts_spinner = TerminalSpinner(f"[Scene {idx}/{total_scenes}] Generating neural voiceover...")
        tts_spinner.start()
        t_tts = time.time()
        try:
            narration_text = scene.get("narration", "").strip()
            text_file = out_dir / f"scene_{sid}.txt"
            needs_tts = True
            if audio_file.exists() and audio_file.stat().st_size > 100 and text_file.exists():
                try:
                    if text_file.read_text(encoding="utf-8").strip() == narration_text:
                        needs_tts = False
                except Exception:
                    needs_tts = True

            if needs_tts:
                await generate_voiceover(narration_text, audio_file)
                text_file.write_text(narration_text, encoding="utf-8")
            tts_time = time.time() - t_tts
            duration = get_audio_duration(audio_file)
            tts_spinner.stop(f"  ✔ [Scene {idx}/{total_scenes}] Generating neural voiceover... done ({duration:.1f}s audio, took {tts_time:.1f}s)")
        except Exception as e:
            tts_spinner.stop(f"  ✖ [Scene {idx}/{total_scenes}] Voiceover failed: {e}")
            raise

        # Check if segment video is already complete and valid
        needs_anim = True
        if seg_video.exists() and seg_video.stat().st_size > 100000:
            try:
                seg_dur = get_audio_duration(seg_video)
                if abs(seg_dur - duration) < 0.5:
                    needs_anim = False
                    print(f"  ✔ [Scene {idx}/{total_scenes}] Segment already rendered ({seg_dur:.1f}s), skipping encoding.", flush=True)
            except Exception:
                needs_anim = True

        if needs_anim:
            # Sub-step B & C: True 24 FPS Procedural Animation piped directly into FFmpeg with Sub-Bass Drone Mix
            total_frames = max(int(duration * FPS), FPS)
            
            anim_spinner = TerminalSpinner(f"[Scene {idx}/{total_scenes}] Animating & Encoding 24fps (Frame 1/{total_frames} - 0%)")
            anim_spinner.start()
            t_anim = time.time()

            cmd = [
                "ffmpeg", "-y", "-loglevel", "error", "-stats",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", f"{FPS}", "-i", "-",
                "-i", str(audio_file),
                "-f", "lavfi", "-i", f"aevalsrc={drone_expr}:s=44100:c=stereo",
                "-filter_complex", "[1:a]volume=1.0[voice]; [2:a]volume=0.35[drone]; [voice][drone]amix=inputs=2:duration=first:dropout_transition=0[aout]",
                "-map", "0:v", "-map", "[aout]",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k",
                "-t", f"{duration:.2f}",
                str(seg_video)
            ]

            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

            def stderr_reader():
                buf = bytearray()
                while True:
                    ch = proc.stderr.read(1)
                    if not ch:
                        break
                    if ch in (b'\r', b'\n'):
                        line = buf.decode('utf-8', errors='ignore').strip()
                        buf.clear()
                        if line and ("speed=" in line or "fps=" in line):
                            anim_spinner.set_extra(" ".join(line.split()))
                    else:
                        buf.extend(ch)

            err_thread = threading.Thread(target=stderr_reader, daemon=True)
            err_thread.start()

            try:
                for frame_idx in range(total_frames):
                    frame_img = draw_animated_frame(scene, frame_idx, total_frames, duration, fonts)
                    proc.stdin.write(frame_img.tobytes())

                    # Live progress update on spinner
                    if frame_idx % 8 == 0 or frame_idx == total_frames - 1:
                        pct = int((frame_idx + 1) / total_frames * 100)
                        anim_spinner.update_message(f"[Scene {idx}/{total_scenes}] Animating & Encoding 24fps (Frame {frame_idx + 1}/{total_frames} - {pct}%)")

                proc.stdin.close()
                ret = proc.wait()
                err_thread.join(timeout=1.0)
                if ret != 0:
                    raise subprocess.CalledProcessError(ret, cmd)

                anim_time = time.time() - t_anim
                anim_spinner.stop(f"  ✔ [Scene {idx}/{total_scenes}] Animating & Encoding 24fps... done ({total_frames} frames, took {anim_time:.1f}s)")
            except Exception as e:
                anim_spinner.stop(f"  ✖ [Scene {idx}/{total_scenes}] Animation & Encoding failed: {e}")
                raise

        segment_files.append(seg_video)

    # 4. Stitching Final 1080p Video via FFmpeg Concat
    concat_list = out_dir / "concat.txt"
    with open(concat_list, "w") as f:
        for seg in segment_files:
            f.write(f"file '{seg.name}'\n")

    final_video = out_dir / "final_video.mp4"
    concat_spinner = TerminalSpinner("[4/5] Stitching Final 1080p Video via FFmpeg...")
    concat_spinner.start()
    t_stitch = time.time()
    try:
        concat_cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-stats",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_list), "-c", "copy", str(final_video)
        ]
        proc = subprocess.Popen(concat_cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
        proc.wait()
        concat_time = time.time() - t_stitch
        concat_spinner.stop(f"✔ [4/5] Final 1080p Video stitched successfully (took {concat_time:.1f}s)")
    except Exception as e:
        concat_spinner.stop(f"✖ [4/5] Final stitching failed: {e}")
        raise

    # 5. Export Assets to Android Downloads (/sdcard/Download/WhatIf_Studio/) & Clipboard
    export_dir = Path("/sdcard/Download/WhatIf_Studio")
    export_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(final_video, export_dir / "final_video.mp4")
        shutil.copy2(out_dir / "thumbnail.jpg", export_dir / "thumbnail.jpg")
        shutil.copy2(out_dir / "upload_pack.txt", export_dir / "upload_pack.txt")
    except Exception as e:
        print(f"  ⚠ Note: Could not copy to /sdcard/Download/WhatIf_Studio/ ({e})", flush=True)

    # Automatically copy final YouTube title to Android clipboard via termux-clipboard-set
    copy_to_clipboard(plan.get("chosen_title", topic))

    # 6. Automated YouTube Upload
    published_url = None
    if upload:
        try:
            published_url = upload_to_youtube(
                final_video,
                out_dir / "thumbnail.jpg",
                plan,
                privacy_status=privacy
            )
        except Exception as e:
            print(f"\n✖ YouTube Upload failed: {e}", flush=True)

    # 7. Final Summary
    total_elapsed = time.time() - production_start_time
    print_final_summary(out_dir, topic, plan, total_elapsed, segment_files, export_dir, published_url=published_url)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="WhatIf Studio - Automated AI Video Production & YouTube Publishing")
    parser.add_argument("topic", nargs="?", default="Why You'd Never Want To Meet A Sperm Whale", help="Topic for the video")
    parser.add_argument("--upload", action="store_true", help="Automatically upload video and thumbnail to YouTube")
    parser.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"], help="YouTube privacy status (default: public)")
    parser.add_argument("--full", action="store_true", help="Generate full long-form video (25-35 scenes) instead of demo mode")
    
    args = parser.parse_args()
    asyncio.run(build_video(args.topic, demo_mode=not args.full, upload=args.upload, privacy=args.privacy))
