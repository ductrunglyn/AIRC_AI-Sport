#!/usr/bin/env python3
"""Render a sample broadcast video from the AgonUp analysis of one video. No API call.

The overlay shows what the service produced, at the time it refers to:

- a scoreboard per player (made / attempts, points), updated at each shot;
- a banner at each shot ("SHOT", then MADE or MISSED);
- a ticker of the last events;
- the four modules (setting, context, players, brands);
- a final card with each player's score (0-100), as computed by the service.

Inputs are the real-time results written by scripts/agonup_realtime_bench.py (shots and per-player scores) and the
four modules from scripts/agonup_analyze.py / the worker (read from the cache). Output: an H.264 MP4 with the
original audio, plus a few still frames for checking.

  python scripts/agonup_broadcast.py videos/Data/<file>.mp4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import _bootstrap  # noqa: F401

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from bball_bench.agonup.analyzer import ModuleAnalyzer
from bball_bench.config import PROJECT_ROOT

GOLD = (232, 188, 67)
INK = (20, 19, 16)
PANEL = (20, 19, 16, 205)
WHITE = (245, 242, 232)
MUTED = (176, 170, 150)
GREEN = (86, 196, 120)
RED = (226, 88, 78)
PLAYER_COLORS = [(232, 188, 67), (110, 168, 235), (205, 120, 220), (120, 210, 200), (240, 150, 90)]
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REVEAL_AFTER = 1.0      # the result banner follows the release by this many seconds (display only)
BANNER_SECONDS = 1.6
END_CARD_SECONDS = 4.0


def player_name(raw: str) -> str:
    """Results written before the English UI use 'Người k'; the service now says 'Player k'."""
    return raw.replace("Người", "Player")


def mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


class Fonts:
    def __init__(self, scale: float):
        f = lambda path, size: ImageFont.truetype(path, max(8, int(size * scale)))  # noqa: E731
        self.brand, self.small, self.body = f(FONT_BOLD, 26), f(FONT, 15), f(FONT, 18)
        self.bold, self.big, self.huge = f(FONT_BOLD, 19), f(FONT_BOLD, 30), f(FONT_BOLD, 40)


def rounded(d: ImageDraw.ImageDraw, box, fill, r: int):
    d.rounded_rectangle(box, radius=r, fill=fill)


class Overlay:
    def __init__(self, width: int, height: int, shots: list[dict], people: list[dict], modules: dict, duration: float,
                 title: str):
        self.w, self.h, self.duration, self.title = width, height, duration, title
        self.s = width / 576
        self.f = Fonts(self.s)
        self.shots = sorted(shots, key=lambda x: x["t"])
        order = []
        for shot in self.shots:
            if shot["person"] not in order:
                order.append(shot["person"])
        self.players = order
        self.final = {p["person"]: p for p in people}
        env = modules.get("environment", {}).get("attributes", {})
        ppl = modules.get("people", {}).get("attributes", {})
        brands = modules.get("products_brands", {}).get("attributes", {}).get("brands", [])
        count = len(self.players) or ppl.get("count")
        self.info = " · ".join(x for x in (
            str(env.get("setting", "")).capitalize(), str(env.get("context", "")).capitalize(),
            f"{count} players" if count else "") if x)
        self.brands = brands

    def px(self, v: float) -> int:
        return int(v * self.s)

    def tally(self, t: float) -> dict[str, dict[str, int]]:
        out = {p: {"made": 0, "attempts": 0} for p in self.players}
        for shot in self.shots:
            if shot["t"] + REVEAL_AFTER <= t:
                out[shot["person"]]["attempts"] += 1
                out[shot["person"]]["made"] += shot["outcome"] == "made"
        return out

    def draw(self, t: float) -> Image.Image:
        img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        p = self.px
        # Header: wordmark, challenge, live badge and clock.
        rounded(d, (p(14), p(14), self.w - p(14), p(74)), PANEL, p(12))
        d.text((p(28), p(22)), "AGONUP", font=self.f.brand, fill=GOLD)
        d.text((p(30), p(52)), self.title.upper(), font=self.f.small, fill=MUTED)
        live = "AI LIVE" if t <= self.duration else "FINAL"
        lw = d.textlength(live, font=self.f.bold)
        x = self.w - p(28) - lw
        d.ellipse((x - p(18), p(30), x - p(6), p(42)), fill=RED if t <= self.duration else GOLD)
        d.text((x, p(24)), live, font=self.f.bold, fill=WHITE)
        clock = mmss(min(t, self.duration))
        d.text((self.w - p(28) - d.textlength(clock, font=self.f.small), p(52)), clock, font=self.f.small, fill=MUTED)

        # Scoreboard.
        tally = self.tally(t)
        top = p(84)
        row = p(40)
        rounded(d, (p(14), top, self.w - p(14), top + p(12) + row * len(self.players)), PANEL, p(12))
        for i, pl in enumerate(self.players):
            y = top + p(6) + i * row
            just = any(s["person"] == pl and 0 <= t - (s["t"] + REVEAL_AFTER) < 1.0 and s["outcome"] == "made"
                       for s in self.shots)
            if just:  # a dark row with a gold outline, so the numbers stay readable on bright frames
                d.rounded_rectangle((p(18), y, self.w - p(18), y + row - p(4)), radius=p(8), fill=(0, 0, 0, 170),
                                    outline=GOLD, width=max(2, p(2)))
            color = PLAYER_COLORS[i % len(PLAYER_COLORS)]
            d.rounded_rectangle((p(26), y + p(9), p(34), y + row - p(13)), radius=p(2), fill=color)
            d.text((p(44), y + p(7)), player_name(pl), font=self.f.bold, fill=WHITE)
            stat = f"{tally[pl]['made']}/{tally[pl]['attempts']}"
            d.text((self.w - p(130), y + p(9)), stat, font=self.f.body, fill=WHITE if just else MUTED)
            pts = str(tally[pl]["made"])
            d.text((self.w - p(30) - d.textlength(pts, font=self.f.big), y + p(1)), pts, font=self.f.big, fill=GOLD)

        # Banner at each shot: SHOT at the release, then the result.
        for shot in self.shots:
            dt = t - shot["t"]
            if 0 <= dt < REVEAL_AFTER + BANNER_SECONDS:
                name = player_name(shot["person"])
                if dt < REVEAL_AFTER:
                    text, color, sub = "SHOT", WHITE, name
                elif shot["outcome"] == "made":
                    text, color, sub = "MADE  +1", GREEN, name
                elif shot["outcome"] == "missed":
                    text, color, sub = "MISSED", RED, name
                else:
                    text, color, sub = "UNCERTAIN", MUTED, name
                bw = max(d.textlength(text, font=self.f.huge), d.textlength(sub, font=self.f.body)) + p(48)
                bx, by = (self.w - bw) / 2, self.h * 0.58
                rounded(d, (bx, by, bx + bw, by + p(84)), PANEL, p(14))
                d.text((self.w / 2, by + p(10)), text, font=self.f.huge, fill=color, anchor="mt")
                d.text((self.w / 2, by + p(58)), sub, font=self.f.body, fill=MUTED, anchor="mt")

        # Bottom: last events and the modules.
        done = [s for s in self.shots if s["t"] + REVEAL_AFTER <= t][-3:]
        bottom = self.h - p(14)
        strip = p(30)
        lines = [f"{mmss(s['t'])}  {player_name(s['person'])}  {s['outcome']}" for s in reversed(done)]
        box_h = p(16) + strip * (2 + len(lines))
        top_b = bottom - box_h
        rounded(d, (p(14), top_b, self.w - p(14), bottom), PANEL, p(12))
        y = top_b + p(10)
        for line in lines:
            outcome = line.rsplit(" ", 1)[-1]
            d.text((p(28), y), line.rsplit(" ", 1)[0], font=self.f.body, fill=WHITE)
            col = GREEN if outcome == "made" else RED if outcome == "missed" else MUTED
            d.text((self.w - p(28), y), outcome.upper(), font=self.f.bold, fill=col, anchor="ra")
            y += strip
        d.text((p(28), y), self.info, font=self.f.small, fill=MUTED)
        y += strip
        brands = ", ".join(self.brands) if self.brands else "none identified"
        d.text((p(28), y), f"Brands: {brands}", font=self.f.small, fill=MUTED)
        return img

    def end_card(self) -> Image.Image:
        img = Image.new("RGBA", (self.w, self.h), (*INK, 225))
        d = ImageDraw.Draw(img)
        p = self.px
        d.text((self.w / 2, self.h * 0.22), "FINAL", font=self.f.huge, fill=GOLD, anchor="mt")
        d.text((self.w / 2, self.h * 0.22 + p(52)), self.title, font=self.f.body, fill=MUTED, anchor="mt")
        ranked = sorted(self.players, key=lambda pl: (-self.final.get(pl, {}).get("score", 0), pl))
        y = self.h * 0.36
        for i, pl in enumerate(ranked):
            r = self.final.get(pl, {})
            rounded(d, (p(30), y, self.w - p(30), y + p(74)), (40, 38, 32, 255), p(12))
            d.text((p(48), y + p(12)), f"{i + 1}. {player_name(pl)}", font=self.f.bold, fill=WHITE)
            d.text((p(48), y + p(42)), f"{r.get('made', 0)} made / {r.get('attempts', 0)} attempts · "
                                       f"longest streak {r.get('longest_streak', 0)}", font=self.f.small, fill=MUTED)
            score = str(r.get("score", "–"))
            d.text((self.w - p(48), y + p(14)), score, font=self.f.huge, fill=GOLD, anchor="ra")
            y += p(88)
        d.text((self.w / 2, y + p(10)), "Score 0-100 = 100 × made ÷ attempts", font=self.f.small, fill=MUTED,
               anchor="mt")
        return img


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("--realtime", type=Path, default=PROJECT_ROOT / "agonup_results" / "realtime_bench.json",
                    help="results of agonup_realtime_bench.py (keyed by video id)")
    ap.add_argument("--key", help="video id in --realtime (default: the file name without extension)")
    ap.add_argument("--title", default="Shooting challenge")
    ap.add_argument("--out", type=Path, help="default: agonup_results/broadcast/<short id>.mp4")
    args = ap.parse_args()

    key = args.key or args.video.stem
    rt = json.loads(args.realtime.read_text())[key]
    if rt["performance"]["status"] != "scored":
        print(f"{key}: the service did not score this video ({rt['performance']['status']})", file=sys.stderr)
        return 1
    modules = ModuleAnalyzer().analyze(args.video)    # read from the cache when the video was analysed before
    if modules["usage"].get("cost_usd"):
        print(f"note: the four modules were not cached; this run cost ${modules['usage']['cost_usd']:.4f}")

    cap = cv2.VideoCapture(str(args.video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    duration = rt["duration_seconds"]
    ov = Overlay(w, h, rt["shots"], rt["performance"]["people"], modules["modules"], duration, args.title)

    out = args.out or PROJECT_ROOT / "agonup_results" / "broadcast" / f"{rt['short']}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    stills = out.with_suffix("")
    stills.mkdir(exist_ok=True)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps}",
         "-i", "-", "-i", str(args.video), "-map", "0:v", "-map", "1:a:0?", "-c:v", "libx264", "-preset", "medium",
         "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    still_times = sorted({round(s["t"] + REVEAL_AFTER + 0.4, 1) for s in rt["shots"]})[:3]
    i, last = 0, None
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = i / fps
        base = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).convert("RGBA")
        composed = Image.alpha_composite(base, ov.draw(t)).convert("RGB")
        bgr = cv2.cvtColor(np.asarray(composed), cv2.COLOR_RGB2BGR)
        enc.stdin.write(bgr.tobytes())
        if still_times and t >= still_times[0]:
            cv2.imwrite(str(stills / f"t{t:05.1f}.jpg"), bgr)
            still_times.pop(0)
        last, i = frame, i + 1
    cap.release()
    if last is not None:
        base = Image.fromarray(cv2.cvtColor(last, cv2.COLOR_BGR2RGB)).convert("RGBA")
        card = cv2.cvtColor(np.asarray(Image.alpha_composite(base, ov.end_card()).convert("RGB")), cv2.COLOR_RGB2BGR)
        cv2.imwrite(str(stills / "final.jpg"), card)
        for _ in range(int(END_CARD_SECONDS * fps)):
            enc.stdin.write(card.tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        print("ffmpeg failed", file=sys.stderr)
        return 1
    print(f"{out}  ({i} frames + {END_CARD_SECONDS:.0f} s final card; stills in {stills}/)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
