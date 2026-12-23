"""Near-real-time analysis for the demo page: results stream in while the video is "uploading", then play along.

How the delay is hidden (the user's idea, 05/11): the page shows "uploading / processing" for a buffer time H while
the service works ahead of playback, then plays the video from 0 with the live panel beside it. Playback pauses
("processing...") only if it catches up with the processed frontier.

- **Shots** (basketball / football shooting, API pipeline): the video is cut into chunks (a short first chunk, then
  up to 12.5 s), each with 1 s of context before and 4 s after, and the chunks are analyzed in parallel with the benchmarked
  pipeline (detect + verify). An attempt belongs to the chunk whose core contains its release time. After each
  chunk, one linking request over all attempts so far assigns consistent people; earlier names are kept stable.
- **Short start delay** (December 2026): chunks begin at the video's keyframes, so cutting them copies packets
  instead of encoding; each is short enough for one detection request; detection uses a low reasoning effort
  (AGONUP_REALTIME_EFFORT) and verification, which decides made or missed, the model's own; and once detection knows
  where a chunk's first candidate attempt is, the part before it can already be played while the attempts are still
  being verified. `predicted_start` tells the page the earliest start that should not need a pause.
- **Juggling** (local detector, no API): the counter runs faster than real time and touches are published as the
  frames are processed.
- **Four modules**: the ModuleAnalyzer runs in parallel and its results appear when ready.

Every event goes into an append-only list (`Job.events`) that the HTTP layer streams to the page.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..analyze import analyze_video, video_entry
from ..config import PROJECT_ROOT, BenchmarkSettings
from ..jsonio import read_json
from ..llm.retry import call_with_retries
from ..llm.runner import replace_settings
from ..llm.types import FrameInput
from ..llm.verify import LINK_SCHEMA, LINK_SYSTEM, RELEASE_GUARD, VERIFY_FRAMES_DIR
from ..video.discovery import probe_video
from ..video.frames import can_decode, extract_window, keyframe_times, wide_gamut
from .performance import Rule, check_rules, person_name, score_juggling, score_shots, summarize_verdicts

CHUNK_CACHE = PROJECT_ROOT / "agonup_results" / "realtime_cache"
SHOT_TYPES = ("basketball_shooting", "football_shooting")
CHUNK_MAX_SIDE = 768        # the models never see larger frames (frame_max_side, VerifyConfig.max_side)
DETECT_SECONDS = 13.0       # usual time from a chunk's start to its detected attempts (80 % take less)...
VERIFY_SECONDS = 14.0       # ...and from there to verified attempts, on the test server with gpt-6-luna


@dataclass(frozen=True)
class ChunkPlan:
    i: int
    core_start: float
    core_end: float
    win_start: float
    win_end: float


PRE_SECONDS, POST_SECONDS = 1.0, 4.0
FIRST_CORE, CORE = (5.0, 9.5), (4.0, 12.5)      # shortest and longest; 12.5 + context stays one detection request


def plan_chunks(duration: float, keyframes: list[float] | None = None) -> list[ChunkPlan]:
    """A short first chunk (so playback can start sooner), then chunks as long as one detection request allows.

    Cores tile [0, duration). A chunk's window opens on a keyframe when there is one in reach (its core starts
    PRE_SECONDS later), because such a window can be cut without encoding."""
    opens = [k + PRE_SECONDS for k in keyframes or [] if k > 0]
    out, start = [], 0.0
    while start < duration - 1e-6:
        shortest, longest = FIRST_CORE if not out else CORE
        end = max([t for t in opens if start + shortest <= t <= start + longest], default=start + longest - 1.5)
        if duration - end < 3.0 and duration - start <= longest + POST_SECONDS:      # do not leave a tiny last chunk
            end = duration
        end = min(end, duration)
        out.append(ChunkPlan(len(out), round(start, 3), round(end, 3), round(max(0.0, start - PRE_SECONDS), 3),
                             round(min(duration, end + POST_SECONDS), 3)))
        start = end
    return out


def cut_chunk(src: Path, dst: Path, start: float, end: float, at_keyframe: bool = False, retag: bool = False) -> None:
    """[start, end] as its own file, frame-accurate, with timestamps from 0.

    A cut that opens on a keyframe (or at 0) needs no encoding: its packets are copied, which takes no time. Any
    other cut is re-encoded, scaled to the size the models see and with the fastest preset: on a 2-vCPU server the
    cuts decide a good part of the start delay.

    retag: mark the copy as ordinary HD colour (see `wide_gamut`). The picture data stays; colours look slightly paler,
    as they did to the OpenCV the accuracy was measured with."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    colour = ["-bsf:v", "h264_metadata=colour_primaries=1"] if retag else []
    if start <= 0 or at_keyframe:
        seek = ["-ss", f"{start + 0.002:.3f}"] if start > 0 else []      # just past it: the seek lands on this keyframe
        cmd = ["ffmpeg", "-v", "error", "-y", "-protocol_whitelist", "file", *seek, "-i", str(src),
               "-t", f"{end - start:.3f}", "-map", "0:v:0", "-c", "copy", "-an", "-avoid_negative_ts", "make_zero",
               *colour, str(dst)]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
            got = probe_video(dst)
            # Not AV1 with an OpenCV that cannot read it, and as long as asked (a wrong seek would shift every time).
            if can_decode(dst) and got["duration_seconds"] and abs(got["duration_seconds"] - (end - start)) < 0.5:
                return
        except subprocess.SubprocessError:
            pass
    cmd = ["ffmpeg", "-v", "error", "-y", "-protocol_whitelist", "file", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{end - start:.3f}",
           "-map", "0:v:0", "-vf",
           f"scale=w='if(gte(iw,ih),min({CHUNK_MAX_SIDE},iw),-2)':h='if(gte(iw,ih),-2,min({CHUNK_MAX_SIDE},ih))'",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", "-an",
           *colour, str(dst)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=300)


