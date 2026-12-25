import asyncio, hashlib, json, math, os, random, re, shutil, struct, subprocess, wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

try:
    import edge_tts
except ImportError:
    raise SystemExit("ERROR: edge-tts belum terinstall.")

FPS, XFADE_SEC, SAMPLE_RATE = 24, 0.35, 44100
SHOT_LEAD_SEC, LINE_GAP_SEC, SHOT_TAIL_SEC = 0.14, 0.20, 0.24

OUT_DIR = Path(os.environ.get("OUTPUT_DIR", "output"))
WORK_DIR, ASSETS_DIR = Path("work_render"), Path("assets")
SCENES_DIR, MUSIC_DIR, SFX_DIR = ASSETS_DIR / "scenes", ASSETS_DIR / "music", ASSETS_DIR / "sfx"

# Profil suara anak-anak alami berbasis id-ID-GadisNeural (tanpa suara pria dewasa)
VOICE_MAP = {
    "leo":     ("id-ID-GadisNeural", "+6%",  "+16Hz"),  # ceria 6 tahun
    "narator": ("id-ID-GadisNeural", "+0%",  "+2Hz"),   # pendongeng hangat
    "teman_1": ("id-ID-GadisNeural", "+10%", "+26Hz"),  # teman kecil imut
    "teman_2": ("id-ID-GadisNeural", "-1%",  "+8Hz"),   # teman ramah kalem
}
SPEAKER_COLOR = {
    "leo": "&H00FFFFFF", "narator": "&H00F0F7FF",
    "teman_1": "&H0066EAFF", "teman_2": "&H00A6FF9E",  # BGR ASS
}
MOODS = {
    "pagi_cerah":  {"sky": ((110,200,255),(235,250,255)), "h1": (122,205,110), "h2": (86,175,86),  "sun": (255,238,130), "tint": (255,240,185,22), "sp": (255,248,180)},
    "taman_siang": {"sky": ((64,178,255), (200,242,255)), "h1": (106,204,98),  "h2": (68,168,72),  "sun": (255,232,105), "tint": (255,252,220,16), "sp": (255,255,210)},
    "hutan_segar": {"sky": ((86,194,190), (205,245,216)), "h1": (74,172,100),  "h2": (46,132,74),  "sun": (245,250,180), "tint": (180,245,200,22), "sp": (210,255,195)},
    "ajaib_emas":  {"sky": ((255,176,98), (255,240,185)), "h1": (146,198,92),  "h2": (100,158,70), "sun": (255,246,168), "tint": (255,215,120,28), "sp": (255,240,150)},
    "sore_hangat": {"sky": ((246,128,118),(255,220,162)), "h1": (126,164,88),  "h2": (82,126,66),  "sun": (255,206,112), "tint": (255,170,120,30), "sp": (255,225,170)},
    "lucu_ceria":  {"sky": ((128,212,255),(255,240,250)), "h1": (132,216,116), "h2": (88,182,92),  "sun": (255,236,124), "tint": (255,220,240,18), "sp": (255,220,245)},
}
VALID_SFX = {"pop", "boing", "sparkle", "whoosh", "splash", "chirp", "laugh", "sneeze", "chime"}
TRANSITIONS = ["fade", "smoothleft", "smoothright", "dissolve", "fadewhite"]

def run(cmd, check=True):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"Gagal ({' '.join(map(str, cmd[:5]))}):\n{p.stderr[-1200:]}")
    return p

def ffprobe_dur(path):
    p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)], check=False)
    try:
        return max(0.0, float(p.stdout.strip()))
    except Exception:
        return 0.0

def ffprobe_info(path):
    p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], check=False)
    try:
        return json.loads(p.stdout) if p.returncode == 0 else {}
    except Exception:
        return {}

def find_font(size):
    for fp in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ):
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()

