"""Local Streamlit UI for creating and verifying ground-truth annotations.

Run:  streamlit run scripts/annotate_app.py
Everything stays local: no video or frame leaves this machine.
"""

from __future__ import annotations

import threading
from pathlib import Path

import _bootstrap  # noqa: F401
import cv2
import streamlit as st

from bball_bench.annotation.core import (
    TIMESTAMP_FIELDS, is_prelabelled, load_schema, mark_verified, new_shot, release_to_ground, validate_annotation,
)
from bball_bench.config import ANNOTATIONS_DIR, MANIFEST_PATH, PROJECT_ROOT, RESULTS_DIR
from bball_bench.jsonio import read_json, write_json_atomic
from bball_bench.video.frames import decodable_copy

st.set_page_config(page_title="Shot annotation", layout="wide")
SS = st.session_state
AUTOSAVE_DIR = ANNOTATIONS_DIR / ".autosave"   # unsaved edits survive a server crash; never read by the benchmark

ENV = ["unknown", "indoor", "outdoor"]
SPORT = ["unknown", "basketball", "soccer", "other"]
CTX = ["unknown", "match", "practice", "shooting_challenge", "skill_challenge"]
OUTCOME = ["uncertain", "made", "missed"]
GROUND = ["uncertain", "observed", "not_in_clip", "occluded"]
ZONES = ["unknown", "free_throw", "top_of_key", "three_point", "logo_range", "other"]
CONF = ["low", "medium", "high"]
FILM_SPAN, FILM_STEP = 12, 4          # filmstrip: +-12 frames around the current one, every 4th frame
QUICK_OUTCOMES_SOCCER = [  # (button, outcome, evidence text)
    ("⚽ Goal", "made", "ball seen crossing the goal line into the goal"),
    ("🧤 Saved", "missed", "shot saved by the goalkeeper"),
    ("↗ Wide/over", "missed", "ball seen going wide of / over the goal"),
    ("❓ Not visible", "uncertain", "outcome not visible (cut / out of frame / occluded)"),
]
QUICK_OUTCOMES = [  # basketball: (button, outcome, evidence text)
    ("✅ Made", "made", "ball seen passing through the hoop"),
    ("❌ Missed (rim/board)", "missed", "ball seen bouncing off rim/backboard and not going in"),
    ("❌ Airball", "missed", "ball seen missing rim and backboard"),
    ("❓ Not visible", "uncertain", "outcome not visible (cut / out of frame / occluded)"),
]
TS_LABELS = {
    "attempt_start_seconds": "Attempt start",
    "release_seconds": "Release (ball leaves hand)",
    "rim_contact_seconds": "First rim contact",
    "backboard_contact_seconds": "First backboard contact",
    "first_ground_contact_seconds": "First ground contact",
}


@st.cache_resource
def _capture(path: str) -> tuple[cv2.VideoCapture, threading.Lock]:
    # The decoder is shared across reruns/sessions and is not thread-safe, so the lock must be cached with it
    # (a module-level lock is re-created on every rerun and protects nothing).
    return cv2.VideoCapture(path), threading.Lock()


@st.cache_resource(show_spinner="Preparing the video…")
def playable(relative_path: str, video_id: str) -> str:
    """The video file (videos/ or the project root), or an H.264 copy with the same frames when OpenCV cannot decode it
    (AV1). The copy lives in frames/ and is only for display: labels keep the original's SHA-256."""
    path = next((p for p in (PROJECT_ROOT / relative_path, PROJECT_ROOT / "videos" / relative_path) if p.exists()),
                PROJECT_ROOT / relative_path)
    return str(decodable_copy(path, PROJECT_ROOT / "frames" / "annotate", video_id))


def read_frame(path: str, idx: int):
    cap, lock = _capture(path)
    with lock:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if ok else None


def read_window(path: str, start: int, count: int) -> dict[int, "object"]:
    """One seek + sequential decode of `count` frames, downscaled for thumbnails."""
    cap, lock = _capture(path)
    out = {}
    with lock:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        for i in range(start, start + count):
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            out[i] = cv2.cvtColor(cv2.resize(frame, (120, int(120 * h / w))), cv2.COLOR_BGR2RGB)
    return out


