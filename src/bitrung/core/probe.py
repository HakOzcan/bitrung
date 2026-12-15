"""
@file probe.py
@brief Read ffprobe's JSON output into MediaInfo.
"""

from fractions import Fraction
from typing import Any

from bitrung.core.media import (
    AudioStream,
    ContentLight,
    DolbyVision,
    MasteringDisplay,
    MediaInfo,
    SubtitleStream,
    Transfer,
    VideoStream,
)

## @brief One JSON object, as json.loads gives it.
type JSON = dict[str, Any]

## @brief The side data type that marks HDR10+ video.
HDR10_PLUS = "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"


def _flag(stream: JSON, name: str) -> bool:
    """@brief Read a disposition flag, like "forced"."""
    return bool(stream.get("disposition", {}).get(name))


def _audio(stream: JSON) -> AudioStream:
    """@brief Read one audio stream."""
    tags = stream.get("tags", {})
    return AudioStream(
        index=stream["index"],
        codec=stream.get("codec_name", "unknown"),
        profile=stream.get("profile"),
        channels=stream["channels"],
        layout=stream.get("channel_layout"),
        language=tags.get("language", "und"),
        title=tags.get("title"),
        default=_flag(stream, "default"),
    )


def _subtitle(stream: JSON) -> SubtitleStream:
    """@brief Read one subtitle stream."""
    tags = stream.get("tags", {})
    return SubtitleStream(
        index=stream["index"],
        codec=stream.get("codec_name", "unknown"),
        language=tags.get("language", "und"),
        title=tags.get("title"),
        default=_flag(stream, "default"),
        forced=_flag(stream, "forced"),
        hearing_impaired=_flag(stream, "hearing_impaired"),
    )


def _ratio(text: str | None) -> Fraction | None:
    """
    @brief Read a ratio like "24000/1001" or "157:144".
    @return None if it is missing, 0 or x/0.
    """
    if not text:
        return None
    try:
        value = Fraction(text.replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        return None
    return value or None


def _transfer(name: str | None) -> Transfer:
    """
    @brief Read ffprobe's color_transfer name.
    @return PQ or HLG for the two HDR curves, SDR for the rest.
    """
    match name:
        case "smpte2084":
            return Transfer.PQ
        case "arib-std-b67":
            return Transfer.HLG
        case _:
            return Transfer.SDR


def _point(item: JSON, name: str) -> tuple[Fraction, Fraction]:
    """@brief Read one (x, y) point, like red_x and red_y."""
    x = Fraction(item[f"{name}_x"])
    y = Fraction(item[f"{name}_y"])
    return x, y


def _mastering(item: JSON) -> MasteringDisplay | None:
    """
    @brief Read the mastering display side data.
    @details ffprobe leaves out what the file doesn't have.
    @return None if the colors or the luminance are missing.
    """
    if "red_x" not in item or "max_luminance" not in item:
        return None
    return MasteringDisplay(
        red=_point(item, "red"),
        green=_point(item, "green"),
        blue=_point(item, "blue"),
        white_point=_point(item, "white_point"),
        min_luminance=Fraction(item["min_luminance"]),
        max_luminance=Fraction(item["max_luminance"]),
    )


def _content_light(item: JSON) -> ContentLight:
    """@brief Read the content light level side data."""
    return ContentLight(
        max_cll=item["max_content"],
        max_fall=item["max_average"],
    )


def _dolby_vision(item: JSON) -> DolbyVision:
    """@brief Read the Dolby Vision configuration record."""
    return DolbyVision(
        profile=item["dv_profile"],
        level=item["dv_level"],
        compatibility=item["dv_bl_signal_compatibility_id"],
    )


def _video(stream: JSON, frame: JSON) -> VideoStream:
    """
    @brief Read the video stream.
    @details HDR metadata can be in the stream, in its first
             frame, or in both, so we merge their side data.
    @param stream The stream, from data["streams"].
    @param frame Its first frame, or {} when we have no frames.
    @return The stream, with its HDR metadata.
    """
    side_data = {
        item["side_data_type"]: item
        for source in (stream, frame)
        for item in source.get("side_data_list", [])
    }
    mastering = side_data.get("Mastering display metadata")
    light = side_data.get("Content light level metadata")
    dovi = side_data.get("DOVI configuration record")
    sar = _ratio(stream.get("sample_aspect_ratio"))
    frame_rate = _ratio(stream.get("r_frame_rate"))
    if frame_rate is None:
        frame_rate = _ratio(stream.get("avg_frame_rate"))
    return VideoStream(
        index=stream["index"],
        codec=stream.get("codec_name", "unknown"),
        width=stream["width"],
        height=stream["height"],
        sar=sar or Fraction(1),
        frame_rate=frame_rate,
        transfer=_transfer(stream.get("color_transfer")),
        mastering=_mastering(mastering) if mastering else None,
        content_light=_content_light(light) if light else None,
        dolby_vision=_dolby_vision(dovi) if dovi else None,
        hdr10plus=HDR10_PLUS in side_data,
    )


def parse_probe(data: JSON) -> MediaInfo:
    """
    @brief Build MediaInfo from ffprobe's JSON output.
    @details data comes from -show_format and -show_streams.
             Many files keep their HDR10 metadata only in the
             video frames, so data["frames"] may also hold the
             first video frame, from -show_frames.
    @param data The output of ffprobe, read with json.loads.
    @return What the file holds.
    """
    streams = data["streams"]
    videos = [
        stream
        for stream in streams
        if stream["codec_type"] == "video"
        and not _flag(stream, "attached_pic")  # cover art
    ]
    frames = data.get("frames") or [{}]
    return MediaInfo(
        duration=float(data["format"]["duration"]),
        video=_video(videos[0], frames[0]) if videos else None,
        audio=tuple(
            _audio(stream)
            for stream in streams
            if stream["codec_type"] == "audio"
        ),
        subtitles=tuple(
            _subtitle(stream)
            for stream in streams
            if stream["codec_type"] == "subtitle"
        ),
    )