def clean_text(text):
    t = str(text or "").strip().replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", re.sub(r"[*_#`~<>]+", "", t)).strip()

def normalize_episode(ep):
    shots = ep.get("shots")
    if isinstance(shots, list) and shots:
        out = []
        for idx, s in enumerate(shots, 1):
            dlgs = []
            for d in s.get("dialogues") or []:
                tx = clean_text(d.get("text"))
                if tx:
                    sp = str(d.get("speaker", "leo")).strip().lower()
                    dlgs.append({"speaker": sp if sp in VOICE_MAP else "leo", "text": tx})
            if not dlgs:
                fb = clean_text(s.get("narration") or s.get("dialogue") or s.get("text"))
                if fb:
                    dlgs.append({"speaker": "leo", "text": fb})
            if not dlgs:
                continue
            cam = str(s.get("camera", "zoom_in")).strip().lower()
            mood = str(s.get("bg_mood", "pagi_cerah")).strip().lower()
            sfx = str(s.get("sfx", "none")).strip().lower()
            out.append({
                "shot_no": int(s.get("shot_no") or idx),
                "camera": cam if cam in {"zoom_in","zoom_out","pan_left","pan_right","close_up","shake_laugh"} else "zoom_in",
                "bg_mood": mood if mood in MOODS else "pagi_cerah",
                "sfx": sfx if sfx in VALID_SFX else "none",
                "dialogues": dlgs,
            })
        if out:
            return out
    cams = ["zoom_in", "pan_right", "close_up", "pan_left", "zoom_out", "shake_laugh"]
    moods = list(MOODS.keys())
    out = []
    for idx, sc in enumerate(ep.get("scenes") or [], 1):
        nar = clean_text(sc.get("narration") or sc.get("text"))
        if nar:
            out.append({
                "shot_no": idx, "camera": cams[(idx-1)%len(cams)], "bg_mood": moods[(idx-1)%len(moods)],
                "sfx": "chirp" if idx == 1 else "none",
                "dialogues": [{"speaker": "leo" if idx % 2 else "narator", "text": nar}],
            })
    return out

def find_leo_master():
    for name in ("leo_master.png", "leo_master.jpg", "leo_master.jpeg", "leo_master.webp"):
        p = ASSETS_DIR / name
        if p.exists():
            return p
    if ASSETS_DIR.exists():
        for p in sorted(ASSETS_DIR.iterdir()):
            if p.is_file() and "leo" in p.stem.lower() and p.suffix.lower() in {".png",".jpg",".jpeg",".webp"}:
                return p
    return None

def find_shot_asset(shot_no):
    if not SCENES_DIR.exists():
        return None, None
    v_ext, i_ext = {".mp4",".mov",".webm",".mkv"}, {".png",".jpg",".jpeg",".webp"}
    files = {p.stem.lower(): p for p in SCENES_DIR.iterdir() if p.is_file()}
    pats = [f"shot_{shot_no:02d}", f"shot_{shot_no}", f"shot{shot_no:02d}", f"shot{shot_no}",
            f"scene_{shot_no:02d}", f"scene_{shot_no}", f"scene{shot_no:02d}", f"scene{shot_no}", f"{shot_no:02d}", f"{shot_no}"]
    for exts, kind in ((v_ext, "video"), (i_ext, "image")):
        for pat in pats:
            if pat in files and files[pat].suffix.lower() in exts:
                return kind, files[pat]
    for p in sorted(SCENES_DIR.iterdir()):
        if not p.is_file():
            continue
        low = p.stem.lower()
        for pref in (f"shot_{shot_no:02d}_", f"scene_{shot_no:02d}_", f"{shot_no:02d}_"):
            if low.startswith(pref):
                if p.suffix.lower() in v_ext:
                    return "video", p
                if p.suffix.lower() in i_ext:
                    return "image", p
    return None, None

def pick_music(ep_id):
    if not MUSIC_DIR.exists():
        return None
    tracks = sorted(p for p in MUSIC_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".mp3",".wav",".m4a",".ogg",".flac"})
    return tracks[int(hashlib.md5(ep_id.encode()).hexdigest(), 16) % len(tracks)] if tracks else None

def find_sfx(name):
    if not name or name == "none" or not SFX_DIR.exists():
        return None
    for ext in (".wav", ".mp3", ".ogg", ".m4a"):
        p = SFX_DIR / f"{name}{ext}"
        if p.exists():
            return p
    return None

def write_wav(path, samples, sr=22050):
    buf = bytearray()
    for s in samples:
        buf += struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(buf)

def synth_bgm(out_wav):
    """Fallback loop musik anak marimba/ukulele lembut (C major, 112 BPM, 4 bar)."""
    sr, beat = 22050, 60.0 / 112.0
    n = int(sr * 16 * beat)
    mix = [0.0] * n
    def tone(t0, ln, f, amp, kind="m"):
        i0 = int(t0 * sr)
        for k in range(int(ln * sr)):
            idx = i0 + k
            if idx >= n: break
            t = k / sr
            if kind == "m":
                e = min(1.0, t/0.008) * math.exp(-t*5.8)
                v = math.sin(2*math.pi*f*t) + 0.28*math.sin(4*math.pi*f*t)*math.exp(-t*10) + 0.12*math.sin(8*math.pi*f*t)*math.exp(-t*22)
            else:
                e = min(1.0, t/0.08) * min(1.0, max(0.0, (ln-t)/0.18))
                v = math.sin(2*math.pi*f*t) + 0.18*math.sin(4*math.pi*f*t)
            mix[idx] += v * e * amp
    chords = [
        (0, 130.81, [261.63,329.63,392.0,523.25]), (4, 196.00, [293.66,392.0,493.88,587.33]),
        (8, 220.00, [261.63,329.63,440.0,523.25]), (12, 174.61, [261.63,349.23,440.0,523.25]),
    ]
    for b0, bf, arp in chords:
        tone(b0*beat, 3.9*beat, bf, 0.18, "p")
        for j in range(4):
            tone((b0+j)*beat, 0.48, arp[j], 0.14)
            tone((b0+j+0.5)*beat, 0.30, arp[(j+2)%4], 0.08)
    mel = [(0,523.25,.45),(.5,587.33,.35),(1,659.25,.5),(2,783.99,.55),(3,659.25,.45),
           (4,587.33,.45),(4.5,659.25,.35),(5,783.99,.5),(6,587.33,.55),(7,493.88,.45),
           (8,523.25,.45),(8.5,659.25,.35),(9,880,.55),(10,783.99,.45),(11,659.25,.45),
           (12,698.46,.45),(12.5,659.25,.35),(13,587.33,.45),(14,523.25,.7)]
    for b, f, ln in mel:
        tone(b*beat, ln, f, 0.20)
    sc = 0.70 / max(1e-6, max(abs(x) for x in mix))
    write_wav(out_wav, [x * sc for x in mix], sr)
    return out_wav

