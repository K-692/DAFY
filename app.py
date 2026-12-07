"""DAFY - Download Anything From YouTube. A small web UI over yt-dlp and ffmpeg."""

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from flask import Flask, jsonify, request, send_file
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled, DownloadError, sanitize_filename

TIERS = {720: "720p", 1080: "1080p", 1440: "2K", 2160: "4K", 4320: "8K"}

# option id -> (group, label, file extension, ffmpeg arguments, bits per second or per sample)
AUDIO = {
    "mp3-128": ("MP3", "128 kbps", "mp3", ["-c:a", "libmp3lame", "-b:a", "128k"], 128_000),
    "mp3-192": ("MP3", "192 kbps", "mp3", ["-c:a", "libmp3lame", "-b:a", "192k"], 192_000),
    "mp3-320": ("MP3", "320 kbps", "mp3", ["-c:a", "libmp3lame", "-b:a", "320k"], 320_000),
    "wav-16": ("WAV", "16-bit", "wav", ["-c:a", "pcm_s16le", "-rf64", "auto"], 16),
    "wav-24": ("WAV", "24-bit", "wav", ["-c:a", "pcm_s24le", "-rf64", "auto"], 24),
    "wav-32": ("WAV", "32-bit float", "wav", ["-c:a", "pcm_f32le", "-rf64", "auto"], 32),
}

# The copy of the UI on GitHub Pages may talk to this server. Other websites may not.
PAGES_ORIGIN = os.environ.get("PAGES_ORIGIN", "https://k-692.github.io")

KEEP_SECONDS = 60 * 60  # finished files are deleted after an hour
WORK_DIR = tempfile.TemporaryDirectory(prefix="dafy-")

YDL_OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "noprogress": True,
    "noplaylist": True,
    "color": "never",
    # YouTube needs a JavaScript runtime; yt-dlp uses whichever of these is installed.
    "js_runtimes": {"deno": {}, "node": {}},
}


class UserError(Exception):
    """An error whose message is meant to be shown in the UI."""


# ---------------------------------------------------------------- YouTube


