#!/usr/bin/env python3
"""Reference list of brands for the benchmark, pooled from every compared model.

The November list was checked from what gpt-6-luna alone had found, so it favoured that model. Here every brand reported
by any model (platform watermarks and low-confidence guesses left out, as in the product) becomes one row to judge per
video, with a picture from each model that reported it. A row says who proposed its verdict and who signed it: only
signed rows count in the benchmark.

  python scripts/brand_reference.py rows                    # rows.json + contact sheets in benchmark_results/brand_review
  python scripts/brand_reference.py propose proposals.json  # ground_truth/brands.csv with unsigned proposals
  python scripts/brand_reference.py page                    # review.html: pictures, proposals, sign and download
  python scripts/brand_reference.py import brand_reference_signed.csv
"""

from __future__ import annotations

import argparse
import base64
import csv
import html
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

import _bootstrap  # noqa: F401
import cv2
import numpy as np

from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT
from bball_bench.jsonio import read_json, write_json_atomic

MODELS = {"gpt-6-luna": "brand_results", "gemini-3.5-flash-lite": "brand_results_models/gemini-3.5-flash-lite",
          "gemini-3.1-flash-lite": "brand_results_models/gemini-3.1-flash-lite"}
WORK = PROJECT_ROOT / "benchmark_results" / "brand_review"
REFERENCE = PROJECT_ROOT / "ground_truth" / "brands.csv"
FIELDS = ["video_id", "brand", "key", "same_as", "verdict", "note", "proposed_by", "verified_by", "verified_on", "models", "categories"]
VERDICTS = ("correct", "wrong", "unverifiable")


def counted(b: dict) -> bool:
    return b["category"] != "platform_overlay" and b["confidence"] != "low"


def key(brand: str) -> str:
    """'NÜTRL' and 'Nutrl' are one brand."""
    plain = unicodedata.normalize("NFKD", brand).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", plain.lower()) or brand.strip().lower()


def pixel_box(model: str, box: list | None, w: int, h: int) -> list[int] | None:
    """Gemini answers [y_min, x_min, y_max, x_max] in thousandths of the frame whatever it is asked; gpt-6-luna in pixels."""
    if not box or len(box) != 4:
        return None
    if model.startswith("gemini"):
        y0, x0, y1, x1 = box
        box = [x0 * w / 1000, y0 * h / 1000, x1 * w / 1000, y1 * h / 1000]
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, x1, y0, y1 = max(0, min(x0, x1)), min(w, max(x0, x1)), max(0, min(y0, y1)), min(h, max(y0, y1))
    return [x0, y0, x1, y1] if x1 - x0 > 3 and y1 - y0 > 3 else None


def pool(per_model: dict[str, dict], video_ids: list[str]) -> list[dict]:
    """One row per video and brand name, whichever models and items it came from."""
    rows: dict[tuple[str, str], dict] = {}
    for model, videos in per_model.items():
        for vid in video_ids:
            for b in videos[vid]["brands"]:
                if not counted(b):
                    continue
                r = rows.setdefault((vid, key(b["brand"])), {"video_id": vid, "key": key(b["brand"]), "brand": b["brand"], "seen": []})
                r["seen"].append({"model": model, "category": b["category"], "item": b["item"], "mark": b["mark_description"],
                                  "confidence": b["confidence"], "seconds": b["best_frame_seconds"], "box": b["box_in_best_frame"]})
    return sorted(rows.values(), key=lambda r: (video_ids.index(r["video_id"]), r["key"]))


def load_models() -> dict[str, dict]:
    return {m: read_json(PROJECT_ROOT / f / "brands_per_video.json")["videos"] for m, f in MODELS.items()}


def video_order() -> list[str]:
    return [v["video_id"] for v in read_json(MANIFEST_PATH)["videos"] if not v.get("duplicate_of")]


def frame(vid: str, seconds: float) -> np.ndarray:
    folder = next(d for d in (PROJECT_ROOT / "frames" / "brand" / vid).iterdir() if (d / "index.json").exists())
    frames = read_json(folder / "index.json")["frames"]
    f = min(frames, key=lambda f: abs(f["timestamp_seconds"] - seconds))
    return cv2.imread(str(folder / f["path"]))


