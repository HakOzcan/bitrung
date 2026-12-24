"""
@file test_plan.py
@brief The encode plan, on small hand-made sources.
@details Sizes are common film and DVD formats, not taken
         from any real file.
"""

from fractions import Fraction

import pytest

from bitrung.core.media import (
    AudioStream,
    DolbyVision,
    MediaInfo,
    SubtitleStream,
    Transfer,
    VideoStream,
)
from bitrung.core.plan import (
    AudioOutput,
    EncodePlan,
    PlanError,
    VideoOutput,
    make_plan,
    short_language,
)
from bitrung.core.settings import Settings

## @brief Every rendition, so a test sees the whole ladder.
EVERY = [
    "2160p-hevc",
    "1080p-hevc",
    "720p-hevc",
    "1080p-h264",
    "720p-h264",
]

## @brief The HEVC renditions only.
HEVC = ["2160p-hevc", "1080p-hevc", "720p-hevc"]


def video(
    width: int = 3840,
    height: int = 2160,
    sar: Fraction = Fraction(1),
    transfer: Transfer = Transfer.SDR,
    vision: DolbyVision | None = None,
) -> VideoStream:
    """@brief A video stream with only what a test needs."""
    return VideoStream(
        index=0,
        codec="hevc",
        width=width,
        height=height,
        sar=sar,
        frame_rate=Fraction(24000, 1001),
        transfer=transfer,
        dolby_vision=vision,
    )


def plan(
    source: VideoStream | None,
    tracks: tuple[AudioStream, ...] = (),
    subs: tuple[SubtitleStream, ...] = (),
    **sections: object,
) -> EncodePlan:
    """
    @brief The plan for a file with these streams.
    @param source The video, or None for a file without one.
    @param tracks The audio tracks.
    @param subs The subtitle tracks.
    @param sections Settings sections, like video={...}.
    """
    media = MediaInfo(60.0, source, tracks, subs)
    return make_plan(media, Settings.model_validate(sections))


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("en", "en"),
        ("eng", "en"),
        ("EN", "en"),
        ("fre", "fr"),  # MKV's older code for French
        ("fra", "fr"),  # MP4's
        ("ger", "de"),
        ("en-US", "en"),
        ("und", "und"),
        ("English", "und"),  # not a code
        ("", "und"),
    ],
)
def test_short_language(code: str, expected: str) -> None:
    assert short_language(code) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            video(4096, 1716),
            [(3840, 1608), (1920, 804), (1280, 536)],
            id="very wide 4K",
        ),
        pytest.param(
            video(3836, 2072),
            [(3836, 2072), (1920, 1038), (1280, 692)],
            id="nearest even size",
        ),
        pytest.param(
            video(1920, 817),
            [(1920, 816), (1280, 544)],
            id="odd height loses a line",
        ),
        pytest.param(
            video(1440, 1080),
            [(1440, 1080), (960, 720)],
            id="4:3",
        ),
        pytest.param(
            video(720, 576, Fraction(64, 45)),
            [(1024, 576)],
            id="PAL 16:9 DVD",
        ),
        pytest.param(
            video(720, 480, Fraction(32, 27)),
            [(854, 480)],
            id="NTSC 16:9 DVD",
        ),
        pytest.param(
            video(2048, 858),
            [(1920, 804), (1280, 536)],
            id="2K is too close to 1080p",
        ),
        pytest.param(
            video(2304, 1296),
            [(1920, 1080), (1280, 720)],
            id="1.44x the pixels is too close",
        ),
        pytest.param(
            video(1568, 720),
            [(1568, 720), (1280, 588)],
            id="exactly 1.5x the pixels is enough",
        ),
    ],
)
def test_sizes(
    source: VideoStream,
    expected: list[tuple[int, int]],
) -> None:
    """@brief The HEVC sizes, biggest first: never upscaled."""
    outputs = plan(source, video={"renditions": HEVC}).video
    assert [(o.width, o.height) for o in outputs] == expected


def test_every_rendition() -> None:
    """@brief The codec, CRF, size and caps of each rung."""
    settings = {
        "renditions": EVERY,
        "hevc_crf": 22,
        "h264_crf": 24,
    }
    outputs = plan(video(), video=settings).video
    assert [o.rendition for o in outputs] == EVERY
    codecs = [o.codec for o in outputs]
    assert codecs == ["hevc", "hevc", "hevc", "h264", "h264"]
    assert [o.crf for o in outputs] == [22, 22, 22, 24, 24]
    sizes = [(o.width, o.height) for o in outputs]
    assert sizes == [
        (3840, 2160),
        (1920, 1080),
        (1280, 720),
        (1920, 1080),
        (1280, 720),
    ]
    caps = [(o.maxrate, o.bufsize) for o in outputs]
    assert caps == [
        (12000, 20000),
        (5000, 8000),
        (2500, 4000),
        (5000, 8000),
        (2500, 4000),
    ]


