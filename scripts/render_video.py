import asyncio, json, math, os, re, struct, subprocess, textwrap, wave
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFont, ImageOps

EP_PATH = Path("data/latest_episode.json")
LEO_MASTER = Path("assets/leo_master.jpg")
SCENE_DIR = Path("assets/scenes")
OUT_DIR, TMP_DIR = Path("output"), Path("output/tmp")
PALETTES = [((102,198,255),(255,241,173)), ((118,215,196),(255,246,200)), ((255,195,113),(255,244,214)), ((165,214,255),(225,245,254)), ((255,182,193),(255,240,210)), ((152,224,173),(255,250,205))]

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg error:\n{r.stderr[-400:]}")
    return r

def probe_dur(p):
    r = run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(p)])
    return max(0.5, float(r.stdout.strip()))

def font(sz, bold=True):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for p in (f"/usr/share/fonts/truetype/dejavu/{name}", f"/usr/share/fonts/truetype/liberation/LiberationSans-{'Bold' if bold else 'Regular'}.ttf"):
        if Path(p).exists():
            return ImageFont.truetype(p, sz)
    return ImageFont.load_default()

def grad_bg(w, h, c1, c2, idx):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    ov = ImageDraw.Draw(img, "RGBA")
    sx, sy = int(w * (0.14 if idx % 2 else 0.86)), int(h * 0.16)
    for r, a in ((int(min(w, h) * 0.2), 45), (int(min(w, h) * 0.11), 85)):
        ov.ellipse([sx-r, sy-r, sx+r, sy+r], fill=(255, 245, 150, a))
    hh = int(h * 0.22)
    ov.ellipse([-int(w*0.2), h-hh, int(w*0.7), h+hh], fill=(120,200,120,140))
    ov.ellipse([int(w*0.35), h-int(hh*0.9), int(w*1.25), h+hh], fill=(95,185,105,155))
    return img

