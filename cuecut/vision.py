import re

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from .matches import Observation, Scene
from .media import SECOND


# The first supported layout is the English ranked BR HUD in 16:9 recordings
# from the test period. Coordinates are in a 1280x720 reference frame.
HUD_SIZE = (1280, 720)
KILL_DIGITS = (1014, 61, 1036, 81)
KILL_ROW = (978, 59, 1050, 84)
SQUAD_HEADER = (1038, 35, 1196, 56)
SPECTATE_TAB = (360, 7, 914, 40)
LOBBY_NAV = (555, 8, 1020, 52)
READY_FOOTER = (505, 646, 784, 704)
SELECT_FOOTER = (537, 677, 751, 712)
SELECT_LEFT = (150, 677, 332, 712)
START_LABEL = (549, 193, 735, 229)
START_VALUE = (595, 225, 684, 263)
SCORE_LABEL = (496, 172, 710, 205)
SCORE_LINE = (508, 244, 722, 270)
SCORE_DIGITS = (544, 250, 564, 269)
SQUAD_PLACED = (975, 1, 1155, 33)
RESULT_BANNER = (295, 284, 998, 388)
EXIT_DIALOG = (447, 275, 832, 313)
CHAMPION_FOOTER = (526, 626, 759, 680)
ELIMINATION_TOAST = (492, 499, 664, 539)


def normalize(frame):
    image = frame.to_ndarray(format="bgr24")
    if (frame.width, frame.height) != HUD_SIZE:
        image = cv2.resize(image, HUD_SIZE, interpolation=cv2.INTER_LINEAR)
    return image


def compact(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


class ApexVision:
    def __init__(self):
        cv2.setNumThreads(1)
        self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    def read(self, image, region, scale=2):
        x, y, right, bottom = region
        patch = image[y:bottom, x:right]
        if scale != 1:
            patch = cv2.resize(
                patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
            )
        lines, _ = self.ocr(patch, use_det=False, use_cls=False)
        return lines[0] if lines else ("", 0.0)

    def word(self, image, region, scale=2):
        text, confidence = self.read(image, region, scale)
        return compact(text) if confidence >= 0.58 else ""

    def personal_kills(self, image, min_confidence=0.68, *, recover_flashing=False):
        # The row is right-aligned, so changes in the damage/assist text
        # move the skull and its number. Find the larger icon before the digits.
        left, top, right, bottom = KILL_ROW
        gray = cv2.cvtColor(image[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        anchors = set()
        for threshold in (155, 175, 195):
            _, _, shapes, _ = cv2.connectedComponentsWithStats(np.uint8(gray > threshold), 8)
            for x, y, width, height, area in shapes[1:]:
                if 10 <= width <= 17 and 12 <= height <= 19 and 63 <= area <= 185 and 3 <= y <= 9:
                    anchors.add((abs(int(width) - 13) + abs(int(height) - 15),
                                 int(left + x + width)))
        regions = [
            (end + 2, 62, end + 21, 81)
            for _, end in sorted(anchors)[:2]
        ]
        regions.extend((KILL_DIGITS, (1031, 61, 1048, 82)))
        for region in regions:
            text, confidence = self.read(image, region, 4)
            value = text.strip()
            if confidence >= min_confidence and re.fullmatch(r"[0-9]{1,2}", value):
                return int(value)
        if recover_flashing:
            # A kill briefly tints the skull counter red. Keep bright, nearly
            # neutral pixels so the white number survives that animation.
            for x, y, right, bottom in regions:
                patch = image[y:bottom, x:right]
                hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                hue, saturation, brightness = cv2.split(hsv)
                red = ((hue < 12) | (hue >= 170)) & (saturation >= 150)
                if np.mean(red) < 0.15:
                    continue
                digits = np.uint8((brightness > 170) & (saturation < 150)) * 255
                digits = cv2.cvtColor(digits, cv2.COLOR_GRAY2BGR)
                text, confidence = self.read(digits, (0, 0, right - x, bottom - y), 4)
                value = text.strip()
                if confidence >= max(min_confidence, 0.78) and re.fullmatch(r"[0-9]{1,2}", value):
                    return int(value)
        return None

    def read_settlement(self, image):
        placed = self.word(image, SQUAD_PLACED)
        label = self.word(image, SCORE_LABEL)
        if "SQUADPLACED" not in placed and "SCOREREPORT" not in label:
            return None
        digits, confidence = self.read(image, SCORE_DIGITS, 5)
        number = re.fullmatch(r"\s*(\d{1,2})[,.:]?\s*", digits)
        if number and confidence >= 0.68:
            return int(number[1])
        line = self.word(image, SCORE_LINE)
        match = re.search(r"KILLS?(\d{1,2})ASS[IL]STS?", line)
        return int(match[1]) if match else None

    def has_elimination(self, image):
        return "ELIMINATED" in self.word(image, ELIMINATION_TOAST)

    def observe(self, time: int, image) -> Observation:
        # Ignore the streamer's embedded camera and graphics on loading frames.
        if np.count_nonzero(image[80:600:16, 300:1230:16] > 35) < 15:
            return Observation(time, Scene.UNKNOWN)

        header = self.word(image, SQUAD_HEADER)
        if "LEFT" in header and ("UADS" in header or "DUADS" in header):
            tab = self.word(image, SPECTATE_TAB)
            if any(word in tab for word in ("SPECTAT", "DEATHRECAP")):
                return Observation(time, Scene.SPECTATE)
            return Observation(time, Scene.PLAY, self.personal_kills(image, 0.78))

        exit_dialog = self.word(image, EXIT_DIALOG, 1)
        if "CONNECTINGTOLOBBY" in exit_dialog:
            return Observation(time, Scene.RETURNING)
        if exit_dialog == "LEAVEMATCH":
            return Observation(time, Scene.RESULT)

        footer = self.word(image, READY_FOOTER)
        if any(word in footer for word in ("MATCHMAKING", "CONNECTINGTOMATCH", "CANCELREADY")):
            return Observation(time, Scene.LOBBY)
        if footer == "READY":
            return Observation(time, Scene.LOBBY)
        navbar = self.word(image, LOBBY_NAV, 1)
        if "LEGENDS" in navbar and "LOADOUT" in navbar:
            return Observation(time, Scene.LOBBY)

        starting = self.word(image, START_LABEL)
        if "STARTINGIN" in starting or starting == "RTINGIN":
            value, confidence = self.read(image, START_VALUE)
            match = re.fullmatch(r"\s*(\d{1,2}\.\d)\s*", value)
            if match and confidence >= 0.8 and float(match[1]) <= 15:
                hint = time + round(float(match[1]) * SECOND)
                return Observation(time, Scene.SELECT, start_hint=hint)

        for region in (SELECT_FOOTER, SELECT_LEFT):
            word = self.word(image, region)
            if "NOWSELECTING" in word or "WAITINGFORTURN" in word:
                return Observation(time, Scene.SELECT)

        settle = self.read_settlement(image)
        if settle is not None:
            return Observation(time, Scene.RESULT, settlement=settle)
        banner = self.word(image, RESULT_BANNER, 1)
        champion = self.word(image, CHAMPION_FOOTER)
        if any(word in banner for word in ("CHAMPION", "SQUADELIMINATED", "LEAVEMATCH")):
            return Observation(time, Scene.RESULT)
        if "CHAMPION" in champion:
            return Observation(time, Scene.RESULT)

        tab = self.word(image, SPECTATE_TAB)
        if any(word in tab for word in ("SPECTAT", "DEATHRECAP")):
            return Observation(time, Scene.SPECTATE)
        return Observation(time, Scene.UNKNOWN)