def _pred_mtime() -> float:
    p = RESULTS_DIR / "predictions.jsonl"
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data
def model_hint_times(video_id: str, _mtime: float) -> list[tuple[float, str]]:
    """Release/attempt times predicted by any model for this video, merged when within 0.75 s.

    Navigation hints only: they are never written into the annotation.
    """
    from bball_bench.jsonio import read_jsonl

    latest: dict[tuple, dict] = {}
    for r in read_jsonl(RESULTS_DIR / "predictions.jsonl"):
        if r.get("video_id") == video_id and r.get("status") == "ok" and r.get("provider") != "mock":
            latest[(r["provider"], r["model"], r["prompt_version"])] = r
    times = sorted(
        (float(t), model)
        for (_p, model, _v), r in latest.items() for s in r["prediction"]["shots"]
        if (t := s.get("release_seconds") if s.get("release_seconds") is not None else s.get("attempt_start_seconds")) is not None
    )
    clusters: list[tuple[list[float], set[str]]] = []
    for t, m in times:
        if clusters and t - clusters[-1][0][-1] <= 0.75:
            clusters[-1][0].append(t)
            clusters[-1][1].add(m)
        else:
            clusters.append(([t], {m}))
    return [(round(min(ts), 2), ", ".join(sorted(ms))) for ts, ms in clusters]


def autosave_path(vid: str) -> Path:
    return AUTOSAVE_DIR / f"{vid}.json"


def clear_autosave(vid: str) -> None:
    autosave_path(vid).unlink(missing_ok=True)


@st.cache_data
def manifest() -> dict:
    return read_json(MANIFEST_PATH)


def ann_path(vid: str) -> Path:
    return ANNOTATIONS_DIR / f"{vid}.json"


def load_ann(vid: str) -> None:
    SS.ann = read_json(ann_path(vid))
    SS.ann_vid = vid
    SS.dirty = False
    SS.load_gen = SS.get("load_gen", 0) + 1   # namespaces widget keys so a reload resets widgets


# ---------------------------------------------------------------- sidebar: video selection
videos = [v for v in manifest()["videos"] if not v.get("duplicate_of")]
labels = {}
for v in videos:
    p = ann_path(v["video_id"])
    status = read_json(p)["annotation_status"] if p.exists() else "no file"
    labels[v["video_id"]] = f"{v['video_id']}  [{status}]"
vid = st.sidebar.selectbox("Video", [v["video_id"] for v in videos], format_func=lambda x: labels[x])
video = next(v for v in videos if v["video_id"] == vid)
if not ann_path(vid).exists():
    st.error("No annotation file. Run `python scripts/scan_videos.py` first.")
    st.stop()
if SS.get("ann_vid") != vid:
    load_ann(vid)
ann = SS.ann
fps, nframes = float(video["fps"]), int(video["total_frames"])
gen = SS.load_gen

st.sidebar.markdown(f"**Status:** `{ann['annotation_status']}`  \n**Shots:** {len(ann['shots'])}  \n"
                    f"**Duration:** {video['duration_seconds']} s @ {fps} fps")
if ann["annotation_status"] == "verified":
    st.sidebar.success(f"Verified by {ann['verified_by']} at {ann['verified_at']}. Saving edits resets status to in_review.")
if st.sidebar.button("Reload from disk (discard unsaved edits)"):
    clear_autosave(vid)
    load_ann(vid)
    st.rerun()

# Check for a crash-surviving draft once per video per browser session (not on every rerun).
_checked = f"autosave_checked:{vid}"
if not SS.get(_checked):
    _auto = autosave_path(vid)
    if _auto.exists() and read_json(_auto) != read_json(ann_path(vid)):
        _saved = read_json(_auto)
        st.warning(f"Found unsaved edits from a previous session ({len(_saved['shots'])} shots). Restore them?")
        r1, r2 = st.columns(2)
        if r1.button("Restore unsaved edits", type="primary"):
            SS.ann = _saved
            SS.load_gen += 1
            SS[_checked] = True
            st.rerun()
        if r2.button("Discard them"):
            clear_autosave(vid)
            SS[_checked] = True
            st.rerun()
        st.stop()
    clear_autosave(vid)
    SS[_checked] = True

