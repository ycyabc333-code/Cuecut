import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe

from cuecut.media import Source, export_clip


class MediaTests(unittest.TestCase):
    def test_cut_keeps_last_source_frame_before_end(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_path = root / "source.mp4"
            subprocess.run([
                get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-f", "lavfi",
                "-i", "nullsrc=s=96x54:r=30000/1001,geq=lum='mod(X+Y+7*N,256)':cb=128:cr=128",
                "-t", "41", "-c:v", "libx264", "-crf", "0", str(source_path),
            ], check=True)
            source = Source.open(source_path)
            clip_path = root / "clip.mp4"
            start, end = 5_012_000, 40_012_000
            export_clip(source, clip_path, start, end)
            clip = Source.open(clip_path)
            expected = [frame for _, frame in source.frames(start, end)]
            actual = [frame for _, frame in clip.frames(0, clip.duration)]
            self.assertEqual(len(actual), len(expected))
            for original, rendered in ((expected[0], actual[0]), (expected[-1], actual[-1])):
                pixels = original.to_ndarray(format="gray").astype(int)
                encoded = rendered.to_ndarray(format="gray").astype(int)
                self.assertLess(float(np.mean(np.abs(pixels - encoded))), 2)