def synth_sfx(name, out_wav):
    sr, rng = 22050, random.Random(name)
    if name == "pop":
        n, ph, s = int(sr*0.16), 0.0, []
        for i in range(n):
            t = i/n; ph += 2*math.pi*(260+560*(t**0.7))/sr
            s.append(0.65*math.sin(ph)*math.sin(math.pi*t)*math.exp(-t*3))
    elif name == "boing":
        n, ph, s = int(sr*0.48), 0.0, []
        for i in range(n):
            t = i/sr; f = 230+170*math.sin(2*math.pi*8.5*t)*math.exp(-t*3.5)+250*t
            ph += 2*math.pi*f/sr; s.append(0.6*math.sin(ph)*min(1,t/0.015)*math.exp(-t*4.2))
    elif name == "sparkle":
        n, s = int(sr*0.72), [0.0]*int(sr*0.72)
        for idx, f in enumerate((1046.5,1318.5,1568,2093,2637)):
            i0 = int(idx*0.08*sr)
            for k in range(int(0.36*sr)):
                if i0+k >= n: break
                t = k/sr; s[i0+k] += 0.28*math.sin(2*math.pi*f*t)*min(1,t/0.008)*math.exp(-t*8.5)
    elif name == "chime":
        n, s = int(sr*0.70), [0.0]*int(sr*0.70)
        for ts, f in ((0,783.99),(0.18,1046.5)):
            i0 = int(ts*sr)
            for k in range(int(0.5*sr)):
                if i0+k >= n: break
                t = k/sr; s[i0+k] += 0.35*(math.sin(2*math.pi*f*t)+0.2*math.sin(4*math.pi*f*t))*min(1,t/0.01)*math.exp(-t*6)
    elif name == "chirp":
        n, s = int(sr*0.42), [0.0]*int(sr*0.42)
        for ts in (0, 0.17):
            i0, ph, m = int(ts*sr), 0.0, int(0.13*sr)
            for k in range(m):
                if i0+k >= n: break
                u = k/m; ph += 2*math.pi*(2200+1100*math.sin(math.pi*u))/sr
                s[i0+k] += 0.38*math.sin(ph)*(math.sin(math.pi*u)**1.3)
    elif name == "whoosh":
        n, prev, s = int(sr*0.5), 0.0, []
        for i in range(n):
            u = i/n; a = 0.06+0.28*math.sin(math.pi*u)
            prev += a*(rng.uniform(-1,1)-prev); s.append(0.75*prev*(math.sin(math.pi*u)**1.8))
    elif name == "splash":
        n, prev, s = int(sr*0.55), 0.0, []
        for i in range(n):
            u = i/n; prev = 0.65*prev+0.35*rng.uniform(-1,1)
            b = 0.22*math.sin(2*math.pi*(420+600*u)*(i/sr))*(0.5+0.5*math.sin(2*math.pi*16*(i/sr)))
            s.append(0.55*(prev+b)*min(1,u/0.05)*math.exp(-u*3.8))
    elif name == "laugh":
        n, s = int(sr*0.62), [0.0]*int(sr*0.62)
        for b, f0 in enumerate((620,680,640,720)):
            i0, ph, m = int(b*0.14*sr), 0.0, int(0.11*sr)
            for k in range(m):
                if i0+k >= n: break
                u = k/m; ph += 2*math.pi*(f0+90*math.sin(math.pi*u))/sr
                s[i0+k] += 0.34*math.sin(ph)*math.sin(math.pi*u)
    elif name == "sneeze":
        n, prev, s = int(sr*0.55), 0.0, []
        for i in range(n):
            u = i/n
            if u < 0.35:
                s.append(0.6*math.sin(2*math.pi*(520+250*u)*(i/sr))*(u/0.35)*0.3)
            else:
                v = (u-0.35)/0.65; prev = 0.45*prev+0.55*rng.uniform(-1,1)
                s.append(0.69*prev*min(1,v/0.08)*math.exp(-v*4.2))
    else:
        return None
    write_wav(out_wav, s, sr)
    return out_wav

async def tts_line(text, speaker, out_mp3):
    voice, rate, pitch = VOICE_MAP.get(speaker, VOICE_MAP["leo"])
    for att in range(3):
        r, p = (rate, pitch) if att < 2 else ("+0%", "+0Hz")
        try:
            await edge_tts.Communicate(text=text, voice=voice, rate=r, pitch=p).save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 400:
                return True
        except Exception as e:
            print(f"TTS retry {att+1}/3 ({speaker}): {e}")
            await asyncio.sleep(1.5 * (att + 1))
    return False

def to_std_wav(src, out_wav):
    run(["ffmpeg", "-y", "-i", str(src), "-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)])
    return ffprobe_dur(out_wav)

def make_silence(dur, out_wav):
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SAMPLE_RATE}",
         "-t", f"{max(0.05, dur):.3f}", "-c:a", "pcm_s16le", str(out_wav)])
    return dur

def concat_wavs(wavs, out_wav, lst):
    lst.write_text("\n".join(f"file '{Path(p).resolve().as_posix()}'" for p in wavs), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_wav)])
    return ffprobe_dur(out_wav)

def chunk_words(text, max_w=5):
    words = text.split()
    if len(words) <= max_w:
        return [text]
    res, i = [], 0
    while i < len(words):
        rem = len(words) - i
        if 4 <= rem <= max_w + 1:
            h = (rem + 1) // 2
            res += [" ".join(words[i:i+h]), " ".join(words[i+h:])]; break
        res.append(" ".join(words[i:i+max_w])); i += max_w
    return res