def picture(vid: str, seen: dict, height: int = 360) -> np.ndarray:
    """The whole frame with the reported box, next to the box enlarged."""
    img = frame(vid, seen["seconds"])
    h, w = img.shape[:2]
    box = seen["box"] if seen["model"] == "" else pixel_box(seen["model"], seen["box"], w, h)
    if seen["model"] == "":
        box = [int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)]
    small = cv2.resize(img, (round(w * height / h), height))
    if box is None:
        return small
    k = height / h
    cv2.rectangle(small, (int(box[0] * k), int(box[1] * k)), (int(box[2] * k), int(box[3] * k)), (0, 255, 255), 2)
    m = max(25, int(0.4 * max(box[2] - box[0], box[3] - box[1])))
    part = img[max(0, box[1] - m):box[3] + m, max(0, box[0] - m):box[2] + m]
    z = min(height / part.shape[0], 420 / part.shape[1])
    part = cv2.resize(part, (max(1, round(part.shape[1] * z)), max(1, round(part.shape[0] * z))), interpolation=cv2.INTER_CUBIC)
    canvas = np.full((height, small.shape[1] + 8 + part.shape[1], 3), 255, np.uint8)
    canvas[:, :small.shape[1]] = small
    canvas[:part.shape[0], small.shape[1] + 8:] = part
    return canvas


def views(row: dict, most: int = 3) -> list[dict]:
    """One picture per model first, then other items."""
    first, rest, models = [], [], set()
    for s in row["seen"]:
        (rest if s["model"] in models else first).append(s)
        models.add(s["model"])
    return (first + rest)[:most]


def read_reference(path: Path = REFERENCE) -> dict[tuple[str, str], dict]:
    if not path.exists():
        return {}
    with open(path, encoding="utf8", newline="") as f:
        return {(r["video_id"], r["key"]): r for r in csv.DictReader(f)}


