import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cuecut import cli, media
from cuecut.matches import Kill, Match
from cuecut.media import SECOND, Source
from cuecut.subtitles import SubtitleWriter, _format_srt


def segment(start, end, text):
    return SimpleNamespace(start=start, end=end, text=text)


def fake_audio(source, destination, start, end):
    with wave.open(str(destination), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x01\x00")


class SubtitleTests(unittest.TestCase):
    def test_srt_clamps_times_and_skips_empty_cues(self):
        cues = [
            segment(-0.25, 0.9, " 你好\n  队友 "),
            segment(1.0, 1.5, " \n"),
            segment(1.25, 3.5, "结束"),
            segment(2.0, 2.1, "超出片段"),
        ]
        self.assertEqual(
            _format_srt(iter(cues), 2 * SECOND),
            "1\n00:00:00,000 --> 00:00:00,900\n你好 队友\n\n2\n00:00:01,250 --> 00:00:02,000\n结束\n",
        )

    def test_writer_reuses_model_and_cleans_up_extracted_audio(self):
        model = Mock()
        model.transcribe.side_effect = lambda *_args, **_kwargs: (iter([segment(0.0, 1.0, "击杀")]), SimpleNamespace(language="zh"))
        factory = Mock(return_value=model)
        source = Source(Path("replay.mp4"), 10 * SECOND, 0, has_audio=True)
        with tempfile.TemporaryDirectory() as temporary, patch.dict(sys.modules, {
            "faster_whisper": SimpleNamespace(WhisperModel=factory),
        }), patch("cuecut.subtitles.extract_clip_audio", side_effect=fake_audio) as extract:
            output = Path(temporary)
            writer = SubtitleWriter("zh")
            for name in ("first.srt", "second.srt"):
                details = writer.write(source, output / name, 2 * SECOND, 4 * SECOND)
                self.assertEqual(details, {"status": "written", "file": name, "language": "zh"})
                self.assertIn("击杀", (output / name).read_text(encoding="utf-8"))
            self.assertEqual(sorted(item.name for item in output.iterdir()), ["first.srt", "second.srt"])
        factory.assert_called_once_with("small", device="cpu", compute_type="int8")
        self.assertEqual(extract.call_count, 2)
        self.assertEqual(model.transcribe.call_args.kwargs, {"language": "zh", "vad_filter": True})

    def test_no_audio_or_speech_leaves_no_sidecar(self):
        model = Mock()
        model.transcribe.return_value = iter([]), SimpleNamespace(language="en")
        writer = SubtitleWriter()
        writer.model = model
        with tempfile.TemporaryDirectory() as temporary, patch(
            "cuecut.subtitles.extract_clip_audio", side_effect=fake_audio,
        ) as extract:
            path = Path(temporary) / "clip.srt"
            source = Source(Path("silent.mp4"), 3 * SECOND, 0)
            self.assertEqual(writer.write(source, path, 0, 2 * SECOND), {"status": "no_audio", "file": None})
            extract.assert_not_called()
            model.transcribe.assert_not_called()

            source = Source(Path("ambient.mp4"), 3 * SECOND, 0, has_audio=True)
            self.assertEqual(writer.write(source, path, 0, 2 * SECOND), {"status": "no_speech", "file": None})
            self.assertFalse(path.exists())

    def test_media_filters_align_audio_and_subtitles_after_trim(self):
        source = Source(Path("replay.mp4"), 40 * SECOND, 2 * SECOND, has_audio=True)

        def create_output(command, **kwargs):
            Path(command[-1]).touch()

        with tempfile.TemporaryDirectory() as temporary, patch(
            "cuecut.media.get_ffmpeg_exe", return_value="ffmpeg",
        ), patch("cuecut.media.subprocess.run", side_effect=create_output) as ffmpeg:
            folder = Path(temporary) / "输出 [a], b"
            folder.mkdir()
            subtitle_file = folder / "match-01-kill-01.srt"
            media.extract_clip_audio(source, folder / "speech.wav", 3 * SECOND, 8 * SECOND)
            audio_command = ffmpeg.call_args.args[0]
            media.export_clip(source, subtitle_file.with_suffix(".mp4"), 3 * SECOND, 8 * SECOND, subtitles=subtitle_file)
            video_command = ffmpeg.call_args.args[0]
            self.assertEqual(ffmpeg.call_args.kwargs["cwd"], folder)
        self.assertEqual(
            audio_command[audio_command.index("-af") + 1],
            "atrim=start=5.000000:end=10.000000,asetpts=PTS-5.000000/TB,aresample=16000:async=1:first_pts=0",
        )
        self.assertEqual(
            video_command[video_command.index("-vf") + 1],
            "trim=start=5.000000:end=10.000000,setpts=PTS-5.000000/TB,subtitles=filename=match-01-kill-01.srt",
        )

    def test_cli_generates_subtitles_only_for_exported_clips(self):
        skip = Match(0, 40 * SECOND, "lobby", 11, "personal_settlement", "skip")
        keep = Match(45 * SECOND, 100 * SECOND, "lobby", 12, "personal_settlement", "keep")
        writer = Mock()

        def write_sidecar(source, destination, start, end):
            destination.write_text("subtitle", encoding="utf-8")
            return {"status": "written", "file": destination.name, "language": "zh"}

        writer.write.side_effect = write_sidecar
        with tempfile.TemporaryDirectory() as temporary:
            input_file = Path(temporary) / "replay.mp4"
            input_file.touch()
            output = Path(temporary) / "result"
            source = Source(input_file, 110 * SECOND, 0, has_audio=True)
            with patch("cuecut.cli.Source.open", return_value=source), patch("cuecut.cli.ApexVision"), \
                 patch("cuecut.cli.scan"), patch("cuecut.cli.find_matches", return_value=[skip, keep]), \
                 patch("cuecut.cli.refine", return_value=[Kill(1, 70 * SECOND)]) as refine, \
                 patch("cuecut.cli.SubtitleWriter", return_value=writer) as factory, patch("cuecut.cli.export_clip") as export:
                self.assertEqual(cli.main([str(input_file), "--output", str(output), "--subtitles", "--subtitle-language", "ZH"]), 0)

            factory.assert_called_once_with("zh")
            refine.assert_called_once()
            self.assertIs(refine.call_args.args[2], keep)
            writer.write.assert_called_once()
            self.assertEqual(writer.write.call_args.args[2:], (45 * SECOND, 75 * SECOND))
            self.assertEqual(export.call_args.kwargs["subtitles"].name, "match-02-kill-01.srt")
            report = json.loads((output / "analysis.json").read_text(encoding="utf-8"))
            self.assertEqual(report["matches"][0]["clips"], [])
            subtitle = report["matches"][1]["clips"][0]["subtitles"]
            self.assertEqual(subtitle["status"], "written")
            self.assertTrue((output / subtitle["file"]).is_file())
