"""
@file test_probe.py
@brief The parser, on small hand-written ffprobe outputs.
@details Each test is a case that real files have. The values
         are standard ones (like a common HDR10 mastering
         display), not taken from any film.
"""

from fractions import Fraction
from typing import Any

import pytest

from bitrung.core.media import (
    ContentLight,
    DolbyVision,
    MasteringDisplay,
    Transfer,
    VideoStream,
)
from bitrung.core.probe import JSON, parse_probe

## @brief The default fields for each kind of stream.
DEFAULTS: dict[str, JSON] = {
    "video": {
        "codec_name": "hevc",
        "width": 3840,
        "height": 2160,
    },
    "audio": {"codec_name": "eac3", "channels": 6},
    "subtitle": {"codec_name": "subrip"},
}

## @brief The disposition flags a subtitle track can have.
SUBTITLE_FLAGS = ("default", "forced", "hearing_impaired")

## @brief A mastering display, as ffprobe prints it.
## @details A common HDR10 one: P3 colors, 1000 cd/m2.
MASTERING: JSON = {
    "side_data_type": "Mastering display metadata",
    "red_x": "34000/50000",
    "red_y": "16000/50000",
    "green_x": "13250/50000",
    "green_y": "34500/50000",
    "blue_x": "7500/50000",
    "blue_y": "3000/50000",
    "white_point_x": "15635/50000",
    "white_point_y": "16450/50000",
    "min_luminance": "1/10000",
    "max_luminance": "10000000/10000",
}

## @brief The same display, as MediaInfo should hold it.
DISPLAY = MasteringDisplay(
    red=(Fraction("0.68"), Fraction("0.32")),
    green=(Fraction("0.265"), Fraction("0.69")),
    blue=(Fraction("0.15"), Fraction("0.06")),
    white_point=(Fraction("0.3127"), Fraction("0.329")),
    min_luminance=Fraction("0.0001"),
    max_luminance=Fraction(1000),
)

## @brief The brightest pixel and frame average, in cd/m2.
LIGHT: JSON = {
    "side_data_type": "Content light level metadata",
    "max_content": 1000,
    "max_average": 400,
}

## @brief Dolby Vision 8.1, whose base layer is HDR10.
DOVI: JSON = {
    "side_data_type": "DOVI configuration record",
    "dv_profile": 8,
    "dv_level": 6,
    "dv_bl_signal_compatibility_id": 1,
}

## @brief ffprobe's name for HDR10+ side data.
PLUS_TYPE = "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"

## @brief HDR10+ side data. We only check that it is there.
HDR10_PLUS: JSON = {"side_data_type": PLUS_TYPE}


def stream(
    kind: str,
    index: int = 0,
    *flags: str,
    language: str | None = None,
    title: str | None = None,
    **fields: Any,
) -> JSON:
    """
    @brief One ffprobe stream, with only what a test needs.
    @param kind "video", "audio" or "subtitle".
    @param index Its place among the streams of the file.
    @param flags Disposition flags, like "default" or "forced".
    @param language Its language tag, like "eng".
    @param title Its title tag, like "Commentary".
    @param fields More fields, or new values for the defaults.
    @return The stream as ffprobe prints it.
    """
    data: JSON = {
        "index": index,
        "codec_type": kind,
        "disposition": dict.fromkeys(flags, 1),
    }
    tags = {"language": language, "title": title}
    if language or title:
        data["tags"] = {k: v for k, v in tags.items() if v}
    return data | DEFAULTS[kind] | fields


def probe_of(
    *streams: JSON,
    frame: JSON | None = None,
) -> JSON:
    """
    @brief The smallest ffprobe output with these streams.
    @param frame The first video frame, if a test needs one.
    """
    data: JSON = {
        "format": {"duration": "60.0"},
        "streams": list(streams),
    }
    if frame is not None:
        data["frames"] = [frame]
    return data


def test_audio_tracks() -> None:
    atmos = "Dolby Digital Plus + Dolby Atmos"
    stereo: JSON = {"channels": 2, "channel_layout": "stereo"}
    ita = stream("audio", 1, "default", language="ita")
    eng = stream("audio", 2, profile=atmos, language="eng")
    talk = stream("audio", 3, title="Commentary", **stereo)
    audio = parse_probe(probe_of(ita, eng, talk)).audio
    assert [a.language for a in audio] == ["ita", "eng", "und"]
    assert [a.default for a in audio] == [True, False, False]
    assert [a.profile for a in audio] == [None, atmos, None]
    assert [a.channels for a in audio] == [6, 6, 2]
    assert [a.layout for a in audio] == [None, None, "stereo"]
    assert audio[2].title == "Commentary"


@pytest.mark.parametrize("flag", SUBTITLE_FLAGS)
def test_subtitle_flag(flag: str) -> None:
    """@brief Each flag sets its own field, and no other."""
    data = probe_of(stream("subtitle", 0, flag))
    track = parse_probe(data).subtitles[0]
    on = [f for f in SUBTITLE_FLAGS if getattr(track, f)]
    assert on == [flag]


