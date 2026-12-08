import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import av
from imageio_ffmpeg import get_ffmpeg_exe


SECOND = 1_000_000


@dataclass(frozen=True)
class Source:
    path: Path
    duration: int
    origin: int
    has_audio: bool = False

    @classmethod
    def open(cls, path: Path) -> "Source":
        with av.open(str(path)) as container:
            if not container.streams.video or not container.duration:
                raise ValueError("录像必须包含可读取的视频轨和时长")
            return cls(path, container.duration, container.start_time or 0, bool(container.streams.audio))

    def frames(self, start: int, end: int, step: int = 0):
        """Yield display timestamps in microseconds on the original media timeline."""
        with av.open(str(self.path)) as container:
            stream = container.streams.video[0]
            stream.thread_type = "AUTO"
            if start:
                container.seek(start + self.origin, backward=True)
            next_sample = start
            for frame in container.decode(stream):
                if frame.pts is None:
                    continue
                timestamp = round(frame.pts * frame.time_base * SECOND) - self.origin
                if timestamp >= end:
                    break
                if timestamp < next_sample:
                    continue
                yield timestamp, frame
                if step:
                    next_sample += ((timestamp - next_sample) // step + 1) * step


def _clip_input(source: Source, start: int, end: int) -> list[str]:
    if not 0 <= start < end <= source.duration:
        raise ValueError("剪辑区间超出录像范围")
    seek = max(0, start - SECOND)
    return [
        get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
        "-copyts", "-ss", f"{seek / SECOND:.6f}", "-i", str(source.path.absolute()),
    ]


def _trim_filter(source: Source, start: int, end: int, *, audio: bool = False) -> str:
    absolute_start = (start + source.origin) / SECOND
    absolute_end = (end + source.origin) / SECOND
    trim, setpts = ("atrim", "asetpts") if audio else ("trim", "setpts")
    return f"{trim}=start={absolute_start:.6f}:end={absolute_end:.6f},{setpts}=PTS-{absolute_start:.6f}/TB"


def extract_clip_audio(source: Source, destination: Path, start: int, end: int) -> None:
    # Preserve the clip timeline by padding a late audio start with silence.
    audio_filter = _trim_filter(source, start, end, audio=True)
    subprocess.run(
        [
            *_clip_input(source, start, end), "-map", "0:a:0",
            "-af", f"{audio_filter},aresample=16000:async=1:first_pts=0",
            "-ac", "1", "-c:a", "pcm_s16le", "-n", str(destination),
        ],
        check=True,
    )


def export_clip(source: Source, destination: Path, start: int, end: int, *, subtitles: Path | None = None) -> None:
    command = _clip_input(source, start, end)
    if destination.exists():
        raise FileExistsError(destination)

    video_filter = _trim_filter(source, start, end)
    audio_filter = _trim_filter(source, start, end, audio=True)
    if subtitles is not None:
        if subtitles.parent != destination.parent or not re.fullmatch(r"[a-zA-Z0-9_.-]+\.srt", subtitles.name):
            raise ValueError("字幕文件须与成片位于同一目录并使用简单文件名")
        # Resolve the generated filename from inside the output directory so
        # drive letters and special characters stay out of the filter graph.
        video_filter += f",subtitles=filename={subtitles.name}"
    partial = destination.with_name(f".{destination.stem}.{uuid4().hex}.mp4")
    try:
        subprocess.run(
            [
                *command, "-map", "0:v:0", "-map", "0:a?",
                "-vf", video_filter, "-af", audio_filter,
                "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                "-fps_mode", "passthrough", "-c:a", "aac", "-movflags", "+faststart",
                "-n", str(partial.absolute()),
            ],
            check=True,
            cwd=destination.parent if subtitles is not None else None,
        )
        os.rename(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