def cmd_rows() -> None:
    rows = pool(load_models(), video_order())
    WORK.mkdir(parents=True, exist_ok=True)
    write_json_atomic(WORK / "rows.json", rows)
    for old in WORK.glob("sheet_*.jpg"):
        old.unlink()
    for n, vid in enumerate(video_order()):
        mine = [r for r in rows if r["video_id"] == vid]
        strips = []
        for r in mine:
            pics = [picture(vid, s, 300) for s in views(r)]
            strip = np.full((330, sum(p.shape[1] + 12 for p in pics), 3), 255, np.uint8)
            x = 0
            for p in pics:
                strip[30:330, x:x + p.shape[1]] = p
                x += p.shape[1] + 12
            who = ",".join(sorted({s["model"].replace("gemini-", "g").replace("-flash-lite", "").replace("gpt-6-", "") for s in r["seen"]}))
            cv2.putText(strip, f'{r["key"]} [{who}]', (4, 22), cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 0, 200), 2)
            strips.append(strip)
        for part in range(0, len(strips), 5):
            chunk = strips[part:part + 5]
            wide = max(s.shape[1] for s in chunk)
            sheet = np.vstack([np.pad(s, ((0, 0), (0, wide - s.shape[1]), (0, 0)), constant_values=255) for s in chunk])
            cv2.imwrite(str(WORK / f"sheet_{n:02d}_{part // 5}.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"{n:02d} {vid[:45]}: {len(mine)} brands")
    print(f"{len(rows)} rows in {WORK}/rows.json")


def october_checks() -> dict[tuple[str, str], tuple[str, str]]:
    """Claude's verdicts of October on gpt-6-luna's answers for the 13 original videos (right when right on any item), with
    the note. No person has checked them: they are proposals like the others."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    with open(PROJECT_ROOT / "brand_results" / "verification.csv", encoding="utf8", newline="") as f:
        for r in csv.DictReader(f):
            if r["category"] == "platform_overlay":
                continue
            k = (r["video_id"], key(r["brand"]))
            if k not in out or VERDICTS.index(r["verdict"]) < VERDICTS.index(out[k][0]):
                out[k] = r["verdict"], r["note"]
    return out


def cmd_propose(path: Path) -> None:
    """Fill ground_truth/brands.csv: signed rows are kept, the rest get a proposal and stay unsigned: the one of
    `path`, else October's (JSON: {video_id: {key: [verdict, note, same_as, look]}}). same_as: the key of the same brand
    under another name; look: [seconds, x0, y0, x1, y1] (fractions of the frame) where to look, when no model's box is right."""
    done, old, new = read_reference(), october_checks(), json.loads(path.read_text())
    out, looks = [], {}
    for r in read_json(WORK / "rows.json"):
        k = (r["video_id"], r["key"])
        verdict, note, same_as, look = (list(new.get(k[0], {}).get(k[1], [])) + [None] * 4)[:4]
        if look:
            looks[f"{k[0]}|{k[1]}"] = look
        base = {"video_id": k[0], "brand": r["brand"], "key": k[1], "same_as": same_as or "", "note": "", "proposed_by": "", "verified_by": "",
                "verified_on": "", "models": " ".join(sorted({s["model"] for s in r["seen"]})),
                "categories": " ".join(sorted({s["category"] for s in r["seen"]}))}
        if done.get(k, {}).get("verified_by"):
            out.append({**base, **{f: done[k][f] for f in ("verdict", "note", "proposed_by", "verified_by", "verified_on")}})
        else:
            if not verdict and k in old:
                verdict, note = old[k]
            if verdict not in VERDICTS:
                raise SystemExit(f"no proposal for {k}")
            out.append({**base, "verdict": verdict, "note": note or "", "proposed_by": "Claude"})
    keys = {(r["video_id"], r["key"]) for r in out}
    if bad := [r["key"] for r in out if r["same_as"] and (r["video_id"], r["same_as"]) not in keys]:
        raise SystemExit(f"same_as names a brand that is not in the list: {bad}")
    write_json_atomic(WORK / "looks.json", looks)
    write_reference(out)
    print(f"{len(out)} rows, {sum(not r['verified_by'] for r in out)} to be signed")


def write_reference(rows: list[dict], path: Path = REFERENCE) -> None:
    with open(path, "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def cmd_import(path: Path) -> None:
    """Take a person's answers from the review page: only rows of the file, only verdicts, signed with their name."""
    ref = read_reference()
    with open(path, encoding="utf-8-sig", newline="") as f:
        answers = list(csv.DictReader(f))
    for a in answers:
        r = ref[(a["video_id"], a["key"])]
        if a["verdict"] not in VERDICTS or not a["verified_by"].strip():
            raise SystemExit(f"not a signed verdict: {a}")
        r.update(verdict=a["verdict"], note=a["note"], verified_by=a["verified_by"].strip(), verified_on=a["verified_on"] or date.today().isoformat())
    write_reference(list(ref.values()))
    print(f"{len(answers)} signed, {sum(not r['verified_by'] for r in ref.values())} still unsigned")


def cmd_page() -> None:
    ref = read_reference()
    rows = {(r["video_id"], r["key"]): r for r in read_json(WORK / "rows.json")}
    looks = read_json(WORK / "looks.json")
    todo = [r for r in ref.values() if not r["verified_by"]]
    blocks, last = [], None
    for n, r in enumerate(todo):
        if r["video_id"] != last:
            last = r["video_id"]
            blocks.append(f"<h2>{html.escape(last[:60])}</h2>")
        pics, look = "", looks.get(f'{r["video_id"]}|{r["key"]}')
        shown = [{"model": "", "seconds": look[0], "box": look[1:], "item": "chỗ nên nhìn"}] if look else []
        for s in shown + views(rows[(r["video_id"], r["key"])], 1 if look else 2):
            ok, jpg = cv2.imencode(".jpg", picture(r["video_id"], s, 340), [cv2.IMWRITE_JPEG_QUALITY, 82])
            pics += (f'<figure><img loading="lazy" src="data:image/jpeg;base64,{base64.b64encode(jpg).decode()}">'
                     f'<figcaption>{html.escape(s["model"] or "Claude")}, giây {s["seconds"]:g}: {html.escape(s["item"][:90])}</figcaption></figure>')
        radios = "".join(f'<label><input type="radio" name="v{n}" value="{v}"{" checked" if v == r["verdict"] else ""}> {t}</label>'
                         for v, t in zip(VERDICTS, ("Đúng", "Sai", "Không rõ")))
        data = " ".join(f'data-{k}="{html.escape(r[f], quote=True)}"' for k, f in (("vid", "video_id"), ("key", "key"), ("was", "verdict")))
        blocks.append(f'<section {data}><h3>{n + 1}. {html.escape(r["brand"])}</h3><div class="p">{pics}</div>'
                      f'<div class="r">{radios}<input class="n" value="{html.escape(r["note"], quote=True)}" placeholder="Ghi chú"></div></section>')
    page = PAGE.replace("@@N@@", str(len(todo))).replace("@@BODY@@", "\n".join(blocks))
    (WORK / "review.html").write_text(page, encoding="utf8")
    print(f"{len(todo)} brands to check in {WORK / 'review.html'} ({(WORK / 'review.html').stat().st_size / 1e6:.0f} MB)")


PAGE = """<!doctype html><html lang="vi"><meta charset="utf-8"><title>Kiểm nhãn thương hiệu</title><style>
body{font:16px system-ui,sans-serif;max-width:1150px;margin:0 auto;padding:16px 16px 90px;color:#1b1b1b;background:#fff}
h2{font-size:16px;margin:32px 0 8px;padding-top:12px;border-top:2px solid #333}h3{margin:0 0 8px;font-size:19px}
section{border:1px solid #ccc;border-radius:8px;padding:12px;margin:12px 0}section.changed{border-color:#b45309;background:#fff8ed}
.p{display:flex;flex-wrap:wrap;gap:16px}figure{margin:0;max-width:100%}img{max-width:100%;height:auto}figcaption{font-size:13px;color:#555;max-width:520px}
.r{display:flex;flex-wrap:wrap;gap:18px;align-items:center;margin-top:10px}.r label{cursor:pointer}.n{flex:1;min-width:200px;padding:5px}
footer{position:fixed;left:0;right:0;bottom:0;background:#1b1b1b;color:#fff;padding:12px 16px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
footer input,footer button{font-size:16px;padding:6px 10px}</style>
<h1>Kiểm nhãn thương hiệu: @@N@@ mục</h1>
<p>Claude đã điền sẵn câu trả lời. Khung vàng là chỗ mô hình nói nhìn thấy thương hiệu, bên cạnh là ảnh phóng to. Sửa mục nào sai, rồi nhập tên và bấm tải xuống ở cuối trang.</p>
<p><b>Đúng</b>: logo hoặc tên thương hiệu này có thật trong hình. <b>Sai</b>: là thương hiệu khác, hoặc không có. <b>Không rõ</b>: nhìn không đủ rõ để kết luận.</p>
@@BODY@@
<footer><span id="c"></span><input id="who" placeholder="Tên người kiểm"><button id="save">Đã xem hết, tải file ký</button></footer>
<script>
const S=[...document.querySelectorAll('section')],val=s=>s.querySelector('input:checked').value;
const upd=()=>{let k=0;S.forEach(s=>{const d=val(s)!==s.dataset.was;s.classList.toggle('changed',d);k+=d});document.getElementById('c').textContent=k+' mục đã sửa'};
document.addEventListener('change',upd);upd();
document.getElementById('save').onclick=()=>{const w=document.getElementById('who').value.trim();if(!w){alert('Nhập tên người kiểm trước.');return}
const q=t=>'"'+String(t).replace(/"/g,'""')+'"',d=new Date().toLocaleDateString('sv');
const L=['video_id,key,verdict,note,verified_by,verified_on',...S.map(s=>[s.dataset.vid,s.dataset.key,val(s),s.querySelector('.n').value,w,d].map(q).join(','))];
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([L.join('\\n')],{type:'text/csv'}));a.download='brand_reference_signed.csv';a.click()};
</script></html>"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["rows", "propose", "page", "import"])
    ap.add_argument("file", nargs="?", type=Path, help="propose: proposals (JSON); import: the file saved by the page")
    args = ap.parse_args()
    if args.command in ("propose", "import"):
        if args.file is None:
            ap.error(f"{args.command} needs a file")
        {"propose": cmd_propose, "import": cmd_import}[args.command](args.file)
    else:
        {"rows": cmd_rows, "page": cmd_page}[args.command]()


if __name__ == "__main__":
    main()
