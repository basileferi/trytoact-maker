import pytest

from trytoact_maker.youtube import canonical_url, parse_youtube_url

VALID = {
    "https://www.youtube.com/watch?v=jNQXAC9IVRw": "jNQXAC9IVRw",
    "https://youtube.com/watch?v=jNQXAC9IVRw&t=4s&list=PL0123": "jNQXAC9IVRw",
    "https://m.youtube.com/watch?v=jNQXAC9IVRw": "jNQXAC9IVRw",
    "https://youtu.be/jNQXAC9IVRw?si=abc": "jNQXAC9IVRw",
    "https://www.youtube.com/shorts/jNQXAC9IVRw": "jNQXAC9IVRw",
    "https://WWW.YOUTUBE.COM/watch?v=jNQXAC9IVRw": "jNQXAC9IVRw",
    "  https://youtu.be/jNQXAC9IVRw  ": "jNQXAC9IVRw",
}

INVALID = [
    "http://www.youtube.com/watch?v=jNQXAC9IVRw",  # pas de HTTPS
    "https://youtube.com.evil.example/watch?v=jNQXAC9IVRw",
    "https://evil.example/?u=https://youtu.be/jNQXAC9IVRw",
    "https://user:pass@youtube.com/watch?v=jNQXAC9IVRw",
    "https://youtube.com@evil.example/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com:8443/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/playlist?list=PL0123456789",
    "https://www.youtube.com/watch?v=short",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw&v=aaaaaaaaaaa",
    "https://www.youtube.com/watch?v=../../etc/pas",
    "https://youtu.be/jNQXAC9IVRw%0Aevil",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw\nX-Evil: 1",
    "https://www.youtube.com/watch?v=" + "a" * 400,
    "",
]


@pytest.mark.parametrize(("url", "video_id"), VALID.items())
def test_valid_urls(url, video_id):
    assert parse_youtube_url(url) == video_id


@pytest.mark.parametrize("url", INVALID)
def test_invalid_urls(url):
    with pytest.raises(ValueError):
        parse_youtube_url(url)


def test_canonical_url():
    assert canonical_url("jNQXAC9IVRw") == "https://www.youtube.com/watch?v=jNQXAC9IVRw"
    with pytest.raises(ValueError):
        canonical_url("x; rm -rf /")
