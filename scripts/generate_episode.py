import datetime, json, os, re, time, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path

WIB = datetime.timezone(datetime.timedelta(hours=7))
NOW = datetime.datetime.now(WIB)
DATE_STR = NOW.strftime("%Y-%m-%d")

LEO_BIBLE = (
    "Nama: Leo. Anak singa antropomorfik lucu, usia 5-6 tahun. Bulu emas keemasan, "
    "wajah bulat ramah ekspresif, mata besar cokelat, hidung kecil cokelat tua, "
    "surai cokelat keemasan pendek lembut, tubuh kecil proporsional. "
    "WAJIB memakai kaos biru muda berlambang bintang kuning, celana pendek merah, sepatu putih. "
    "Sifat: ceria, pemberani, baik hati, penasaran, suka membantu & belajar."
)

LEO_EN_PREFIX = (
    "3D Pixar-style kids cartoon, cute 5-year-old anthropomorphic golden lion cub Leo, "
    "round expressive face, big brown eyes, short soft golden-brown mane, "
    "light blue t-shirt with yellow star emblem, red shorts, white sneakers. "
)

def fetch_trends():
    for url in (
        "https://trends.google.com/trending/rss?geo=ID",
        "https://trends.google.com/trends/trendingsearches/daily/rss?geo=ID",
    ):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                root = ET.fromstring(r.read())
            items = [i.find("title").text.strip() for i in root.findall(".//item")[:15]
                     if i.find("title") is not None and i.find("title").text]
            if items:
                return items, url
        except Exception:
            pass
    return [], "fallback_evergreen"

def pick_models(key):
    forced = os.environ.get("GEMINI_MODEL", "").strip()
    if forced:
        return [forced]
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
    data = json.loads(urllib.request.urlopen(url, timeout=20).read().decode())
    skip = ("embedding", "tts", "image", "audio", "aqa", "robotics", "thinking", "exp", "live", "computer", "dialog")
    cands = []
    for m in data.get("models", []):
        name = m.get("name", "").replace("models/", "")
        if "generateContent" not in m.get("supportedGenerationMethods", []) or not name.startswith("gemini"):
            continue
        if any(w in name.lower() for w in skip):
            continue
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
        score = (
            (10 if "flash" in name.lower() else 0)
            + (float(ver.group(1)) if ver else 0)
            - (2 if "lite" in name.lower() else 0)
            - (3 if "preview" in name.lower() else 0)
        )
        cands.append((score, name))
    cands.sort(reverse=True)
    if not cands:
        raise RuntimeError("Model Gemini generateContent tidak ditemukan.")
    return [c[1] for c in cands[:6]]

def extract_json(raw_text):
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
    s, e = txt.find("{"), txt.rfind("}")
    if s != -1 and e > s:
        txt = txt[s:e + 1]
    return json.loads(txt, strict=False)

def call_gemini(key, model, prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.85,
            "responseMimeType": "application/json",
            "maxOutputTokens": 16384,
        },
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    res = json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8"))
    cand = res["candidates"][0]
    finish = cand.get("finishReason", "UNKNOWN")
    parts = cand.get("content", {}).get("parts", [])
    txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not txt.strip():
        raise RuntimeError(f"Output kosong (finishReason={finish})")
    try:
        return extract_json(txt), finish
    except Exception as exc:
        raise RuntimeError(f"JSON gagal (finishReason={finish}, len={len(txt)}): {exc}")

