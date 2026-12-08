#!/usr/bin/env python3
"""TryToAct Maker : une vidéo (.mp4 / .mov) ou un lien YouTube -> un pack .trytoact.

Format .trytoact (lu dans le code de trytoact.com) : un zip contenant
  - video.mp4    la vidéo
  - karaoke.mp3  la piste de fond sans les voix
  - pack.json    {title, author, clips:[{start,end,character,caption}], characterNames}

Utilisation :
  ./run.sh                       -> ouvre l'interface dans le navigateur
  ./run.sh video.mp4             -> crée le pack en ligne de commande
  ./run.sh "https://youtu.be/…"  -> idem depuis un lien YouTube
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
OUT_DIR = APP_DIR / "sorties"
MODELS_DIR = APP_DIR / ".models"
NAMES = ["Personnage A", "Personnage B", "Personnage C", "Personnage D"]  # le site gère 4 rôles max
WHISPER_MODEL = "large-v3-turbo"


def noop(_frac, _msg):
    pass


def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Échec de {cmd[0]} :\n{r.stderr[-2000:]}")
    return r.stdout


# ---------------------------------------------------------------- entrée

def download_youtube(url, workdir):
    """Télécharge la vidéo d'un lien (YouTube ou autre site géré par yt-dlp)."""
    import yt_dlp

    opts = {
        "outtmpl": str(workdir / "source.%(ext)s"),
        "format": "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*[height<=1080]+ba/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "js_runtimes": {"node": {}, "deno": {}},
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = sorted(workdir.glob("source.*"))
    if not files:
        raise RuntimeError("Le téléchargement n'a produit aucun fichier.")
    return files[0], info.get("title") or "Pack"


def probe(path):
    out = sh(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
              "-of", "json", str(path)])
    streams = json.loads(out).get("streams", [])
    v = next((s["codec_name"] for s in streams if s["codec_type"] == "video"), None)
    a = next((s["codec_name"] for s in streams if s["codec_type"] == "audio"), None)
    return v, a


def prepare_video(src, dst):
    """Produit un MP4 (H.264 + AAC) lisible par tous les navigateurs."""
    vcodec, acodec = probe(src)
    if not vcodec:
        raise RuntimeError("Ce fichier ne contient pas de vidéo.")
    if not acodec:
        raise RuntimeError("Cette vidéo n'a pas de son : rien à doubler.")
    if vcodec == "h264" and acodec in ("aac", "mp3"):
        if src.suffix.lower() == ".mp4":
            shutil.copyfile(src, dst)
        else:  # .mov, .mkv… déjà compatibles : simple changement de conteneur
            sh(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0",
                "-c", "copy", "-movflags", "+faststart", str(dst)])
    else:
        sh(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(dst)])


# ---------------------------------------------------------------- audio

def separate_voices(video, workdir):
    """Demucs : renvoie (voix.wav, fond.wav)."""
    wav = workdir / "audio.wav"
    sh(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-ac", "2", "-ar", "44100", str(wav)])
    sh([sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs",
        "-o", str(workdir / "sep"), str(wav)])
    d = workdir / "sep" / "htdemucs" / "audio"
    return d / "vocals.wav", d / "no_vocals.wav"


def load_16k_mono(path, workdir):
    import soundfile as sf

    out = workdir / "vocals16k.wav"
    sh(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-ac", "1", "-ar", "16000", str(out)])
    audio, _ = sf.read(out, dtype="float32")
    return audio


# ---------------------------------------------------------------- texte

def transcribe(audio, language):
    from faster_whisper import WhisperModel

    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    segments, info = model.transcribe(audio, language=language, word_timestamps=True,
                                      vad_filter=True, beam_size=5,
                                      condition_on_previous_text=False)
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"start": w.start, "end": w.end, "text": w.word, "p": w.probability})
    return words, info.language


def words_to_lines(words):
    """Regroupe les mots en répliques : on coupe sur les silences et la ponctuation."""
    lines, cur = [], []
    for w in words:
        if w["end"] - w["start"] > 1.5:  # mot « étiré » sur un silence : on le raccourcit
            w["start"] = w["end"] - 1.5
        if cur:
            gap = w["start"] - cur[-1]["end"]
            ends_sentence = cur[-1]["text"].strip()[-1:] in ".?!…"
            too_long = w["end"] - cur[0]["start"] > 8
            if gap > 0.6 or ends_sentence or too_long:
                lines.append(cur)
                cur = []
        cur.append(w)
    if cur:
        lines.append(cur)

    out = []
    for ws in lines:
        text = re.sub(r"\s+", " ", "".join(w["text"] for w in ws)).strip()
        conf = sum(w["p"] for w in ws) / len(ws)
        letters = len(re.sub(r"\W", "", text))
        if letters == 0 or (letters <= 3 and conf < 0.5) or conf < 0.3:
            continue  # bruit ou mot halluciné
        out.append({"start": ws[0]["start"], "end": ws[-1]["end"], "caption": text})
    return out


