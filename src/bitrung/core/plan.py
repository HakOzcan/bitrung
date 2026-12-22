"""
@file plan.py
@brief What to make from one source file.
@details Only decisions: nothing runs ffmpeg here. The runner
         turns the plan into ffmpeg commands later.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from langcodes import Language

from bitrung.core.media import (
    AudioStream,
    MediaInfo,
    SubtitleStream,
    Transfer,
    VideoStream,
)
from bitrung.core.settings import (
    ArchiveSettings,
    AudioSettings,
    Rendition,
    Settings,
    SubtitleSettings,
    VideoSettings,
)

## @brief The video codecs we make.
type VideoCodec = Literal["hevc", "h264"]


class PlanError(ValueError):
    """@brief A source file we can't make streams from."""


@dataclass(frozen=True, slots=True)
class VideoOutput:
    """
    @brief One video stream to make.
    @details rendition is None for the archive copy: it keeps
             the source's size and pixel shape, with no caps.
    """

    rendition: Rendition | None
    codec: VideoCodec
    width: int
    height: int
    crf: int
    maxrate: int | None  # kbit/s
    bufsize: int | None  # kbit/s
    transfer: Transfer  # differs from the source's: tone-map


@dataclass(frozen=True, slots=True)
class AudioOutput:
    """@brief One audio stream to make from a source track."""

    source: int  # the stream index in the source file
    language: str
    codec: str  # "aac", "ac3" or "eac3"
    channels: int
    bitrate: int | None  # kbit/s; None: copy it as it is
    commentary: bool = False


@dataclass(frozen=True, slots=True)
class SubtitleOutput:
    """@brief One WebVTT track to make from a text subtitle."""

    source: int  # the stream index in the source file
    language: str
    forced: bool
    hearing_impaired: bool


@dataclass(frozen=True, slots=True)
class EncodePlan:
    """
    @brief Everything to make from one source file.
    @details The archive, if any, also copies every audio and
             subtitle track as it is.
    """

    video: tuple[VideoOutput, ...]
    archive: VideoOutput | None
    audio: tuple[AudioOutput, ...]
    subtitles: tuple[SubtitleOutput, ...]


def short_language(code: str) -> str:
    """
    @brief The short form of a language code.
    @details "en", "eng" and "en-US" all become "en"; "fre" and
             "fra" both become "fr". A code that isn't one,
             like "English", becomes "und" (undetermined).
    @param code A code from a file or from the settings.
    @return The code to compare and to put in the playlist.
    """
    try:
        return Language.get(code).language or "und"
    except ValueError:
        return "und"


@dataclass(frozen=True, slots=True)
class Rung:
    """@brief The box and the bitrate caps of one rendition."""

    codec: VideoCodec
    width: int
    height: int
    maxrate: int  # kbit/s
    bufsize: int  # kbit/s


## @brief Every rendition, from the biggest to the smallest.
RUNGS = {
    Rendition.HEVC_2160: Rung("hevc", 3840, 2160, 12000, 20000),
    Rendition.HEVC_1080: Rung("hevc", 1920, 1080, 5000, 8000),
    Rendition.HEVC_720: Rung("hevc", 1280, 720, 2500, 4000),
    Rendition.H264_1080: Rung("h264", 1920, 1080, 5000, 8000),
    Rendition.H264_720: Rung("h264", 1280, 720, 2500, 4000),
}

## @brief A rung needs this many times the pixels of the one
##        below it, or the two would look almost the same.
MIN_STEP = 1.5


def _even(size: Fraction | int) -> int:
    """
    @brief The even number of pixels nearest to a size.
    @details On a tie it goes down: an odd source side loses
             one pixel instead of gaining one.
    """
    down = int(size) // 2 * 2
    return down + 2 if size - down > 1 else down


def _fit(
    width: Fraction,
    height: int,
    rung: Rung,
) -> tuple[int, int]:
    """
    @brief The size of a picture shrunk to fit in a rung's box.
    @details It keeps its shape and never grows. Sizes are even,
             because the codecs store colour at half size.
    @param width The width, in square pixels.
    @param height The height.
    @param rung The rung with the box.
    """
    scale = min(
        rung.width / width,
        Fraction(rung.height, height),
        Fraction(1),
    )
    return _even(width * scale), _even(height * scale)


def _ladder(
    video: VideoStream,
    settings: VideoSettings,
) -> tuple[VideoOutput, ...]:
    """
    @brief The renditions to make, biggest first, HEVC first.
    @details A rung is left out when the source is too small to
             make it much bigger than the rung below it.
    """
    shown = video.width * video.sar  # in square pixels
    # pixels of the last rung kept, for each codec
    below: dict[VideoCodec, int] = {}
    outputs: list[VideoOutput] = []
    # RUNGS goes from big to small, so this goes small to big.
    for rendition, rung in reversed(RUNGS.items()):
        if rendition not in settings.renditions:
            continue
        width, height = _fit(shown, video.height, rung)
        pixels = width * height
        if pixels < MIN_STEP * below.get(rung.codec, 0):
            continue
        below[rung.codec] = pixels
        hevc = rung.codec == "hevc"
        output = VideoOutput(
            rendition=rendition,
            codec=rung.codec,
            width=width,
            height=height,
            crf=settings.hevc_crf if hevc else settings.h264_crf,
            maxrate=rung.maxrate,
            bufsize=rung.bufsize,
            transfer=video.transfer if hevc else Transfer.SDR,
        )
        outputs.append(output)
    return tuple(reversed(outputs))


