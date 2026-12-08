import math
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from .media import Source, extract_clip_audio


def _timestamp(milliseconds: int) -> str:
    total_seconds, milliseconds = divmod(milliseconds, 1000)
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def _format_srt(segments, duration: int) -> str:
    end_of_clip = duration // 1000
    cues = []
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text or not math.isfinite(segment.start) or not math.isfinite(segment.end):
            continue
        start = max(0, round(segment.start * 1000))
        end = min(end_of_clip, round(segment.end * 1000))
        if start < end:
            cues.append(f"{len(cues) + 1}\n{_timestamp(start)} --> {_timestamp(end)}\n{text}\n")
    return "\n".join(cues)


class SubtitleWriter:
    def __init__(self, language: str | None = None):
        self.language = language
        self.model = None

    def _transcribe(self, audio: Path, duration: int) -> tuple[str, str]:
        if self.model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as error:
                raise RuntimeError('字幕依赖不可用，请安装 Cuecut 的字幕依赖 pip install -e ".[subtitles]"') from error
            try:
                self.model = WhisperModel("small", device="cpu", compute_type="int8")
            except Exception as error:
                raise RuntimeError(f"无法加载字幕模型 {error}") from error

        try:
            segments, info = self.model.transcribe(str(audio), language=self.language, vad_filter=True)
            return _format_srt(segments, duration), info.language
        except Exception as error:
            raise RuntimeError(f"字幕转写失败 {error}") from error

    def write(self, source: Source, destination: Path, start: int, end: int) -> dict:
        if not source.has_audio:
            return {"status": "no_audio", "file": None}

        with TemporaryDirectory(prefix=".cuecut-audio-", dir=destination.parent) as temporary:
            audio = Path(temporary) / "speech.wav"
            extract_clip_audio(source, audio, start, end)
            with wave.open(str(audio), "rb") as samples:
                has_samples = samples.getnframes() > 0
            if not has_samples:
                return {"status": "no_audio", "file": None}
            text, language = self._transcribe(audio, end - start)

        if not text:
            return {"status": "no_speech", "file": None}

        destination.write_text(text, encoding="utf-8", newline="\n")
        return {"status": "written", "file": destination.name, "language": language}
