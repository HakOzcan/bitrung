"""
@file settings.py
@brief What the user wants made, read from a TOML file.
@details Every key is optional: missing keys keep the default.
         Unknown keys and bad values are errors, so a typo
         stops the app before hours of encoding.
"""

import tomllib
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class Rendition(StrEnum):
    """@brief One rung of the ladder: a size and a codec."""

    HEVC_2160 = "2160p-hevc"
    HEVC_1080 = "1080p-hevc"
    HEVC_720 = "720p-hevc"
    H264_1080 = "1080p-h264"
    H264_720 = "720p-h264"


## @brief The renditions to make when the settings don't say.
DEFAULT_RENDITIONS = frozenset(
    {
        Rendition.HEVC_2160,
        Rendition.HEVC_1080,
        Rendition.HEVC_720,
        Rendition.H264_1080,
    }
)

## @brief The x264/x265 presets: slower makes smaller files.
type Speed = Literal[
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

## @brief A CRF: lower means better quality and bigger files.
type Crf = Annotated[int, Field(ge=0, le=51)]

## @brief A language code, like "en" or "eng".
type Language = Annotated[str, Field(pattern="^[a-z]{2,3}$")]


class Section(BaseModel):
    """
    @brief The base of every settings section.
    @details Unknown keys are errors, and no value can change
             after loading.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class VideoSettings(Section):
    """@brief Which renditions to make, and how."""

    renditions: frozenset[Rendition] = Field(
        default=DEFAULT_RENDITIONS,
        min_length=1,
    )
    hevc_crf: Crf = 25
    h264_crf: Crf = 25
    speed: Speed = "medium"
    segment_seconds: int = Field(default=10, ge=1, le=20)


class AudioSettings(Section):
    """@brief Which audio tracks to keep, in which forms."""

    languages: tuple[Language, ...] = ()  # empty: all of them
    dolby: bool = True  # keep or make a Dolby Digital Plus
    surround: bool = True  # AAC 5.1; AAC stereo is always made


class SubtitleSettings(Section):
    """@brief Which subtitle tracks to keep."""

    languages: tuple[Language, ...] = ()  # empty: all of them


class ArchiveSettings(Section):
    """@brief A full-size HEVC copy to re-encode later."""

    enabled: bool = False
    crf: Crf = 23


class Settings(Section):
    """@brief Everything the encode plan needs to know."""

    video: VideoSettings = VideoSettings()
    audio: AudioSettings = AudioSettings()
    subtitles: SubtitleSettings = SubtitleSettings()
    archive: ArchiveSettings = ArchiveSettings()


def load_settings(path: Path) -> Settings:
    """
    @brief Read the settings file.
    @param path Where the file is. It may not exist yet.
    @return The settings, or the defaults if there is no file.
    @throws tomllib.TOMLDecodeError If it isn't valid TOML.
    @throws pydantic.ValidationError If a key or value is bad.
    """
    if not path.exists():
        return Settings()
    with path.open("rb") as file:
        return Settings.model_validate(tomllib.load(file))
