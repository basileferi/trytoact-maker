import itertools
import json
import shutil
import subprocess
import zipfile

import pytest

from trytoact_maker.pipeline import (
    PipelineError,
    clean_title,
    finalize_clips,
    prepare_video,
    safe_name,
    words_to_lines,
    write_pack,
)


def w(start, end, text, p=0.9):
    return {"start": start, "end": end, "text": text, "p": p}


def test_lines_split_on_sentences_and_silences():
    words = [
        w(0.0, 0.3, " Partez."),
        w(0.35, 0.6, " Non,"),
        w(0.6, 0.9, " jamais."),
        w(2.0, 2.4, " Tirez"),
        w(2.4, 2.6, " !"),
    ]
    lines = words_to_lines(words)
    assert [ln["caption"] for ln in lines] == ["Partez.", "Non, jamais.", "Tirez !"]


def test_lines_drop_low_confidence_noise():
    lines = words_to_lines([w(0, 0.2, " Qu", p=0.1), w(5, 6, " Bonjour à tous.")])
    assert [ln["caption"] for ln in lines] == ["Bonjour à tous."]


def test_clips_never_overlap_and_stay_in_bounds():
    lines = [
        {"start": 0.05, "end": 1.0, "caption": "a", "speaker": 0},
        {"start": 1.02, "end": 2.0, "caption": "b", "speaker": 1},
        {"start": 2.01, "end": 3.0, "caption": "c", "speaker": 0},
    ]
    clips = finalize_clips(lines, duration=3.05)
    assert clips[0]["start"] == 0.0
    assert clips[-1]["end"] <= 3.05
    for a, b in itertools.pairwise(clips):
        assert a["end"] <= b["start"]
    assert [c["character"] for c in clips] == ["Personnage A", "Personnage B", "Personnage A"]


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("../../etc/passwd", "etcpasswd"),
        ("Les Samouraïs : épisode 1/2", "Les Samouraïs épisode 12"),
        ("....", "pack"),
        ("a" * 200, "a" * 60),
        ("nul\x00byte\nline", "nulbyteline"),
    ],
)
def test_safe_name(title, expected):
    assert safe_name(title) == expected


def test_clean_title_removes_control_characters():
    assert clean_title("Titre\x1b[31m‮ rouge\n") == "Titre[31m rouge"


def test_write_pack_structure(tmp_path):
    video, karaoke = tmp_path / "v.mp4", tmp_path / "k.mp3"
    video.write_bytes(b"video")
    karaoke.write_bytes(b"audio")
    out = tmp_path / "x.trytoact"
    write_pack(out, video, karaoke, {"title": "T", "clips": []})
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["karaoke.mp3", "pack.json", "video.mp4"]
        assert json.loads(z.read("pack.json"))["title"] == "T"


ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


@ffmpeg
def test_rejects_disguised_playlist(tmp_path):
    evil = tmp_path / "evil.mp4"
    evil.write_text(
        "#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:10.0,\nfile:///etc/passwd\n"
        "#EXTINF:10.0,\nhttp://169.254.169.254/latest/meta-data\n#EXT-X-ENDLIST\n"
    )
    with pytest.raises(PipelineError):
        prepare_video(evil, tmp_path / "out.mp4")


@ffmpeg
def test_rejects_text_file(tmp_path):
    f = tmp_path / "x.mp4"
    f.write_text("pas une vidéo")
    with pytest.raises(PipelineError):
        prepare_video(f, tmp_path / "out.mp4")


@ffmpeg
def test_accepts_small_video_and_enforces_duration(tmp_path):
    src = tmp_path / "in.mov"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
         "-f", "lavfi", "-i", "sine=duration=2", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)],
        check=True,
    )  # fmt: skip
    duration = prepare_video(src, tmp_path / "ok.mp4")
    assert 1.5 < duration < 2.5
    with pytest.raises(PipelineError, match="trop longue"):
        prepare_video(src, tmp_path / "ko.mp4", max_duration=1)


@ffmpeg
def test_rejects_video_without_audio(tmp_path):
    src = tmp_path / "mute.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
         "-c:v", "libx264", str(src)],
        check=True,
    )  # fmt: skip
    with pytest.raises(PipelineError, match="pas de son"):
        prepare_video(src, tmp_path / "out.mp4")