# ---------------------------------------------------------------- personnages

def assign_speakers(lines, audio, n_speakers):
    """Reconnaît les voix (ECAPA) et regroupe les répliques par personnage."""
    if not lines:
        return
    if n_speakers == 1 or len(lines) == 1:
        for ln in lines:
            ln["speaker"] = 0
        return

    import numpy as np
    import torch
    from sklearn.cluster import AgglomerativeClustering
    from speechbrain.inference.speaker import EncoderClassifier

    enc = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                                         savedir=str(MODELS_DIR / "ecapa"),
                                         run_opts={"device": "cpu"})
    sr, embs = 16000, []
    for ln in lines:
        s, e = ln["start"], ln["end"]
        if e - s < 1.0:  # trop court pour reconnaître une voix : on élargit un peu
            mid = (s + e) / 2
            s, e = mid - 0.5, mid + 0.5
        chunk = audio[max(0, int(s * sr)):int(e * sr)]
        with torch.no_grad():
            emb = enc.encode_batch(torch.from_numpy(chunk).unsqueeze(0)).squeeze().numpy()
        embs.append(emb / (np.linalg.norm(emb) + 1e-9))
    X = np.stack(embs)

    if n_speakers:
        k = min(n_speakers, len(lines))
        labels = AgglomerativeClustering(n_clusters=k, metric="cosine", linkage="average").fit_predict(X)
    else:
        labels = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                         distance_threshold=0.75).fit_predict(X)
        if len(set(labels)) > 4:
            labels = AgglomerativeClustering(n_clusters=4, metric="cosine",
                                             linkage="average").fit_predict(X)
        labels = absorb_small_groups(X, labels, min_size=max(3, round(0.08 * len(lines))))

    # numérotation dans l'ordre d'apparition : A parle en premier, puis B…
    order = {}
    for lab in labels:
        order.setdefault(lab, len(order))
    for ln, lab in zip(lines, labels):
        ln["speaker"] = order[lab]


def absorb_small_groups(X, labels, min_size):
    """Rattache les groupes de voix trop petits (souvent des cris ou du bruit) au plus proche."""
    import numpy as np

    labels = np.asarray(labels).copy()
    while True:
        groups, counts = np.unique(labels, return_counts=True)
        big = groups[counts >= min_size]
        small = groups[counts < min_size]
        if len(small) == 0 or len(big) == 0:
            return labels
        centers = {g: X[labels == g].mean(axis=0) for g in big}
        for g in small:
            for i in np.where(labels == g)[0]:
                labels[i] = max(big, key=lambda b: float(X[i] @ centers[b]))


def finalize_clips(lines, duration):
    """Ajoute une petite marge autour de chaque réplique, sans déborder sur les voisines."""
    clips = []
    for i, ln in enumerate(lines):
        lo = (lines[i - 1]["end"] + ln["start"]) / 2 if i else 0.0
        hi = (ln["end"] + lines[i + 1]["start"]) / 2 if i + 1 < len(lines) else duration
        start = max(lo, ln["start"] - 0.1, 0.0)
        end = min(hi, ln["end"] + 0.15, duration)
        clips.append({"start": round(start, 2), "end": round(end, 2),
                      "character": NAMES[ln["speaker"]], "caption": ln["caption"][:500]})
    return clips


# ---------------------------------------------------------------- pack

def safe_name(title):
    name = re.sub(r"[^\w\- ]", "", title, flags=re.UNICODE).strip()[:60] or "pack"
    return name


