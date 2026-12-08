import math
import wave
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .media import Source, extract_clip_audio
from .translation import TRANSLATION_TARGET, load_translator


SUBTITLE_MODES = ("original", "translated", "bilingual")


@dataclass(frozen=True)
class _Cue:
    start_ms: int
    end_ms: int
    text: str


def _timestamp(milliseconds: int) -> str:
    total_seconds, milliseconds = divmod(milliseconds, 1000)
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def _collect_cues(segments, duration: int) -> list[_Cue]:
    end_of_clip = duration // 1000
    cues = []
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text or not math.isfinite(segment.start) or not math.isfinite(segment.end):
            continue
        start = max(0, round(segment.start * 1000))
        end = min(end_of_clip, round(segment.end * 1000))
        if start < end:
            cues.append(_Cue(start, end, text))
    return cues


def _format_srt(cues: list[_Cue]) -> str:
    return "\n".join(
        f"{number}\n{_timestamp(cue.start_ms)} --> {_timestamp(cue.end_ms)}\n{cue.text}\n"
        for number, cue in enumerate(cues, 1)
    )


class SubtitleWriter:
    def __init__(self, language: str | None = None, *, mode: str = "original"):
        if mode not in SUBTITLE_MODES:
            raise ValueError(f"无效字幕模式 {mode}")
        self.language = language
        self.mode = mode
        self.model = None
        self.translators: dict[tuple[str, str], Callable[[str], str]] = {}

    def _transcribe(self, audio: Path, duration: int) -> tuple[list[_Cue], str]:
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
            return _collect_cues(segments, duration), info.language
        except Exception as error:
            raise RuntimeError(f"字幕转写失败 {error}") from error

    def _translate(self, cues: list[_Cue], language: str, target: str) -> tuple[list[_Cue], str]:
        pair = language, target
        if pair not in self.translators:
            self.translators[pair] = load_translator(language, target)
        translate = self.translators[pair]

        result = []
        status = "translated"
        try:
            for cue in cues:
                text = " ".join(translate(cue.text).split())
                if not text:
                    result.append(cue)
                    status = "partial"
                    continue
                if self.mode == "bilingual":
                    text = f"{cue.text}\n{text}"
                result.append(replace(cue, text=text))
        except Exception as error:
            raise RuntimeError(f"{language} → {target} 字幕翻译失败 {error}") from error
        return result, status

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
            cues, language = self._transcribe(audio, end - start)

        if not cues:
            return {"status": "no_speech", "file": None}

        details = {"status": "written", "file": destination.name, "language": language}
        if self.mode != "original":
            target = TRANSLATION_TARGET.get(language)
            if target is None:
                details.update(mode="original", translation_status="unsupported_language")
            else:
                cues, status = self._translate(cues, language, target)
                details.update(mode=self.mode, target_language=target, translation_status=status)

        destination.write_text(_format_srt(cues), encoding="utf-8", newline="\n")
        return details