# ---------------------------------------------------------------- frame viewer
fkey = f"frame:{vid}"
SS.setdefault(fkey, 0)


def step(delta: int) -> None:
    SS[fkey] = int(min(max(0, SS[fkey] + delta), nframes - 1))


col_v, col_f = st.columns([3, 2])
vpath = playable(video["relative_path"], vid)


def goto_frame(j: int) -> None:
    SS[fkey] = int(min(max(0, j), nframes - 1))


with col_v:
    st.subheader("Frame viewer")
    b = st.columns(6)
    for c, d in zip(b, (-30, -10, -1, 1, 10, 30)):
        c.button(f"{d:+d}", on_click=step, args=(d,), key=f"step{d}", width="stretch")
    st.slider("Frame index", 0, nframes - 1, key=fkey)
    cur_idx = int(SS[fkey])
    cur_t = round(cur_idx / fps, 3)
    st.markdown(f"**Frame {cur_idx} / {nframes - 1}  →  t = {cur_t:.3f} s**")

    # filmstrip: one seek + sequential decode around the current frame; click a thumbnail's button to jump
    offs = list(range(-FILM_SPAN, FILM_SPAN + 1, FILM_STEP))
    start = max(0, cur_idx + offs[0])
    window = read_window(vpath, start, cur_idx + offs[-1] - start + 1)
    fcols = st.columns(len(offs))
    for c, o in zip(fcols, offs):
        j = cur_idx + o
        im = window.get(j)
        if im is None:
            continue
        c.image(im, caption=f"{j / fps:.2f}s" + (" ◀" if o == 0 else ""), width="stretch")
        c.button("go", key=f"film{o}", on_click=goto_frame, args=(j,), disabled=o == 0, width="stretch")

    img = read_frame(vpath, cur_idx)
    if img is not None:
        st.image(img, width=420)
    with st.expander("Play video (context; use the player's ⋮ menu for 1.5x/2x speed)"):
        st.video(vpath, start_time=int(cur_t))

    hints = model_hint_times(vid, _pred_mtime())
    if hints and st.toggle("🎯 Show candidate moments from model predictions", value=True, key="show_hints"):
        st.caption("Navigation hints only (jumps to 1 s before each moment). Models can be wrong and can MISS "
                   "shots: still skim the whole video. Nothing is filled in from these hints.")
        hcols = st.columns(6)
        for k, (t, who) in enumerate(hints):
            hcols[k % 6].button(f"{t:.1f}s", key=f"hint{k}", help=f"flagged by: {who}", width="stretch",
                                on_click=goto_frame, args=(int(round(max(0.0, t - 1.0) * fps)),))

