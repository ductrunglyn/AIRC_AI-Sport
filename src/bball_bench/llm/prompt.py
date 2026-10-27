"""Prompt and structured-output contract. Bump PROMPT_VERSION on any change (it is part of the cache key)."""

from __future__ import annotations

from typing import Any

PROMPT_VERSION = "v1.3"
# v1.1 (2026-10-17): v1.0 told the model to return null when an event fell between sampled frames; gpt-5-mini
#   then omitted release_seconds for 45/47 shots, making temporal matching impossible. v1.1 asks for the nearest-
#   frame estimate plus `release_basis`, defines what counts as a basketball shot, and clarifies ground contact.
# v1.2 (2026-10-17): on a 24-shot video both models listed only 1-6 shots even with 3x denser frames, and
#   gpt-5-mini timestamps were ~+0.45 s late. v1.2 asks for `attempt_count` before the list, demands every attempt
#   be listed (no sampling/summarizing), and asks for the last frame with the ball in hand and the first frame with
#   the ball free; release_seconds is then derived as their midpoint (see runner.normalize_prediction).
# v1.3 (2026-10-20): the dataset also contains soccer videos. v1.3 is sport-aware: the model reports the `sport` and
#   every scoring attempt (basketball shot at the hoop, soccer shot at the goal); juggling, passing, dribbling and
#   tricks are not attempts. Basketball-only fields stay null/unknown for other sports. Field names are unchanged.

SYSTEM_PROMPT = (
    "You are a sports video analysis assistant. Analyze only the visual evidence provided in the video or "
    "timestamped frames. First identify the sport. Then identify every observable scoring attempt: in basketball a "
    "shot thrown toward the hoop, in soccer a shot (kick or header) aimed at the goal. Juggling, keep-ups, passing, "
    "dribbling, warm-ups and trick touches are NOT scoring attempts. For each attempt report who took it (anonymous, "
    "video-local ids such as 'P1', reused for the same person), whether it scored, relevant event timestamps and the "
    "first observed ball-to-ground contact after release. Use timestamps in seconds relative to the start of the "
    "original video. Do not infer events that are not visible. If a result, identity, or timestamp cannot be "
    "established, return an explicit unknown/uncertain value or null. Do not use on-screen score graphics or captions "
    "as the sole evidence for an outcome. Return valid JSON following the requested schema."
)

_NUM_OR_NULL = {"type": ["number", "null"]}

PREDICTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["video_summary", "sport", "attempt_count", "shots"],
    "properties": {
        "sport": {"type": "string", "enum": ["basketball", "soccer", "other", "unknown"]},
        "video_summary": {"type": "string", "description": "One or two sentences on what is visible."},
        "attempt_count": {"type": "integer", "description": "Number of distinct shot attempts seen; must equal len(shots)."},
        "shots": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "event_id", "shooter_id", "shooter_label", "attempt_start_seconds", "release_seconds",
                    "release_basis", "last_frame_in_hand_seconds", "first_frame_ball_free_seconds",
                    "rim_contact_seconds", "backboard_contact_seconds", "made_missed", "outcome_evidence",
                    "first_ground_contact_seconds", "ground_contact_status", "shooting_zone",
                    "evidence_timestamps_seconds", "confidence", "reasoning",
                ],
                "properties": {
                    "event_id": {"type": "string"},
                    "shooter_id": {"type": ["string", "null"]},
                    "shooter_label": {"type": "string"},
                    "attempt_start_seconds": _NUM_OR_NULL,
                    "release_seconds": _NUM_OR_NULL,
                    "release_basis": {"type": "string", "enum": ["seen_in_frame", "nearest_frame_estimate", "not_visible"]},
                    "last_frame_in_hand_seconds": _NUM_OR_NULL,
                    "first_frame_ball_free_seconds": _NUM_OR_NULL,
                    "rim_contact_seconds": _NUM_OR_NULL,
                    "backboard_contact_seconds": _NUM_OR_NULL,
                    "made_missed": {"type": "string", "enum": ["made", "missed", "uncertain"]},
                    "outcome_evidence": {"type": "string"},
                    "first_ground_contact_seconds": _NUM_OR_NULL,
                    "ground_contact_status": {"type": "string", "enum": ["observed", "not_in_clip", "occluded", "uncertain"]},
                    "shooting_zone": {"type": "string", "enum": ["free_throw", "top_of_key", "three_point", "logo_range", "other", "unknown"]},
                    "evidence_timestamps_seconds": {"type": "array", "items": {"type": "number"}},
                    "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                    "reasoning": {"type": "string"},
                },
            },
        },
    },
}