def test_subtitle_tags() -> None:
    ita = stream("subtitle", 1, language="ita")
    sdh = stream("subtitle", 2, title="SDH")
    subtitles = parse_probe(probe_of(ita, sdh)).subtitles
    assert [s.language for s in subtitles] == ["ita", "und"]
    assert [s.title for s in subtitles] == [None, "SDH"]


@pytest.mark.parametrize(
    ("codec", "is_text"),
    [
        ("subrip", True),
        ("mov_text", True),  # MP4's text subtitles
        ("hdmv_pgs_subtitle", False),  # Blu-ray pictures
    ],
)
def test_text_or_picture(codec: str, is_text: bool) -> None:
    data = probe_of(stream("subtitle", codec_name=codec))
    assert parse_probe(data).subtitles[0].is_text is is_text


def parse_video(
    *streams: JSON,
    frame: JSON | None = None,
) -> VideoStream:
    """@brief Parse the streams and return the video."""
    video = parse_probe(probe_of(*streams, frame=frame)).video
    assert video is not None
    return video


def test_cover_art_is_not_the_video() -> None:
    art = stream("video", 0, "attached_pic", codec_name="png")
    film = stream("video", 1, codec_name="h264")
    video = parse_video(art, film)
    assert (video.index, video.codec) == (1, "h264")
    assert (video.width, video.height) == (3840, 2160)


def test_music_file_with_cover_art_has_no_video() -> None:
    song = stream("audio", 0, codec_name="mp3", channels=2)
    art = stream("video", 1, "attached_pic", codec_name="png")
    info = parse_probe(probe_of(song, art))
    assert info.video is None
    assert [a.codec for a in info.audio] == ["mp3"]
    assert info.duration == 60.0


@pytest.mark.parametrize(
    ("exact", "average", "expected"),
    [
        ("24000/1001", "2997/125", Fraction(24000, 1001)),
        ("0/0", "25/1", Fraction(25)),
        ("0/1", "25/1", Fraction(25)),  # 0 means unknown too
        ("0/0", "0/0", None),
    ],
)
def test_frame_rate(
    exact: str,
    average: str,
    expected: Fraction | None,
) -> None:
    rates = {"r_frame_rate": exact, "avg_frame_rate": average}
    video = parse_video(stream("video") | rates)
    assert video.frame_rate == expected


@pytest.mark.parametrize(
    ("sar", "expected"),
    [
        ("12:11", Fraction(12, 11)),  # PAL DVD, a bit wide
        ("0:1", Fraction(1)),  # ffprobe's "unknown"
        (None, Fraction(1)),  # no field at all
    ],
)
def test_pixel_shape(
    sar: str | None,
    expected: Fraction,
) -> None:
    fields = {"sample_aspect_ratio": sar} if sar else {}
    video = parse_video(stream("video") | fields)
    assert video.sar == expected


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("smpte2084", Transfer.PQ),
        ("arib-std-b67", Transfer.HLG),
        ("bt709", Transfer.SDR),
        (None, Transfer.SDR),  # no color tags at all
    ],
)
def test_transfer(tag: str | None, expected: Transfer) -> None:
    fields = {"color_transfer": tag} if tag else {}
    video = parse_video(stream("video") | fields)
    assert video.transfer is expected


@pytest.mark.parametrize("in_frame", [False, True])
def test_hdr10_metadata(in_frame: bool) -> None:
    """
    @brief HDR10 metadata is read from the stream or its frame.
    @details Many files keep it only in their first frame.
    """
    side_data = {"side_data_list": [MASTERING, LIGHT]}
    if in_frame:
        video = parse_video(stream("video"), frame=side_data)
    else:
        video = parse_video(stream("video") | side_data)
    levels = ContentLight(max_cll=1000, max_fall=400)
    assert video.mastering == DISPLAY
    assert video.content_light == levels
    assert not video.hdr10plus


@pytest.mark.parametrize("cut", [("_x", "_y"), ("luminance",)])
def test_partial_mastering_display_is_none(
    cut: tuple[str, ...],
) -> None:
    """
    @brief Colors without luminance, or the other way round.
    @details ffprobe prints only the parts the file has.
    """
    kept = [key for key in MASTERING if not key.endswith(cut)]
    partial = {key: MASTERING[key] for key in kept}
    side_data = {"side_data_list": [partial]}
    video = parse_video(stream("video") | side_data)
    assert video.mastering is None


def test_dolby_vision_and_hdr10_plus() -> None:
    video = parse_video(
        stream("video", side_data_list=[DOVI]),
        frame={"side_data_list": [HDR10_PLUS]},
    )
    record = DolbyVision(profile=8, level=6, compatibility=1)
    assert video.dolby_vision == record
    assert video.hdr10plus


def test_dolby_vision_record_on_an_sdr_picture() -> None:
    """@brief Some SDR files claim Dolby Vision."""
    sdr = stream("video", color_transfer="bt709")
    video = parse_video(sdr | {"side_data_list": [DOVI]})
    assert video.transfer is Transfer.SDR
    assert video.dolby_vision is not None