@pytest.mark.parametrize(
    ("renditions", "source", "expected"),
    [
        pytest.param(
            None,
            video(),
            [
                "2160p-hevc",
                "1080p-hevc",
                "720p-hevc",
                "1080p-h264",
            ],
            id="the defaults",
        ),
        pytest.param(
            EVERY,
            video(1280, 720),
            ["720p-hevc", "720p-h264"],
            id="720p: one rung for each codec",
        ),
    ],
)
def test_renditions(
    renditions: list[str] | None,
    source: VideoStream,
    expected: list[str],
) -> None:
    settings = {"renditions": renditions} if renditions else {}
    outputs = plan(source, video=settings).video
    assert [o.rendition for o in outputs] == expected


@pytest.mark.parametrize("transfer", list(Transfer))
def test_hdr_stays_on_hevc_only(transfer: Transfer) -> None:
    source = video(transfer=transfer)
    outputs = plan(source, video={"renditions": EVERY}).video
    hevc = [o.transfer for o in outputs if o.codec == "hevc"]
    h264 = [o.transfer for o in outputs if o.codec == "h264"]
    assert hevc == [transfer] * 3
    assert h264 == [Transfer.SDR] * 2


def test_dolby_vision_with_an_hdr10_base() -> None:
    vision = DolbyVision(profile=8, level=6, compatibility=1)
    source = video(transfer=Transfer.PQ, vision=vision)
    assert plan(source).video[0].transfer is Transfer.PQ


def test_dolby_vision_profile_5_is_an_error() -> None:
    vision = DolbyVision(profile=5, level=6, compatibility=0)
    with pytest.raises(PlanError, match="profile 5"):
        plan(video(vision=vision))


@pytest.mark.parametrize(
    "source",
    [None, video(1, 1080), video(1920, 1)],
)
def test_no_usable_video(source: VideoStream | None) -> None:
    with pytest.raises(PlanError, match="no video"):
        plan(source)


def test_archive_keeps_the_source() -> None:
    """@brief Its size and pixel shape, its HDR, and no caps."""
    source = video(1917, 817, Fraction(4, 3), Transfer.PQ)
    archive = {"enabled": True, "crf": 20}
    assert plan(source, archive=archive).archive == VideoOutput(
        rendition=None,
        codec="hevc",
        width=1916,
        height=816,
        crf=20,
        maxrate=None,
        bufsize=None,
        transfer=Transfer.PQ,
    )


def test_no_archive_by_default() -> None:
    assert plan(video()).archive is None


def track(
    index: int,
    codec: str,
    channels: int,
    language: str = "eng",
    title: str | None = None,
    default: bool = False,
) -> AudioStream:
    """@brief An audio track with only what a test needs."""
    return AudioStream(
        index=index,
        codec=codec,
        profile=None,
        channels=channels,
        layout=None,
        language=language,
        title=title,
        default=default,
    )


def made(*tracks: AudioStream, **settings: object) -> str:
    """
    @brief The plan's audio, like "eac3 6 640, aac 2 copy".
    @details Each stream is its codec, its channels and its
             kbit/s, or "copy" when the track is copied.
    """
    streams: list[str] = []
    for o in plan(video(), tracks, audio=settings).audio:
        rate = o.bitrate or "copy"
        streams.append(f"{o.codec} {o.channels} {rate}")
    return ", ".join(streams)


@pytest.mark.parametrize(
    ("codec", "channels", "expected"),
    [
        ("truehd", 8, "eac3 6 640, aac 6 384, aac 2 192"),
        ("eac3", 8, "eac3 8 copy, aac 6 384, aac 2 192"),
        ("ac3", 6, "ac3 6 copy, aac 6 384, aac 2 192"),
        ("dts", 5, "eac3 5 640, aac 5 384, aac 2 192"),
        ("dts", 3, "eac3 3 640, aac 3 384, aac 2 192"),
        ("aac", 6, "eac3 6 640, aac 6 copy, aac 2 192"),
        ("aac", 8, "eac3 6 640, aac 6 384, aac 2 192"),
        ("ac3", 2, "aac 2 192"),
        ("aac", 2, "aac 2 copy"),
        ("flac", 1, "aac 2 192"),
        ("aac", 1, "aac 1 copy"),
    ],
)
def test_streams_from_a_main_track(
    codec: str,
    channels: int,
    expected: str,
) -> None:
    assert made(track(1, codec, channels)) == expected


