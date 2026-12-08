#!/usr/bin/env python3
"""watch.py: zet een video om naar input die Claude kan lezen.

Resultaat in de uitvoermap:
  frames/frame_0001.jpg ...  losse beelden met een bekend tijdstip
  transcript.txt             gesproken tekst met tijdstempels (als beschikbaar)
  watch.md                   tijdlijn: per frame het beeld plus de tekst die erna wordt gezegd

Gebruik:
  python3 watch.py BRON [opties]
BRON is een URL (YouTube, Instagram, enz., via yt-dlp) of een lokaal videobestand.
"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def run(cmd, check=True):
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def need(tool, hint):
    if shutil.which(tool) is None:
        sys.exit(f"FOUT: '{tool}' is niet geinstalleerd. {hint}")


def fmt_time(sec):
    sec = int(round(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_time(value):
    """Accepteert 90, 1:30 of 1:02:03 en geeft seconden terug."""
    if value is None:
        return None
    parts = [float(p) for p in str(value).split(":")]
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def is_url(src):
    return bool(re.match(r"^https?://", src))


def find_video(outdir):
    return next(iter(sorted(outdir.glob("video.mp4"))), None) or next(
        (p for p in outdir.glob("video.*") if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov"}),
        None,
    )


def download_subs(url, outdir, langs, cookies_browser, notes):
    """Haalt ondertitels apart op. Een fout hier (bijv. HTTP 429) stopt het script niet."""
    wanted = [l.strip() for l in langs.split(",") if l.strip()]
    # Elke taal los proberen, plus het originele automatische spoor (xx-orig).
    attempts = []
    for l in wanted:
        attempts.append(l)
        attempts.append(f"{l}-orig")
    for lang in attempts:
        if list(outdir.glob("video.*.vtt")) or list(outdir.glob("video.*.srt")):
            return
        cmd = ["yt-dlp", "--no-playlist", "--skip-download",
               "--write-subs", "--write-auto-subs",
               "--sub-langs", lang, "--sub-format", "vtt/srt/best",
               "-o", str(outdir / "video.%(ext)s"), url]
        if cookies_browser:
            cmd[1:1] = ["--cookies-from-browser", cookies_browser]
        res = run(cmd, check=False)
        if res.returncode != 0:
            last = (res.stderr or res.stdout).strip().splitlines()[-1:] or [""]
            notes.append(f"Ondertitels '{lang}' niet opgehaald: {last[0][:150]}")
            time.sleep(2)


def download(url, outdir, langs, cookies_browser, want_subs, notes):
    need("yt-dlp", "Installeer met: pip install yt-dlp (of brew install yt-dlp)")
    # Stap 1: alleen de video (en info). Ondertitels mogen dit niet kunnen laten mislukken.
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f", "bv*[height<=720]+ba/b[height<=720]/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "-o", str(outdir / "video.%(ext)s"),
        url,
    ]
    if cookies_browser:
        cmd[1:1] = ["--cookies-from-browser", cookies_browser]
    res = run(cmd, check=False)
    video = find_video(outdir)
    if video is None:
        msg = (res.stderr or res.stdout).strip().splitlines()[-3:]
        hint = ""
        text = " ".join(msg).lower()
        if "login" in text or "private" in text or "cookies" in text or "rate-limit" in text:
            hint = ("\nTip: deze video vraagt waarschijnlijk om inloggen. Draai opnieuw met "
                    "--cookies-from-browser chrome (gebruikt de login van je eigen browser).")
        sys.exit("FOUT: downloaden mislukt.\n" + "\n".join(msg) + hint)
    # Stap 2: ondertitels apart, alleen als die gevraagd zijn.
    if want_subs:
        download_subs(url, outdir, langs, cookies_browser, notes)
    return video


def probe_duration(video):
    res = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(video)])
    return float(res.stdout.strip())


def has_audio(video):
    res = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
               "stream=index", "-of", "csv=p=0", str(video)], check=False)
    return bool(res.stdout.strip())


def extract_frames(video, outdir, start, end, interval, max_frames, width):
    frames_dir = outdir / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    span = end - start
    interval = max(interval, span / max_frames)
    count = max(1, min(max_frames, math.ceil(span / interval)))
    frames = []
    for k in range(count):
        t = start + (k + 0.5) * span / count  # midden van elk blok
        path = frames_dir / f"frame_{k + 1:04d}.jpg"
        res = run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video),
                   "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2", "-q:v", "4", str(path)],
                  check=False)
        if res.returncode == 0 and path.exists():
            frames.append((t, path))
    return frames, span / count


# ---------- transcript ----------

TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->")


def parse_subs(path):
    """Leest .vtt of .srt en geeft [(start_sec, tekst)] terug, zonder dubbele auto-ondertitelregels."""
    segs = []
    cur_start = None
    buf = []
    last_line = None

    def flush():
        nonlocal buf, cur_start, last_line
        if cur_start is not None:
            for line in buf:
                line = re.sub(r"<[^>]+>", "", line).strip()
                if line and line != last_line:
                    segs.append((cur_start, line))
                    last_line = line
        buf = []

    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = TS.search(raw)
        if m:
            flush()
            h = int(m.group(1) or 0)
            cur_start = h * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000
        elif raw.strip() == "" or raw.strip().isdigit() or raw.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        elif cur_start is not None:
            buf.append(raw)
    flush()
    return segs


def find_subs(video, outdir, langs):
    order = [l.strip() for l in langs.split(",") if l.strip()]
    candidates = list(outdir.glob("video.*.vtt")) + list(outdir.glob("video.*.srt"))
    candidates += list(video.parent.glob(video.stem + "*.vtt")) + list(video.parent.glob(video.stem + "*.srt"))
    for lang in order:
        for c in candidates:
            if f".{lang}" in c.name:
                return c
    return candidates[0] if candidates else None


def whisper_transcribe(video, model_name, language):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    model = WhisperModel(model_name, compute_type="int8")
    segments, _ = model.transcribe(str(video), language=language or None, vad_filter=True)
    return [(s.start, s.text.strip()) for s in segments if s.text.strip()]


def get_transcript(video, outdir, mode, langs, model_name):
    notes = []
    segs = None
    if mode in ("auto", "subs"):
        sub = find_subs(video, outdir, langs)
        if sub:
            segs = parse_subs(sub)
            notes.append(f"Transcript uit ondertitels: {sub.name}")
    if not segs and mode in ("auto", "whisper"):
        if not has_audio(video):
            notes.append("Video heeft geen geluidsspoor, dus geen transcript.")
        else:
            lang = langs.split(",")[0] if langs else None
            segs = whisper_transcribe(video, model_name, lang)
            if segs:
                notes.append(f"Transcript gemaakt met faster-whisper ({model_name}).")
            else:
                notes.append("Geen ondertitels gevonden en faster-whisper is niet geinstalleerd "
                             "(pip install faster-whisper). Er is dus GEEN transcript.")
    if mode == "none":
        notes.append("Transcript overgeslagen (--transcribe none).")
    return segs or [], notes


# ---------- uitvoer ----------

def build_markdown(source, outdir, duration, start, end, step, frames, segs, notes, meta):
    lines = [f"# Video: {meta.get('title') or Path(source).name}", ""]
    lines.append(f"- Bron: {source}")
    if meta.get("uploader"):
        lines.append(f"- Maker: {meta['uploader']}")
    lines.append(f"- Lengte: {fmt_time(duration)}  (bekeken deel: {fmt_time(start)} tot {fmt_time(end)})")
    lines.append(f"- Frames: {len(frames)}, ongeveer een per {step:.0f} seconden")
    for n in notes:
        lines.append(f"- {n}")
    lines += ["", "Lees de frames hieronder met de Read-tool. De tijd bij elk frame is het tijdstip in de video.", ""]

    for i, (t, path) in enumerate(frames):
        block_start = t - step / 2
        block_end = t + step / 2
        spoken = " ".join(txt for ts, txt in segs if block_start <= ts < block_end)
        lines.append(f"## [{fmt_time(t)}] {path.relative_to(outdir)}")
        lines.append(f"Gezegd rond dit moment: {spoken if spoken else '(niets of geen transcript)'}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="URL of lokaal videobestand")
    ap.add_argument("--out", default="watch_output", help="uitvoermap (standaard: watch_output)")
    ap.add_argument("--interval", type=float, default=5.0, help="seconden tussen frames (standaard 5)")
    ap.add_argument("--max-frames", type=int, default=30, help="maximum aantal frames (standaard 30)")
    ap.add_argument("--width", type=int, default=768, help="maximale breedte van frames in pixels")
    ap.add_argument("--start", help="begin van het deel dat bekeken wordt (90, 1:30, 1:02:03)")
    ap.add_argument("--end", help="einde van het deel dat bekeken wordt")
    ap.add_argument("--transcribe", choices=["auto", "subs", "whisper", "none"], default="auto")
    ap.add_argument("--lang", default="nl,en", help="taalvoorkeur voor ondertitels, komma-gescheiden (standaard nl,en)")
    ap.add_argument("--whisper-model", default="small", help="faster-whisper model (standaard small)")
    ap.add_argument("--cookies-from-browser", help="bijvoorbeeld chrome, voor video's achter een login")
    args = ap.parse_args()

    need("ffmpeg", "Installeer met: brew install ffmpeg (Mac) of apt install ffmpeg (Linux)")
    need("ffprobe", "Hoort bij ffmpeg")

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    meta = {}
    if is_url(args.source):
        dl_notes = []
        video = download(args.source, outdir, args.lang, args.cookies_from_browser,
                         args.transcribe in ("auto", "subs"), dl_notes)
        info = next(iter(outdir.glob("video.info.json")), None)
        if info:
            try:
                meta = json.loads(info.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}
    else:
        dl_notes = []
        video = Path(args.source).expanduser()
        if not video.exists():
            sys.exit(f"FOUT: bestand niet gevonden: {video}")

    duration = probe_duration(video)
    start = max(0.0, parse_time(args.start) or 0.0)
    end = min(duration, parse_time(args.end) or duration)
    if end <= start:
        sys.exit("FOUT: einde ligt voor het begin.")

    frames, step = extract_frames(video, outdir, start, end, args.interval, args.max_frames, args.width)
    if not frames:
        sys.exit("FOUT: geen frames kunnen maken.")

    segs, notes = get_transcript(video, outdir, args.transcribe, args.lang, args.whisper_model)
    notes = dl_notes + notes
    segs = [(t, x) for t, x in segs if start - 1 <= t <= end + 1]
    if segs:
        (outdir / "transcript.txt").write_text(
            "\n".join(f"[{fmt_time(t)}] {x}" for t, x in segs), encoding="utf-8")

    md = build_markdown(args.source, outdir, duration, start, end, step, frames, segs, notes, meta)
    (outdir / "watch.md").write_text(md, encoding="utf-8")

    print(f"Klaar. Lees: {outdir / 'watch.md'}")
    print(f"Frames: {len(frames)} | transcriptregels: {len(segs)}")
    for n in notes:
        print(n)


if __name__ == "__main__":
    main()
