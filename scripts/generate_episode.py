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
    "Sifat: ceria, pemberani, baik hati, penasaran, suka membantu & belajar. "
    "Gaya: 3D cartoon berkualitas tinggi, warna cerah, sinematik, ramah anak."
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
            items = [i.find("title").text.strip() for i in root.findall(".//item")[:15] if i.find("title") is not None and i.find("title").text]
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
        score = (10 if "flash" in name.lower() else 0) + (float(ver.group(1)) if ver else 0) - (2 if "lite" in name.lower() else 0) - (3 if "preview" in name.lower() else 0)
        cands.append((score, name))
    cands.sort(reverse=True)
    if not cands:
        raise RuntimeError("Model Gemini generateContent tidak ditemukan.")
    return [c[1] for c in cands[:3]]

def call_gemini(key, model, prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    res = json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8"))
    return json.loads(res["candidates"][0]["content"]["parts"][0]["text"])

def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise SystemExit("ERROR: GEMINI_API_KEY belum diset.")
    fmt = "short" if os.environ.get("VIDEO_FORMAT", "long").strip().lower() == "short" else "long"
    ratio, dur, n_scenes = ("9:16", "35-50 detik", 4) if fmt == "short" else ("16:9", "3-4 menit", 6)
    trends, src = fetch_trends()
    trend_info = (
        f"Tren Google Indonesia: {', '.join(trends)}. Pilih 1 jika aman untuk anak; jika tidak, pakai tema evergreen dan catat jujur di trend_basis."
        if trends else
        "RSS tren tidak tersedia. Pakai tema evergreen ramah anak (hewan/kendaraan/alam/sains/warna/luar angkasa) & catat jujur di trend_basis (bukan klaim viral)."
    )
    prompt = f"""Kamu LEO KIDS AUTONOMOUS STUDIO. Buat 1 episode animasi anak 100% ORISINAL Bahasa Indonesia (usia 3-7 tahun).
CHARACTER BIBLE: {LEO_BIBLE}
FORMAT: {fmt.upper()} | Rasio: {ratio} | Durasi: {dur} | Scene: {n_scenes}
TREN: {trend_info}
ATURAN: Tanpa karakter berhak cipta, kekerasan, horor, perundungan, bahaya, atau ajakan membeli. Wajib ada hook 3 detik, masalah sederhana, petualangan, momen lucu, edukasi, penyelesaian, penutup hangat. Setiap image_prompt wajib Bahasa Inggris, menyebut lengkap pakaian/ciri Leo & 3D cartoon style, rasio {ratio}, tanpa teks/watermark.
Balas HANYA JSON valid:
{{"episode_id":"LEO-{DATE_STR}-{fmt.upper()}","date_wib":"{DATE_STR}","format":"{fmt}","aspect_ratio":"{ratio}","trend_source":"{src}","trend_basis":"","title":"","theme":"","hook_3s":"","problem":"","education_value":"","description":"","hashtags":["#LeoKids","#AnimasiAnak","#CeritaAnak","#PetualanganLeo","#KartunAnak"],"tags":[],"thumbnail_prompt":"","scenes":[{{"scene_no":1,"duration_sec":15,"visual":"","leo_action":"","emotion":"","narration":"","image_prompt":""}}]}}"""
    models = pick_models(key)
    print(f"Kandidat model: {models} | Format: {fmt} | Trends: {len(trends)} ({src})")
    ep, used = None, ""
    for i in range(3):
        model = models[i % len(models)]
        try:
            data = call_gemini(key, model, prompt)
            if data.get("title") and data.get("scenes"):
                ep, used = data, model
                break
        except Exception as e:
            detail = e.read().decode("utf-8", "ignore")[:250] if hasattr(e, "read") else str(e)
            print(f"Retry {i+1}/3 ({model}): {detail}")
            time.sleep(5 * (i + 1))
    if not ep:
        raise SystemExit("GAGAL membuat episode setelah 3 percobaan.")
    ep.update({"model_used": used, "generated_at_wib": NOW.isoformat(), "cost_rp": 0})
    Path("data/episodes").mkdir(parents=True, exist_ok=True)
    out = Path(f"data/episodes/{DATE_STR}_{fmt}.json")
    txt = json.dumps(ep, ensure_ascii=False, indent=2)
    out.write_text(txt, encoding="utf-8")
    Path("data/latest_episode.json").write_text(txt, encoding="utf-8")
    print(f"BERHASIL [{used}]: {ep['title']} -> {out}")

if __name__ == "__main__":
    main()
