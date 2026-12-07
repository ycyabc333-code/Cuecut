import os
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

    @classmethod
    def open(cls, path: Path) -> "Source":
        with av.open(str(path)) as container:
            if not container.streams.video or not container.duration:
                raise ValueError("录像必须包含可读取的视频轨和时长")
            return cls(path, container.duration, container.start_time or 0)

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


def export_clip(source: Source, destination: Path, start: int, end: int) -> None:
    if not 0 <= start < end <= source.duration:
        raise ValueError("剪辑区间超出录像范围")
    if destination.exists():
        raise FileExistsError(destination)

    partial = destination.with_name(f".{destination.stem}.{uuid4().hex}.mp4")
    seek = max(0, start - SECOND)
    absolute_start = (start + source.origin) / SECOND
    absolute_end = (end + source.origin) / SECOND
    video_filter = (
        f"trim=start={absolute_start:.6f}:end={absolute_end:.6f},"
        f"setpts=PTS-{absolute_start:.6f}/TB"
    )
    audio_filter = (
        f"atrim=start={absolute_start:.6f}:end={absolute_end:.6f},"
        f"asetpts=PTS-{absolute_start:.6f}/TB"
    )
    try:
        subprocess.run(
            [
                get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
                "-copyts", "-ss", f"{seek / SECOND:.6f}", "-i", str(source.path),
                "-map", "0:v:0", "-map", "0:a?",
                "-vf", video_filter, "-af", audio_filter,
                "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                "-fps_mode", "passthrough", "-c:a", "aac", "-movflags", "+faststart",
                "-n", str(partial),
            ],
            check=True,
        )
        os.rename(partial, destination)
    finally:
        partial.unlink(missing_ok=True)
