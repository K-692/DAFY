<div align="center">

# DAFY

**Download Anything From YouTube**

Drop a link, check the preview, pick a format, download.

**[Open the web app](https://k-692.github.io/DAFY/)** (needs [DAFY running](#run-it) on your computer)

![DAFY with a video loaded, showing the preview and format choices](docs/video.png)

</div>

## Formats

| | Choices |
|---|---|
| **MP4** (video + audio) | 720p, 1080p, 2K, 4K, 8K |
| **MP3** | 128, 192, 320 kbps |
| **WAV** | 16-bit, 24-bit, 32-bit float |

- Resolutions the video doesn't have are greyed out. If it never reaches 720p, you get its best one instead.
- 720p and 1080p normally use H.264, which plays everywhere. YouTube only offers 2K and above as AV1 or VP9, so if your player won't open one, use [VLC](https://www.videolan.org/).
- Each resolution uses the highest frame rate YouTube has for it.
- YouTube's audio is already compressed. A higher bitrate or bit depth avoids further loss and suits editing, but can't add detail that isn't there.

## Screenshots

| Start | Downloading |
|---|---|
| ![Start screen with a single link field](docs/home.png) | ![Download button filling up as progress](docs/downloading.png) |

<div align="center">
<img src="docs/mobile.png" width="280" alt="DAFY in dark mode at phone size">
</div>

## Run it

You need [Python 3.10+](https://www.python.org/downloads/), [ffmpeg](https://ffmpeg.org/download.html), and either [Deno](https://deno.com/) or [Node.js 22+](https://nodejs.org/), which yt-dlp uses to read YouTube pages.

On macOS, Homebrew installs all three:

```bash
brew install python ffmpeg deno
```

Then:

```bash
git clone https://github.com/K-692/DAFY.git
cd DAFY
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

On Windows, use `python` instead of `python3`, and `.venv\Scripts\` instead of `.venv/bin/`.

Open **http://localhost:8692**.

### Using the GitHub Pages version

GitHub Pages can only serve static files, so it can't run yt-dlp or ffmpeg. [The hosted page](https://k-692.github.io/DAFY/) is the same UI, and it connects to the DAFY running on your computer. Start DAFY as above, open the page, and allow access to your local network or device if the browser asks. Safari blocks this kind of connection, so use `http://localhost:8692` there.

### Settings

Set these as environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8692` | Port to listen on. The GitHub Pages version needs the default. |
| `HOST` | `127.0.0.1` | Set to `0.0.0.0` to open DAFY from other devices on your network. There is no login, so don't expose it to the internet. |
| `PAGES_ORIGIN` | `https://k-692.github.io` | The one website allowed to connect. Change it if you publish your own fork. |

## If a download fails

YouTube changes often. Updating yt-dlp fixes most problems:

```bash
.venv/bin/pip install -U "yt-dlp[default]"
```

## How it works

- [`app.py`](app.py) is a small Flask server. yt-dlp finds and downloads the streams, and ffmpeg merges or converts them.
- [`static/`](static) is the UI in plain HTML, CSS and JavaScript, with no build step.
- Files are made in a temporary folder and deleted an hour later, or when DAFY stops.

Run the tests with:

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest
```

## Fair use

Only download videos you own or have permission to download, and follow YouTube's terms and your local copyright law. DAFY is not affiliated with YouTube.

The screenshots show [Big Buck Bunny](https://peach.blender.org/), © Blender Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).

## License

[Apache License 2.0](LICENSE)
