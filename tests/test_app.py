import pytest

import app as dafy

VID = "aqz-KE-bpKQ"


@pytest.mark.parametrize("link", [
    f"https://www.youtube.com/watch?v={VID}",
    f"https://www.youtube.com/watch?list=PL123&v={VID}&t=10s",
    f"https://youtu.be/{VID}?si=abc",
    f"youtube.com/shorts/{VID}",
    f"https://m.youtube.com/live/{VID}",
    f"  https://music.youtube.com/watch?v={VID} ",
])
def test_accepts_youtube_links(link):
    assert dafy.video_id(link) == VID


@pytest.mark.parametrize("link", [
    "", None, 5, "hello", "https://example.com/watch?v=" + VID, "https://youtube.com.evil.com/watch?v=" + VID,
    "https://www.youtube.com/@channel", "https://youtu.be/short", "file:///etc/passwd", "http://[bad",
])
def test_rejects_everything_else(link):
    with pytest.raises(dafy.UserError):
        dafy.video_id(link)


@pytest.mark.parametrize("width,height,tier", [
    (1280, 720, 720), (1920, 1080, 1080), (2560, 1440, 1440), (3840, 2160, 2160), (7680, 4320, 4320),
    (1080, 1920, 1080),  # vertical
    (3840, 1600, 2160),  # ultra-wide
    (1440, 1080, 1080),  # 4:3
])
def test_resolution_tiers(width, height, tier):
    fmt = {"width": width, "height": height}
    assert [t for t in dafy.TIERS if dafy.in_tier(fmt, t)] == [tier]


def fmt(id, width=None, height=None, vcodec="none", acodec="none", **extra):
    return {"format_id": id, "width": width, "height": height, "vcodec": vcodec, "acodec": acodec, **extra}


def test_prefers_h264_and_original_audio():
    info = {"duration": 10, "formats": [
        fmt("h264", 1920, 1080, "avc1.64", fps=30, filesize=100),
        fmt("vp9", 1920, 1080, "vp9", fps=30, filesize=80),
        fmt("dub", acodec="mp4a", ext="m4a", abr=130, language_preference=-1, filesize=10),
        fmt("orig-drc", acodec="mp4a", ext="m4a", abr=130, language_preference=10, filesize=10),
        fmt("orig", acodec="mp4a", ext="m4a", abr=129, language_preference=10, filesize=10),
    ]}
    assert [f["format_id"] for f in dafy.video_selection(info, 1080)] == ["h264", "orig"]
    options = {o["id"]: o for o in dafy.list_options(info)}
    assert options["mp4-1080"]["bytes"] == 110
    assert not options["mp4-2160"]["available"]
    assert options["mp3-320"]["bytes"] == 400_000


def test_low_resolution_video_still_has_an_option():
    info = {"formats": [fmt("sd", 640, 480, "avc1", "mp4a")]}
    assert [o["id"] for o in dafy.list_options(info) if o["group"] == "MP4"] == ["mp4-480"]


def test_only_the_pages_site_gets_cors_access():
    client = dafy.app.test_client()
    allowed = client.options("/api/info", headers={"Origin": "https://k-692.github.io"})
    assert allowed.headers["Access-Control-Allow-Origin"] == "https://k-692.github.io"
    other = client.options("/api/info", headers={"Origin": "https://example.com"})
    assert "Access-Control-Allow-Origin" not in other.headers


def test_api_rejects_bad_input():
    client = dafy.app.test_client()
    assert client.post("/api/info", json={"url": "nope"}).status_code == 400
    assert client.post("/api/info", data={"url": "nope"}).status_code == 415
    assert client.post("/api/jobs", json={"url": f"https://youtu.be/{VID}", "option": "exe"}).status_code == 400
    assert client.get("/api/jobs/missing/file").status_code == 400