def fmt_srt(sec):
    ms = max(0, int(round(sec*1000))); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def fmt_ass(sec):
    cs = max(0, int(round(sec*100))); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def write_subtitles(cues, srt_p, ass_p, w, h):
    srt_p.write_text("\n".join(f"{i}\n{fmt_srt(c['start'])} --> {fmt_srt(c['end'])}\n{c['text']}\n" for i, c in enumerate(cues, 1)), encoding="utf-8")
    fs = max(34, int(h * (0.060 if w > h else 0.038)))
    mv = int(h * (0.065 if w > h else 0.11))
    ol = 3.8 if w > h else 3.4
    head = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Kids,DejaVu Sans,{fs},&H00FFFFFF,&H00FFFFFF,&H001A1A1A,&H80000000,-1,0,0,0,100,100,0.4,0,1,{ol},1.6,2,56,56,{mv},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    ev = []
    for c in cues:
        tx = c["text"].replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        ev.append(f"Dialogue: 0,{fmt_ass(c['start'])},{fmt_ass(c['end'])},Kids,{c['speaker']},0,0,0,,{{\\c{SPEAKER_COLOR.get(c['speaker'],'&H00FFFFFF')}}}{tx}")
    ass_p.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")

def draw_scene_bg(w, h, mood, shot_no):
    pal = MOODS.get(mood, MOODS["pagi_cerah"])
    top, bot = pal["sky"]
    img = Image.new("RGB", (w, h), bot); dr = ImageDraw.Draw(img)
    for y in range(h):
        t = (y / max(1, h-1)) ** 0.9
        dr.line([(0, y), (w, y)], fill=tuple(int(top[k] + (bot[k]-top[k])*t) for k in range(3)))
    img = img.convert("RGBA"); rng = random.Random(100 + shot_no)
    sun = Image.new("RGBA", (w, h), (0,0,0,0)); sd = ImageDraw.Draw(sun)
    sx, sy, rs = int(w*(0.20 if shot_no%2==0 else 0.80)), int(h*0.22), int(min(w,h)*0.13)
    for rm, a in ((2.9,32),(2.1,48),(1.45,72)):
        rr = int(rs*rm); sd.ellipse((sx-rr,sy-rr,sx+rr,sy+rr), fill=(*pal["sun"],a))
    sd.ellipse((sx-rs,sy-rs,sx+rs,sy+rs), fill=(*pal["sun"],235))
    img = Image.alpha_composite(img, sun.filter(ImageFilter.GaussianBlur(4)))
    cl = Image.new("RGBA", (w, h), (0,0,0,0)); cd = ImageDraw.Draw(cl)
    for _ in range(4):
        cx, cy = rng.randint(int(w*.08),int(w*.92)), rng.randint(int(h*.10),int(h*.36))
        cw = rng.randint(int(w*.12),int(w*.20)); ch = int(cw*0.36)
        cd.ellipse((cx-cw,cy-ch,cx+cw,cy+ch), fill=(255,255,255,200))
        cd.ellipse((cx-int(cw*.6),cy-int(ch*1.4),cx+int(cw*.5),cy+int(ch*.7)), fill=(255,255,255,215))
    img = Image.alpha_composite(img, cl.filter(ImageFilter.GaussianBlur(2)))
    hd = ImageDraw.Draw(img); sh = rng.randint(-int(w*.12), int(w*.12))
    hd.ellipse((-int(w*.25)+sh,int(h*.58),int(w*.75)+sh,int(h*1.35)), fill=(*pal["h1"],255))
    hd.ellipse((int(w*.28)-sh,int(h*.62),int(w*1.30)-sh,int(h*1.40)), fill=(*pal["h1"],255))
    hd.ellipse((-int(w*.18),int(h*.73),int(w*1.18),int(h*1.50)), fill=(*pal["h2"],255))
    cols = [(255,118,138),(255,224,96),(255,255,255),(195,145,255)]
    for _ in range(18):
        fx, fy, fr = rng.randint(int(w*.04),int(w*.96)), rng.randint(int(h*.80),int(h*.96)), rng.randint(5,10)
        hd.ellipse((fx-fr,fy-fr,fx+fr,fy+fr), fill=(*rng.choice(cols),220))
        hd.ellipse((fx-fr//2,fy-fr//2,fx+fr//2,fy+fr//2), fill=(255,232,95,240))
    return img

def has_alpha(im):
    if im.mode not in ("RGBA", "LA"):
        return False
    return sum(im.split()[-1].histogram()[:40]) / max(1, im.width * im.height) > 0.08

def build_canvas(out_png, w, h, mood, shot_no, cam, leo_p, scene_p=None):
    uw, uh = int(w*1.5), int(h*1.5)
    pal = MOODS.get(mood, MOODS["pagi_cerah"])
    if scene_p:
        base = Image.open(scene_p).convert("RGB")
        fit = ImageOps.fit(base, (uw, uh), Image.Resampling.LANCZOS, centering=(0.5, 0.36 if cam=="close_up" else 0.48))
        fit = ImageEnhance.Contrast(ImageEnhance.Color(fit).enhance(1.08)).enhance(1.04).convert("RGBA")
        canvas = Image.alpha_composite(fit, Image.new("RGBA", (uw, uh), pal["tint"]))
    elif leo_p:
        leo = Image.open(leo_p).convert("RGBA")
        if has_alpha(leo):
            canvas = draw_scene_bg(uw, uh, mood, shot_no)
            bb = leo.getbbox()
            if bb: leo = leo.crop(bb)
            th = int(uh * (0.88 if cam=="close_up" else (0.68 if shot_no%3==0 else 0.76)))
            tw = int(leo.width * (th / max(1, leo.height)))
            lr = leo.resize((tw, th), Image.Resampling.LANCZOS)
            cx = int(uw * (0.50 if cam=="close_up" or shot_no%3==1 else (0.36 if shot_no%3==0 else 0.64)))
            py = uh - th - int(uh * (0.01 if cam=="close_up" else 0.08))
            sh = Image.new("RGBA", (uw, uh), (0,0,0,0)); sw = int(tw*0.62); sy = py+th-int(uh*0.03)
            ImageDraw.Draw(sh).ellipse((cx-sw//2,sy-20,cx+sw//2,sy+24), fill=(25,45,20,95))
            canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(10)))
            canvas.alpha_composite(lr, (cx - tw//2, py))
        else:
            sr, dr = leo.width/max(1,leo.height), uw/max(1,uh)
            if max(sr/dr, dr/sr) <= 1.32:
                xo = 0.38 if cam=="pan_left" else (0.62 if cam=="pan_right" else 0.50)
                fit = ImageOps.fit(leo.convert("RGB"), (uw, uh), Image.Resampling.LANCZOS, centering=(xo, 0.25 if cam=="close_up" else 0.42))
                canvas = Image.alpha_composite(ImageEnhance.Color(fit).enhance(1.08).convert("RGBA"), Image.new("RGBA",(uw,uh),pal["tint"]))
            else:
                bg = ImageOps.fit(leo.convert("RGB"), (uw, uh), Image.Resampling.LANCZOS, centering=(0.5,0.4)).filter(ImageFilter.GaussianBlur(34))
                canvas = Image.alpha_composite(ImageEnhance.Brightness(bg).enhance(1.06).convert("RGBA"), Image.new("RGBA",(uw,uh),(*pal["sky"][0],95)))
                th = int(uh * (1.12 if cam=="close_up" else 0.98))
                tw = int(leo.width * (th / max(1, leo.height)))
                lr = ImageEnhance.Color(leo.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)).enhance(1.08)
                mask = Image.new("L", (tw, th), 255); md = ImageDraw.Draw(mask); fade = max(24, int(tw*0.16))
                for x in range(fade):
                    a = int(255*((x/fade)**1.4)); md.line([(x,0),(x,th)], fill=a); md.line([(tw-1-x,0),(tw-1-x,th)], fill=a)
                py = int(uh * (-0.04 if cam=="close_up" else 0.02))
                if py > 0:
                    tf = max(12, int(th*0.04))
                    for y in range(tf):
                        a = int(255*(y/tf)); md.line([(0,y),(tw,y)], fill=a); md.line([(0,th-1-y),(tw,th-1-y)], fill=a)
                px = int((uw-tw)*(0.36 if cam=="pan_left" else (0.64 if cam=="pan_right" else 0.50)))
                canvas.paste(lr, (px, py), mask)
                canvas = Image.alpha_composite(canvas, Image.new("RGBA",(uw,uh),pal["tint"]))
    else:
        canvas = draw_scene_bg(uw, uh, mood, shot_no)
    vig = Image.new("L", (uw, uh), 0)
    ImageDraw.Draw(vig).ellipse((-int(uw*.08),-int(uh*.12),int(uw*1.08),int(uh*1.12)), fill=255)
    dark = Image.new("RGBA", (uw, uh), (12,18,28,50))
    canvas.paste(Image.alpha_composite(canvas, dark), (0,0), Image.eval(vig.filter(ImageFilter.GaussianBlur(70)), lambda p: 255-p))
    canvas.convert("RGB").save(out_png, quality=92)

def build_particles(out_png, w, h, mood):
    ow, oh = w + 60, h + 60
    pal = MOODS.get(mood, MOODS["pagi_cerah"]); rng = random.Random(f"pt-{mood}")
    lay = Image.new("RGBA", (ow, oh), (0,0,0,0)); d = ImageDraw.Draw(lay)
    for _ in range(26):
        px, py, r = rng.randint(20,ow-20), rng.randint(20,oh-20), rng.randint(5,20)
        d.ellipse((px-r,py-r,px+r,py+r), fill=(*pal["sp"], rng.randint(32,90)))
    for _ in range(10):
        px, py, r = rng.randint(40,ow-40), rng.randint(40,int(oh*.72)), rng.randint(3,6)
        d.ellipse((px-r,py-r,px+r,py+r), fill=(255,255,255,165))
    lay.filter(ImageFilter.GaussianBlur(2.2)).save(out_png)
    return out_png

def render_shot(out_mp4, w, h, clip_dur, cam, bg_png=None, part_png=None, src_vid=None):
    frames = max(2, int(round(clip_dur * FPS))); den = max(1, frames - 1)
    if src_vid:
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src_vid), "-t", f"{clip_dur:.3f}", "-an",
             "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},setsar=1,eq=saturation=1.06:contrast=1.03,format=yuv420p",
             "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-r", str(FPS), "-video_track_timescale", "24000", str(out_mp4)])
        return
    zps = {
        "zoom_out":    f"z='1.16-0.16*on/{den}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.38'",
        "pan_left":    f"z='1.14':x='(iw-iw/zoom)*(1-on/{den})':y='(ih-ih/zoom)*0.38'",
        "pan_right":   f"z='1.14':x='(iw-iw/zoom)*(on/{den})':y='(ih-ih/zoom)*0.38'",
        "close_up":    f"z='1.20+0.10*on/{den}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.20'",
        "shake_laugh": "z='1.15+0.025*sin(on*0.55)':x='(iw-iw/zoom)*0.5+6*sin(on*0.7)':y='(ih-ih/zoom)*0.35+8*sin(on*0.9)'",
    }.get(cam, f"z='1.0+0.16*on/{den}':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.38'")
    fc = f"[0:v]zoompan={zps}:d={frames}:s={w}x{h}:fps={FPS},setsar=1[bg];[bg][1:v]overlay=x='-30+18*sin(t*0.7)':y='-30+20*cos(t*0.45)':shortest=1,format=yuv420p[v]"
    run(["ffmpeg", "-y", "-i", str(bg_png), "-loop", "1", "-framerate", str(FPS), "-t", f"{clip_dur:.3f}", "-i", str(part_png),
         "-filter_complex", fc, "-map", "[v]", "-t", f"{clip_dur:.3f}", "-frames:v", str(frames),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", str(FPS), "-video_track_timescale", "24000", str(out_mp4)])

def merge_xfade(clips, t_fade, out_mp4):
    if len(clips) == 1:
        shutil.copyfile(clips[0], out_mp4); return
    actual = [ffprobe_dur(c) for c in clips]
    tf = min(t_fade, min(actual) * 0.25)
    inp = []
    for c in clips: inp += ["-i", str(c)]
    parts = [f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[v{i}]" for i in range(len(clips))]
    acc, prev = actual[0], "v0"
    for i in range(1, len(clips)):
        off = max(0.05, acc - tf)
        nxt = f"xf{i}"
        parts.append(f"[{prev}][v{i}]xfade=transition={TRANSITIONS[(i-1)%len(TRANSITIONS)]}:duration={tf:.3f}:offset={off:.3f}[{nxt}]")
        acc = off + actual[i]; prev = nxt
    try:
        run(["ffmpeg", "-y", *inp, "-filter_complex", ";".join(parts), "-map", f"[{prev}]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", str(FPS), "-pix_fmt", "yuv420p", str(out_mp4)])
    except Exception as e:
        print(f"xfade fallback concat ({e})")
        lst = WORK_DIR / "concat_vid.txt"
        lst.write_text("\n".join(f"file '{Path(c).resolve().as_posix()}'" for c in clips), encoding="utf-8")
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_mp4)])