def task_text(*, duration: float, fps: float, width: int, height: int, mode: str, n_frames: int | None,
              native_fps: float | None = None, segment: dict[str, float] | None = None) -> str:
    if mode == "native_video":
        visual = (f"You are given the video file. The provider samples it at about {native_fps} frame(s) per "
                  "second; report timestamps in seconds (decimal) from the start of the video.")
    else:
        visual = (f"You are given {n_frames} still frames sampled from the video. Each frame is preceded by its "
                  "exact timestamp. Frames are NOT continuous: events between frames are unseen, so report "
                  "timestamps from the frames. If an event happens between two frames, give the timestamp of the "
                  "nearest frame as your best estimate instead of null.")
    if segment is not None:
        visual += (f" These frames cover only t={segment['context_start']:.2f}-{segment['context_end']:.2f} s of the "
                   f"video. Report ONLY shots whose release happens at or after {segment['core_start']:.2f} s and "
                   f"before {segment['core_end']:.2f} s; frames outside that range are context for shots that "
                   "start or finish near the edges.")
    return (
        f"Video metadata: duration {duration:.3f} s, original frame rate {fps:.3f} fps, resolution {width}x{height}.\n"
        f"{visual}\n\n"
        "Set `sport` to basketball, soccer, other or unknown.\n"
        "A scoring attempt ('shot') is a basketball thrown toward the hoop, or a soccer ball kicked or headed toward "
        "the goal. Juggling, keep-ups, passes, dribbles and tricks are not attempts; a video may contain none.\n"
        "List EVERY attempt as a separate entry, even when attempts are repetitive (a shooting drill, penalty "
        "challenge or shootout can contain 20+ attempts). Do not sample, group or summarize attempts. First count the "
        "distinct attempts and put the number in `attempt_count`; it must equal the number of entries in `shots`.\n"
        "For every observable attempt return one entry in `shots` with:\n"
        "- release_seconds: when the ball first leaves the shooter's hand (basketball) or foot/head (soccer). "
        "Always give your best estimate for "
        "every shot you report: if the exact release falls between frames, use the nearest frame (just before or "
        "just after release) and set release_basis='nearest_frame_estimate'; use 'seen_in_frame' when a frame "
        "shows the release itself. Use null with release_basis='not_visible' only when no part of the shooting "
        "motion or ball flight for this shot is visible.\n"
        "- last_frame_in_hand_seconds: timestamp of the last frame where the ball is still in the shooter's hand(s), "
        "or for soccer the last frame before the ball leaves the foot/head; first_frame_ball_free_seconds: the first "
        "frame where the ball has clearly left the hand/foot/head. Use null for either if no such frame exists. The "
        "release lies between these two frames.\n"
        "- attempt_start_seconds: when the shooting motion starts (null if not visible).\n"
        "- rim_contact_seconds / backboard_contact_seconds: basketball only, first visible contact, else null "
        "(always null for other sports).\n"
        "- made_missed: 'made' only if the ball is seen passing through the hoop (basketball) or crossing the goal "
        "line into the goal (soccer); 'missed' only if a failed attempt is clearly visible (rim out, saved by the "
        "goalkeeper, wide, over, blocked); otherwise 'uncertain'.\n"
        "- first_ground_contact_seconds: first contact of that ball with the floor/ground after release. If a "
        "frame shows the ball touching or resting on the floor after the shot, set ground_contact_status="
        "'observed' and give the earliest such frame's timestamp. Use 'not_in_clip' only if the video/frames end "
        "or the ball leaves the view before landing, 'occluded' if it is hidden, else 'uncertain' (null timestamp "
        "for these three).\n"
        "- shooting_zone (basketball): free_throw, top_of_key, three_point, logo_range, other or unknown; for other "
        "sports use other or unknown.\n"
        "- evidence_timestamps_seconds: timestamps that support your answer.\n"
        "- reasoning: brief, evidence-based.\n"
        "If no scoring attempt is visible, return an empty `shots` list with attempt_count 0."
    )