def required_buffer(frontier_times: list[tuple[float, float]], duration: float, reveal_lag: float = 0.0) -> float:
    """Smallest start delay H (s) so that playback never waits: frontier_times = [(wall_s, frontier_s)].

    Playback position at wall time w is (w - H). It must not pass the frontier minus the reveal lag, so for each
    point where the frontier reached f at wall time w: w - H <= ... is checked just before it advanced."""
    h = 0.0
    pts = sorted(frontier_times)
    prev_frontier = 0.0
    for wall, frontier in pts:
        # until `wall`, the frontier was prev_frontier: playback must still be at or before it then
        h = max(h, wall - max(0.0, prev_frontier - reveal_lag))
        prev_frontier = max(prev_frontier, frontier)
        if prev_frontier >= duration - 1e-6:
            break
    return round(h, 1)


def safe_until(p: ChunkPlan, candidates: list[float]) -> float:
    """How far into its core a detected but not yet verified chunk can be played: up to the first candidate attempt,
    less the most that verification can move a release. `candidates` are seconds in the chunk's own clip."""
    times = [p.win_start + t for t in candidates]
    times = [t for t in times if t >= p.core_start - RELEASE_GUARD]      # earlier ones belong to the chunk before
    return p.core_end if not times else round(max(p.core_start, min(p.core_end, min(times) - RELEASE_GUARD)), 3)