def _archive(
    video: VideoStream,
    settings: ArchiveSettings,
) -> VideoOutput | None:
    """@brief The archive copy, if the settings ask for one."""
    if not settings.enabled:
        return None
    return VideoOutput(
        rendition=None,
        codec="hevc",
        width=_even(video.width),
        height=_even(video.height),
        crf=settings.crf,
        maxrate=None,
        bufsize=None,
        transfer=video.transfer,
    )


## @brief Audio codecs the Dolby stream copies as they are.
DOLBY = frozenset({"ac3", "eac3"})


def _is_commentary(track: AudioStream) -> bool:
    """@brief True if the title says it's a commentary."""
    return "comment" in (track.title or "").lower()


def _by_language[T: (AudioStream, SubtitleStream)](
    tracks: Iterable[T],
    wanted: tuple[str, ...],
) -> dict[str, list[T]]:
    """
    @brief Sort tracks by language, keeping the wanted ones.
    @param tracks The tracks, in file order.
    @param wanted The languages to keep; empty keeps them all.
    @return Each kept language's tracks: in the order of wanted,
            or in file order when wanted is empty.
    """
    groups: dict[str, list[T]] = {}
    for track in tracks:
        code = short_language(track.language)
        groups.setdefault(code, []).append(track)
    if not wanted:
        return groups
    order = dict.fromkeys(short_language(c) for c in wanted)
    return {c: groups[c] for c in order if c in groups}


def _dolby(track: AudioStream, language: str) -> AudioOutput:
    """
    @brief A Dolby Digital (Plus) stream from a surround track.
    @details AC-3 and E-AC-3 are copied as they are; the rest
             becomes E-AC-3 with at most 6 channels (5.1).
    """
    copy = track.codec in DOLBY
    channels = min(track.channels, 6)
    return AudioOutput(
        source=track.index,
        language=language,
        codec=track.codec if copy else "eac3",
        channels=track.channels if copy else channels,
        bitrate=None if copy else 640,
    )


def _aac(
    track: AudioStream,
    language: str,
    channels: int,
    bitrate: int,
) -> AudioOutput:
    """
    @brief An AAC stream with at most this many channels.
    @details An AAC track that fits already is copied as it is.
    """
    copy = track.codec == "aac" and track.channels <= channels
    return AudioOutput(
        source=track.index,
        language=language,
        codec="aac",
        channels=track.channels if copy else channels,
        bitrate=None if copy else bitrate,
        commentary=_is_commentary(track),
    )


def _from_main(
    track: AudioStream,
    language: str,
    settings: AudioSettings,
) -> list[AudioOutput]:
    """@brief What to make from a language's main track."""
    outputs: list[AudioOutput] = []
    if track.channels > 2:  # surround
        if settings.dolby:
            outputs.append(_dolby(track, language))
        if settings.surround:
            channels = min(track.channels, 6)
            outputs.append(_aac(track, language, channels, 384))
    outputs.append(_aac(track, language, 2, 192))
    return outputs


def _audio(
    tracks: tuple[AudioStream, ...],
    settings: AudioSettings,
) -> tuple[AudioOutput, ...]:
    """
    @brief The audio streams to make, language by language.
    @details A language's main track is the one with the most
             channels; each commentary becomes stereo. If no
             track is in a wanted language, the default track's
             language is kept, so the film is never silent.
    """
    groups = _by_language(tracks, settings.languages)
    if tracks and not groups:
        main = next((t for t in tracks if t.default), tracks[0])
        groups = _by_language(tracks, (main.language,))
    outputs: list[AudioOutput] = []
    for language, group in groups.items():
        mains = [t for t in group if not _is_commentary(t)]
        if mains:
            best = max(mains, key=lambda t: t.channels)
            outputs += _from_main(best, language, settings)
        for track in group:
            if _is_commentary(track):
                outputs.append(_aac(track, language, 2, 192))
    return tuple(outputs)


def _subtitles(
    tracks: tuple[SubtitleStream, ...],
    settings: SubtitleSettings,
) -> tuple[SubtitleOutput, ...]:
    """
    @brief The WebVTT tracks to make, language by language.
    @details Picture subtitles, like PGS, are left out for now.
    """
    text = [track for track in tracks if track.is_text]
    groups = _by_language(text, settings.languages)
    outputs: list[SubtitleOutput] = []
    for language, group in groups.items():
        for track in group:
            output = SubtitleOutput(
                source=track.index,
                language=language,
                forced=track.forced,
                hearing_impaired=track.hearing_impaired,
            )
            outputs.append(output)
    return tuple(outputs)


def make_plan(
    media: MediaInfo,
    settings: Settings,
) -> EncodePlan:
    """
    @brief Decide what to make from one source file.
    @param media What the file holds, from parse_probe().
    @param settings What the user wants made.
    @return The streams to make.
    @throws PlanError If there's no picture we can use.
    """
    video = media.video
    if video is None or video.width < 2 or video.height < 2:
        raise PlanError("This file has no video we can use.")
    vision = video.dolby_vision
    if vision is not None and vision.compatibility == 0:
        # Profile 5: no HDR10 or SDR picture to start from
        name = f"Dolby Vision profile {vision.profile}"
        raise PlanError(f"{name} isn't supported yet.")
    return EncodePlan(
        _ladder(video, settings.video),
        _archive(video, settings.archive),
        _audio(media.audio, settings.audio),
        _subtitles(media.subtitles, settings.subtitles),
    )
