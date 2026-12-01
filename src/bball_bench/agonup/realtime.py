"""Near-real-time analysis for the demo page: results stream in while the video is "uploading", then play along.

How the delay is hidden (the user's idea, 05/11): the page shows "uploading / processing" for a buffer time H while
the service works ahead of playback, then plays the video from 0 with the live panel beside it. Playback pauses
("processing...") only if it catches up with the processed frontier.

- **Shots** (basketball / football shooting, API pipeline): the video is cut into chunks (a short first chunk, then
  15 s), each with 1 s of context before and 4 s after, and the chunks are analyzed in parallel with the benchmarked
  pipeline (detect + verify). An attempt belongs to the chunk whose core contains its release time. After each
  chunk, one linking request over all attempts so far assigns consistent people; earlier names are kept stable.
- **Juggling** (local detector, no API): the counter runs faster than real time and touches are published as the
  frames are processed.
- **Four modules**: the ModuleAnalyzer runs in parallel and its results appear when ready.

Every event goes into an append-only list (`Job.events`) that the HTTP layer streams to the page.
"""

from __future__ import annotations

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
from ..llm.verify import LINK_SCHEMA, LINK_SYSTEM, VERIFY_FRAMES_DIR
from ..video.frames import extract_window
from .performance import Rule, check_rules, person_name, score_juggling, score_shots, summarize_verdicts

CHUNK_CACHE = PROJECT_ROOT / "agonup_results" / "realtime_cache"
SHOT_TYPES = ("basketball_shooting", "football_shooting")


@dataclass(frozen=True)
class ChunkPlan:
    i: int
    core_start: float
    core_end: float
    win_start: float
    win_end: float


def plan_chunks(duration: float, *, first_core: float = 8.0, core: float = 15.0, pre: float = 1.0,
                post: float = 4.0) -> list[ChunkPlan]:
    """A short first chunk (so playback can start sooner), then equal chunks. Cores tile [0, duration)."""
    out, start, i = [], 0.0, 0
    while start < duration - 1e-6:
        length = first_core if i == 0 else core
        end = min(duration, start + length)
        if duration - end < 3.0:          # do not leave a tiny last chunk
            end = duration
        out.append(ChunkPlan(i, round(start, 3), round(end, 3), round(max(0.0, start - pre), 3),
                             round(min(duration, end + post), 3)))
        start, i = end, i + 1
    return out


def cut_chunk(src: Path, dst: Path, start: float, end: float) -> None:
    """Re-encode [start, end] so the cut is frame-accurate and timestamps start at 0."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{end - start:.3f}",
           "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-an",
           "-protocol_whitelist", "file", str(dst)]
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


@dataclass
class Job:
    id: str
    video: Path
    challenge_type: str
    rules: list[Rule]
    parallel: int = 6
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    t0: float = field(default_factory=time.monotonic)
    cond: threading.Condition = field(default_factory=threading.Condition)
    state: dict[str, Any] = field(default_factory=dict)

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
        plans = plan_chunks(v["duration_seconds"])
        job.emit("plan", chunks=[p.__dict__ for p in plans], parallel=job.parallel)
        cache_root = CHUNK_CACHE / v["source_sha256"][:16]
        done: dict[int, list[dict[str, Any]]] = {}
        shots: list[dict[str, Any]] = []
        lock = threading.Lock()
        job.state["frontier_times"] = []

        def run_chunk(p: ChunkPlan) -> tuple[ChunkPlan, list[dict[str, Any]], dict[str, Any]]:
            out_dir = cache_root / f"{p.win_start:.3f}_{p.win_end:.3f}"
            clip = out_dir / "clip.mp4"
            if not clip.exists():
                cut_chunk(job.video, clip, p.win_start, p.win_end)
            cached = (out_dir / "result.json").exists()
            res = read_json(out_dir / "result.json") if cached else analyze_video(
                clip, self.settings, out_dir, interval=0.5, verify=True, link=False, workers=4, keep_frames=False)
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

        frontier = 0.0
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
        with ThreadPoolExecutor(max_workers=max(1, job.parallel)) as pool:
            futures = [pool.submit(run_chunk, p) for p in plans]
            for fut in as_completed(futures):
                try:
                    p, got, info = fut.result()
                except Exception as e:  # noqa: BLE001
                    job.emit("chunk_error", message=f"{type(e).__name__}: {e}"[:300])
                    continue
                with lock:
                    done[p.i] = got
                    shots.extend(got)
                    shots.sort(key=lambda x: x["t"])
                    k = 0
                    while k in done:
                        k += 1
                    new_frontier = plans[k - 1].core_end if k else 0.0
                job.emit("chunk", i=p.i, core=[p.core_start, p.core_end], attempts=len(got), **info)
                publish()
                if new_frontier > frontier:
                    frontier = new_frontier
                    job.state["frontier_times"].append((time.monotonic() - job.t0, frontier))
                    job.emit("frontier", seconds=frontier)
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