def predicted_start(plans: list[ChunkPlan], done: set[int], partial: dict[int, float], started: dict[int, float],
                    detected: dict[int, float], now: float, parallel: int, margin: float = 1.0) -> float:
    """Wall second at which playback can start and, if every chunk takes the usual time, never wait.

    A chunk is playable from the point it is already safe to (`partial`), or from its core's start, once verified:
    about VERIFY_SECONDS after detection, or DETECT_SECONDS + VERIFY_SECONDS after it began. Playback started at H
    reaches position x at H + x, so H >= ready time - x for each unfinished chunk."""
    h = now
    whole = DETECT_SECONDS + VERIFY_SECONDS
    running = [started[p.i] + whole for p in plans if p.i in started and p.i not in done]
    slot_free = max(now, min(running)) if running else now
    queued = 0
    for p in plans:
        if p.i in done:
            continue
        if p.i in detected:
            ready = detected[p.i] + VERIFY_SECONDS
        elif p.i in started:
            ready = started[p.i] + whole
        else:                                      # waiting for a free slot
            ready = slot_free + whole * (1 + queued // max(1, parallel))
            queued += 1
        h = max(h, max(now + 0.5, ready) + margin - partial.get(p.i, p.core_start))
    return round(h, 1)


def simulate_playback(events: list[dict[str, Any]], duration: float) -> dict[str, float | int | None]:
    """What a viewer gets from a job's events, with the page's own rules: start delay, pauses and their total."""
    evs = [e for e in events if e["type"] in ("frontier", "done")]
    pts = [(e["wall"], e["seconds"]) for e in evs if e["type"] == "frontier"]
    start, f = None, 0.0
    for k, e in enumerate(evs):
        if e["type"] == "frontier":
            f = e["seconds"]
        if e["type"] == "done" or f >= duration - 0.01:
            begin = e["wall"]
        elif f > 0 and e.get("start_at") is not None:
            begin = max(e["wall"], e["start_at"])
        else:
            continue
        if k + 1 >= len(evs) or begin <= evs[k + 1]["wall"]:
            start = begin
            break
    if start is None:
        return {"start": None, "pauses": 0, "paused_seconds": 0.0}
    pos, wall, pauses, paused = 0.0, start, 0, 0.0
    f = max([x for w, x in pts if w <= wall] or [0.0])
    later = [(w, x) for w, x in pts if w > wall]
    while f < duration - 0.01 and pos < duration:
        if not later:
            break
        w, x = later.pop(0)
        if wall + (f - pos) >= w:                    # the frontier moved before playback reached it
            pos, wall, f = pos + (w - wall), w, max(f, x)
            continue
        wall, pos = wall + (f - pos), f               # playback reached the frontier: pause until 3 s ahead
        pauses += 1
        resume = w
        f = max(f, x)
        while f <= pos + 3 and f < duration - 0.01 and later:
            resume, x = later.pop(0)
            f = max(f, x)
        paused += resume - wall
        wall = resume
    return {"start": round(start, 1), "pauses": pauses, "paused_seconds": round(paused, 1)}


@dataclass
class Job:
    id: str
    video: Path
    challenge_type: str
    rules: list[Rule]
    parallel: int = 8
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    t0: float = field(default_factory=time.monotonic)
    cond: threading.Condition = field(default_factory=threading.Condition)
    state: dict[str, Any] = field(default_factory=dict)
    frames_ready: threading.Event = field(default_factory=threading.Event)   # every chunk's frames are decoded

    def emit(self, kind: str, **data: Any) -> None:
        with self.cond:
            self.events.append({"seq": len(self.events), "type": kind, "wall": round(time.monotonic() - self.t0, 2),
                                **data})
            self.cond.notify_all()

    def wait(self, after: int, timeout: float = 15.0) -> list[dict[str, Any]]:
        with self.cond:
            if len(self.events) <= after and not self.done:
                self.cond.wait(timeout)
            return self.events[after:]


class Runner:
    """Runs one Job end to end in background threads."""

    def __init__(self, settings: BenchmarkSettings | None = None, module_analyzer=None,
                 juggle_weights: Path = PROJECT_ROOT / "weights" / "yolo11m.pt"):
        base = settings or BenchmarkSettings.from_env()
        # Detection runs at a low effort: a third less time, and it finds the attempts as well (F1 on the labelled
        # videos in docs/SPORT.md). Verification keeps the model's own effort: at a low one it gets made or missed
        # wrong more often. "default" (or empty) uses the model's own effort for detection too.
        effort = os.environ.get("AGONUP_REALTIME_EFFORT", "low").strip().lower()
        self.detect_effort = "" if effort == "default" else effort
        self.settings = replace_settings(base, provider="openai", model="gpt-6-luna",
                                         request_timeout_seconds=max(base.request_timeout_seconds, 300.0))
        self.module_analyzer = module_analyzer
        self.juggle_weights = juggle_weights

    # -- entry --------------------------------------------------------------------------------------------------------
    def start(self, job: Job) -> threading.Thread:
        th = threading.Thread(target=self._run, args=(job,), daemon=True, name=f"job-{job.id}")
        th.start()
        return th

    def _run(self, job: Job) -> None:
        try:
            v = video_entry(job.video)
            job.state["video"] = {k: v[k] for k in ("video_id", "duration_seconds", "fps", "width", "height")}
            job.emit("start", video=job.state["video"], challenge_type=job.challenge_type,
                     rules=[r.to_json() for r in job.rules])
            threads = []
            if self.module_analyzer is not None:
                threads.append(threading.Thread(target=self._modules, args=(job,), daemon=True))
            if job.challenge_type in SHOT_TYPES:
                threads.append(threading.Thread(target=self._shots, args=(job, v), daemon=True))
            elif job.challenge_type == "football_juggling":
                threads.append(threading.Thread(target=self._juggling, args=(job, v), daemon=True))
            else:
                job.emit("frontier", seconds=v["duration_seconds"])
                job.emit("performance", performance={"applicable": False, "status": "not_applicable",
                                                     "reason": "This challenge type is not scored.", "people": [],
                                                     "timeline": []})
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self._final(job)
        except Exception as e:  # noqa: BLE001 - shown on the page, never raised into the server
            job.emit("error", message=f"{type(e).__name__}: {e}"[:500])
        finally:
            with job.cond:
                job.done = True
                job.cond.notify_all()

    # -- four modules ---------------------------------------------------------------------------------------------
    def _modules(self, job: Job) -> None:
        # Playback waits for the first chunk, not for the modules: let the chunks' frames have the CPU first. The
        # modules then decode theirs while the detection requests are out.
        if job.challenge_type in SHOT_TYPES:
            job.frames_ready.wait(20)
        try:
            res = self.module_analyzer.analyze(job.video)
            job.state["modules"] = res["modules"]
            job.emit("modules", modules=res["modules"], usage=res["usage"],
                     brands=[{"brand": b["brand"], "category": b["category"], "confidence": b["confidence"],
                              "seconds": b.get("best_frame_seconds")} for b in res["evidence"]["brands"]])
        except Exception as e:  # noqa: BLE001
            job.emit("modules_error", message=f"{type(e).__name__}: {e}"[:300])

    # -- shots ----------------------------------------------------------------------------------------------------
    def _shots(self, job: Job, v: dict[str, Any]) -> None:
        keyframes = keyframe_times(job.video)
        plans = plan_chunks(v["duration_seconds"], keyframes)
        retag = wide_gamut(job.video)
        job.emit("plan", chunks=[p.__dict__ for p in plans], parallel=job.parallel)
        cache_root = CHUNK_CACHE / v["source_sha256"][:16]
        effort = self.detect_effort
        done: dict[int, list[dict[str, Any]]] = {}
        partial: dict[int, float] = {}        # chunk -> playable until here while its attempts are being verified
        started: dict[int, float] = {}        # chunk -> wall second its analysis began
        detected: dict[int, float] = {}       # chunk -> wall second its attempts were detected
        shots: list[dict[str, Any]] = []
        decoded = {p.i: threading.Event() for p in plans}
        lock = threading.Lock()
        job.state["frontier_times"] = []

        def run_chunk(p: ChunkPlan) -> tuple[ChunkPlan, list[dict[str, Any]], dict[str, Any]]:
            out_dir = cache_root / (f"{p.win_start:.3f}_{p.win_end:.3f}" + (f"_{effort}" if effort else ""))
            clip = out_dir / "clip.mp4"
            with lock:
                started[p.i] = time.monotonic() - job.t0
            cuts[p.i].result()
            if p.i:
                decoded[p.i - 1].wait(20)     # one chunk's frames at a time, in order: the first is not kept waiting

            def on_progress(stage: str, info: dict[str, Any]) -> None:
                if stage == "detect" and info.get("status") == "started":      # its frames are decoded
                    decoded[p.i].set()
                    if all(e.is_set() for e in decoded.values()):
                        job.frames_ready.set()
                if stage == "detect" and info.get("status") == "finished":
                    with lock:
                        detected[p.i] = time.monotonic() - job.t0
                        partial[p.i] = safe_until(p, info.get("candidate_seconds") or [])
                    advance()

            cached = (out_dir / "result.json").exists()
            # Attempts in the context belong to the neighbouring chunk, which verifies them.
            mine = (p.core_start - p.win_start - RELEASE_GUARD - 0.1, p.core_end - p.win_start + RELEASE_GUARD + 0.1)
            try:
                res = read_json(out_dir / "result.json") if cached else analyze_video(
                    clip, self.settings, out_dir, interval=0.5, verify=True, link=False, workers=8, keep_frames=False,
                    progress=on_progress, detect_effort=effort, only_between=mine)
            finally:
                decoded[p.i].set()            # also after a failure or a cached result: the next chunk must not wait
            got = []
            for n, a in enumerate(res["attempts"]):
                t = a.get("release_seconds")
                if t is None:
                    continue
                t_abs = round(p.win_start + t, 3)
                if p.core_start <= t_abs < p.core_end or (p.core_end >= v["duration_seconds"] and t_abs >= p.core_start):
                    got.append({"uid": f"{p.i}:{n}", "t": t_abs, "person": f"c{p.i}:{a.get('shooter_id') or '?'}",
                                "stage1": f"c{p.i}:{a.get('shooter_id') or n}",
                                "outcome": a.get("outcome"), "confidence": a.get("confidence"),
                                "label": (a.get("shooter_label") or "")[:120],
                                "evidence": a.get("evidence")})
            return p, got, {"cached": cached, "cost_usd": (res.get("usage") or {}).get("estimated_cost_usd")}

        def cut(p: ChunkPlan) -> None:
            clip = cache_root / (f"{p.win_start:.3f}_{p.win_end:.3f}" + (f"_{effort}" if effort else "")) / "clip.mp4"
            if not clip.exists():
                tmp = clip.with_name(f"cut_{job.id}.mp4")
                cut_chunk(job.video, tmp, p.win_start, p.win_end, at_keyframe=p.win_start in keyframes, retag=retag)
                tmp.replace(clip)

        frontier = 0.0

        def advance() -> None:
            """Move the frontier over the finished chunks and the playable part of the next one."""
            nonlocal frontier
            with lock:
                k = 0
                while k in done:
                    k += 1
                new = plans[k - 1].core_end if k else 0.0
                if k in partial:
                    new = max(new, partial[k])
                now = time.monotonic() - job.t0
                start_at = predicted_start(plans, set(done), partial, started, detected, now, job.parallel)
                if new <= frontier + 1e-6:
                    return
                frontier = new
                job.state["frontier_times"].append((now, frontier))
                job.emit("frontier", seconds=frontier, start_at=start_at)

        finished = threading.Event()
        relink_needed = threading.Event()

        def publish(final: bool = False) -> None:
            with lock:
                snapshot = [dict(x) for x in shots]
            perf = score_shots(snapshot, job.challenge_type, required_attempts=_required_attempts(job.rules),
                               video_seconds=v["duration_seconds"])
            job.state["performance"] = perf
            job.emit("performance", performance=perf, final=final)

        def relinker() -> None:
            while True:
                relink_needed.wait()
                relink_needed.clear()
                with lock:
                    snapshot = [dict(x) for x in shots]
                names = self._link(job, v, snapshot)
                if names:
                    with lock:
                        for x in shots:
                            if x["uid"] in names:
                                x["person"] = names[x["uid"]]
                    publish(final=finished.is_set() and not relink_needed.is_set())
                if finished.is_set() and not relink_needed.is_set():
                    return

        rl = threading.Thread(target=relinker, daemon=True)
        rl.start()
        # One cut at a time, in order: together they would share the CPU and the first one would be late.
        with ThreadPoolExecutor(max_workers=1) as cutter, ThreadPoolExecutor(max_workers=max(1, job.parallel)) as pool:
            cuts = {p.i: cutter.submit(cut, p) for p in plans}
            futures = [pool.submit(run_chunk, p) for p in plans]
            for fut in as_completed(futures):
                try:
                    p, got, info = fut.result()
                except Exception as e:  # noqa: BLE001
                    job.emit("chunk_error", message=f"{type(e).__name__}: {e}"[:300])
                    continue
                with lock:
                    shots.extend(got)
                    shots.sort(key=lambda x: x["t"])
                job.emit("chunk", i=p.i, core=[p.core_start, p.core_end], attempts=len(got), **info)
                publish()                     # the panel gets the attempts before the frontier lets playback reach them
                with lock:
                    done[p.i] = got
                advance()
                relink_needed.set()
        finished.set()
        relink_needed.set()
        rl.join()
        if frontier < v["duration_seconds"]:  # a chunk failed: say so, do not pretend it was processed
            job.emit("frontier", seconds=frontier, incomplete=True)
        job.state["shots"] = shots
        publish(final=True)

    def _link(self, job: Job, v: dict[str, Any], shots: list[dict[str, Any]]) -> dict[str, str] | None:
        """One linking request over all attempts so far; returns {attempt uid: "Player k"} with stable names."""
        timed = [x for x in shots if x.get("t") is not None]
        if not timed:
            return None
        known: dict[str, str] = job.state.setdefault("linked", {})
        all_names: list[str] = job.state.setdefault("all_names", [])
        if len(timed) == 1:
            name = known.get(timed[0]["uid"]) or (all_names[0] if all_names else person_name(1))
            if name not in all_names:
                all_names.append(name)
            known[timed[0]["uid"]] = name
            return {timed[0]["uid"]: name}
        try:
            frames = []
            for x in timed:
                rec = extract_window(job.video, v["video_id"], VERIFY_FRAMES_DIR, v["fps"], v["total_frames"],
                                     x["t"], x["t"], 1.0, 768)
                frames.append(FrameInput(VERIFY_FRAMES_DIR / v["video_id"] / rec[0].path, rec[0].timestamp_seconds))
            task = ("Attempts in order: " + "; ".join(
                f"attempt {k} at t={x['t']:.2f}s (first look: {x.get('label') or 'no description'})"
                for k, x in enumerate(timed, 1))
                    + ". Frame i corresponds to attempt i. Attempts at the same moment are always different people. "
                    "Return one assignment per attempt number with a short visual description of the person.")
            provider = self._link_provider()
            res, _ = call_with_retries(lambda: provider.analyze_frames(LINK_SYSTEM, task, frames, LINK_SCHEMA),
                                       max_retries=2)
        except Exception as e:  # noqa: BLE001 - keep the previous names
            job.emit("link_error", message=f"{type(e).__name__}: {e}"[:200])
            return None
        assign = {a["attempt"]: str(a["person_id"]).strip() for a in (res.parsed or {}).get("assignments", [])
                  if isinstance(a.get("attempt"), int) and str(a.get("person_id", "")).strip()}
        # Keep earlier display names: map each new id to the name most of its attempts had before.
        votes: dict[str, dict[str, int]] = {}
        for k, x in enumerate(timed, 1):
            pid, old = assign.get(k), known.get(x["uid"])
            if pid and old:
                votes.setdefault(pid, {}).setdefault(old, 0)
                votes[pid][old] += 1
        mapping: dict[str, str] = {}
        taken: set[str] = set()
        for pid, cnt in sorted(votes.items(), key=lambda kv: -max(kv[1].values())):
            best = max(cnt, key=cnt.get)
            if best not in taken:
                mapping[pid] = best
                taken.add(best)
        out: dict[str, str] = {}
        for k, x in enumerate(timed, 1):
            pid = assign.get(k)
            if pid is None:
                if x["uid"] in known:
                    out[x["uid"]] = known[x["uid"]]
                continue
            if pid not in mapping:
                free = [n for n in all_names if n not in taken]
                mapping[pid] = free[0] if free else person_name(len(all_names) + 1)
                taken.add(mapping[pid])
            if mapping[pid] not in all_names:
                all_names.append(mapping[pid])
            out[x["uid"]] = mapping[pid]
        # Two attempts at the same moment that the chunk's own detection gave to different people cannot be one
        # person (the frames are identical, so linking cannot tell them apart).
        for a_i, x in enumerate(timed):
            for y in timed[a_i + 1:]:
                if abs(x["t"] - y["t"]) < 0.5 and x["stage1"] != y["stage1"] \
                        and out.get(x["uid"]) and out.get(x["uid"]) == out.get(y["uid"]):
                    same_group = [z for z in timed if z["stage1"] == y["stage1"] and out.get(z["uid"]) != out[x["uid"]]]
                    name = out[same_group[0]["uid"]] if same_group else None
                    if not name or name == out[x["uid"]]:
                        name = person_name(len(all_names) + 1)  # a new person; never borrow someone else's name
                    if name not in all_names:
                        all_names.append(name)
                    out[y["uid"]] = name
        known.update(out)
        # Number people by first appearance in the video (chunks can finish out of order). Names can change only
        # while earlier chunks are still running, which is normally before playback starts.
        first: dict[str, float] = {}
        for x in timed:
            name = known.get(x["uid"])
            if name and (name not in first or x["t"] < first[name]):
                first[name] = x["t"]
        rename = {old: person_name(i) for i, old in enumerate(sorted(first, key=first.get), 1)}
        for uid in list(known):
            known[uid] = rename.get(known[uid], known[uid])
        all_names[:] = sorted(set(known.values()), key=lambda n: int(n.split()[-1]) if n.split()[-1].isdigit() else 0)
        return {uid: known[uid] for uid in out}

    def _link_provider(self):
        if not hasattr(self, "_lp"):
            from ..llm.providers import get_provider
            self._lp = get_provider(self.settings)
        return self._lp

    # -- juggling -------------------------------------------------------------------------------------------------
    def _juggling(self, job: Job, v: dict[str, Any]) -> None:
        from ..juggling.events import Params, detect_events
        from ..juggling.tracking import build_track, detect_video

        params = Params()
        job.state["frontier_times"] = []
        published = {"n": 0}

        def partial(det: dict[str, Any]) -> None:
            n = det["frames"]
            if n < det["fps"] * 2:
                return
            snap = {**det, "balls": det["balls"][:n], "persons": det["persons"][:n], "cuts": det["cuts"][:n]}
            events = detect_events(build_track(snap), params)
            safe = n / det["fps"] - 1.0           # the last second can still change
            ready = [e for e in events if e["t"] < safe]
            perf = score_juggling(ready)
            job.state["performance"] = perf
            if len(ready) != published["n"] or n % int(det["fps"] * 2) == 0:
                published["n"] = len(ready)
                job.emit("performance", performance=perf, final=False)
            job.state["frontier_times"].append((time.monotonic() - job.t0, safe))
            job.emit("frontier", seconds=round(safe, 2))

        det = detect_video(job.video, self.juggle_weights, partial=partial, partial_every=int(round(v["fps"])))
        events = detect_events(build_track(det), params)
        job.state["performance"] = score_juggling(events)
        job.state["frontier_times"].append((time.monotonic() - job.t0, v["duration_seconds"]))
        job.emit("frontier", seconds=v["duration_seconds"])
        job.emit("performance", performance=job.state["performance"], final=True)

    # -- end ----------------------------------------------------------------------------------------------------------
    def _final(self, job: Job) -> None:
        perf = job.state.get("performance") or {}
        results = check_rules(job.rules, modules=job.state.get("modules"), performance=perf)
        H = required_buffer(job.state.get("frontier_times", []), job.state["video"]["duration_seconds"])
        job.state["rules"] = results
        job.emit("rules", rules=results, overall=summarize_verdicts(results))
        job.emit("done", wall_seconds=round(time.monotonic() - job.t0, 1), required_buffer_seconds=H)


def _required_attempts(rules: list[Rule]) -> int | None:
    for r in rules:
        if r.kind == "attempts":
            return r.params.get("exact") or r.params.get("min")
    return None


def clear_chunk_cache(sha256: str) -> None:
    shutil.rmtree(CHUNK_CACHE / sha256[:16], ignore_errors=True)