def video_id(link):
    """Return the 11-character video id in a YouTube link, or raise UserError."""
    link = link.strip() if isinstance(link, str) else ""
    if "://" not in link:
        link = "https://" + link
    try:
        url = urlparse(link)
        host = (url.hostname or "").removeprefix("www.")
    except ValueError:
        url, host = None, ""

    found = ""
    if host == "youtu.be":
        found = url.path.strip("/").split("/")[0]
    elif host in {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}:
        parts = url.path.strip("/").split("/")
        if parts[0] == "watch":
            found = parse_qs(url.query).get("v", [""])[0]
        elif parts[0] in {"shorts", "live", "embed"} and len(parts) > 1:
            found = parts[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", found):
        raise UserError("That isn’t a link to a YouTube video.")
    return found


def fetch(vid):
    try:
        with YoutubeDL(YDL_OPTIONS) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    except DownloadError as error:
        raise UserError(explain(error)) from error
    if info.get("live_status") in {"is_live", "is_upcoming"}:
        raise UserError("This is a live stream. Try again once it has ended.")
    return info


def explain(error):
    """Strip yt-dlp's prefixes and bug-report boilerplate from an error message."""
    text = re.sub(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([\w-]{11}:\s*)?", "", str(error))
    return re.split(r"\s*(?:Use --cookies|; please report|Please report)", text)[0].strip()


def nominal_height(fmt):
    """The "p" number YouTube would use, also for vertical and ultra-wide video."""
    width, height = fmt.get("width") or 0, fmt.get("height") or 0
    return round(max(min(width, height), max(width, height) * 9 / 16))


def in_tier(fmt, tier):
    height = nominal_height(fmt)
    return height >= 720 * 0.95 and min(TIERS, key=lambda t: abs(t - height)) == tier


def size_of(fmt):
    return fmt.get("filesize") or fmt.get("filesize_approx") or 0


def video_formats(info):
    """Map each available height to the best format for it."""
    videos = [f for f in info["formats"] if f.get("vcodec") not in (None, "none") and f.get("height")]

    def rank(fmt):
        codec = fmt["vcodec"]
        # H.264 plays everywhere but stops at 1080p; above that AV1 is the best fit for MP4.
        codec_rank = 2 if codec.startswith("avc") else 1 if codec.startswith("av01") else 0
        return (
            fmt.get("dynamic_range") in (None, "SDR"),
            not (fmt.get("protocol") or "").startswith("m3u8"),
            nominal_height(fmt),
            fmt.get("fps") or 0,
            codec_rank,
            fmt.get("tbr") or 0,
        )

    best = {}
    for tier in TIERS:
        matches = [f for f in videos if in_tier(f, tier)]
        if matches:
            best[tier] = max(matches, key=rank)
    if not best and videos:  # older uploads that never reach 720p
        top = max(videos, key=rank)
        best[nominal_height(top)] = top
    return best


def best_audio(info, ext=None):
    audio = [
        f for f in info["formats"]
        if f.get("acodec") not in (None, "none") and f.get("vcodec") == "none" and ext in (None, f.get("ext"))
        and not f["acodec"].startswith("iamf")  # spatial audio that most players can't decode
    ]
    # Original language first, then stereo over surround, then full dynamic range
    # over YouTube's compressed "drc" copy, then the highest bitrate.
    return max(audio, default=None, key=lambda f: (
        f.get("language_preference") or -1,
        (f.get("audio_channels") or 2) <= 2,
        not f["format_id"].endswith("-drc"),
        f.get("abr") or 0,
    ))


def video_selection(info, height):
    """Formats to download for a height: one combined file, or video plus audio."""
    video = video_formats(info).get(height)
    if not video:
        raise UserError("That resolution isn’t available for this video.")
    if video.get("acodec") not in (None, "none"):
        return [video]
    audio = best_audio(info, "m4a") or best_audio(info)
    return [video, audio] if audio else [video]


def list_options(info):
    available = video_formats(info)
    options = []
    for height in TIERS if available.keys() <= TIERS.keys() else available:
        size = sum(map(size_of, video_selection(info, height))) if height in available else 0
        options.append({
            "id": f"mp4-{height}", "group": "MP4", "label": TIERS.get(height, f"{height}p"),
            "available": height in available, "bytes": size,
        })

    source = best_audio(info)
    has_audio = any(f.get("acodec") not in (None, "none") for f in info["formats"])
    duration = info.get("duration") or 0
    for key, (group, label, _, _, bits) in AUDIO.items():
        if group == "WAV":
            bits *= ((source or {}).get("asr") or 48_000) * ((source or {}).get("audio_channels") or 2)
        options.append({
            "id": key, "group": group, "label": label,
            "available": has_audio, "bytes": round(duration * bits / 8),
        })
    return options


# ------------------------------------------------------------------- Jobs


@dataclass
class Job:
    id: str
    vid: str
    option: str
    state: str = "starting"  # starting, downloading, converting, done, error
    progress: float = 0
    error: str = ""
    file: Path | None = None
    name: str = ""
    cancelled: bool = False
    finished: float = 0

    @property
    def folder(self):
        return Path(WORK_DIR.name) / self.id


jobs = {}
workers = ThreadPoolExecutor(max_workers=3)


def run(job):
    try:
        check(job)
        job.folder.mkdir()
        info = fetch(job.vid)
        check(job)
        if job.option in AUDIO:
            make_audio(job, info)
        else:
            make_video(job, info)
        check(job)
        job.state = "done"
    except DownloadCancelled:
        pass
    except UserError as error:
        job.state, job.error = "error", str(error)
    except DownloadError as error:
        job.state, job.error = "error", explain(error)
    except Exception:
        app.logger.exception("Job failed")
        job.state, job.error = "error", "Something went wrong while making the file. Try again."
    finally:
        job.finished = time.time()
        if job.state != "done":
            shutil.rmtree(job.folder, ignore_errors=True)


def check(job):
    if job.cancelled:
        raise DownloadCancelled()


def download(job, formats):
    """Download the given formats (merged to MP4 if there are two) and return the file."""
    total = sum(map(size_of, formats))
    received = {}

    def on_progress(update):
        check(job)
        received[update["info_dict"]["format_id"]] = update.get("downloaded_bytes") or 0
        job.state = "downloading"
        if total:
            job.progress = max(job.progress, min(sum(received.values()) / total, 1))

    def on_postprocess(update):
        check(job)
        job.state = "converting"

    options = {
        **YDL_OPTIONS,
        "format": "+".join(f["format_id"] for f in formats),
        "outtmpl": str(job.folder / "source.%(ext)s"),
        "merge_output_format": "mp4",
        "progress_hooks": [on_progress],
        "postprocessor_hooks": [on_postprocess],
        "concurrent_fragment_downloads": 4,
    }
    # Look the video up again: YouTube answers 403 when processed info is reused for a download.
    with YoutubeDL(options) as ydl:
        result = ydl.extract_info(f"https://www.youtube.com/watch?v={job.vid}")
    return Path(result["requested_downloads"][0]["filepath"])


def make_video(job, info):
    height = int(job.option.removeprefix("mp4-"))
    source = download(job, video_selection(info, height))
    if source.suffix != ".mp4":
        job.state = "converting"
        target = source.with_suffix(".mp4")
        ffmpeg("-i", source, "-c", "copy", target)
        source = target
    finish(job, info, source, TIERS.get(height, f"{height}p"))


def make_audio(job, info):
    _, label, ext, codec, _ = AUDIO[job.option]
    source = best_audio(info) or next(iter(video_formats(info).values()), None)
    if not source:
        raise UserError("This video has no audio.")
    source = download(job, [source])
    job.state = "converting"
    target = job.folder / f"audio.{ext}"
    tags = ["-metadata", f"title={info['title']}", "-metadata", f"artist={info.get('channel') or ''}"]
    ffmpeg("-i", source, "-vn", "-map_metadata", "-1", *tags, *codec, target)
    source.unlink()
    finish(job, info, target, label)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def finish(job, info, file, label):
    job.file = file
    job.name = sanitize_filename(f"{info['title'][:150]} ({label})") + file.suffix


def clean_up():
    while True:
        time.sleep(60)
        for job in list(jobs.values()):
            if job.finished and time.time() - job.finished > KEEP_SECONDS:
                jobs.pop(job.id, None)
                shutil.rmtree(job.folder, ignore_errors=True)


# -------------------------------------------------------------------- Web

app = Flask(__name__, static_url_path="")


@app.errorhandler(UserError)
def user_error(error):
    return jsonify(error=str(error)), 400


@app.after_request
def allow_pages(response):
    response.vary.add("Origin")
    if request.headers.get("Origin") == PAGES_ORIGIN:
        response.headers["Access-Control-Allow-Origin"] = PAGES_ORIGIN
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE"
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


def body():
    # Requiring JSON keeps other websites from posting here through the browser.
    data = request.get_json()
    return data if isinstance(data, dict) else {}


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.post("/api/info")
def info_route():
    info = fetch(video_id(body().get("url")))
    return jsonify(
        id=info["id"],
        title=info["title"],
        channel=info.get("channel") or info.get("uploader") or "",
        duration=info.get("duration") or 0,
        thumbnail=info.get("thumbnail") or "",
        embeddable=info.get("playable_in_embed") is not False,
        options=list_options(info),
    )


@app.post("/api/jobs")
def create_job():
    data = body()
    option = str(data.get("option"))
    if option not in AUDIO and not re.fullmatch(r"mp4-[0-9]{2,4}", option):
        raise UserError("Choose a format first.")
    job = Job(uuid.uuid4().hex, video_id(data.get("url")), option)
    jobs[job.id] = job
    workers.submit(run, job)
    return jsonify(id=job.id), 202


def get_job(job_id):
    if job_id not in jobs:
        raise UserError("This download has expired. Start it again.")
    return jobs[job_id]


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    job = get_job(job_id)
    return jsonify(state=job.state, progress=job.progress, error=job.error)


@app.delete("/api/jobs/<job_id>")
def cancel_job(job_id):
    get_job(job_id).cancelled = True
    return "", 204


@app.get("/api/jobs/<job_id>/file")
def job_file(job_id):
    job = get_job(job_id)
    if job.state != "done":
        raise UserError("This file isn’t ready yet.")
    return send_file(job.file, as_attachment=True, download_name=job.name)


def main():
    from waitress import serve

    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg was not found. Install it first, for example: brew install ffmpeg")
    if not (shutil.which("deno") or shutil.which("node")):
        print("Warning: install Deno or Node.js 22+, or some formats will be missing.")
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8692"))
    threading.Thread(target=clean_up, daemon=True).start()
    print(f"DAFY is running at http://{'localhost' if host == '127.0.0.1' else host}:{port}", flush=True)
    serve(app, host=host, port=port, threads=16)


if __name__ == "__main__":
    main()