def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise SystemExit("ERROR: GEMINI_API_KEY belum diset.")
    fmt = "short" if os.environ.get("VIDEO_FORMAT", "long").strip().lower() == "short" else "long"
    ratio, dur, n_shots, w_hint = ("9:16", "40-60 detik", 6, "15-20") if fmt == "short" else ("16:9", "2.5-3.5 menit", 10, "28-40")
    trends, src = fetch_trends()
    trend_info = (
        f"Tren Google ID: {', '.join(trends[:10])}. Pakai 1 jika aman untuk anak; jika tidak, pakai tema evergreen & catat jujur di trend_basis."
        if trends else
        "Pakai tema evergreen ramah anak (hewan/alam/kendaraan/sains/warna) & catat jujur di trend_basis."
    )
    prompt = f"""Buat 1 episode animasi anak ORISINAL Bahasa Indonesia (usia 3-7 tahun) yang hidup, ekspresif, interaktif.
TOKOH UTAMA: {LEO_BIBLE}
FORMAT: {fmt.upper()} | Rasio: {ratio} | Target durasi: {dur} | Jumlah shot: EXACTLY {n_shots} shot.
TREN: {trend_info}
ATURAN:
- Leo selalu hadir + 1-2 teman kecil lucu (burung/kelinci/tupai/kupu-kupu). Aman untuk anak, tanpa merek/hak cipta/bahaya.
- Ada hook 3 detik, masalah sederhana, petualangan, momen lucu, sapaan interaktif ("Ayo hitung/tebak!"), pesan moral hangat.
- Tiap shot: 2-3 baris "dialogues" pendek ceria ({w_hint} kata total per shot). speaker HANYA: leo, narator, teman_1, teman_2.
- camera HANYA: zoom_in, zoom_out, pan_left, pan_right, close_up, shake_laugh (variasikan!).
- sfx HANYA: none, pop, boing, sparkle, whoosh, splash, chirp, laugh, sneeze, chime.
- bg_mood HANYA: pagi_cerah, taman_siang, hutan_segar, ajaib_emas, sore_hangat, lucu_ceria.
- "visual" dan "leo_action" singkat (maks 12 kata).
- "image_prompt": SINGKAT (maks 22 kata Bahasa Inggris: hanya aksi, pose, framing, latar, tanpa mengulang baju Leo karena akan ditambah otomatis).
Balas HANYA JSON valid ringkas:
{{"episode_id":"LEO-{DATE_STR}-{fmt.upper()}","date_wib":"{DATE_STR}","format":"{fmt}","aspect_ratio":"{ratio}","trend_source":"{src}","trend_basis":"","title":"","theme":"","hook_3s":"","problem":"","education_value":"","description":"","hashtags":["#LeoKids","#AnimasiAnak","#CeritaAnak","#PetualanganLeo"],"tags":[],"supporting_cast":[{{"role":"teman_1","name":"","species":"","personality":""}}],"thumbnail_prompt":"","shots":[{{"shot_no":1,"camera":"zoom_in","bg_mood":"pagi_cerah","sfx":"chirp","emotion":"ceria","visual":"","leo_action":"","dialogues":[{{"speaker":"leo","text":""}},{{"speaker":"teman_1","text":""}}],"image_prompt":""}}]}}"""
    models = pick_models(key)
    print(f"Kandidat model: {models} | Format: {fmt} | Shots: {n_shots} | Trends: {len(trends)} ({src})")
    ep, used = None, ""
    attempts = max(6, len(models))
    for i in range(attempts):
        model = models[i % len(models)]
        try:
            data, finish = call_gemini(key, model, prompt)
            shots = data.get("shots", [])
            if data.get("title") and len(shots) >= max(4, n_shots // 2):
                for s in shots:
                    ip = str(s.get("image_prompt", "")).strip()
                    if ip and "light blue t-shirt" not in ip.lower():
                        s["image_prompt"] = f"{LEO_EN_PREFIX}{ip} Aspect ratio {ratio}, no text, no watermark."
                tp = str(data.get("thumbnail_prompt", "")).strip()
                if tp and "light blue t-shirt" not in tp.lower():
                    data["thumbnail_prompt"] = f"{LEO_EN_PREFIX}{tp} Aspect ratio 16:9, vibrant thumbnail."
                ep, used = data, model
                print(f"FinishReason={finish}")
                break
            print(f"Retry {i+1}/{attempts} ({model}): data tidak lengkap ({len(shots)} shots)")
        except Exception as e:
            detail = e.read().decode("utf-8", "ignore")[:250] if hasattr(e, "read") else str(e)
            print(f"Retry {i+1}/{attempts} ({model}): {detail}")
            time.sleep(3 * min(i + 1, 3))
    if not ep:
        raise SystemExit(f"GAGAL membuat episode setelah {attempts} percobaan.")
    ep.update({"model_used": used, "generated_at_wib": NOW.isoformat(), "cost_rp": 0})
    Path("data/episodes").mkdir(parents=True, exist_ok=True)
    out = Path(f"data/episodes/{DATE_STR}_{fmt}.json")
    txt = json.dumps(ep, ensure_ascii=False, indent=2)
    out.write_text(txt, encoding="utf-8")
    Path("data/latest_episode.json").write_text(txt, encoding="utf-8")
    print(f"BERHASIL [{used}]: {ep['title']} ({len(ep['shots'])} shots) -> {out}")

if __name__ == "__main__":
    main()
