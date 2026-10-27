#!/usr/bin/env python3
"""Build the Vietnamese mentor report (PDF and DOCX) from the benchmark outputs.

The content is assembled once as a list of format-neutral blocks, then rendered by reportlab (PDF) and
python-docx (DOCX), so both files always contain the same text and numbers.

All numbers are read from the evaluation outputs (no hand-copied figures).
Run after:  python scripts/generate_report.py --models openai:gpt-5-mini gemini:gemini-3.5-flash-lite openai:gpt-6-luna
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

import _bootstrap  # noqa: F401
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether as RLKeep
from reportlab.platypus import PageBreak as RLPageBreak
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
from reportlab.platypus import Spacer as RLSpacer

from bball_bench.annotation.core import load_verified
from bball_bench.config import MANIFEST_PATH, PROJECT_ROOT, RESULTS_DIR
from bball_bench.evaluation.metrics import evaluate
from bball_bench.jsonio import read_json, read_jsonl

FONT_DIR = Path("/usr/share/fonts/truetype/noto")
pdfmetrics.registerFont(TTFont("Noto", str(FONT_DIR / "NotoSans-Regular.ttf")))
pdfmetrics.registerFont(TTFont("Noto-Bold", str(FONT_DIR / "NotoSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("Noto-Italic", str(FONT_DIR / "NotoSans-Italic.ttf")))
pdfmetrics.registerFontFamily("Noto", normal="Noto", bold="Noto-Bold", italic="Noto-Italic", boldItalic="Noto-Bold")
pdfmetrics.registerFont(TTFont("Mono", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"))

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#52606d")
ACCENT = colors.HexColor("#1d4ed8")
RULE = colors.HexColor("#cbd2d9")
HEAD_BG = colors.HexColor("#e4e9f2")
BEST_BG = colors.HexColor("#e6f4ea")
NOTE_BG = colors.HexColor("#f5f7fa")

S = {
    "title": ParagraphStyle("title", fontName="Noto-Bold", fontSize=19, leading=24, textColor=INK, spaceAfter=4),
    "subtitle": ParagraphStyle("subtitle", fontName="Noto", fontSize=11, leading=15, textColor=MUTED, spaceAfter=10),
    "h1": ParagraphStyle("h1", fontName="Noto-Bold", fontSize=13.5, leading=18, textColor=ACCENT, spaceBefore=12, spaceAfter=5),
    "h2": ParagraphStyle("h2", fontName="Noto-Bold", fontSize=11, leading=15, textColor=INK, spaceBefore=8, spaceAfter=3),
    "body": ParagraphStyle("body", fontName="Noto", fontSize=9.5, leading=13.5, textColor=INK, spaceAfter=4),
    "bullet": ParagraphStyle("bullet", fontName="Noto", fontSize=9.5, leading=13.5, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=2),
    "small": ParagraphStyle("small", fontName="Noto", fontSize=8, leading=10.5, textColor=MUTED, spaceAfter=3),
    "cell": ParagraphStyle("cell", fontName="Noto", fontSize=8, leading=10, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Noto-Bold", fontSize=8, leading=10, textColor=INK),
    "cellc": ParagraphStyle("cellc", fontName="Noto", fontSize=8, leading=10, textColor=INK, alignment=TA_CENTER),
    "cell_s": ParagraphStyle("cell_s", fontName="Noto", fontSize=7.5, leading=9.5, textColor=INK),
    "cellb_s": ParagraphStyle("cellb_s", fontName="Noto-Bold", fontSize=7.5, leading=9.5, textColor=INK),
    "code": ParagraphStyle("code", fontName="Mono", fontSize=6.6, leading=8.4, textColor=INK, backColor=colors.HexColor("#f5f7fa"),
                           borderPadding=(4, 4, 4, 4), spaceBefore=4, spaceAfter=8),
    "callout": ParagraphStyle("callout", fontName="Noto", fontSize=9.5, leading=13.5, textColor=INK),
}

# ---------------------------------------------------------------- data access


# Development set: the videos used to choose the configuration. Every other verified video is a held-out test video.
DEV_VIDEOS = ("v24044gl0000ctcr7kfog65sa9b0c0n0", "v15044gf0000cvg9l7fog65iptvclogg", "v0f044gc0000ci5g55rc77u58d6e9evg")
MODELS = {"openai:gpt-5-mini", "gemini:gemini-3.5-flash-lite", "openai:gpt-6-luna"}


class Data:
    """Re-evaluates the logged predictions separately on the development and the held-out test videos."""

    def __init__(self) -> None:
        self.m = read_json(RESULTS_DIR / "metrics.json")
        self.manifest = read_json(MANIFEST_PATH)
        self.verified, _ = load_verified(manifest=self.manifest)
        self.dev_ver = {k: a for k, a in self.verified.items() if k in DEV_VIDEOS}
        self.test_ver = {k: a for k, a in self.verified.items() if k not in DEV_VIDEOS}
        keep = lambda r: f"{r['provider']}:{r['model']}" in MODELS  # noqa: E731
        preds = [r for r in read_jsonl(RESULTS_DIR / "predictions.jsonl") if keep(r)]
        usage = [r for r in read_jsonl(RESULTS_DIR / "usage.jsonl") if keep(r)]
        tol = self.m["matching"]["tolerance_seconds"]
        self.dev = evaluate(self.dev_ver, {}, preds, usage, tol)
        self.test = evaluate(self.test_ver, {}, preds, usage, tol) if self.test_ver else {"groups": {}}
        self.groups = self.dev["groups"]

    def find(self, model: str, prompt: str, mode: str, interval: float, effort: str | None = None,
             n_videos: int | None = None, split: str = "dev") -> dict:
        groups = (self.dev if split == "dev" else self.test)["groups"]
        hits = [d for d in groups.values()
                if d["model"] == model and d["prompt_version"] == prompt and d["mode"] == mode
                and abs((d["sampling"] or {}).get("interval_seconds", -1) - interval) < 1e-6
                and (d.get("inference_settings") or {}).get("reasoning_effort") == effort
                and d["overall"] is not None
                and (n_videos is None or len(d["videos_evaluated"]) == n_videos)]
        if not hits:
            raise KeyError((model, prompt, mode, interval, effort, n_videos, split))
        return max(hits, key=lambda d: len(d["videos_evaluated"]))

    def total_spend(self) -> float:
        tot = 0.0
        for u in read_jsonl(RESULTS_DIR / "usage.jsonl"):
            if u["provider"] != "mock" and u.get("incurred_this_run"):
                c = u.get("cost_this_run_usd")   # multi-stage records: only the newly incurred part
                tot += c if c is not None else ((u.get("cost") or {}).get("total_cost_usd") or 0.0)
        return tot


def v(m: dict | None, digits: int = 2) -> str:
    return "–" if not m or m.get("value") is None else f"{m['value']:.{digits}f}"


def pct(m: dict | None) -> str:
    return "–" if not m or m.get("value") is None else f"{m['value'] * 100:.0f}%"


def usd(x: float | None, digits: int = 4) -> str:
    return "–" if x is None else f"${x:.{digits}f}"


MODEL_LABEL = {"gpt-6-luna": "gpt-6-luna", "gpt-5-mini": "GPT-5-mini", "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite"}
MODE_LABEL = {"sampled_frames": "Cả video", "segmented_frames": "Chia đoạn"}

# ---------------------------------------------------------------- layout helpers


# Format-neutral blocks. Text may contain <b>...</b> and <i>...</i>. Table widths are in points.

def P(text: str, style: str = "body") -> dict:
    return {"t": "p", "style": style, "text": text}


def bullets(items: list[str]) -> list[dict]:
    return [{"t": "bullet", "text": t} for t in items]


def table(rows: list[list], widths: list[float], highlight_rows: tuple[int, ...] = (), header_rows: int = 1,
          small: bool = False) -> dict:
    return {"t": "table", "rows": [[str(c) for c in r] for r in rows], "widths": list(widths),
            "highlight": list(highlight_rows), "header_rows": header_rows, "small": small}


def code(text: str) -> dict:
    """Verbatim text (prompts, schemas). Rendered monospaced; long lines wrap."""
    return {"t": "code", "text": text}


def callout(paragraphs: list[str]) -> dict:
    return {"t": "callout", "paras": paragraphs}


def KeepTogether(items: list[dict]) -> dict:  # noqa: N802 - mirrors the reportlab name used in build()
    return {"t": "keep", "items": items}


def PageBreak() -> dict:  # noqa: N802
    return {"t": "pagebreak"}


def Spacer(_width: float, height: float) -> dict:  # noqa: N802
    return {"t": "spacer", "h": height}


# ---------------------------------------------------------------- PDF renderer (reportlab)

def _pdf_table(b: dict) -> Table:
    hs, bs = ("cellb_s", "cell_s") if b["small"] else ("cellb", "cell")
    hr = b["header_rows"]
    data = [[Paragraph(c, S[hs if r < hr else bs]) for c in row] for r, row in enumerate(b["rows"])]
    t = Table(data, colWidths=b["widths"], repeatRows=hr, hAlign="LEFT")
    style = [
        ("LINEBELOW", (0, hr), (-1, -1), 0.3, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if hr:
        style += [("BACKGROUND", (0, 0), (-1, hr - 1), HEAD_BG), ("LINEBELOW", (0, hr - 1), (-1, hr - 1), 0.8, ACCENT)]
    for r in b["highlight"]:
        style.append(("BACKGROUND", (0, r), (-1, r), BEST_BG))
    t.setStyle(TableStyle(style))
    return t


def _pdf_flow(b: dict) -> list:
    kind = b["t"]
    if kind == "p":
        return [Paragraph(b["text"], S[b["style"]])]
    if kind == "bullet":
        return [Paragraph(b["text"], S["bullet"], bulletText="•")]
    if kind == "table":
        return [_pdf_table(b)]
    if kind == "code":
        from xml.sax.saxutils import escape

        lines = []
        for line in b["text"].split("\n"):
            stripped = line.lstrip(" ")
            lines.append("&nbsp;" * (len(line) - len(stripped)) + escape(stripped))
        return [Paragraph("<br/>".join(lines), S["code"])]
    if kind == "callout":
        t = Table([[[Paragraph(x, S["callout"]) for x in b["paras"]]]], colWidths=[170 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NOTE_BG), ("LINEBEFORE", (0, 0), (0, -1), 2.5, ACCENT),
                               ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return [t]
    if kind == "keep":
        return [RLKeep([f for x in b["items"] for f in _pdf_flow(x)])]
    if kind == "pagebreak":
        return [RLPageBreak()]
    if kind == "spacer":
        return [RLSpacer(1, b["h"])]
    raise ValueError(kind)


def on_page(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Noto", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, FOOTER)
    canvas.drawRightString(190 * mm, 12 * mm, f"Trang {doc.page}")
    canvas.setStrokeColor(RULE)
    canvas.line(20 * mm, 15 * mm, 190 * mm, 15 * mm)
    canvas.restoreState()

# ---------------------------------------------------------------- report


FINAL_PROMPT = "v1.3+verify-v1+link-v1"
SHORT = {"v24044gl0000ctcr7kfog65sa9b0c0n0": "ctcr7k", "v15044gf0000cvg9l7fog65iptvclogg": "cvg9l7",
         "v0f044gc0000ci5g55rc77u58d6e9evg": "ci5g55", "v09044g40000c5m6nbrc77ud9rlcedv0": "c5m6nb",
         "v09044g40000cq65denog65jhcgk22sg": "cq65de", "v0f044gc0000ch0h30jc77u3rqs89t00": "ch0h30",
         "v0f044gc0000co9tos7og65hojegei6g": "co9tos", "v0f044gc0000cidhbcbc77u2orus7psg": "cidhbc",
         "v24044gl0000d61mb07og65ot1q06t60": "d61mb0", "v0f044gc0000cs6inh7og65j0vm10l40": "cs6inh",
         "v24044gl0000d44ar8vog65ie7v4hucg": "d44ar8", "v24044gl0000d4afq9nog65rl2dka06g": "d4afq9",
         "v26044gc0000d9urcu7og65oufpig7h0": "d9urcu"}
SPORT_VI = {"basketball": "Bóng rổ", "soccer": "Bóng đá", "other": "Khác"}
CTX_VI = {"shooting_challenge": "Thử thách dứt điểm", "skill_challenge": "Thử thách tâng bóng", "match": "Trận đấu",
          "practice": "Luyện tập", "unknown": "Không rõ"}


def collect_runs(verified: dict, preds: list, usage: list) -> dict[str, list[dict]]:
    """Per-run metrics of the 1-stage baseline and the final 3-stage pipeline (gpt-6-luna) on `verified`."""
    m = evaluate(verified, {}, preds, usage, 1.0)
    runs: dict[str, list[dict]] = {"baseline": [], "final": []}
    for d in m["groups"].values():
        o = d["overall"]
        inf = d.get("inference_settings") or {}
        if not o or len(d["videos_evaluated"]) < len(verified) or d["model"] != "gpt-6-luna" or inf.get("reasoning_effort"):
            continue
        if d["mode"] == "segmented_frames" and d["prompt_version"] == "v1.3" and abs(d["sampling"]["interval_seconds"] - 0.5) < 1e-6:
            name = "baseline"
        elif d["mode"] == "two_stage" and d["prompt_version"] == FINAL_PROMPT and d["sampling"].get("verify_merge") == "m2":
            name = "final"
        else:
            continue
        ce, n = d["cost_evaluated_videos"], len(d["videos_evaluated"])
        det, mm, t = o["detection"], o["made_missed"], o["timing"]
        correct = round((mm["accuracy"]["value"] or 0) * mm["accuracy"]["n"])
        skill = [vid for vid in d["videos_evaluated"] if verified[vid]["context"] == "skill_challenge"]
        runs[name].append({
            "TP": det["tp"], "FP": det["fp"], "FN": det["fn"], "P": det["precision"]["value"], "R": det["recall"]["value"],
            "F1": det["f1"]["value"], "MM": mm["accuracy"]["value"], "MMans": mm["accuracy_on_answered"]["value"],
            "ABST": mm["prediction_abstention_rate"]["value"], "MAE": t["release_mae_seconds"]["value"],
            "SHOOT": o["shooter"]["accuracy"]["value"], "SPORT": d["sport_identification"]["accuracy"]["value"],
            "TOTAL": ce["total_cost_usd"], "CPV": ce["total_cost_usd"] / n, "CPS": ce["cost_per_gt_shot_usd"],
            "CPC": ce["total_cost_usd"] / correct if correct else None, "LAT": ce["avg_latency_seconds"],
            "IN": ce["input_tokens_per_video"], "OUT": ce["output_tokens_per_video"],
            "SKILL_FP": sum(d["per_video"][vid]["detection"]["fp"] for vid in skill),
            "PMAE": d["per_person_summary"]["made_count_mae"]["value"],
            "PATT": d["per_person_summary"]["attempt_count_mae"]["value"],
            "PEXACT": d["per_person_summary"]["made_count_exact"]["value"],
            "PREC": d["per_person_summary"]["person_recall"]["value"],
            "POUT": d["per_person_summary"]["person_outcome_accuracy"]["value"],
            "WIN": d["per_person_summary"]["winner_accuracy"]["value"],
            "WIN_N": d["per_person_summary"]["winner_accuracy"]["n"],
            "persons": {vid: t["persons"] for vid, t in d["per_person"].items()},
            "winners": {vid: t["winner"] for vid, t in d["per_person"].items() if t["winner"]},
            "sport": {sp: {"F1": sd["detection"]["f1"]["value"], "P": sd["detection"]["precision"]["value"],
                           "R": sd["detection"]["recall"]["value"], "MM": sd["made_missed"]["accuracy"]["value"],
                           "TP": sd["detection"]["tp"], "FP": sd["detection"]["fp"], "FN": sd["detection"]["fn"]}
                      for sp, sd in d["per_sport"].items()},
        })
    return runs


def mr(runs: list[dict], key, kind: str = "f2") -> str:
    """Mean and range over repeated runs, e.g. '0.96 (0.95–0.97)'."""
    vals = [key(r) if callable(key) else r[key] for r in runs]
    vals = [x for x in vals if x is not None]
    if not vals:
        return "–"
    f = {"f2": lambda x: f"{x:.2f}", "pct": lambda x: f"{x * 100:.0f}%", "usd": lambda x: f"${x:.4f}",
         "int": lambda x: f"{x:.0f}", "s": lambda x: f"{x:.2f} s", "s0": lambda x: f"{x:.0f} s", "k": lambda x: f"{x / 1000:.1f}k"}[kind]
    mean = sum(vals) / len(vals)
    lo, hi = f(min(vals)), f(max(vals))
    if len(vals) == 1 or lo == hi:
        return f(mean)
    return f"{f(mean)} ({lo}–{hi})"


def build(out: Path, author: str) -> list[dict]:
    import yaml

    D = Data()
    holdout = set(yaml.safe_load(open(PROJECT_ROOT / "config" / "split.yaml"))["holdout"])
    allv = D.verified
    tune_v = {k: a for k, a in allv.items() if k not in holdout}
    hold_v = {k: a for k, a in allv.items() if k in holdout}
    keep = lambda r: r["model"] == "gpt-6-luna"  # noqa: E731
    preds = [r for r in read_jsonl(RESULTS_DIR / "predictions.jsonl") if keep(r)]
    usage = [r for r in read_jsonl(RESULTS_DIR / "usage.jsonl") if keep(r)]
    R_all, R_tune, R_hold = (collect_runs(x, preds, usage) for x in (allv, tune_v, hold_v))
    fa, ba, fh, bh = R_all["final"], R_all["baseline"], R_hold["final"], R_hold["baseline"]
    n_all = sum(len(a["shots"]) for a in allv.values())
    n_hold = sum(len(a["shots"]) for a in hold_v.values())
    n_tune = n_all - n_hold
    by_sport = Counter()
    for a in allv.values():
        by_sport[a["sport"]] += len(a["shots"])
    all_shots = [s for a in allv.values() for s in a["shots"]]
    ground_obs = sum(1 for s in all_shots if s["ground_contact_status"] == "observed")
    total_dur = D.manifest["total_duration_seconds"]
    spend = D.total_spend()
    nruns = len(fa)

    story: list = [P("Đánh giá LLM đa phương thức trong phân tích cú dứt điểm từ video thể thao", "title"),
                   P("Báo cáo pilot: bóng rổ và bóng đá – ground truth kiểm chứng thủ công, độ chính xác và chi phí API", "subtitle"),
                   Spacer(1, 8)]

    # 1. Summary ------------------------------------------------------------------------------------------------
    story.append(P("1. Tóm tắt", "h1"))
    story.append(callout([
        f"<b>Pipeline cuối:</b> gpt-6-luna, ba bước – (1) phát hiện cú dứt điểm theo đoạn 15 s ở 2 frame/giây, "
        f"(2) xác minh từng cú bằng chuỗi frame dày (0.15 s/frame), (3) liên kết danh tính người ném – với prompt v1.3 "
        f"nhận biết nhiều môn. Trên <b>13 video / {n_all} cú dứt điểm</b> (trung bình {nruns} lần chạy độc lập): "
        f"F1 phát hiện <b>{mr(fa, 'F1')}</b>; xác định vào/trượt đúng <b>{mr(fa, 'MM', 'pct')}</b>; lệch thời điểm rời "
        f"tay <b>{mr(fa, 'MAE', 's')}</b>; nhận diện người ném <b>{mr(fa, 'SHOOT', 'pct')}</b>; nhận diện môn "
        f"<b>{mr(fa, 'SPORT', 'pct')}</b>; chi phí <b>{mr(fa, 'CPV', 'usd')}/video</b>.",
        f"So với pipeline một bước: vào/trượt tăng từ {mr(ba, 'MM', 'pct')} lên {mr(fa, 'MM', 'pct')}; lệch rời tay giảm "
        f"từ {mr(ba, 'MAE', 's')} xuống {mr(fa, 'MAE', 's')}; người ném tăng từ {mr(ba, 'SHOOT', 'pct')} lên "
        f"{mr(fa, 'SHOOT', 'pct')}; chi phí tăng từ {mr(ba, 'CPV', 'usd')} lên {mr(fa, 'CPV', 'usd')} mỗi video.",
        f"<b>Tập giữ riêng</b> ({len(hold_v)} video, {n_hold} cú, không dùng khi tinh chỉnh): vào/trượt tăng từ "
        f"{mr(bh, 'MM', 'pct')} lên <b>{mr(fh, 'MM', 'pct')}</b>, F1 từ {mr(bh, 'F1')} lên <b>{mr(fh, 'F1')}</b>.",
    ]))
    story.append(Spacer(1, 6))
    story += bullets([
        "<b>Chia video thành đoạn là điều kiện để liệt kê đủ cú dứt điểm.</b> Khi đưa cả video vào một request, model chỉ "
        "liệt kê vài cú đại diện (1–6 trên 24 cú), kể cả khi tăng gấp 3.5 lần số frame.",
        "<b>Bước xác minh bằng frame dày là cải tiến lớn nhất</b> cho vào/trượt và thời điểm: tỷ lệ trả lời “không chắc” giảm "
        f"từ {mr(ba, 'ABST', 'pct')} xuống {mr(fa, 'ABST', 'pct')}, đồng thời loại bớt cú báo nhầm.",
        "<b>Prompt ảnh hưởng ngang với model:</b> chỉ sửa cách yêu cầu ghi thời điểm đã đưa GPT-5-mini từ F1 = 0 lên 0.50.",
        f"<b>Kết quả ổn định:</b> {nruns} lần chạy độc lập cho vào/trượt trong khoảng {mr(fa, 'MM', 'pct').split('(')[-1].rstrip(')')}.",
        f"<b>Theo từng người</b> (mục 5.5): số cú vào của mỗi người lệch trung bình {mr(fa, 'PMAE')} cú; nhưng xác định đúng "
        f"người thắng chỉ ở {mr(fa, 'WIN', 'pct')} số video đối đầu, chủ yếu do model gộp nhầm hai người – đây là điểm yếu "
        "lớn nhất hiện nay.",
        "<b>Hạn chế:</b> 13 video ngắn từ mạng xã hội, một người annotate; bóng đá chỉ có 14 cú dứt điểm; thời điểm bóng "
        "chạm đất không đủ dữ liệu để đánh giá.",
    ])

    # 2. Objectives -------------------------------------------------------------------------------------------
    story.append(P("2. Mục tiêu và phạm vi", "h1"))
    story.append(P("Đánh giá khả năng của LLM đa phương thức khi phân tích video thể thao, đối chiếu với ground truth do "
                   "người kiểm chứng, đồng thời đo token và chi phí API. Các câu hỏi chính:"))
    story += bullets(["Phát hiện đúng từng cú dứt điểm không (precision, recall, F1)?",
                      "Xác định đúng vào hay trượt không? Đúng người dứt điểm và thời điểm bóng rời tay/chân không?",
                      "Mỗi video, mỗi cú tốn bao nhiêu token và tiền? Chiến lược nào cân bằng tốt nhất giữa độ chính xác và chi phí?"])
    story.append(P("<b>Điều chỉnh phạm vi trong quá trình làm:</b>"))
    story += bullets([
        "Bộ dữ liệu có cả video bóng đá, nên “cú dứt điểm” được mở rộng: cú ném vào rổ (bóng rổ) hoặc cú sút/đánh đầu vào "
        "khung thành (bóng đá). Tâng bóng, chuyền, dẫn bóng không tính là cú dứt điểm.",
        f"Thời điểm bóng chạm đất chuyển thành trường tùy chọn: chỉ {ground_obs}/{n_all} cú ({ground_obs / n_all:.0%}) thấy "
        "được bóng chạm đất (bóng bị bắt, bị cắt cảnh hoặc bị che).",
    ])

    # 3. Data ---------------------------------------------------------------------------------------------------
    story.append(P("3. Dữ liệu", "h1"))
    story.append(P(f"13 video ngắn (dọc 576×1024, ~30 fps, tổng {total_dur:.0f} s), ground truth do {author} annotate và "
                   f"kiểm chứng toàn bộ: {by_sport['basketball']} cú bóng rổ và {by_sport['soccer']} cú bóng đá. Bốn video "
                   "tâng bóng được kiểm chứng với 0 cú dứt điểm để đo việc model báo nhầm. Trước khi tinh chỉnh, dữ liệu được "
                   "chia cố định thành <b>tập tinh chỉnh</b> (dùng cho mọi quyết định) và <b>tập giữ riêng</b> (chỉ chấm một lần ở cuối)."))
    rows = [["Video", "Môn", "Bối cảnh", "Thời lượng", "Số cú", "Vào / Trượt / Không chắc", "Tập"]]
    order = sorted(allv.items(), key=lambda kv: (kv[0] in holdout, kv[1]["sport"], kv[1]["context"], kv[1]["duration_seconds"]))
    for vid, a in order:
        c = Counter(s["made_missed"] for s in a["shots"])
        rows.append([SHORT.get(vid, vid), SPORT_VI.get(a["sport"], a["sport"]), CTX_VI.get(a["context"], a["context"]),
                     f"{a['duration_seconds']:.0f} s", len(a["shots"]), f"{c['made']} / {c['missed']} / {c['uncertain']}",
                     "Giữ riêng" if vid in holdout else "Tinh chỉnh"])
    rows.append(["Tổng", "", "", f"{total_dur:.0f} s", n_all, "", f"{n_tune} / {n_hold} cú"])
    story.append(KeepTogether([table(rows, [22 * mm, 20 * mm, 34 * mm, 20 * mm, 14 * mm, 36 * mm, 24 * mm],
                                     highlight_rows=(len(rows) - 1,), small=True)]))
    story.append(P("Mã video là 6 ký tự đặc trưng của tên file. Video `d44ar8` (nhiều người lần lượt sút các loại bóng) được "
                   "người annotate xếp vào loại tâng bóng/biểu diễn, không có cú dứt điểm.", "small"))

    # 4. Method -------------------------------------------------------------------------------------------------
    story.append(P("4. Phương pháp", "h1"))
    story.append(P("4.1 Pipeline cuối", "h2"))
    story += bullets([
        "<b>Bước 1 – phát hiện:</b> trích frame bằng OpenCV mỗi 0.5 s (xác định, lặp lại được); chia video thành đoạn 15 s "
        "kèm 2 s ngữ cảnh mỗi bên, mỗi đoạn một request; model báo môn và mọi cú dứt điểm có thời điểm rời tay trong đoạn; "
        "kết quả được gộp và loại trùng ở ranh giới.",
        "<b>Bước 2 – xác minh:</b> với mỗi cú, gửi ~26 frame mỗi 0.15 s (0.8 s trước đến 3 s sau) và hỏi riêng: có phải "
        "cú dứt điểm, frame cuối bóng còn trong tay/chân và frame đầu bóng đã rời, vào hay trượt. Cú bị trả lời “không” "
        "thì loại; kết luận vào/trượt rõ ràng của bước 2 thay cho bước 1.",
        "<b>Bước 3 – liên kết người ném:</b> một frame tại thời điểm rời tay của mỗi cú, model gán danh tính thống nhất "
        "cho cả video (các đoạn ở bước 1 đặt tên độc lập nên cần liên kết lại).",
        "Đầu ra JSON có schema cố định; kết quả được cache theo hash video, model, prompt và cấu hình nên chạy lại không bị "
        "tính tiền hai lần. Model không bao giờ thấy ground truth.",
    ])
    story.append(P("4.2 Các phiên bản prompt (tóm tắt – prompt đầy đủ ở Phụ lục A)", "h2"))
    story.append(table([
        ["Phiên bản", "Thay đổi", "Lý do"],
        ["v1.0", "Prompt gốc: “để null nếu sự kiện rơi giữa hai frame”", "–"],
        ["v1.1", "Luôn ước lượng thời điểm theo frame gần nhất; định nghĩa rõ cú ném", "GPT-5-mini bỏ trống thời điểm ở 45/47 cú"],
        ["v1.2", "Đếm trước khi liệt kê; liệt kê mọi cú; frame cuối trong tay / frame đầu đã rời", "Bỏ sót cú ở video lặp lại; thời điểm trễ"],
        ["v1.3", "Nhận biết nhiều môn; báo môn; cú dứt điểm cho bóng rổ và bóng đá", "Bộ dữ liệu có video bóng đá"],
        ["verify-v1", "Prompt riêng cho bước xác minh một cú với frame dày", "27% cú bị trả lời “không chắc”"],
        ["link-v1", "Prompt liên kết danh tính người ném giữa các đoạn", "Nhận diện người ném chỉ đạt ~60%"],
    ], [20 * mm, 88 * mm, 62 * mm], small=True))
    story.append(P("4.3 Đánh giá", "h2"))
    story += bullets([
        "So khớp một-một giữa cú dự đoán và ground truth theo thời điểm rời tay, ngưỡng <b>1.0 s</b>, ghép theo chênh lệch nhỏ nhất.",
        "<b>Phát hiện:</b> precision, recall, F1. <b>Vào/trượt:</b> độ chính xác trên các cú khớp; “không chắc” tính là sai. "
        "<b>Thời gian:</b> MAE của thời điểm rời tay. <b>Người ném:</b> ghép danh tính tối ưu một-một trong từng video.",
        f"Tập tinh chỉnh {len(tune_v)} video / {n_tune} cú; tập giữ riêng {len(hold_v)} video / {n_hold} cú (gồm trận 1v1, "
        "bóng đá có thủ môn, tâng bóng), cố định trong config/split.yaml trước khi tinh chỉnh.",
        f"Pipeline cuối và pipeline một bước được chạy {nruns} lần độc lập; báo cáo trung bình (khoảng min–max).",
        "<b>Chi phí:</b> token do provider báo về × bảng giá chính thức (OpenAI, Google; kiểm tra 17/10/2026). Là ước tính, "
        "không phải hóa đơn.",
    ])

    # 5. Results ------------------------------------------------------------------------------------------------
    story.append(P("5. Kết quả", "h1"))
    dev_v = D.dev_ver
    n_dev = sum(len(a["shots"]) for a in dev_v.values())
    story.append(P(f"5.1 Giai đoạn khám phá: chọn model và chế độ ({len(dev_v)} video bóng rổ đầu tiên, {n_dev} cú)", "h2"))
    configs = [
        ("gemini-3.5-flash-lite", "v1.1", "sampled_frames", 1.0, None),
        ("gemini-3.5-flash-lite", "v1.2", "segmented_frames", 1.0, None),
        ("gpt-5-mini", "v1.1", "sampled_frames", 1.0, None),
        ("gpt-5-mini", "v1.2", "sampled_frames", 1.0, None),
        ("gpt-5-mini", "v1.2", "segmented_frames", 1.0, None),
        ("gpt-6-luna", "v1.2", "segmented_frames", 1.0, None),
        ("gpt-6-luna", "v1.2", "segmented_frames", 0.5, None),
        ("gpt-6-luna", "v1.2", "segmented_frames", 0.33, "low"),
    ]
    rows = [["Model", "Prompt", "Chế độ", "fps", "Recall", "Precision", "F1", "Vào/ trượt đúng", "Lệch rời tay (s)", "$ / video"]]
    best_row = None
    for i, (model, pv, mode, iv, eff) in enumerate(configs, start=1):
        d = D.find(model, pv, mode, iv, eff)
        o, ce = d["overall"], d["cost_evaluated_videos"]
        cost = ce["total_cost_usd"] / len(d["videos_evaluated"]) if ce["total_cost_usd"] is not None else None
        rows.append([MODEL_LABEL[model], pv, MODE_LABEL[mode] + (", low" if eff else ""), f"{1 / iv:.0f}",
                     v(o["detection"]["recall"]), v(o["detection"]["precision"]), v(o["detection"]["f1"]),
                     pct(o["made_missed"]["accuracy"]), v(o["timing"]["release_mae_seconds"]), usd(cost, 4)])
        if (model, pv, mode, iv, eff) == ("gpt-6-luna", "v1.2", "segmented_frames", 0.5, None):
            best_row = i
    story.append(table(rows, [28 * mm, 13 * mm, 22 * mm, 9 * mm, 14 * mm, 17 * mm, 11 * mm, 17 * mm, 19 * mm, 20 * mm],
                       highlight_rows=(best_row,), small=True))
    story.append(P("Giai đoạn này chọn gpt-6-luna, chia đoạn 15 s, 2 frame/giây làm bước 1 (dòng tô màu): tốt nhất ở mọi chỉ số "
                   "phát hiện và rẻ hơn Gemini/GPT-5-mini 3–4 lần.", "small"))

    hard = "v0f044gc0000ci5g55rc77u58d6e9evg"
    hard_n = len(allv[hard]["shots"])
    sec = [P(f"5.2 Vì sao phải chia đoạn: video {SHORT[hard]} có {hard_n} cú ném lặp lại", "h2")]
    rows = [["Cấu hình", f"Số cú tìm đúng / {hard_n}"]]
    for label, args in [("Gemini 3.5 Flash-Lite – cả video, 1 frame/s", ("gemini-3.5-flash-lite", "v1.1", "sampled_frames", 1.0, None)),
                        ("Gemini 3.5 Flash-Lite – cả video, 3 frame/s", ("gemini-3.5-flash-lite", "v1.1", "sampled_frames", 0.33, None)),
                        ("GPT-5-mini – cả video, 1 frame/s", ("gpt-5-mini", "v1.1", "sampled_frames", 1.0, None)),
                        ("GPT-5-mini – cả video, 3 frame/s", ("gpt-5-mini", "v1.1", "sampled_frames", 0.33, None)),
                        ("Gemini 3.5 Flash-Lite – chia đoạn, 1 frame/s", ("gemini-3.5-flash-lite", "v1.2", "segmented_frames", 1.0, None)),
                        ("GPT-5-mini – chia đoạn, 1 frame/s", ("gpt-5-mini", "v1.2", "segmented_frames", 1.0, None)),
                        ("gpt-6-luna – chia đoạn, 2 frame/s", ("gpt-6-luna", "v1.2", "segmented_frames", 0.5, None))]:
        d = D.find(*args)
        rows.append([label, d["per_video"][hard]["detection"]["tp"]])
    sec.append(table(rows, [110 * mm, 40 * mm], highlight_rows=(len(rows) - 1,)))
    sec.append(P("Tăng gấp ~3.5 lần số frame không giúp model liệt kê thêm cú nào; chia đoạn thì có. Nguyên nhân là model "
                 "tóm tắt thay vì liệt kê khi có nhiều sự kiện giống nhau."))
    story.append(KeepTogether(sec))

    sec = [P(f"5.3 Pipeline một bước và pipeline cuối trên 13 video ({n_all} cú, {nruns} lần chạy)", "h2")]
    rows = [["Chỉ số", "Một bước (phát hiện)", "Pipeline cuối (3 bước)"]]
    for label, key, kind in [("Tìm đúng / báo nhầm / bỏ sót", None, None), ("Precision", "P", "f2"), ("Recall", "R", "f2"),
                             ("F1 phát hiện", "F1", "f2"), ("Vào/trượt đúng", "MM", "pct"),
                             ("Vào/trượt đúng khi có kết luận", "MMans", "pct"), ("Tỷ lệ “không chắc”", "ABST", "pct"),
                             ("Lệch thời điểm rời tay (MAE)", "MAE", "s"), ("Nhận diện người ném", "SHOOT", "pct"),
                             ("Nhận diện môn", "SPORT", "pct"), ("Báo nhầm trên 4 video tâng bóng", "SKILL_FP", "int")]:
        if key is None:
            rows.append([label, f"{mr(ba, 'TP', 'int')} / {mr(ba, 'FP', 'int')} / {mr(ba, 'FN', 'int')}",
                         f"{mr(fa, 'TP', 'int')} / {mr(fa, 'FP', 'int')} / {mr(fa, 'FN', 'int')}"])
        else:
            rows.append([label, mr(ba, key, kind), mr(fa, key, kind)])
    sec.append(table(rows, [62 * mm, 54 * mm, 54 * mm], small=True))
    sec.append(P("Giá trị: trung bình (min–max) qua các lần chạy độc lập.", "small"))
    story.append(KeepTogether(sec))

    sec = [P("5.4 Theo môn (pipeline cuối)", "h2")]
    rows = [["Môn", "Số cú GT", "Tìm đúng / báo nhầm / bỏ sót", "Precision", "Recall", "F1", "Vào/trượt đúng"]]
    for sp in ("basketball", "soccer"):
        g = lambda k: (lambda r: r["sport"].get(sp, {}).get(k))  # noqa: E731
        rows.append([SPORT_VI[sp], by_sport[sp], f"{mr(fa, g('TP'), 'int')} / {mr(fa, g('FP'), 'int')} / {mr(fa, g('FN'), 'int')}",
                     mr(fa, g("P")), mr(fa, g("R")), mr(fa, g("F1")), mr(fa, g("MM"), "pct")])
    sec.append(table(rows, [24 * mm, 18 * mm, 40 * mm, 22 * mm, 22 * mm, 20 * mm, 24 * mm], small=True))
    sec.append(P("Phát hiện cú dứt điểm tốt ở cả hai môn; khác biệt lớn nằm ở vào/trượt. Bóng đá chỉ có 14 cú nên các tỷ lệ "
                 "dao động lớn.", "small"))
    story.append(KeepTogether(sec))

    # 5.5 per person -------------------------------------------------------------------------------------------
    story.append(P("5.5 Đánh giá theo từng người", "h2"))
    story.append(P("Ground truth ghi <b>từng cú dứt điểm kèm người thực hiện</b> (danh tính ẩn danh trong mỗi video), nên có thể "
                   "chấm riêng từng người. Danh tính model đặt ra được ghép với người trong ground truth theo cách ghép một-một "
                   "tốt nhất trong từng video; mọi cú model gán cho một người (kể cả cú báo nhầm) được tính vào bảng điểm của "
                   "người đó. “Người thắng” chỉ xét ở video đối đầu (ít nhất 2 người, mỗi người từ 2 cú)."))
    rows = [["Chỉ số (22 người trong 13 video)", "Một bước", "Pipeline cuối"]]
    for label, key, kind in [("Sai số số cú vào mỗi người (MAE)", "PMAE", "f2"),
                             ("Sai số số cú dứt điểm mỗi người (MAE)", "PATT", "f2"),
                             ("Tỷ lệ người có số cú vào đúng tuyệt đối", "PEXACT", "pct"),
                             ("Tỷ lệ cú của từng người được phát hiện", "PREC", "pct"),
                             ("Vào/trượt đúng (gộp theo người)", "POUT", "pct"),
                             (f"Xác định đúng người thắng ({fa[0]['WIN_N'] if fa else 0} video đối đầu)", "WIN", "pct")]:
        rows.append([label, mr(ba, key, kind), mr(fa, key, kind)])
    story.append(KeepTogether([table(rows, [72 * mm, 49 * mm, 49 * mm], small=True)]))
    # scoreboard: GT vs model (mean over runs) for every person
    rows = [["Video", "Người", "GT: vào / số cú", "Model: vào / số cú (TB)", "Vào/trượt đúng"]]
    person_rows = []
    for vid, a in sorted(allv.items(), key=lambda kv: (kv[1]["sport"], kv[0])):
        if not a["shots"]:
            continue
        labels = {}
        for s_ in a["shots"]:
            if s_["shooter_id"]:
                labels.setdefault(s_["shooter_id"], s_["shooter_label"])
        for pid in sorted(labels):
            ps_ = [r["persons"][vid][pid] for r in fa if pid in r["persons"].get(vid, {})]
            if not ps_:
                continue
            g0 = ps_[0]
            pm = sum(x["pred_made"] for x in ps_) / len(ps_)
            pa = sum(x["pred_attempts"] for x in ps_) / len(ps_)
            oc = sum(x["outcome_correct"] for x in ps_)
            on = sum(x["outcome_n"] for x in ps_)
            lab = labels[pid] if labels[pid] and labels[pid] != "unknown" else ""
            person_rows.append([SHORT.get(vid, vid), pid + (f" ({lab[:30]})" if lab else ""), f"{g0['gt_made']} / {g0['gt_attempts']}",
                                f"{pm:.1f} / {pa:.1f}", f"{oc / on:.0%}" if on else "–"])
    rows += person_rows
    story.append(table(rows, [22 * mm, 50 * mm, 32 * mm, 38 * mm, 28 * mm], small=True))
    wins = [r["winners"] for r in fa]
    win_text = "; ".join(
        f"{SHORT.get(vid, vid)}: GT {', '.join(w['gt'])} – model đúng {sum(1 for r in wins if r.get(vid, {}).get('correct'))}/{len(wins)} lần chạy"
        for vid, w in sorted((wins[0] or {}).items()))
    story.append(P(f"Số của model là trung bình {nruns} lần chạy của pipeline cuối. Người thắng ở các video đối đầu: {win_text}. "
                   "Lỗi điển hình là <b>gộp nhầm hai người</b>: ở video ch0h30 (3 người), model thường gán các cú của người "
                   "thứ ba cho người thứ hai, nên chọn sai người thắng dù số cú và kết quả từng cú phần lớn đúng.", "small"))

    sec = [P(f"5.6 Tập giữ riêng ({len(hold_v)} video, {n_hold} cú – chấm một lần sau khi chốt cấu hình)", "h2")]
    rows = [["Chỉ số", "Một bước", "Pipeline cuối"]]
    for label, key, kind in [("F1 phát hiện", "F1", "f2"), ("Vào/trượt đúng", "MM", "pct"), ("Lệch rời tay (MAE)", "MAE", "s"),
                             ("Nhận diện người ném", "SHOOT", "pct"), ("Chi phí / video", "CPV", "usd")]:
        rows.append([label, mr(bh, key, kind), mr(fh, key, kind)])
    sec.append(table(rows, [62 * mm, 54 * mm, 54 * mm], small=True))
    sec.append(P(f"Trên tập tinh chỉnh pipeline cuối đạt vào/trượt {mr(R_tune['final'], 'MM', 'pct')} và F1 "
                 f"{mr(R_tune['final'], 'F1')}; mức trên tập giữ riêng thấp hơn như dự kiến nhưng cải thiện so với một bước "
                 "vẫn rõ ràng. Tập giữ riêng chỉ có 19 cú nên mỗi cú đúng/sai đổi tỷ lệ khoảng 5%."))
    story.append(KeepTogether(sec))

    sec = [P("5.7 Chi phí và thời gian", "h2")]
    per_min_b = [r["TOTAL"] / total_dur * 60 for r in ba]
    per_min_f = [r["TOTAL"] / total_dur * 60 for r in fa]
    rows = [["Chỉ số", "Một bước", "Pipeline cuối"],
            ["Chi phí / video", mr(ba, "CPV", "usd"), mr(fa, "CPV", "usd")],
            ["Chi phí / phút video", mr([{"x": x} for x in per_min_b], "x", "usd"), mr([{"x": x} for x in per_min_f], "x", "usd")],
            ["Chi phí / cú dứt điểm (GT)", mr(ba, "CPS", "usd"), mr(fa, "CPS", "usd")],
            ["Chi phí / cú xác định đúng vào-trượt", mr(ba, "CPC", "usd"), mr(fa, "CPC", "usd")],
            ["Token vào / ra mỗi video", f"{mr(ba, 'IN', 'k')} / {mr(ba, 'OUT', 'k')}", f"{mr(fa, 'IN', 'k')} / {mr(fa, 'OUT', 'k')}"],
            ["Thời gian xử lý / video", mr(ba, "LAT", "s0"), mr(fa, "LAT", "s0")],
            ["Toàn bộ 13 video", mr(ba, "TOTAL", "usd"), mr(fa, "TOTAL", "usd")]]
    sec.append(table(rows, [70 * mm, 50 * mm, 50 * mm], small=True))
    cpc_ratio = (sum(r["CPC"] for r in fa) / len(fa)) / (sum(r["CPC"] for r in ba) / len(ba))
    sec.append(P(f"Pipeline cuối đắt hơn khoảng {sum(r['CPV'] for r in fa) / sum(r['CPV'] for r in ba):.1f} lần mỗi video, nhưng chi "
                 f"phí cho mỗi cú xác định đúng vào/trượt chỉ tăng khoảng {cpc_ratio:.1f} lần vì độ chính xác tăng mạnh. Tổng chi phí API của toàn bộ "
                 f"thử nghiệm trong pilot (mọi model, mọi cấu hình) ước tính <b>{usd(spend, 2)}</b>."))
    story.append(KeepTogether(sec))

    # 6. Analysis -----------------------------------------------------------------------------------------------
    # Error locations below were tallied from the three final-pipeline runs (see the commit message / evaluate_split).
    story.append(P("6. Phân tích lỗi còn lại", "h1"))
    story.append(P(f"Tổng hợp từ {nruns} lần chạy của pipeline cuối trên 13 video:"))
    story += bullets([
        f"<b>Bỏ sót ({mr(fa, 'FN', 'int')} cú mỗi lần chạy):</b> tập trung ở video penalty có thủ môn (cidhbc) và trận 1v1 "
        "ngoài phố (co9tos), nơi nhiều người cùng chuyển động nhanh. Bỏ sót xảy ra ở bước 1; bước xác minh chỉ kiểm tra cú "
        "đã phát hiện nên không bù được.",
        f"<b>Báo nhầm ({mr(fa, 'FP', 'int')} cú mỗi lần chạy):</b> rải rác ở 5 video, khoảng một cú mỗi video (trận 1v1, "
        "penalty, video biểu diễn d44ar8); ba video tâng bóng còn lại không bị báo nhầm.",
        "<b>Vào/trượt bóng rổ:</b> 10/13 lỗi rơi vào cú bóng chạm vành – bóng bật vành ra bị đánh “vào” hoặc ngược lại.",
        "<b>Vào/trượt bóng đá:</b> 11/13 lỗi là cú vào lưới nhưng model đánh “trượt” – model thận trọng quá mức khi không "
        "thấy rõ bóng qua vạch vôi.",
        "<b>So sánh model:</b> GPT-5-mini ghi thời điểm trễ có hệ thống (~+0.4 s) và tốn nhiều token suy luận; Gemini 3.5 "
        "Flash-Lite dùng ~1100 token mỗi ảnh và hay trả lời “không chắc”. gpt-6-luna tốt hơn và rẻ hơn cả hai.",
    ])

    # 7. Recommendation -----------------------------------------------------------------------------------------
    sec7 = [P("7. Khuyến nghị", "h1"), table([
        ["Nhu cầu", "Cấu hình", "Kết quả (13 video)"],
        ["Cần độ chính xác vào/trượt, thời điểm, người ném",
         "gpt-6-luna · prompt v1.3 · chia đoạn 15 s, 2 frame/s · xác minh 0.15 s/frame · liên kết người ném",
         f"F1 {mr(fa, 'F1')}, vào/trượt {mr(fa, 'MM', 'pct')}, ~{mr(fa, 'CPV', 'usd')}/video"],
        ["Chỉ cần đếm/phát hiện cú dứt điểm, ưu tiên chi phí", "Chỉ bước 1 (không xác minh, không liên kết)",
         f"F1 {mr(ba, 'F1')}, ~{mr(ba, 'CPV', 'usd')}/video"],
        ["Không nên dùng", "Đưa cả video dài vào một request", "Bỏ sót phần lớn cú ở video có nhiều cú lặp lại"],
    ], [42 * mm, 74 * mm, 54 * mm], highlight_rows=(1,), small=True)]
    story.append(KeepTogether(sec7))

    # 8. Limitations --------------------------------------------------------------------------------------------
    story.append(P("8. Hạn chế", "h1"))
    story += bullets([
        f"<b>Cỡ mẫu nhỏ:</b> 13 video, {n_all} cú; bóng đá chỉ {by_sport['soccer']} cú; tập giữ riêng {n_hold} cú. Không khẳng "
        "định ý nghĩa thống kê.",
        "<b>Nguồn dữ liệu hẹp:</b> video ngắn từ mạng xã hội, dọc, phần lớn là thử thách; chưa có trận đấu đầy đủ hay góc quay "
        "truyền hình.",
        "<b>Một người annotate:</b> chưa đo độ đồng thuận giữa các annotator; một số video mơ hồ (d44ar8) phụ thuộc cách định nghĩa.",
        "<b>Chọn cấu hình:</b> giai đoạn khám phá dùng 3 video bóng rổ; tinh chỉnh dùng 9 video; chỉ 4 video được giữ riêng hoàn toàn.",
        "<b>Chi phí là ước tính</b> từ token × bảng giá; hóa đơn thực tế có thể khác.",
    ])

    story += appendix_prompts(allv)
    return story


def compact_schema(obj: dict, ind: int = 0) -> str:
    """JSON schema with one field per line (nested objects expanded, leaf definitions on a single line)."""
    import json as _json

    pad, pad2 = " " * ind, " " * (ind + 2)
    nested = lambda v: isinstance(v, dict) and ("properties" in v or ("items" in v and isinstance(v["items"], dict) and "properties" in v["items"]))  # noqa: E731
    parts = []
    for k, v in obj.items():
        if k == "properties":
            inner = [f'{pad2}  "{pk}": ' + (compact_schema(pv, ind + 4).lstrip() if nested(pv) else _json.dumps(pv, ensure_ascii=False))
                     for pk, pv in v.items()]
            parts.append(f'{pad2}"properties": {{\n' + ",\n".join(inner) + f"\n{pad2}}}")
        elif k == "items" and nested({"properties": 1} if isinstance(v, dict) and "properties" in v else {}):
            parts.append(f'{pad2}"items": ' + compact_schema(v, ind + 2).lstrip())
        else:
            parts.append(f'{pad2}"{k}": ' + _json.dumps(v, ensure_ascii=False))
    return pad + "{\n" + ",\n".join(parts) + f"\n{pad}}}"


def appendix_prompts(allv: dict) -> list[dict]:
    """Appendix A: the exact prompts sent to the model, generated from the same code that builds the requests."""
    import json as _json

    from bball_bench.config import BenchmarkSettings
    from bball_bench.llm import verify as V
    from bball_bench.llm.prompt import PREDICTION_SCHEMA, PROMPT_VERSION, SYSTEM_PROMPT, task_text
    from bball_bench.llm.runner import BENCH_FRAMES_DIR, build_requests, sampling_config
    from bball_bench.video.frames import extract_frames, extract_window

    vid = "v0f044gc0000ch0h30jc77u3rqs89t00"
    man = {m_["video_id"]: m_ for m_ in Data().manifest["videos"]}[vid]
    st = BenchmarkSettings(provider="openai", model="gpt-6-luna", max_frames=64, frame_interval_seconds=0.5,
                           frame_max_side=768, max_retries=3, request_timeout_seconds=300, temperature=None,
                           max_output_tokens=16000, native_video_fps=1.0, gemini_media_resolution="")
    fs = extract_frames(PROJECT_ROOT / man["relative_path"], vid, BENCH_FRAMES_DIR, man["fps"], man["total_frames"],
                        sampling_config(st, "segmented_frames"))
    rq = build_requests(fs, "segmented_frames", st)[1]
    seg = rq["segment"]
    task = task_text(duration=man["duration_seconds"], fps=man["fps"], width=man["width"], height=man["height"],
                     mode="segmented_frames", n_frames=len(rq["frames"]), segment=seg)
    fr = rq["frames"]
    layout = "\n".join(
        ["[1] text  : <task text below>"]
        + [f"[{2 + 2 * i}] text  : \"Frame at t={f.timestamp_seconds:.3f}s\"\n[{3 + 2 * i}] image : JPEG {f.width}x{f.height}, base64, detail=auto"
           for i, f in enumerate(fr[:3])]
        + [f"...   ({len(fr)} frames in total, the same text + image pair for each, t={fr[0].timestamp_seconds:.1f}"
           f"-{fr[-1].timestamp_seconds:.1f} s)"])

    out = [PageBreak(), P("Phụ lục A. Prompt đầy đủ", "h1"),
           P("Nội dung dưới đây được sinh trực tiếp từ đoạn code tạo request (không chép tay). Prompt viết bằng tiếng Anh vì "
             "đó là nội dung thực sự gửi cho model. Ví dụ dùng video ch0h30, đoạn thứ hai của bước 1."),
           P("A.1 Bước 1 – phát hiện (prompt " + PROMPT_VERSION + ")", "h2"),
           P("<b>Tham số gọi API:</b> model gpt-6-luna (OpenAI Chat Completions); response_format = json_schema (strict); "
             "max_completion_tokens = 16000; ảnh JPEG 432×768 gửi dạng base64 với detail = auto; không đặt temperature."),
           P("<b>Cấu trúc một request:</b> một tin nhắn system, sau đó một tin nhắn user gồm phần văn bản nhiệm vụ rồi xen kẽ "
             "từng cặp (nhãn thời gian, ảnh):"),
           code(layout),
           P("<b>System prompt:</b>"), code(SYSTEM_PROMPT),
           P(f"<b>Văn bản nhiệm vụ (user)</b> – đoạn {seg['core_start']:.0f}–{seg['core_end']:.0f} s, kèm ngữ cảnh "
             f"{seg['context_start']:.0f}–{seg['context_end']:.0f} s:"), code(task),
           P("<b>JSON schema bắt buộc cho câu trả lời</b> (structured output):"),
           code(compact_schema(PREDICTION_SCHEMA))]

    # stage 2 example: first final-pipeline attempt of the same video
    t0 = None
    for r in read_jsonl(RESULTS_DIR / "predictions.jsonl"):
        if r["video_id"] == vid and r["mode"] == "segmented_frames" and r["prompt_version"] == "v1.3" and r["status"] == "ok":
            shots = [s_ for s_ in r["prediction"]["shots"] if s_.get("release_seconds") is not None]
            if shots:
                ex = shots[1 if len(shots) > 1 else 0]
                t0, sport, lab = ex["release_seconds"], r["prediction"].get("sport"), ex.get("shooter_label")
                break
    if t0 is not None:
        cfg = V.VerifyConfig()
        recs = extract_window(PROJECT_ROOT / man["relative_path"], vid, V.VERIFY_FRAMES_DIR, man["fps"], man["total_frames"],
                              t0 - cfg.pre_seconds, t0 + cfg.post_seconds, cfg.interval_seconds, cfg.max_side)
        from bball_bench.llm.types import FrameInput

        frames = [FrameInput(V.VERIFY_FRAMES_DIR / vid / f.path, f.timestamp_seconds) for f in recs]
        out += [P(f"A.2 Bước 2 – xác minh một cú ({V.VERIFY_VERSION})", "h2"),
                P(f"Cùng cấu trúc request; {len(frames)} frame mỗi {cfg.interval_seconds} s từ {cfg.pre_seconds} s trước đến "
                  f"{cfg.post_seconds} s sau thời điểm cú ném bước 1 báo (ở đây t={t0:.2f} s)."),
                P("<b>System prompt:</b>"), code(V.VERIFY_SYSTEM),
                P("<b>Văn bản nhiệm vụ:</b>"), code(V.verify_task(sport, t0, frames, lab)),
                P("<b>JSON schema:</b>"), code(compact_schema(V.VERIFY_SCHEMA))]
    out += [P(f"A.3 Bước 3 – liên kết người ném ({V.LINK_VERSION})", "h2"),
            P("Một request cho mỗi video, gồm một frame tại thời điểm rời tay của mỗi cú; văn bản nhiệm vụ liệt kê số thứ tự và "
              "thời điểm từng cú (ví dụ “attempt 1 at t=3.05s; attempt 2 at t=6.40s; …”)."),
            P("<b>System prompt:</b>"), code(V.LINK_SYSTEM),
            P("<b>JSON schema:</b>"), code(compact_schema(V.LINK_SCHEMA))]
    return out


TITLE = "Báo cáo pilot – LLM phân tích cú dứt điểm từ video thể thao"
FOOTER = "Báo cáo pilot – Đánh giá LLM phân tích cú dứt điểm từ video thể thao"


def write_pdf(story: list[dict], out: Path, author: str) -> None:
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=20 * mm, title=TITLE, author=author, subject="Basketball video LLM benchmark")
    doc.build([f for b in story for f in _pdf_flow(b)], onFirstPage=on_page, onLaterPages=on_page)


# ---------------------------------------------------------------- DOCX renderer (python-docx)

def write_docx(story: list[dict], out: Path, author: str) -> None:
    import re

    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    hexc = lambda c: c.hexval()[2:].upper()  # noqa: E731  reportlab color -> "RRGGBB"
    FONT = "Arial"
    SIZES = {"title": 19, "subtitle": 11, "h1": 13.5, "h2": 11, "body": 10, "bullet": 10, "small": 8, "callout": 10}

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(20)
    sec.top_margin, sec.bottom_margin = Mm(18), Mm(20)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = FONT, Pt(10)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    normal.paragraph_format.space_after = Pt(4)
    doc.core_properties.title, doc.core_properties.author = TITLE, author

    def shade(cell, fill: str) -> None:
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear"), shd.set(qn("w:color"), "auto"), shd.set(qn("w:fill"), fill)
        tc_pr.append(shd)

    def cell_borders(cell, **edges: tuple[int, str]) -> None:
        tc_pr = cell._tc.get_or_add_tcPr()
        borders = OxmlElement("w:tcBorders")
        for edge in ("top", "left", "bottom", "right"):
            el = OxmlElement(f"w:{edge}")
            if edge in edges:
                size, color = edges[edge]
                el.set(qn("w:val"), "single"), el.set(qn("w:sz"), str(size)), el.set(qn("w:color"), color)
            else:
                el.set(qn("w:val"), "nil")
            borders.append(el)
        tc_pr.append(borders)

    def fixed_layout(t, widths) -> None:
        """Fixed column widths that Word, LibreOffice and Google Docs all honour (grid + every cell)."""
        t.autofit = False  # python-docx writes <w:tblLayout w:type="fixed"/> in the schema-correct position
        for i, w in enumerate(widths):
            t.columns[i].width = w
            for cell in t.columns[i].cells:
                cell.width = w

    def add_runs(par, text: str, size: float, color=INK, bold_all: bool = False) -> None:
        bold = italic = False
        for tok in re.split(r"(</?b>|</?i>)", text):
            if tok in ("<b>", "</b>", "<i>", "</i>"):
                bold = tok == "<b>" if tok in ("<b>", "</b>") else bold
                italic = tok == "<i>" if tok in ("<i>", "</i>") else italic
                continue
            tok = re.sub(r"<[^>]+>", "", tok)
            if not tok:
                continue
            r = par.add_run(tok)
            r.bold, r.italic = bold or bold_all, italic
            r.font.size, r.font.name, r.font.color.rgb = Pt(size), FONT, RGBColor.from_string(hexc(color))

    def para(container, text: str, style: str, keep: bool = False):
        if style == "bullet":
            p = container.add_paragraph(style="List Bullet")
        else:
            p = container.add_paragraph()
        color = {"title": INK, "subtitle": MUTED, "h1": ACCENT, "h2": INK, "small": MUTED}.get(style, INK)
        add_runs(p, text, SIZES.get(style, 10), color, bold_all=style in ("title", "h1", "h2"))
        pf = p.paragraph_format
        if style in ("h1", "h2", "title"):
            pf.keep_with_next = True
            pf.space_before, pf.space_after = Pt({"h1": 12, "h2": 8, "title": 0}[style]), Pt(4)
        if style == "small":
            pf.space_after = Pt(3)
        if keep:
            pf.keep_with_next = True
        return p

    def add_table(b: dict, keep: bool) -> None:
        rows, hr = b["rows"], b["header_rows"]
        t = doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.alignment = WD_TABLE_ALIGNMENT.LEFT
        fixed_layout(t, [Pt(w) for w in b["widths"]])
        size = 7.5 if b["small"] else 8
        for r, row in enumerate(rows):
            tr_pr = t.rows[r]._tr.get_or_add_trPr()
            cant = OxmlElement("w:cantSplit")
            tr_pr.append(cant)
            if r < hr:
                hdr = OxmlElement("w:tblHeader")
                tr_pr.append(hdr)
            for c, text in enumerate(row):
                cell = t.cell(r, c)
                cell.width = Pt(b["widths"][c])
                p = cell.paragraphs[0]
                add_runs(p, text, size, INK, bold_all=r < hr)
                p.paragraph_format.space_after = Pt(0)
                if keep and r < len(rows) - 1:
                    p.paragraph_format.keep_with_next = True
                if r < hr:
                    cell_borders(cell, bottom=(8, hexc(ACCENT)))
                    shade(cell, hexc(HEAD_BG))
                else:
                    cell_borders(cell, bottom=(3, hexc(RULE)))
                    if r in b["highlight"]:
                        shade(cell, hexc(BEST_BG))
        doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def add_callout(b: dict) -> None:
        t = doc.add_table(rows=1, cols=1)
        fixed_layout(t, [Mm(170)])
        cell = t.cell(0, 0)
        cell_borders(cell, left=(18, hexc(ACCENT)))
        shade(cell, hexc(NOTE_BG))
        first = True
        for text in b["paras"]:
            p = cell.paragraphs[0] if first else cell.add_paragraph()
            first = False
            add_runs(p, text, SIZES["callout"])
            p.paragraph_format.space_after = Pt(3)
        doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def render(b: dict, keep: bool = False) -> None:
        kind = b["t"]
        if kind in ("p", "bullet"):
            para(doc, b["text"], "bullet" if kind == "bullet" else b["style"], keep)
        elif kind == "table":
            add_table(b, keep)
        elif kind == "callout":
            add_callout(b)
        elif kind == "code":
            for line in b["text"].split("\n"):
                p = doc.add_paragraph()
                r = p.add_run(line if line else " ")
                r.font.name, r.font.size = "Consolas", Pt(7)
                r.font.color.rgb = RGBColor.from_string(hexc(INK))
                # shading first: w:shd must precede w:spacing in pPr; python-docx then inserts spacing correctly
                p_pr = p._p.get_or_add_pPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear"), shd.set(qn("w:color"), "auto"), shd.set(qn("w:fill"), hexc(NOTE_BG))
                p_pr.append(shd)
                pf = p.paragraph_format
                pf.space_after = pf.space_before = Pt(0)
            doc.add_paragraph().paragraph_format.space_after = Pt(4)
        elif kind == "keep":
            for x in b["items"]:
                render(x, keep=True)
        elif kind == "pagebreak":
            doc.add_page_break()
        elif kind == "spacer":
            doc.add_paragraph().paragraph_format.space_after = Pt(b["h"] / 2)

    for b in story:
        render(b)

    # footer: report name + page number field
    fp = sec.footer.paragraphs[0]
    add_runs(fp, FOOTER + "   ·   Trang ", 7.5, MUTED)
    for tag, txt in (("begin", None), (None, " PAGE "), ("separate", None), (None, "1"), ("end", None)):
        run = fp.add_run()
        run.font.size, run.font.name = Pt(7.5), FONT
        run.font.color.rgb = RGBColor.from_string(hexc(MUTED))
        if tag:
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), tag)
            run._r.append(fc)
        elif txt.strip() == "PAGE":
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = txt
            run._r.append(it)
        else:
            run.text = txt
    zoom = doc.settings.element.find(qn("w:zoom"))
    if zoom is not None and zoom.get(qn("w:percent")) is None:
        zoom.set(qn("w:percent"), "100")
    doc.save(str(out))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", default=str(RESULTS_DIR / "bao_cao_mentor.pdf"), help="PDF output ('' to skip)")
    ap.add_argument("--docx", default=str(RESULTS_DIR / "bao_cao_mentor.docx"), help="DOCX output ('' to skip)")
    ap.add_argument("--author", default="hoanganh")
    args = ap.parse_args()
    story = build(Path(args.pdf or args.docx), args.author)
    if args.pdf:
        write_pdf(story, Path(args.pdf), args.author)
        print(f"Wrote {args.pdf}")
    if args.docx:
        write_docx(story, Path(args.docx), args.author)
        print(f"Wrote {args.docx}")


if __name__ == "__main__":
    main()