# ---------------------------------------------------------------- annotation form
with col_f:
    if is_prelabelled(ann) and ann["annotation_status"] != "verified":
        st.info("**Pre-filled draft.** Watch the whole video, check every shot with the two 👁 buttons and look for missed "
                "attempts; correct and save what is wrong, then sign it below.\n\n" + ann["notes"])
    with st.expander("Video-level", expanded=not ann["annotator"] or ann.get("sport", "unknown") == "unknown"):
        ann["sport"] = st.radio("Sport (required before verifying)", SPORT, SPORT.index(ann.get("sport", "unknown")),
                                horizontal=True, key=f"sport:{vid}:{gen}",
                                help="A 'shot' = scoring attempt: basketball shot at the hoop or soccer shot at the goal. "
                                     "Juggling, passing and tricks are not attempts; such a video is verified with 0 shots.")
        ann["annotator"] = st.text_input("Annotator", ann["annotator"] or SS.get("last_annotator", ""),
                                         key=f"annotator:{vid}:{gen}")
        if ann["annotator"] and not is_prelabelled(ann):
            SS["last_annotator"] = ann["annotator"]
        ann["environment"] = st.radio("Environment", ENV, ENV.index(ann["environment"]), horizontal=True,
                                      key=f"env:{vid}:{gen}")
        ann["context"] = st.radio("Context", CTX, CTX.index(ann["context"]), horizontal=True, key=f"ctx:{vid}:{gen}",
                                  help="Do not infer a competitive match or venue from ambiguous visuals.")
        ann["notes"] = st.text_area("Video notes", ann["notes"], key=f"vnotes:{vid}:{gen}", height=68)

    st.subheader("Shots")
    ids = [s["shot_id"] for s in ann["shots"]]

    def new_shot_now(t: float) -> None:
        n = 1
        while f"S{n:02d}" in ids:
            n += 1
        s = new_shot(f"S{n:02d}")
        s["release_seconds"] = t
        if ann["shots"]:  # carry over the fields that rarely change within one video
            prev = ann["shots"][-1]
            s["shooting_zone"], s["confidence"] = prev["shooting_zone"], prev["confidence"]
        ann["shots"].append(s)
        ann["shots"].sort(key=lambda x: x["release_seconds"] if x["release_seconds"] is not None
                          else x["attempt_start_seconds"] if x["attempt_start_seconds"] is not None else 1e9)
        SS[f"sel:{vid}"] = s["shot_id"]

    st.button(f"➕ New shot — ball leaves hand/foot at {cur_t:.2f}s (current frame)", type="primary",
              on_click=new_shot_now, args=(cur_t,), width="stretch")
    if not ann["shots"]:
        st.info("No shots yet. Go to the frame where the ball leaves the hand (basketball) or foot (soccer) and click "
                "'New shot'. "
                "A verified file with zero shots asserts the video contains no shot attempts.")
    else:
        c1, c2 = st.columns([3, 1])
        sid = c1.selectbox("Edit shot", [s["shot_id"] for s in ann["shots"]], key=f"sel:{vid}")
        st.caption(" · ".join(f"{s['shot_id']}: {s['release_seconds']}s {s['made_missed']}" for s in ann["shots"]))
        shot = next(s for s in ann["shots"] if s["shot_id"] == sid)

        def delete_shot(target: str) -> None:
            ann["shots"] = [s for s in ann["shots"] if s["shot_id"] != target]
            SS.pop(f"sel:{vid}", None)

        c2.button("🗑 Delete", on_click=delete_shot, args=(sid,), width="stretch")

        # jump to the two frames that decide the label; the result is the last evidence that is not the ground contact
        rel_t = shot["release_seconds"]
        out_t = max((t for t in shot["evidence_timestamps_seconds"]
                     if t > (rel_t or 0.0) and t != shot["first_ground_contact_seconds"]), default=None)
        for col, name, t in zip(st.columns(2), ("release", "result"), (rel_t, out_t)):
            col.button(f"👁 Show {name}" + (f" ({t:.3f}s)" if t is not None else ""), key=f"show_{name}", disabled=t is None,
                       on_click=goto_frame, args=(round((t or 0.0) * fps),), width="stretch")

        def wk(field: str) -> str:
            return f"w:{vid}:{gen}:{sid}:{field}"

        # initialise every widget key once from the stored shot (widgets below are key-only)
        for f in TIMESTAMP_FIELDS:
            SS.setdefault(wk(f), shot[f])
        SS.setdefault(wk("outcome"), shot["made_missed"])
        SS.setdefault(wk("evid"), shot["outcome_evidence"])
        SS.setdefault(wk("gstat"), shot["ground_contact_status"])
        SS.setdefault(wk("shooter"), shot["shooter_id"] or "")
        SS.setdefault(wk("conf"), shot["confidence"])
        ev_key = wk("evts")
        SS.setdefault(ev_key, ", ".join(f"{t:.3f}" for t in shot["evidence_timestamps_seconds"]))

        def set_ts(field: str, value: float | None) -> None:
            SS[wk(field)] = value

        def add_evidence(t: float) -> None:
            cur = SS[ev_key].strip()
            SS[ev_key] = (cur + ", " if cur else "") + f"{t:.3f}"

        def set_outcome(outcome: str, text: str, t: float) -> None:
            SS[wk("outcome")] = outcome
            SS[wk("evid")] = f"{text} (at {t:.2f}s)"
            add_evidence(t)

        def set_ground(status: str, t: float | None) -> None:
            SS[wk("gstat")] = status
            SS[wk("first_ground_contact_seconds")] = t
            if t is not None:
                add_evidence(t)

        def ts_row(f: str) -> None:
            a, bset, bclr = st.columns([3, 1, 1])
            a.number_input(TS_LABELS[f], min_value=0.0, max_value=float(video["duration_seconds"]), step=1 / fps,
                           format="%.3f", key=wk(f), placeholder="null (not observed)")
            bset.button("= now", key=wk(f) + ":set", on_click=set_ts, args=(f, cur_t), help=f"set to {cur_t:.3f}s")
            bclr.button("null", key=wk(f) + ":clr", on_click=set_ts, args=(f, None))

        # 1. release
        ts_row("release_seconds")

        # 2. outcome: one click sets outcome + evidence text + evidence timestamp (current frame)
        st.markdown("**Outcome** — go to the frame that shows it, then click:")
        q = st.columns(4)
        quick = QUICK_OUTCOMES_SOCCER if ann.get("sport") == "soccer" else QUICK_OUTCOMES
        for col, (lab, oc, txt) in zip(q, quick):
            col.button(lab, key=wk("q" + lab), on_click=set_outcome, args=(oc, txt, cur_t), width="stretch")
        st.radio("Outcome", OUTCOME, horizontal=True, key=wk("outcome"), label_visibility="collapsed")
        st.text_input("Outcome evidence", key=wk("evid"))

        # 3. ground contact
        st.markdown("**Ground contact** *(optional — leave 'uncertain' if the ball is caught or the landing is not shown)*")
        g = st.columns(3)
        g[0].button("🟫 Ball hits ground = now", key=wk("g_obs"), on_click=set_ground, args=("observed", cur_t), width="stretch")
        g[1].button("Not in clip", key=wk("g_nic"), on_click=set_ground, args=("not_in_clip", None), width="stretch")
        g[2].button("Occluded", key=wk("g_occ"), on_click=set_ground, args=("occluded", None), width="stretch")
        ts_row("first_ground_contact_seconds")
        st.radio("Ground contact status", GROUND, horizontal=True, key=wk("gstat"))

        # 4. shooter + confidence
        known = sorted({s["shooter_id"] for s in ann["shots"] if s["shooter_id"]} | {"P1"})
        nxt = f"P{len(known) + 1}"
        sc = st.columns(len(known) + 2)
        for col, pid in zip(sc, known + [nxt]):
            col.button(pid, key=wk("sh" + pid), on_click=lambda p=pid: SS.__setitem__(wk("shooter"), p), width="stretch")
        sc[-1].button("?", key=wk("sh?"), help="unknown shooter", on_click=lambda: SS.__setitem__(wk("shooter"), ""),
                      width="stretch")
        st.text_input("Shooter id (blank = unknown)", key=wk("shooter"))
        st.radio("Confidence", CONF, horizontal=True, key=wk("conf"))

        # 5. optional fields
        with st.expander("More fields (optional)"):
            bb_fields = ("rim_contact_seconds", "backboard_contact_seconds") if ann.get("sport") in ("basketball", "unknown") else ()
            for f in ("attempt_start_seconds", *bb_fields):
                ts_row(f)
            shot["shooting_zone"] = st.selectbox("Shooting zone", ZONES, ZONES.index(shot["shooting_zone"]), key=wk("zone"))
            shot["shooter_label"] = st.text_input("Shooter label (jersey / clothing)", shot["shooter_label"],
                                                  key=wk("slabel")) or "unknown"
            e1, e2 = st.columns([4, 1])
            e1.text_input("Evidence timestamps (s, comma-separated)", key=ev_key)
            e2.button("+ now", key=ev_key + ":add", on_click=add_evidence, args=(cur_t,))
            oc_key = wk("other")
            SS.setdefault(oc_key, "; ".join(f"{c['seconds']:.3f}:{c['object']}" for c in shot["other_contacts"]))
            st.text_input("Other contacts ('seconds:object; ...', e.g. 12.400:player)", key=oc_key)
            shot["body_movement_notes"] = st.text_area("Body movement notes", shot["body_movement_notes"], key=wk("body"), height=68)
            shot["notes"] = st.text_area("Shot notes", shot["notes"], key=wk("notes"), height=68)

        # sync widget state back into the shot
        for f in TIMESTAMP_FIELDS:
            shot[f] = None if SS[wk(f)] is None else round(float(SS[wk(f)]), 3)
        shot["made_missed"] = SS[wk("outcome")]
        shot["outcome_evidence"] = SS[wk("evid")]
        shot["ground_contact_status"] = SS[wk("gstat")]
        shot["shooter_id"] = SS[wk("shooter")].strip() or None
        shot["confidence"] = SS[wk("conf")]
        shot["release_to_ground_seconds"] = release_to_ground(shot["release_seconds"], shot["first_ground_contact_seconds"],
                                                              shot["ground_contact_status"])
        st.caption(f"release_to_ground_seconds (auto) = {shot['release_to_ground_seconds']}")
        try:
            shot["evidence_timestamps_seconds"] = sorted({round(float(x), 3) for x in SS[ev_key].split(",") if x.strip()})
        except ValueError:
            st.warning("Evidence timestamps must be numbers")
        try:
            shot["other_contacts"] = [{"seconds": round(float(p.split(":", 1)[0]), 3), "object": p.split(":", 1)[1].strip()}
                                      for p in SS[oc_key].split(";") if p.strip()]
        except (ValueError, IndexError):
            st.warning("Other contacts format: seconds:object; seconds:object")