def build_audio(voice_wav, sfx_events, total_dur, bgm_path, real_bgm, out_m4a):
    sfx_wav = WORK_DIR / "full_sfx.wav"
    if sfx_events:
        inp = ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SAMPLE_RATE}"]
        fp = [f"[0:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS[base]"]; lbl = ["[base]"]
        for i, (ts, sp) in enumerate(sfx_events, 1):
            inp += ["-i", str(sp)]; ms = max(0, int(round(ts*1000)))
            fp.append(f"[{i}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,volume=0.38,adelay={ms}|{ms}[s{i}]")
            lbl.append(f"[s{i}]")
        fp.append(f"{''.join(lbl)}amix=inputs={len(lbl)}:duration=first:normalize=0,alimiter=limit=0.95[sfx]")
        try:
            run(["ffmpeg", "-y", *inp, "-filter_complex", ";".join(fp), "-map", "[sfx]", "-t", f"{total_dur:.3f}", "-c:a", "pcm_s16le", str(sfx_wav)])
        except Exception as e:
            print(f"SFX mix fallback hening ({e})"); make_silence(total_dur, sfx_wav)
    else:
        make_silence(total_dur, sfx_wav)
    vol, fout = (0.20 if real_bgm else 0.14), max(0.0, total_dur - 2.0)
    fc_d = (f"[0:a]asplit=2[vm][vs];"
            f"[1:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,volume={vol},afade=t=in:st=0:d=1.2,afade=t=out:st={fout:.3f}:d=2.0[bg];"
            f"[bg][vs]sidechaincompress=threshold=0.03:ratio=5:attack=120:release=450[bgd];"
            f"[vm][bgd][2:a]amix=inputs=3:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    try:
        run(["ffmpeg", "-y", "-i", str(voice_wav), "-stream_loop", "-1", "-t", f"{total_dur:.3f}", "-i", str(bgm_path),
             "-i", str(sfx_wav), "-filter_complex", fc_d, "-map", "[aout]", "-t", f"{total_dur:.3f}",
             "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), str(out_m4a)])
    except Exception as e:
        print(f"Ducking fallback mix standar ({e})")
        fc_s = (f"[1:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,volume={vol*0.72:.3f},afade=t=in:st=0:d=1.2,afade=t=out:st={fout:.3f}:d=2.0[bg];"
                f"[0:a][bg][2:a]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.95[aout]")
        run(["ffmpeg", "-y", "-i", str(voice_wav), "-stream_loop", "-1", "-t", f"{total_dur:.3f}", "-i", str(bgm_path),
             "-i", str(sfx_wav), "-filter_complex", fc_s, "-map", "[aout]", "-t", f"{total_dur:.3f}",
             "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), str(out_m4a)])

def make_thumbnail(out_jpg, title, leo_p, scene_p=None):
    w, h = 1280, 720
    if scene_p:
        bg = ImageEnhance.Contrast(ImageEnhance.Color(ImageOps.fit(Image.open(scene_p).convert("RGB"), (w,h), Image.Resampling.LANCZOS, centering=(0.5,0.35))).enhance(1.18)).enhance(1.10).convert("RGBA")
    elif leo_p:
        leo = Image.open(leo_p).convert("RGBA")
        if has_alpha(leo):
            bg = draw_scene_bg(w, h, "pagi_cerah", 1); bb = leo.getbbox()
            if bb: leo = leo.crop(bb)
            th = int(h*0.92); tw = int(leo.width*(th/max(1,leo.height)))
            bg.alpha_composite(leo.resize((tw,th), Image.Resampling.LANCZOS), (int(w*0.72)-tw//2, h-th+12))
        else:
            bg = ImageEnhance.Contrast(ImageEnhance.Color(ImageOps.fit(leo.convert("RGB"), (w,h), Image.Resampling.LANCZOS, centering=(0.62,0.32))).enhance(1.18)).enhance(1.08).convert("RGBA")
    else:
        bg = draw_scene_bg(w, h, "pagi_cerah", 1)
    ov = Image.new("RGBA", (w, h), (0,0,0,0)); od = ImageDraw.Draw(ov)
    for x in range(int(w*0.74)):
        od.line([(x,0),(x,h)], fill=(12,32,68,int(170*(1-x/(w*0.74))**1.3)))
    bg = Image.alpha_composite(bg, ov); dr = ImageDraw.Draw(bg)
    dr.rounded_rectangle((46,42,268,102), radius=28, fill=(255,210,48,255), outline=(255,255,255,255), width=4)
    dr.text((76,53), "LEO KIDS", font=find_font(34), fill=(26,46,92,255))
    t_clean = re.sub(r"\s+", " ", str(title or "Petualangan Leo")).strip().upper()
    fs = 76 if len(t_clean) <= 28 else 64; tf = find_font(fs)
    lines, cur = [], ""
    for wd in t_clean.split():
        tst = (cur + " " + wd).strip()
        if dr.textbbox((0,0), tst, font=tf)[2] <= 660: cur = tst
        else:
            if cur: lines.append(cur)
            cur = wd
    if cur: lines.append(cur)
    lines = lines[:3]; y = 190 if len(lines)==3 else 245; cols = [(255,255,255),(255,232,68),(165,240,255)]
    for i, ln in enumerate(lines):
        dr.text((54,y+8), ln, font=tf, fill=(10,18,36,200), stroke_width=8, stroke_fill=(10,18,36,200))
        dr.text((48,y), ln, font=tf, fill=cols[i%3], stroke_width=7, stroke_fill=(20,34,72)); y += fs + 18
    bg.convert("RGB").save(out_jpg, quality=93)

async def main():
    ep_p = Path("data/latest_episode.json")
    if not ep_p.exists(): raise SystemExit("ERROR: data/latest_episode.json tidak ditemukan.")
    ep = json.loads(ep_p.read_text(encoding="utf-8"))
    fmt = "short" if str(ep.get("format","long")).lower() == "short" else "long"
    w, h = (720, 1280) if fmt == "short" else (1280, 720)
    shots = normalize_episode(ep)
    if not shots: raise SystemExit("ERROR: Tidak ada shots/dialog valid.")
    if WORK_DIR.exists(): shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True); OUT_DIR.mkdir(parents=True, exist_ok=True)
    leo_p = find_leo_master()
    print(f"Episode: {ep.get('title')} | {fmt} ({w}x{h}) | {len(shots)} shots | Leo: {leo_p}")

    cues, sv_list, durs, sfx_ev, t_cur, sfx_cache, n_csfx, n_csc = [], [], [], [], 0.0, {}, 0, 0
    for s in shots:
        sno = s["shot_no"]; lead = WORK_DIR / f"s{sno:02d}_lead.wav"
        make_silence(SHOT_LEAD_SEC, lead); parts = [lead]; st = t_cur + SHOT_LEAD_SEC
        if s["sfx"] != "none":
            cf = find_sfx(s["sfx"])
            if cf: sfx_ev.append((t_cur+0.12, cf)); n_csfx += 1
            else:
                if s["sfx"] not in sfx_cache: sfx_cache[s["sfx"]] = synth_sfx(s["sfx"], WORK_DIR / f"sfx_{s['sfx']}.wav")
                if sfx_cache[s["sfx"]]: sfx_ev.append((t_cur+0.12, sfx_cache[s["sfx"]]))
        for di, d in enumerate(s["dialogues"]):
            mp3, wav = WORK_DIR / f"s{sno:02d}_d{di}.mp3", WORK_DIR / f"s{sno:02d}_d{di}.wav"
            ok = await tts_line(d["text"], d["speaker"], mp3); await asyncio.sleep(0.12)
            dl = to_std_wav(mp3, wav) if ok else make_silence(max(1.4, len(d["text"].split())*0.42), wav)
            chs = chunk_words(d["text"], 5 if fmt=="long" else 4)
            wts = [max(1, len(re.sub(r"\s+", "", c))) for c in chs]; tw, ct = sum(wts), st
            for c, wt in zip(chs, wts):
                cd = dl * (wt / tw); cues.append({"start": ct, "end": ct+cd, "speaker": d["speaker"], "text": c}); ct += cd
            parts.append(wav); st += dl
            if di < len(s["dialogues"]) - 1:
                gp = WORK_DIR / f"s{sno:02d}_g{di}.wav"; make_silence(LINE_GAP_SEC, gp); parts.append(gp); st += LINE_GAP_SEC
        tail = WORK_DIR / f"s{sno:02d}_tail.wav"; make_silence(SHOT_TAIL_SEC, tail); parts.append(tail)
        sv = WORK_DIR / f"shot_{sno:02d}_voice.wav"; sd = concat_wavs(parts, sv, WORK_DIR / f"ls_{sno:02d}.txt")
        sv_list.append(sv); durs.append(sd); t_cur += sd
        print(f"Shot {sno:02d} [{s['camera']}|{s['bg_mood']}|sfx={s['sfx']}]: {sd:.2f}s")

    full_v = WORK_DIR / "full_voice.wav"
    total_dur = concat_wavs(sv_list, full_v, WORK_DIR / "ls_all.txt")
    srt_p, ass_p = OUT_DIR / "subtitles.srt", WORK_DIR / "subtitles.ass"
    write_subtitles(cues, srt_p, ass_p, w, h)

    cm = pick_music(str(ep.get("episode_id", "LEO")))
    bgm_p, is_real = (cm, True) if cm else (synth_bgm(WORK_DIR / "fb_bgm.wav"), False)
    master_a = WORK_DIR / "master_audio.m4a"
    build_audio(full_v, sfx_ev, total_dur, bgm_p, is_real, master_a)

    tf = min(XFADE_SEC, min(durs)*0.25) if len(durs) > 1 else 0.0
    pt_cache, clips, thumb_sc = {}, [], None
    for idx, (s, sd) in enumerate(zip(shots, durs)):
        sno = s["shot_no"]; cd = sd + (tf if idx < len(shots)-1 else 0.0)
        kind, ap = find_shot_asset(sno); cmp4 = WORK_DIR / f"clip_{sno:02d}.mp4"
        if kind == "video":
            n_csc += 1; render_shot(cmp4, w, h, cd, s["camera"], src_vid=ap)
        else:
            if kind == "image":
                n_csc += 1
                if thumb_sc is None: thumb_sc = ap
            bgp = WORK_DIR / f"bg_{sno:02d}.png"
            build_canvas(bgp, w, h, s["bg_mood"], sno, s["camera"], leo_p, ap if kind=="image" else None)
            if s["bg_mood"] not in pt_cache:
                pt_cache[s["bg_mood"]] = build_particles(WORK_DIR / f"pt_{s['bg_mood']}.png", w, h, s["bg_mood"])
            render_shot(cmp4, w, h, cd, s["camera"], bgp, pt_cache[s["bg_mood"]])
        clips.append(cmp4)

    merged = WORK_DIR / "merged.mp4"; merge_xfade(clips, tf, merged)
    final_mp4 = OUT_DIR / "leo_episode.mp4"
    run(["ffmpeg", "-y", "-i", str(merged), "-i", str(master_a),
         "-vf", f"subtitles='{ass_p.as_posix().replace(':', chr(92)+':')}'",
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
         "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", "-shortest", str(final_mp4)])

    thumb_p = OUT_DIR / "thumbnail.jpg"
    make_thumbnail(thumb_p, ep.get("title", "Petualangan Leo"), leo_p, thumb_sc)

    info = ffprobe_info(final_mp4); sts = info.get("streams", [])
    vs = next((x for x in sts if x.get("codec_type")=="video"), {})
    as_ = next((x for x in sts if x.get("codec_type")=="audio"), {})
    fdur = float(info.get("format", {}).get("duration") or 0.0)
    ok = final_mp4.exists() and bool(vs) and bool(as_) and fdur >= 20.0 and thumb_p.exists() and srt_p.exists()
    qc = {
        "qc_status": "PASS" if ok else "CHECK", "episode_id": ep.get("episode_id"), "title": ep.get("title"),
        "format": fmt, "resolution": f"{vs.get('width',0)}x{vs.get('height',0)}", "duration_sec": round(fdur, 2),
        "file_size_mb": round(final_mp4.stat().st_size/(1024*1024), 2) if final_mp4.exists() else 0.0,
        "shots_rendered": len(shots), "subtitle_cues": len(cues),
        "voice_profile": "id-ID-GadisNeural (multi-karakter anak)",
        "music_source": cm.name if cm else "fallback_marimba_ceria",
        "custom_scenes_used": f"{n_csc}/{len(shots)}", "custom_sfx_used": n_csfx, "cost_rp": 0,
    }
    qc_txt = json.dumps(qc, ensure_ascii=False, indent=2)
    (OUT_DIR / "qc_report.json").write_text(qc_txt, encoding="utf-8")
    print("Laporan QC Leo Kids:\n" + qc_txt)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("## Laporan QC Leo Kids\n```json\n" + qc_txt + "\n```\n")
    if not ok: raise SystemExit("QC belum PASS.")

if __name__ == "__main__":
    asyncio.run(main())