@pytest.mark.parametrize(
    ("dolby", "surround", "expected"),
    [
        (True, True, "eac3 6 640, aac 6 384, aac 2 192"),
        (False, True, "aac 6 384, aac 2 192"),
        (True, False, "eac3 6 640, aac 2 192"),
        (False, False, "aac 2 192"),
    ],
)
def test_dolby_and_surround_settings(
    dolby: bool,
    surround: bool,
    expected: str,
) -> None:
    truehd = track(1, "truehd", 8)
    found = made(truehd, dolby=dolby, surround=surround)
    assert found == expected


def test_one_main_track_and_the_commentaries() -> None:
    """@brief The most channels wins; commentaries are stereo."""
    tracks = (
        track(1, "ac3", 6),
        track(2, "truehd", 8),
        track(3, "ac3", 2, title="Director's Commentary"),
        track(4, "ac3", 2, "ita", title="Commento"),
    )
    assert plan(video(), tracks).audio == (
        AudioOutput(2, "en", "eac3", 6, 640),
        AudioOutput(2, "en", "aac", 6, 384),
        AudioOutput(2, "en", "aac", 2, 192),
        AudioOutput(3, "en", "aac", 2, 192, commentary=True),
        AudioOutput(4, "it", "aac", 2, 192, commentary=True),
    )


def test_a_tie_goes_to_the_first_track() -> None:
    tracks = (track(1, "dts", 6), track(2, "ac3", 6))
    sources = {o.source for o in plan(video(), tracks).audio}
    assert sources == {1}


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        ([], ["it", "en", "fr"]),
        (["en"], ["en"]),
        (["fr", "eng"], ["fr", "en"]),
        (["en", "eng"], ["en"]),
        (["de"], ["en"]),  # none: the default track's language
    ],
)
def test_audio_languages(
    wanted: list[str],
    expected: list[str],
) -> None:
    tracks = (
        track(1, "aac", 2, "ita"),
        track(2, "aac", 2, "eng", default=True),
        track(3, "aac", 2, "fre"),
    )
    settings = {"languages": wanted}
    outputs = plan(video(), tracks, audio=settings).audio
    assert [o.language for o in outputs] == expected


def test_no_wanted_language_and_no_default() -> None:
    """@brief Then the first track's language is kept."""
    tracks = (track(1, "aac", 2, "ita"), track(2, "aac", 2))
    settings = {"languages": ["de"]}
    outputs = plan(video(), tracks, audio=settings).audio
    assert [o.language for o in outputs] == ["it"]


def test_no_audio() -> None:
    assert plan(video()).audio == ()


def subtitle(
    index: int,
    codec: str,
    language: str = "eng",
    forced: bool = False,
    sdh: bool = False,
) -> SubtitleStream:
    """@brief A subtitle track with only what a test needs."""
    return SubtitleStream(
        index=index,
        codec=codec,
        language=language,
        title=None,
        default=False,
        forced=forced,
        hearing_impaired=sdh,
    )


## @brief Text and picture subtitles in two languages.
SUBTITLES = (
    subtitle(2, "subrip"),
    subtitle(3, "hdmv_pgs_subtitle"),  # pictures: left out
    subtitle(4, "ass", "tur"),
    subtitle(5, "mov_text", forced=True),
    subtitle(6, "subrip", sdh=True),
)


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        ([], ["2 en", "5 en forced", "6 en sdh", "4 tr"]),
        (
            ["tr", "en"],
            ["4 tr", "2 en", "5 en forced", "6 en sdh"],
        ),
        (["es"], []),  # no fallback for subtitles
    ],
)
def test_subtitles(
    wanted: list[str],
    expected: list[str],
) -> None:
    """@brief Text tracks become WebVTT; pictures don't."""
    settings = {"languages": wanted}
    outputs = plan(video(), subs=SUBTITLES, subtitles=settings)
    found = [
        f"{o.source} {o.language}"
        + (" forced" if o.forced else "")
        + (" sdh" if o.hearing_impaired else "")
        for o in outputs.subtitles
    ]
    assert found == expected