def make_pack(source=None, url=None, n_speakers=None, language=None, progress=noop):
    """Pipeline complet. Renvoie (chemin du .trytoact, résumé)."""
    OUT_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trytoact-") as tmp:
        work = Path(tmp)
        if url:
            progress(0.02, "Téléchargement de la vidéo…")
            source, title = download_youtube(url, work)
        else:
            source = Path(source)
            title = source.stem

        progress(0.10, "Préparation de la vidéo…")
        video = work / "video.mp4"
        prepare_video(source, video)
        duration = float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                             "-of", "csv=p=0", str(video)]).strip())

        progress(0.15, "Séparation des voix et de la musique (Demucs)…")
        vocals, backing = separate_voices(video, work)
        karaoke = work / "karaoke.mp3"
        sh(["ffmpeg", "-v", "error", "-y", "-i", str(backing), "-c:a", "libmp3lame",
            "-b:a", "192k", str(karaoke)])

        progress(0.45, "Transcription des dialogues (Whisper)…")
        audio = load_16k_mono(vocals, work)
        words, lang = transcribe(audio, language)
        lines = words_to_lines(words)
        if not lines:
            raise RuntimeError("Aucun dialogue détecté dans cette vidéo.")

        progress(0.85, "Reconnaissance des personnages…")
        assign_speakers(lines, audio, n_speakers)
        clips = finalize_clips(lines, duration)
        names = [n for n in NAMES if any(c["character"] == n for c in clips)]

        pack = {"title": title, "author": "", "clips": clips, "characterNames": names}

        progress(0.95, "Création du .trytoact…")
        out = OUT_DIR / f"{safe_name(title)}.trytoact"
        i = 2
        while out.exists():
            out = OUT_DIR / f"{safe_name(title)} ({i}).trytoact"
            i += 1
        with zipfile.ZipFile(out, "w") as z:
            z.write(video, "video.mp4", compress_type=zipfile.ZIP_STORED)
            z.write(karaoke, "karaoke.mp3", compress_type=zipfile.ZIP_STORED)
            z.writestr("pack.json", json.dumps(pack, ensure_ascii=False, indent=2),
                       compress_type=zipfile.ZIP_DEFLATED)

    counts = {n: sum(c["character"] == n for c in clips) for n in names}
    summary = (f"**{title}** : {len(clips)} répliques, langue détectée : {lang}\n\n"
               + "\n".join(f"- {n} : {k} répliques" for n, k in counts.items()))
    progress(1.0, "Terminé")
    return out, summary


# ---------------------------------------------------------------- interfaces

LANGS = [("Détection auto", ""), ("Français", "fr"), ("Anglais", "en"), ("Espagnol", "es"),
         ("Allemand", "de"), ("Italien", "it"), ("Portugais", "pt"), ("Japonais", "ja")]


def build_ui():
    import gradio as gr

    def run(file, url, n, lang, progress=gr.Progress()):
        url = (url or "").strip()
        if not file and not url:
            raise gr.Error("Dépose une vidéo ou colle un lien.")
        try:
            path, summary = make_pack(
                source=None if url else file, url=url or None,
                n_speakers=None if n == "Auto" else int(n), language=lang or None,
                progress=lambda f, m: progress(f, desc=m))
        except Exception as e:
            raise gr.Error(str(e)[:500])
        return str(path), summary + f"\n\nFichier enregistré dans `{path}`"

    with gr.Blocks(title="TryToAct Maker") as demo:
        gr.Markdown("# 🎬 TryToAct Maker\nDépose une vidéo **ou** colle un lien YouTube, "
                    "puis clique sur *Créer*. Compte quelques minutes pour une vidéo de 2-3 min.")
        with gr.Row():
            file = gr.File(label="Vidéo (.mp4, .mov…)", type="filepath",
                           file_types=[".mp4", ".mov", ".mkv", ".webm", ".m4v"])
            with gr.Column():
                url = gr.Textbox(label="… ou lien YouTube", placeholder="https://www.youtube.com/watch?v=…")
                n = gr.Dropdown(["Auto", "1", "2", "3", "4"], value="Auto", label="Nombre de personnages")
                lang = gr.Dropdown(LANGS, value="", label="Langue")
        btn = gr.Button("Créer le .trytoact", variant="primary")
        out = gr.File(label="Ton pack (à déposer sur trytoact.com)")
        info = gr.Markdown()
        btn.click(run, [file, url, n, lang], [out, info], api_name="creer")
    return demo


def gui():
    build_ui().queue().launch(inbrowser=True)


def cli():
    ap = argparse.ArgumentParser(description="Crée un pack .trytoact à partir d'une vidéo ou d'un lien.")
    ap.add_argument("source", help="fichier vidéo (.mp4, .mov…) ou lien YouTube")
    ap.add_argument("-n", "--personnages", type=int, choices=[1, 2, 3, 4],
                    help="nombre de personnages (auto par défaut)")
    ap.add_argument("-l", "--langue", help="code langue : fr, en… (auto par défaut)")
    a = ap.parse_args()
    is_url = re.match(r"https?://", a.source)
    path, summary = make_pack(source=None if is_url else a.source, url=a.source if is_url else None,
                              n_speakers=a.personnages, language=a.langue,
                              progress=lambda f, m: print(f"[{int(f * 100):3d}%] {m}", flush=True))
    print("\n" + summary.replace("**", "") + f"\n\n=> {path}")


if __name__ == "__main__":
    cli() if len(sys.argv) > 1 else gui()
