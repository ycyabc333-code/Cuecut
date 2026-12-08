import argparse
import json
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

import av

from .matches import MIN_KILLS, POST_ROLL, PRE_ROLL, Kill, Match, clip_window, find_matches
from .media import SECOND, Source, export_clip
from .subtitles import SUBTITLE_MODES, SubtitleWriter
from .vision import ApexVision, normalize


SAMPLE_STEP = SECOND


def parse_time(value: str) -> int:
    try:
        seconds = sum(Decimal(part) * 60 ** place
                      for place, part in enumerate(reversed(value.split(":"))))
        if seconds < 0 or not seconds.is_finite():
            raise ValueError
        return round(seconds * SECOND)
    except (InvalidOperation, ValueError, OverflowError) as error:
        raise argparse.ArgumentTypeError(f"无效时间 {value}") from error


def scan(source: Source, vision: ApexVision, start: int, end: int):
    observations = []
    next_message = start + 60 * SECOND
    for time, frame in source.frames(start, end, step=SAMPLE_STEP):
        observations.append(vision.observe(time, normalize(frame)))
        if time >= next_message:
            print(f"已分析至输入录像 {time / SECOND:.1f} 秒", file=sys.stderr, flush=True)
            next_message += 60 * SECOND
    return observations


def refine(source: Source, vision: ApexVision, match: Match) -> list[Kill]:
    found = {}
    for rise in match.rises:
        end = min(match.end, rise.first_after + SAMPLE_STEP)
        pending = None
        for time, frame in source.frames(rise.last_before, end):
            image = normalize(frame)
            number = vision.personal_kills(image, recover_flashing=True)
            if number is None or not rise.before < number <= rise.after:
                pending = None
                continue
            if pending is not None and pending[0] == number:
                if rise.unshown_zero and not pending[2] and not vision.has_elimination(image):
                    continue
                found.setdefault(number, Kill(number, pending[1]))
                if number == rise.after:
                    break
            else:
                pending = number, time, rise.unshown_zero and vision.has_elimination(image)
    return sorted(found.values(), key=lambda kill: kill.time)


def seconds(time: int) -> float:
    return time / SECOND


def run(
    source: Source, output: Path, start: int, end: int, render: bool,
    *, subtitle_writer: SubtitleWriter | None = None,
) -> dict:
    if not 0 <= start < end <= source.duration:
        raise ValueError("分析范围超出输入录像")
    if output.exists():
        raise FileExistsError(f"请选择新的输出目录，现有目录会保留：{output}")
    if not render and subtitle_writer is not None:
        raise ValueError("生成字幕需要开启成片导出")

    vision = ApexVision()
    matches = find_matches(scan(source, vision, start, end), end)
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "source": str(source.path),
        "duration": seconds(source.duration),
        "analyzed": [seconds(start), seconds(end)],
        "minimum_personal_kills": MIN_KILLS,
        "pre_roll": seconds(PRE_ROLL),
        "post_roll": seconds(POST_ROLL),
        "matches": [],
    }
    with TemporaryDirectory(prefix=".cuecut-", dir=output.parent) as temporary:
        staging = Path(temporary) / "result"
        staging.mkdir()
        for number, match in enumerate(matches, 1):
            kills = refine(source, vision, match) if match.status == "keep" else []
            clips = []
            for kill in kills:
                left, right = clip_window(match, kill)
                name = f"match-{number:02}-kill-{kill.number:02}.mp4"
                clip = {
                    "number": kill.number,
                    "kill_time": seconds(kill.time),
                    "start": seconds(left),
                    "end": seconds(right),
                    "duration": seconds(right - left),
                    "clipped_to_match": right - left < PRE_ROLL + POST_ROLL,
                    "file": name if render else None,
                }
                if render:
                    destination = staging / name
                    subtitles = None
                    if subtitle_writer is not None:
                        sidecar = destination.with_suffix(".srt")
                        subtitle = subtitle_writer.write(source, sidecar, left, right)
                        clip["subtitles"] = subtitle
                        if subtitle["file"] is not None:
                            subtitles = sidecar
                    export_clip(source, destination, left, right, subtitles=subtitles)
                clips.append(clip)
            localized = {kill.number for kill in kills}
            missing = (
                sorted(set(range(1, match.total_kills + 1)) - localized)
                if match.status == "keep" and match.total_kills is not None else None
            )
            report["matches"].append({
                "number": number,
                "start": seconds(match.start),
                "end": seconds(match.end),
                "end_cue": match.end_cue,
                "personal_kills": match.total_kills,
                "kills_evidence": match.kills_evidence,
                "status": match.status,
                "missing_kill_numbers": missing,
                "clips": clips,
            })
        (staging / "analysis.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staging.rename(output)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="从 Apex 本地回放导出达标局的个人击杀片段")
    parser.add_argument("source", type=Path, help="本地录像")
    parser.add_argument("--output", type=Path, required=True, help="新的输出目录")
    parser.add_argument("--start", type=parse_time, default=0, help="输入录像中的起始时间")
    parser.add_argument("--end", type=parse_time, help="输入录像中的结束时间")
    rendering = parser.add_mutually_exclusive_group()
    rendering.add_argument("--analyze-only", action="store_true", help="只导出分析清单")
    rendering.add_argument("--subtitles", action="store_true", help="转写音轨，生成 SRT 和带字幕的 MP4")
    parser.add_argument("--subtitle-language", type=str.lower, help="指定转写语言，如 zh 或 en，默认自动识别")
    parser.add_argument("--subtitle-mode", choices=SUBTITLE_MODES, help="原文、译文或中英双语字幕，默认为 original")
    args = parser.parse_args(argv)
    if not args.subtitles and (args.subtitle_language is not None or args.subtitle_mode is not None):
        parser.error("--subtitle-language 和 --subtitle-mode 需要与 --subtitles 一起使用")
    try:
        source = Source.open(args.source.resolve(strict=True))
        end = source.duration if args.end is None else args.end
        subtitle_writer = SubtitleWriter(args.subtitle_language, mode=args.subtitle_mode or "original") if args.subtitles else None
        report = run(source, args.output.resolve(), args.start, end, not args.analyze_only, subtitle_writer=subtitle_writer)
    except (av.FFmpegError, OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Cuecut: {error}", file=sys.stderr)
        return 1
    print(f"{len(report['matches'])} 局 · {args.output.resolve() / 'analysis.json'}")
    return 0