# ---------------------------------------------------------------- validate / save / verify
st.divider()
res = validate_annotation(ann, load_schema(), video)
v1, v2 = st.columns(2)
with v1:
    if res.errors:
        st.error("Validation errors:\n\n" + "\n".join(f"- {e}" for e in res.errors))
    else:
        st.success("No validation errors")
    if res.warnings:
        st.warning("Warnings:\n\n" + "\n".join(f"- {w}" for w in res.warnings))
with v2:
    disk = read_json(ann_path(vid))
    changed = {k: v for k, v in ann.items() if k not in ("annotation_status", "verified_by", "verified_at")} != \
              {k: v for k, v in disk.items() if k not in ("annotation_status", "verified_by", "verified_at")}
    if changed:
        st.info("Unsaved changes (a draft copy is auto-kept until you Save)")
        write_json_atomic(autosave_path(vid), ann)
    if st.button("💾 Save", type="primary", disabled=not changed):
        if disk["annotation_status"] == "verified":
            ann.update(annotation_status="in_review", verified_by=None, verified_at=None)
        ann["shots"].sort(key=lambda x: (x["release_seconds"] if x["release_seconds"] is not None
                                         else x["attempt_start_seconds"] if x["attempt_start_seconds"] is not None else 1e9))
        write_json_atomic(ann_path(vid), ann)
        clear_autosave(vid)
        st.toast("Saved")
        st.rerun()
    if st.button("Mark in_review", disabled=changed or ann["annotation_status"] != "draft"):
        ann["annotation_status"] = "in_review"
        write_json_atomic(ann_path(vid), ann)
        st.rerun()
    st.markdown("**Verify** (only after you reviewed every shot in the full video):")
    # a pre-filled draft is signed by the person who checked it: the name is typed once, then kept for the next drafts
    reviewer = st.text_input("Reviewer name", SS.get("last_reviewer", "") if is_prelabelled(ann) else ann["annotator"],
                             key=f"reviewer:{vid}:{gen}")
    if is_prelabelled(ann) and reviewer.strip():
        SS["last_reviewer"] = reviewer
    ok_box = st.checkbox("I personally reviewed all shots in this video against the footage", key=f"okbox:{vid}:{gen}")
    if st.button("✅ Mark verified", disabled=changed or not ok_box or not reviewer.strip() or bool(res.errors)
                 or ann["annotation_status"] == "verified"):
        r = mark_verified(ann_path(vid), reviewer, manifest_entry=video)
        if r.ok:
            load_ann(vid)
            st.rerun()
        else:
            st.error("; ".join(r.errors))