def rounded_card(base, img_path, x, y, sz, rad):
    im = ImageOps.fit(Image.open(img_path).convert("RGB"), (sz, sz), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (sz, sz), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, sz, sz], radius=rad, fill=255)
    pad = max(10, sz // 45)
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([x-pad+8, y-pad+10, x+sz+pad+8, y+sz+pad+10], radius=rad+6, fill=(0,0,0,55))
    od.rounded_rectangle([x-pad, y-pad, x+sz+pad, y+sz+pad], radius=rad+6, fill=(255,255,255,248))
    out = Image.alpha_composite(base.convert("RGBA"), ov)
    out.paste(im, (x, y), mask)
    return out

def draw_pill(d, text, f, x, y, bg_col, fg_col, pad_x=22, pad_y=11):
    bb = d.textbbox((0, 0), text, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    d.rounded_rectangle([x, y, x + tw + pad_x*2, y + th + pad_y*2], radius=(th + pad_y*2)//2, fill=bg_col)
    d.text((x + pad_x - bb[0], y + pad_y - bb[1]), text, font=f, fill=fg_col)

def wrap_px(d, text, f, max_w):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        cand = f"{cur} {wd}".strip()
        if d.textbbox((0, 0), cand, font=f)[2] <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur); cur = wd
    if cur:
        lines.append(cur)
    return lines

def make_frame(sc, idx, total, w, h, out_p):
    for ext in (".png",".jpg",".jpeg",".webp"):
        c = SCENE_DIR / f"scene_{idx:02d}{ext}"
        if c.exists():
            ImageOps.fit(Image.open(c).convert("RGB"), (w, h), method=Image.Resampling.LANCZOS).save(out_p, quality=92)
            return
    c1, c2 = PALETTES[(idx - 1) % len(PALETTES)]
    is_s = h > w
    bg = grad_bg(w, h, c1, c2, idx)
    sz = int(w * 0.76) if is_s else int(h * 0.68)
    cx = (w - sz) // 2 if is_s else int(w * 0.055)
    cy = int(h * 0.14) if is_s else int(h * 0.13)
    bg = rounded_card(bg, LEO_MASTER, cx, cy, sz, sz // 12)
    d = ImageDraw.Draw(bg, "RGBA")
    fb = font(max(20, min(w, h) // 30), True)
    draw_pill(d, f"LEO KIDS  •  ADEGAN {idx}/{total}", fb, int(w * 0.04), int(h * 0.03), (32,92,168,235), (255,232,85), 22, 10)
    emo = (sc.get("emotion") or "Ceria").strip()
    if not is_s:
        px, py = cx + sz + int(w * 0.048), int(h * 0.20)
        pw, ph = w - px - int(w * 0.04), int(h * 0.48)
        d.rounded_rectangle([px, py, px + pw, py + ph], radius=30, fill=(255,255,255,232))
        fe, ft = font(max(22, h // 28), True), font(max(20, h // 32), False)
        yy = py + 26
        for ln in wrap_px(d, f"Ekspresi: {emo}", fe, pw - 56)[:2]:
            d.text((px + 28, yy), ln, font=fe, fill=(28,78,148)); yy += fe.size + 8
        yy += 12
        for ln in wrap_px(d, (sc.get("visual") or "").strip(), ft, pw - 56)[:6]:
            d.text((px + 28, yy), ln, font=ft, fill=(45,52,65)); yy += ft.size + 10
    else:
        fe = font(max(24, w // 25), True)
        txt = f"Ekspresi: {emo}"
        while d.textbbox((0, 0), txt, font=fe)[2] + 48 > w - 32 and fe.size > 16:
            fe = font(fe.size - 2, True)
        tw = d.textbbox((0, 0), txt, font=fe)[2] + 48
        draw_pill(d, txt, fe, max(16, (w - tw) // 2), cy + sz + 36, (255,255,255,235), (28,78,148), 24, 12)
    bg.convert("RGB").save(out_p, quality=92)

def make_thumb(title, out_p):
    w, h = 1280, 720
    bg = grad_bg(w, h, (42,165,255), (255,226,95), 2)
    sz = 500
    bg = rounded_card(bg, LEO_MASTER, w - sz - 56, 110, sz, 44)
    d = ImageDraw.Draw(bg, "RGBA")
    draw_pill(d, "LEO KIDS", font(34, True), 54, 72, (235,64,52,255), (255,255,255), 28, 12)
    ft = font(60, True)
    yy = 185
    for ln in wrap_px(d, title.upper(), ft, w - sz - 150)[:4]:
        d.text((54, yy), ln, font=ft, fill=(255,255,255), stroke_width=4, stroke_fill=(20,45,90))
        yy += 76
    bg.convert("RGB").save(out_p, quality=94)

def make_bgm(out_p, total_sec):
    sr, beat = 22050, 0.45
    notes = [523.25, 659.25, 783.99, 659.25, 587.33, 698.46, 880.0, 783.99]
    buf = bytearray()
    for i in range(int(sr * (total_sec + 2.0))):
        t = i / sr
        pos = t / beat
        freq, frac = notes[int(pos) % len(notes)], pos - int(pos)
        env = math.sin(min(1.0, frac * 12) * math.pi / 2) * math.exp(-frac * 2.8)
        v = (math.sin(2*math.pi*freq*t) + 0.25*math.sin(4*math.pi*freq*t)) * env * 0.20
        buf.extend(struct.pack("<h", max(-32767, min(32767, int(v * 32767)))))
    with wave.open(str(out_p), "w") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes(bytes(buf))

def fmt_srt(s):
    hh, r = divmod(int(round(s * 1000)), 3600000)
    mm, r = divmod(r, 60000)
    ss, ms = divmod(r, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"

def split_subs(txt, width=62):
    out = []
    for p in re.split(r"(?<=[.!?])\s+", txt.strip()):
        if p.strip():
            out.extend(textwrap.wrap(p.strip(), width=width) if len(p) > width + 18 else [p.strip()])
    return out or [txt.strip()]

async def tts(text, out_p, voice, pitch, rate):
    err = None
    for i in range(3):
        try:
            await edge_tts.Communicate(text, voice=voice, pitch=pitch, rate=rate).save(str(out_p))
            if out_p.exists() and out_p.stat().st_size > 500:
                return
        except Exception as e:
            err = e; print(f"TTS retry {i+1}/3: {e}"); await asyncio.sleep(2 * (i + 1))
    raise RuntimeError(f"TTS gagal: {err}")

def main():
    if not EP_PATH.exists() or not LEO_MASTER.exists():
        raise SystemExit("ERROR: data/latest_episode.json atau assets/leo_master.jpg belum ada.")
    ep = json.loads(EP_PATH.read_text(encoding="utf-8"))
    fmt = ep.get("format", "long").lower()
    is_s = fmt == "short"
    w, h, fps = (720, 1280, 24) if is_s else (1280, 720, 24)
    voice = os.environ.get("TTS_VOICE", "id-ID-ArdiNeural").strip()
    pitch = os.environ.get("TTS_PITCH", "+18Hz").strip()
    rate = os.environ.get("TTS_RATE", "+4%").strip()
    OUT_DIR.mkdir(parents=True, exist_ok=True); TMP_DIR.mkdir(parents=True, exist_ok=True)
    scenes = [s for s in ep.get("scenes", []) if (s.get("narration") or "").strip()]
    if not scenes:
        raise SystemExit("ERROR: scene narasi kosong.")
    clips, srt, s_idx, cur = [], [], 1, 0.0
    for i, sc in enumerate(scenes, 1):
        mp3, img_p, clip_p = TMP_DIR/f"s{i:02d}.mp3", TMP_DIR/f"s{i:02d}.jpg", TMP_DIR/f"c{i:02d}.mp4"
        print(f"[Scene {i}/{len(scenes)}] Suara & visual...")
        asyncio.run(tts(sc["narration"].strip(), mp3, voice, pitch, rate))
        adur = probe_dur(mp3); dur = adur + 1.2
        make_frame(sc, i, len(scenes), w, h, img_p)
        nf = max(24, int(round(dur * fps)))
        z = f"1.0+0.06*(on/{nf})" if i % 2 else f"1.06-0.06*(on/{nf})"
        vf = f"scale={w}:{h},zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={nf}:s={w}x{h}:fps={fps},format=yuv420p"
        run(["ffmpeg","-y","-i",str(img_p),"-i",str(mp3),"-filter_complex",f"[0:v]{vf}[v];[1:a]apad=pad_dur=1.2[a]","-map","[v]","-map","[a]","-t",f"{dur:.3f}","-c:v","libx264","-preset","veryfast","-crf","23","-c:a","aac","-b:a","128k","-ar","44100","-ac","2",str(clip_p)])
        clips.append(clip_p)
        chunks = split_subs(sc["narration"], 36 if is_s else 62)
        tot = max(1, sum(len(c) for c in chunks)); tc = cur
        for c in chunks:
            te = min(cur + adur + 0.4, tc + max(0.8, adur * len(c) / tot))
            srt.append(f"{s_idx}\n{fmt_srt(tc)} --> {fmt_srt(te)}\n{c}\n")
            s_idx += 1; tc = te
        cur += dur
    concat_p, merged, srt_p, bgm_p = TMP_DIR/"concat.txt", TMP_DIR/"merged.mp4", OUT_DIR/"subtitles.srt", TMP_DIR/"bgm.wav"
    concat_p.write_text("\n".join(f"file '{c.resolve().as_posix()}'" for c in clips), encoding="utf-8")
    run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat_p),"-c","copy",str(merged)])
    srt_p.write_text("\n".join(srt), encoding="utf-8")
    make_bgm(bgm_p, cur)
    final_p, thumb_p = OUT_DIR/"leo_episode.mp4", OUT_DIR/"thumbnail.jpg"
    fs, mv = (10, 22) if is_s else (14, 18)
    style = f"FontName=DejaVu Sans,FontSize={fs},PrimaryColour=&H00FFFFFF,OutlineColour=&H00202020,BorderStyle=3,Outline=2,MarginV={mv},MarginL=16,MarginR=16,Alignment=2"
    try:
        run(["ffmpeg","-y","-i",str(merged),"-i",str(bgm_p),"-filter_complex",f"[0:v]subtitles={srt_p.as_posix()}:force_style='{style}'[v];[1:a]volume=0.14[bgm];[0:a][bgm]amix=inputs=2:duration=first,volume=1.7[a]","-map","[v]","-map","[a]","-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart",str(final_p)])
        sub_st = "BURNED_IN_AND_SRT"
    except Exception as e:
        print(f"Subtitle burn-in dilewati: {e}")
        run(["ffmpeg","-y","-i",str(merged),"-i",str(bgm_p),"-filter_complex","[1:a]volume=0.14[bgm];[0:a][bgm]amix=inputs=2:duration=first,volume=1.7[a]","-map","0:v","-map","[a]","-c:v","copy","-c:a","aac","-b:a","128k","-movflags","+faststart",str(final_p)])
        sub_st = "SRT_ONLY"
    make_thumb(ep.get("title", "Petualangan Leo"), thumb_p)
    fdur = probe_dur(final_p)
    qc = {"episode_id":ep.get("episode_id"),"title":ep.get("title"),"format":fmt,"resolution":f"{w}x{h}","duration_sec":round(fdur,2),"video_bytes":final_p.stat().st_size,"scenes_rendered":len(clips),"subtitle_status":sub_st,"leo_master_used":str(LEO_MASTER),"voice_used":voice,"cost_rp":0,"qc_status":"PASS" if final_p.stat().st_size>10000 and fdur>5 else "FAIL"}
    (OUT_DIR/"qc_report.json").write_text(json.dumps(qc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SELESAI:", json.dumps(qc, ensure_ascii=False))
    if qc["qc_status"] != "PASS":
        raise SystemExit("ERROR: QC FAIL")

if __name__ == "__main__":
    main()
