import shutil, sys, tempfile, os, threading, uuid, webbrowser, json, subprocess, time, queue, urllib.request
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from yt_dlp.utils import DownloadCancelled
from flask import Flask, request, send_file, jsonify, abort

# Agar Deno (dipakai yt-dlp untuk YouTube) ditemukan walau venv tidak diaktifkan
os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")

app = Flask(__name__)

SITUS = ("youtube.com", "youtu.be", "x.com", "twitter.com", "instagram.com",
         "tiktok.com", "facebook.com", "fb.watch")

HALAMAN = Path(__file__).with_name("halaman.html")
TUGAS = {}
ANTREAN = queue.Queue()
CODESPACES = os.environ.get("CODESPACES") == "true"
HOST_DIIZINKAN = ["127.0.0.1", "localhost"]
if CODESPACES:
    HOST_DIIZINKAN.append("{}-5000.{}".format(
        os.environ.get("CODESPACE_NAME"), os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")))

PESAN_ERROR = (
    (("private", "privat"), "Video ini privat, tidak bisa diunduh."),
    (("not a bot", "429", "rate-limit", "rate limit", "too many"), "Situs sedang menolak. Tunggu beberapa jam, atau matikan VPN."),
    (("login", "log in", "sign in", "cookies"), "Video ini perlu login, jadi tidak bisa diunduh."),
    (("unavailable", "removed", "404", "does not exist"), "Video tidak ditemukan atau sudah dihapus."),
    (("no video", "tidak ada video", "unsupported url"), "Tidak ada video di link ini."),
    (("timed out", "getaddrinfo", "connection", "network", "resolve"), "Koneksi bermasalah. Cek internet lalu coba lagi."),
    (("no space", "permission denied", "access is denied"), "Tidak bisa menyimpan file. Cek ruang disk atau ganti folder."),
)


def pesan_ramah(galat):
    teks = str(galat).lower()
    for kata, pesan in PESAN_ERROR:
        if any(k in teks for k in kata):
            return pesan
    return "Gagal mengunduh. Coba lagi, atau lihat jendela hitam untuk detailnya."
DATA = Path(__file__).with_name("data.json")
KUNCI = threading.Lock()


def baca_data():
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"folder": str(Path.home() / "Downloads" / "UnduhCepat"), "riwayat": []}


def tulis_data(data):
    DATA.write_text(json.dumps(data, indent=1), encoding="utf-8")


def simpan(berkas):
    """Pindahkan hasil ke folder pilihan tanpa menimpa file lama."""
    with KUNCI:
        data = baca_data()
        folder = Path(data["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        tujuan, n = folder / berkas.name, 2
        while tujuan.exists():
            tujuan = folder / f"{berkas.stem} ({n}){berkas.suffix}"
            n += 1
        shutil.move(str(berkas), tujuan)
        catatan = {"nama": tujuan.name, "waktu": time.strftime("%d/%m/%Y %H:%M")}
        data["riwayat"] = [catatan] + data["riwayat"][:49]
        tulis_data(data)
    return tujuan


def link_valid(url):
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(
        host == s or host.endswith("." + s) for s in SITUS)


def unduh(url, jenis, folder, lapor=lambda **k: None):
    def saat_unduh(d):
        lapor()  # memberi kesempatan untuk membatalkan
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d["status"] == "downloading" and total:
            persen = int(d.get("downloaded_bytes", 0) * 100 / total)
            bagian = "audio" if d.get("info_dict", {}).get("vcodec") == "none" else "video"
            lapor(persen=min(persen, 100), pesan=f"Mengunduh {bagian}: {min(persen, 100)}%")

    def saat_olah(d):
        if d["status"] == "started":
            lapor(persen=100, pesan="Menyelesaikan file, tunggu sebentar...")

    opsi = {
        "progress_hooks": [saat_unduh],
        "postprocessor_hooks": [saat_olah],
        "outtmpl": str(Path(folder) / "%(title).80B [%(id)s].%(ext)s"),
        "noplaylist": True,
        "playlist_items": "1",
        "restrictfilenames": True,
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
    }
    if jenis == "audio":
        opsi["format"] = "bestaudio/best"
        opsi["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
    else:
        opsi["format"] = "bv*+ba/b"
        opsi["format_sort"] = [f"res:{jenis if jenis in ('480', '720', '1080') else '720'}", "vcodec:h264", "acodec:aac"]
        opsi["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(opsi) as ydl:
        ydl.download([url])
    hasil = [f for f in Path(folder).iterdir() if f.suffix not in (".part", ".ytdl")]
    if not hasil:
        raise RuntimeError("Tidak ada video di link ini.")
    return max(hasil, key=lambda f: f.stat().st_size)


@app.before_request
def hanya_lokal():
    if request.host.split(":")[0] not in HOST_DIIZINKAN:
        abort(403)


def kerjakan(tugas):
    folder = tempfile.mkdtemp()

    def lapor(**k):
        if tugas["batal"]:
            raise DownloadCancelled("dibatalkan")
        tugas.update(k)

    try:
        lapor(status="jalan", pesan="Membaca link...")
        hasil = unduh(tugas["url"], tugas["jenis"], folder, lapor)
        lapor()
        tujuan = simpan(hasil)
        tugas.update(status="selesai", persen=100, pesan="Selesai", judul=tujuan.name, berkas=str(tujuan))
    except Exception as e:
        if tugas["batal"]:
            tugas.update(status="batal", pesan="Dibatalkan")
        else:
            print("GAGAL:", e)
            tugas.update(status="gagal", pesan=pesan_ramah(e))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def pekerja():
    while True:
        tugas = ANTREAN.get()
        if not tugas["batal"]:
            kerjakan(tugas)


threading.Thread(target=pekerja, daemon=True).start()


def data_json():
    """Ambil isi permintaan; hanya JSON, agar situs lain tidak bisa mengirim perintah."""
    if not request.is_json:
        abort(400)
    return request.get_json(silent=True) or {}


@app.get("/")
def beranda():
    html = HALAMAN.read_text(encoding="utf-8")
    if CODESPACES:
        html = html.replace("</style>", "#buka,#ubah{display:none}</style>")
    return html


@app.get("/tanda")
def tanda():
    return "UnduhCepat"


@app.post("/info")
def info():
    url = str(data_json().get("url", "")).strip()
    if not link_valid(url):
        return jsonify(pesan="Link tidak didukung."), 400
    try:
        with yt_dlp.YoutubeDL({"noplaylist": True, "playlist_items": "1", "quiet": True}) as ydl:
            d = ydl.extract_info(url, download=False)
        if d.get("entries") is not None:
            d = next(iter(d["entries"]))
    except Exception as e:
        print("GAGAL:", e)
        return jsonify(pesan=pesan_ramah(e)), 502
    return jsonify(judul=d.get("title"), gambar=d.get("thumbnail"), durasi=d.get("duration"))


@app.post("/mulai")
def mulai():
    data = data_json()
    url = str(data.get("url", "")).strip()
    if not link_valid(url):
        return jsonify(pesan="Link tidak didukung."), 400
    id_ = uuid.uuid4().hex
    TUGAS[id_] = {"url": url, "jenis": data.get("jenis"), "status": "antre", "persen": 0,
                  "pesan": "Menunggu giliran", "judul": str(data.get("judul") or url), "batal": False}
    ANTREAN.put(TUGAS[id_])
    return jsonify(id=id_)


@app.get("/antrean")
def antrean():
    kunci = ("status", "persen", "pesan", "judul")
    return jsonify([dict({k: t[k] for k in kunci}, id=i, ambil=CODESPACES and "berkas" in t) for i, t in list(TUGAS.items())])


@app.get("/berkas/<id_>")
def berkas(id_):
    t = TUGAS.get(id_)
    if not t or "berkas" not in t or not Path(t["berkas"]).is_file():
        abort(404)
    return send_file(t["berkas"], as_attachment=True)


@app.post("/batal/<id_>")
def batal(id_):
    data_json()
    t = TUGAS.get(id_) or abort(404)
    if t["status"] in ("antre", "jalan"):
        t["batal"] = True
        if t["status"] == "antre":
            t.update(status="batal", pesan="Dibatalkan")
        else:
            t["pesan"] = "Membatalkan..."
    return jsonify(ok=True)


@app.post("/buka-folder")
def buka_folder():
    data_json()
    data = baca_data()
    folder = Path(data["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
    return jsonify(data)


@app.get("/data")
def lihat_data():
    return jsonify(baca_data())


@app.post("/pilih-folder")
def pilih_folder():
    if not request.is_json:
        abort(400)
    kode = ("import sys, tkinter as tk; from tkinter import filedialog; "
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
            "sys.stdout.buffer.write(filedialog.askdirectory().encode('utf-8'))")
    hasil = subprocess.run([sys.executable, "-c", kode], capture_output=True)
    if hasil.returncode:
        return jsonify(pesan="Jendela pilih folder tidak bisa dibuka."), 500
    pilihan = hasil.stdout.decode("utf-8")
    with KUNCI:
        data = baca_data()
        if pilihan:
            data["folder"] = str(Path(pilihan))
            tulis_data(data)
    return jsonify(data)


@app.post("/hapus-riwayat")
def hapus_riwayat():
    if not request.is_json:
        abort(400)
    with KUNCI:
        data = baca_data()
        data["riwayat"] = []
        tulis_data(data)
    return jsonify(data)


def sudah_jalan():
    try:
        buka = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        return buka("http://127.0.0.1:5000/tanda", timeout=2).read() == b"UnduhCepat"
    except OSError:
        return False


if __name__ == "__main__":
    if sudah_jalan():
        webbrowser.open("http://127.0.0.1:5000")
    else:
        if not CODESPACES:
            threading.Timer(1.5, webbrowser.open, ["http://127.0.0.1:5000"]).start()
        app.run(host="127.0.0.1", port=5000)
