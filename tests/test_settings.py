"""
@file test_settings.py
@brief The settings: defaults, a full file, and the mistakes
       a user can make.
"""

import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from bitrung.core.settings import (
    ArchiveSettings,
    Settings,
    VideoSettings,
    load_settings,
)

## @brief The x264/x265 preset names, fastest first.
SPEEDS = [
    "ultrafast",
    "superfast",
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
]

## @brief A settings file that sets every key.
FULL = """
[video]
renditions = ["1080p-hevc", "720p-h264"]
hevc_crf = 22
h264_crf = 23
speed = "slow"
segment_seconds = 6

[audio]
languages = ["eng", "tur"]
dolby = false
surround = false

[subtitles]
languages = ["eng", "tur", "spa"]

[archive]
enabled = true
crf = 20
"""


def test_defaults() -> None:
    """@brief An empty file gives your old app's values."""
    settings = Settings.model_validate(tomllib.loads(""))
    video = settings.video
    assert video.renditions == {
        "2160p-hevc",
        "1080p-hevc",
        "720p-hevc",
        "1080p-h264",
    }
    assert (video.hevc_crf, video.h264_crf) == (25, 25)
    assert video.speed == "medium"
    assert video.segment_seconds == 10
    assert settings.audio.languages == ()
    assert settings.audio.dolby and settings.audio.surround
    assert settings.subtitles.languages == ()
    assert not settings.archive.enabled
    assert settings.archive.crf == 23


def test_a_partial_file_keeps_the_rest() -> None:
    data = tomllib.loads('audio.languages = ["eng"]')
    settings = Settings.model_validate(data)
    assert settings.audio.languages == ("eng",)
    assert settings.audio.dolby  # still the default
    assert settings.video == VideoSettings()
    assert settings.archive == ArchiveSettings()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("video.renditions", "[]"),
        ("video.renditions", '["1440p-hevc"]'),
        ("video.hevc_crf", "52"),
        ("video.h264_crf", "-1"),
        ("video.speed", '"fastest"'),
        ("video.segment_seconds", "0"),
        ("video.segment_seconds", "21"),
        ("audio.langauges", '["eng"]'),  # a typo
        ("audio.languages", '["EN"]'),
        ("subtitles.languages", '["english"]'),
        ("archive.crf", "52"),
        ("vidoe", "{}"),  # a typo
    ],
)
def test_mistakes(key: str, value: str) -> None:
    """@brief A bad key or value is an error, at that key."""
    data = tomllib.loads(f"{key} = {value}")
    with pytest.raises(ValidationError) as caught:
        Settings.model_validate(data)
    errors = caught.value.errors()
    where = ".".join(str(part) for part in errors[0]["loc"])
    assert len(errors) == 1
    assert where.startswith(key)


@pytest.mark.parametrize("speed", SPEEDS)
def test_speed_names(speed: str) -> None:
    video = VideoSettings.model_validate({"speed": speed})
    assert video.speed == speed


def test_settings_cannot_change() -> None:
    video = VideoSettings()
    with pytest.raises(ValidationError):
        video.speed = "slow"


def test_load_a_full_file(tmp_path: Path) -> None:
    """@brief tmp_path is a new, empty folder for each test."""
    path = tmp_path / "settings.toml"
    path.write_text(FULL, encoding="utf-8")
    settings = load_settings(path)
    video = settings.video
    assert video.renditions == {"1080p-hevc", "720p-h264"}
    assert (video.hevc_crf, video.h264_crf) == (22, 23)
    assert (video.speed, video.segment_seconds) == ("slow", 6)
    audio = settings.audio
    assert audio.languages == ("eng", "tur")
    assert not (audio.dolby or audio.surround)
    subtitles = settings.subtitles
    assert subtitles.languages == ("eng", "tur", "spa")
    archive = ArchiveSettings(enabled=True, crf=20)
    assert settings.archive == archive


def test_no_file_gives_the_defaults(tmp_path: Path) -> None:
    path = tmp_path / "missing.toml"
    assert load_settings(path) == Settings()


def test_broken_toml_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("[video\n", encoding="utf-8")
    with pytest.raises(tomllib.TOMLDecodeError):
        load_settings(path)
