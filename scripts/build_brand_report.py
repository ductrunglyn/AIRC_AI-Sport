#!/usr/bin/env python3
"""Build the Vietnamese brand-recognition report (DOCX and PDF) with illustrated examples.

Reads the outputs of scripts/brand_probe.py (brand_results/brands_per_video.json) and the visual
verification labels (brand_results/verification.csv), draws each illustrated detection on its source
frame, then renders the same format-neutral blocks with python-docx (DOCX) and reportlab (PDF), like
scripts/build_mentor_report.py. Outputs go to brand_results/report/ (git-ignored: the figures are
frames of the research-only videos).

Run after:  python scripts/brand_probe.py --yes
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import _bootstrap  # noqa: F401
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from bball_bench.config import PROJECT_ROOT

RES = PROJECT_ROOT / "brand_results"
FRAMES = PROJECT_ROOT / "frames" / "brand"
TITLE = "Nhận diện thương hiệu trong video thể thao bằng gpt-6-luna"
FOOTER = "Thử nghiệm nhận diện thương hiệu – gpt-6-luna trên 13 video"

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Body", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("Body-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("Body-Italic", str(FONT_DIR / "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-Bold")

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#52606d")
ACCENT = colors.HexColor("#1d4ed8")
RULE = colors.HexColor("#cbd2d9")
HEAD_BG = colors.HexColor("#e4e9f2")
NOTE_BG = colors.HexColor("#f5f7fa")
VERDICT = {  # box colour on the figures and colour of the verdict word in the captions
    "correct": ("#1a7f37", "Đúng"),
    "wrong": ("#cf222e", "Sai"),
    "unverifiable": ("#b7791f", "Không kiểm được"),
    "unidentified": ("#475569", "Không gọi được tên"),
    "missed": ("#475569", "Bỏ sót"),
}

S = {
    "title": ParagraphStyle("title", fontName="Body-Bold", fontSize=17, leading=22, textColor=INK, spaceAfter=4),
    "subtitle": ParagraphStyle("subtitle", fontName="Body", fontSize=10.5, leading=14, textColor=MUTED, spaceAfter=10),
    "h1": ParagraphStyle("h1", fontName="Body-Bold", fontSize=13, leading=17, textColor=ACCENT, spaceBefore=12, spaceAfter=5),
    "h2": ParagraphStyle("h2", fontName="Body-Bold", fontSize=10.5, leading=14, textColor=INK, spaceBefore=8, spaceAfter=3),
    "body": ParagraphStyle("body", fontName="Body", fontSize=9.2, leading=13.2, textColor=INK, spaceAfter=4),
    "bullet": ParagraphStyle("bullet", fontName="Body", fontSize=9.2, leading=13.2, textColor=INK, leftIndent=12,
                             bulletIndent=2, spaceAfter=2),
    "small": ParagraphStyle("small", fontName="Body", fontSize=7.8, leading=10.3, textColor=MUTED, spaceAfter=3),
    "cell": ParagraphStyle("cell", fontName="Body", fontSize=7.6, leading=9.8, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Body-Bold", fontSize=7.6, leading=9.8, textColor=INK),
    "cap": ParagraphStyle("cap", fontName="Body", fontSize=7.6, leading=10, textColor=INK),
    "callout": ParagraphStyle("callout", fontName="Body", fontSize=9.2, leading=13.2, textColor=INK),
}

# ---------------------------------------------------------------- illustrated examples

# (video, detection index in brands_per_video.json, note). Wrong and unverifiable cases are all shown,
# with the notes of verification.csv in Vietnamese; correct cases are a selection across object types.
CORRECT = [
    ("d4afq9", 2, "Ba sọc Adidas rõ trên giày."),
    ("cidhbc", 2, "Chữ N đỏ của New Balance trên giày. File mô tả ghi video này \"không đủ rõ\"."),
    ("ctcr7k", 1, "Swoosh xanh lá trên giày."),
    ("d4afq9", 1, "Logo Adidas trên áo AS Roma."),
    ("ctcr7k", 0, "Swoosh trắng trên áo thun đen, logo chỉ khoảng 20 pixel."),
    ("cs6inh", 11, "Chữ Emirates trên áo AC Milan; logo Puma bên cạnh cũng được báo riêng."),
    ("cvg9l7", 2, "Băng rôn OBL treo trong sân, thương hiệu file mô tả nêu tên."),
    ("c5m6nb", 4, "Chữ Spalding trên quả bóng màu tím vàng của Lakers."),
]
WRONG_NOTE = {
    ("cq65de", 6): "Biển ghi Skyhawks, không phải Skechers.",
    ("ch0h30", 16): "Thấy swoosh đỏ: giày Nike, không phải New Balance.",
    ("ch0h30", 18): "Bóng in \"Wil…\" và logo FIBA: Wilson, không phải Spalding.",
    ("d44ar8", 5): "Giày đỏ có ba sọc trắng: Adidas, không phải Nike.",
    ("d9urcu", 3): "Giày đỏ có ba sọc trắng: Adidas, không phải Nike.",
}
UNVERIFIABLE_NOTE = {
    ("ch0h30", 17): "Giày cổ cao màu trắng, chỉ thấy một đường cong ở đế, không rõ swoosh.",
    ("ci5g55", 6): "Giày màu be, swoosh không đọc được.",
    ("co9tos", 4): "Chữ trên sticker không đọc được.",
    ("co9tos", 5): "Giày quá mờ.",
    ("cs6inh", 14): "Model không trả khung toạ độ. Của MSC chỉ thấy chữ \"SC\" ở mép băng rôn (khung nét đứt).",
    ("cs6inh", 15): "Không thấy swoosh trên giày trong vùng cắt.",
    ("cvg9l7", 5): "Khung toạ độ chỉ vào sàn; không thấy swoosh trên quần.",
    ("d44ar8", 4): "Logo quá nhỏ; trông giống Erreà hơn Kappa.",
}
REVIEWER_BOX = {("cs6inh", 14): (320, 418, 354, 450)}  # illustrated detections the model returned without a box
# (video, index in unidentified_marks, note): logos the model saw but listed as not identifiable
UNIDENTIFIED = [
    ("cidhbc", 0, "Miếng dán LFP (LaLiga) trên tay áo Real Madrid. Phóng to đọc được chữ LFP."),
    ("ch0h30", 1, "Nhãn FIBA Europe Cup trên bảng rổ. Phóng to đọc được chữ."),
    ("ci5g55", 0, "Chữ trên các quả bóng ở giá, quá nhỏ để đọc."),
    ("d9urcu", 0, "Biểu tượng xanh đậm trên ngực áo, không xác định được."),
    ("cvg9l7", 2, "Biểu tượng lớn giữa sân, không có chữ để đọc."),
]
# (video, time, box drawn by the reviewer, note): logos the model did not mention at all
MISSED = [
    ("cidhbc", 0, (62, 884, 168, 944),
     "Logo Adidas trên đôi tất trắng không được nêu. Thương hiệu Adidas vẫn có trong kết quả nhờ chiếc quần ở giây 61."),
]

CATEGORY_VI = {"venue_signage": "Biển quảng cáo, sân", "apparel": "Quần áo", "footwear": "Giày",
               "kit_sponsor": "Nhà tài trợ trên áo", "club_or_team": "Câu lạc bộ, đội", "ball": "Bóng",
               "equipment": "Dụng cụ (rổ, bảng rổ)", "platform_overlay": "Watermark, tên tài khoản",
               "onscreen_graphic": "Đồ hoạ trên màn hình", "other": "Khác"}

# Context and reference columns of the per-video table (the reference column quotes AI video analysis.docx).
VIDEO_ROWS = [
    ("c5m6nb", "Bóng rổ, phố đi bộ", "Kenzo, The North Face, Nike (tất), bóng Spalding với logo Lakers, bảng rổ Kipsta, "
     "biển Zara, Etam, Minelli", "–", "Hãng của rổ có thể nhận ra (72 %)"),
    ("cq65de", "Bóng rổ, nhà thi đấu", "Cap City Basketball, NÜTRL, Pepsi", "Sai: \"Skechers\" (biển ghi Skyhawks)",
     "Logo trong sân, không chắc hãng (76 %)"),
    ("ch0h30", "Bóng rổ, nhà thi đấu FC Porto", "Bordisport, FC Porto, BOXPT, Fidelidade, Derichebourg, Earth Containers, "
     "bóng Wilson, giày Adidas", "Sai: giày \"New Balance\" (là Nike), bóng \"Spalding\" (là Wilson). "
     "Không kiểm được: giày Nike", "Logo trên áo và trong sân (81 %)"),
    ("ci5g55", "Bóng rổ, phòng tập", "Bóng Molten, mũ Nike, giày Adidas, áo Warriors", "Không kiểm được: giày Nike",
     "Có thể có logo trên áo (68 %)"),
    ("co9tos", "Bóng rổ 1-đấu-1 ngoài trời", "Jordan, Nike (quần)", "Không kiểm được: sticker Converse, giày Nike",
     "Giày xanh lá có thể nhận ra (61 %)"),
    ("cvg9l7", "Bóng rổ, ném tính giờ", "OBL, bảng rổ Gared, giày Nike", "Không kiểm được: Nike trên quần",
     "OBL rõ (82 %)"),
    ("ctcr7k", "Bóng rổ, hai quả bóng", "Áo Nike, giày Nike", "–", "Không đủ rõ"),
    ("d4afq9", "Tâng bóng tennis, tiệm cắt tóc", "AS Roma, Toyota, áo Adidas, giày Adidas", "–",
     "AS Roma, Adidas, Toyota; giày không rõ"),
    ("d44ar8", "Đa môn, sân cỏ", "Betsson, giày Adidas, bóng Tarmak", "Sai: giày \"Nike\" (là Adidas). "
     "Không kiểm được: quần Kappa (giống Erreà)", "Betsson"),
    ("d61mb0", "Bóng đá, chạm bóng và sút", "Real Madrid, Emirates, Adidas", "–", "Áo \"Ronaldo 7\", đội và hãng 86 %"),
    ("d9urcu", "Bóng đá, chuỗi kỹ thuật", "Quần Adidas", "Sai: giày \"Nike\" (là Adidas)", "Logo trên áo (79 %)"),
    ("cs6inh", "Tâng bóng, sân tập AC Milan", "AC Milan, Puma, Emirates, eFootball, Konami, Adidas, bwin, Opel, BMW, "
     "Banco BPM, Kumho Tire, Corpay, Socios.com, SNAI, Clivet", "Không kiểm được: MSC, giày Nike",
     "AC Milan, Emirates, Puma"),
    ("cidhbc", "Bóng đá, sút có thủ môn", "Liverpool, Standard Chartered, áo Nike, giày Nike, giày New Balance, "
     "quần Adidas, Emirates", "–", "Không đủ rõ"),
]


def short(video_id: str) -> str:
    return video_id[12:18]


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Data:
    def __init__(self) -> None:
        self.run = json.loads((RES / "brands_per_video.json").read_text())
        self.videos = {short(k): (k, v) for k, v in self.run["videos"].items()}
        with open(RES / "verification.csv", newline="") as f:
            self.rows = list(csv.DictReader(f))
        self.real = [r for r in self.rows if r["category"] != "platform_overlay"]

    def brand(self, vid: str, idx: int) -> dict:
        return self.videos[vid][1]["brands"][idx]

    def verdict(self, vid: str, idx: int) -> str:
        return next(r["verdict"] for r in self.rows if r["video"] == vid and int(r["idx"]) == idx)

    def frame(self, vid: str, t: float) -> tuple[Image.Image, float]:
        video_id = self.videos[vid][0]
        index = json.loads(next((FRAMES / video_id).glob("*/index.json")).read_text())
        fr = min(index["frames"], key=lambda f: abs(f["timestamp_seconds"] - t))
        return Image.open(FRAMES / video_id / index["config_key"] / fr["path"]).convert("RGB"), fr["timestamp_seconds"]


# ---------------------------------------------------------------- figures

THUMB_H, ZOOM_W, GAP = 840, 600, 16  # composite: whole frame (left) + zoomed region (right), pixels


def _rect(draw: ImageDraw.ImageDraw, box, color: str, width: int, dashed: bool = False) -> None:
    x0, y0, x1, y1 = box
    if not dashed:
        draw.rectangle(box, outline=color, width=width)
        return
    dash = 4 * width
    for a, b, horizontal, fixed in ((x0, x1, True, y0), (x0, x1, True, y1), (y0, y1, False, x0), (y0, y1, False, x1)):
        p = a
        while p < b:
            q = min(p + dash, b)
            seg = (p, fixed, q, fixed) if horizontal else (fixed, p, fixed, q)
            draw.line(seg, fill=color, width=width)
            p += 2 * dash


def composite(img: Image.Image, box, color: str, out: Path, dashed: bool = False) -> None:
    """Whole frame with the box, next to an enlarged region around it (box drawn in both)."""
    w, h = img.size
    x0, y0, x1, y1 = box
    aspect = ZOOM_W / THUMB_H
    hw = max((x1 - x0) / 2 + 45, ((y1 - y0) / 2 + 45) * aspect, 75)
    hh = hw / aspect
    if 2 * hh > h:  # very large boxes: show as much of the frame as fits the aspect
        hh, hw = h / 2, h / 2 * aspect
    cx = min(max((x0 + x1) / 2, hw), w - hw)
    cy = min(max((y0 + y1) / 2, hh), h - hh)
    region = (cx - hw, cy - hh, cx + hw, cy + hh)

    s = THUMB_H / h
    thumb = img.resize((round(w * s), THUMB_H), Image.LANCZOS)
    d = ImageDraw.Draw(thumb)
    d.rectangle([v * s for v in region], outline="#ffffff", width=2)
    _rect(d, [v * s for v in box], color, 5, dashed)

    zoom = img.crop(tuple(round(v) for v in region)).resize((ZOOM_W, THUMB_H), Image.LANCZOS)
    z = ZOOM_W / (region[2] - region[0])
    zb = [(x0 - region[0]) * z, (y0 - region[1]) * z, (x1 - region[0]) * z, (y1 - region[1]) * z]
    _rect(ImageDraw.Draw(zoom), zb, color, 5, dashed)

    canvas = Image.new("RGB", (thumb.width + GAP + ZOOM_W, THUMB_H), "white")
    canvas.paste(thumb, (0, 0))
    canvas.paste(zoom, (thumb.width + GAP, 0))
    canvas.save(out, quality=88)


def fig(path: Path, verdict: str, head: str, where: str, note: str) -> dict:
    return {"path": path, "verdict": verdict, "head": head, "where": where, "note": note}


def make_figures(data: Data, out_dir: Path) -> dict[str, list[dict]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    conf_vi = {"high": "high", "medium": "medium", "low": "low"}

    def detection(vid: str, idx: int, note: str) -> dict:
        b = data.brand(vid, idx)
        verdict = data.verdict(vid, idx)
        img, ts = data.frame(vid, b["best_frame_seconds"])
        path = out_dir / f"{vid}_{idx:02d}_{verdict}.jpg"
        box = b["box_in_best_frame"]
        composite(img, box or REVIEWER_BOX[(vid, idx)], VERDICT[verdict][0], path, dashed=box is None)
        head = f"{b['brand']} · {CATEGORY_VI[b['category']].lower()} · {conf_vi[b['confidence']]}"
        return fig(path, verdict, head, f"{vid}, giây {ts:g}", note)

    wrong = [k for k, _ in WRONG_NOTE.items()]
    unver = [k for k, _ in UNVERIFIABLE_NOTE.items()]
    assert sorted(wrong) == sorted((r["video"], int(r["idx"])) for r in data.rows if r["verdict"] == "wrong")
    assert sorted(unver) == sorted((r["video"], int(r["idx"])) for r in data.rows if r["verdict"] == "unverifiable")
    figs = {
        "correct": [detection(v, i, n) for v, i, n in CORRECT],
        "wrong": [detection(v, i, WRONG_NOTE[(v, i)]) for v, i in wrong],
        "unverifiable": [detection(v, i, UNVERIFIABLE_NOTE[(v, i)]) for v, i in unver],
        "unrecognized": [],
    }
    assert all(f["verdict"] == "correct" for f in figs["correct"])
    for vid, j, note in UNIDENTIFIED:
        m = data.videos[vid][1]["unidentified_marks"][j]
        img, ts = data.frame(vid, m["best_frame_seconds"])
        path = out_dir / f"{vid}_u{j}_unidentified.jpg"
        composite(img, m["box_in_best_frame"], VERDICT["unidentified"][0], path)
        figs["unrecognized"].append(fig(path, "unidentified", "Model ghi: logo không nhận ra", f"{vid}, giây {ts:g}", note))
    for vid, t, box, note in MISSED:
        img, ts = data.frame(vid, t)
        path = out_dir / f"{vid}_missed_t{t:g}.jpg"
        composite(img, box, VERDICT["missed"][0], path, dashed=True)
        figs["unrecognized"].append(fig(path, "missed", "Model không nêu", f"{vid}, giây {ts:g}", note))
    return figs


# ---------------------------------------------------------------- report content (format-neutral blocks)
# Text may contain <b>...</b>. Table widths are in millimetres.

def P(text: str, style: str = "body") -> dict:
    return {"t": "p", "style": style, "text": text}


def bullets(items: list[str]) -> list[dict]:
    return [{"t": "bullet", "text": t} for t in items]


def table(rows: list[list], widths: list[float]) -> dict:
    return {"t": "table", "rows": [[str(c) for c in r] for r in rows], "widths": widths}


def figures(items: list[dict]) -> dict:
    return {"t": "figures", "items": items}


def callout(paragraphs: list[str]) -> dict:
    return {"t": "callout", "paras": paragraphs}


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f} %"


def usd(x: float, digits: int = 4) -> str:
    return f"${x:.{digits}f}".replace(".", ",")


def build(data: Data, figs: dict[str, list[dict]]) -> list[dict]:
    real = data.real
    count = Counter(r["verdict"] for r in real)
    ok, bad, unk = count["correct"], count["wrong"], count["unverifiable"]
    shoes = Counter(r["verdict"] for r in real if r["category"] == "footwear")
    by_conf = {c: Counter(r["verdict"] for r in real if r["confidence"] == c) for c in ("high", "medium", "low")}
    overlays = [r for r in data.rows if r["category"] == "platform_overlay"]
    distinct = {norm(r["brand"]) for r in real if r["verdict"] == "correct"}
    usage = [v["usage"] for _, v in data.videos.values()]
    cost = sum(u["cost_usd"] for u in usage)
    tok_in, tok_out = sum(u["input_tokens"] for u in usage), sum(u["output_tokens"] for u in usage)
    tok_reason = sum(u["reasoning_tokens"] for u in usage)
    requests, latency = sum(u["requests"] for u in usage), sum(u["latency_s"] for u in usage)
    frames = sum(v["frames_sent"] for _, v in data.videos.values())
    duration = sum(v["duration_seconds"] for _, v in data.videos.values())
    n_unidentified = sum(len(v["unidentified_marks"]) for _, v in data.videos.values())
    n = len(data.videos)

    story: list[dict] = [
        P(TITLE, "title"),
        P(f"Thử nghiệm trên {n} video của dự án JD26_AI-Sport · 27/10/2026", "subtitle"),
        P("Tóm tắt", "h1"),
        callout([
            f"gpt-6-luna nhận ra được thương hiệu nổi tiếng trong cả {n} video: <b>{ok}/{ok + bad} phát hiện kiểm được là "
            f"đúng ({pct(ok, ok + bad)})</b>. Điểm yếu đáng kể duy nhất là giày: {shoes['correct']}/"
            f"{shoes['correct'] + shoes['wrong']} đúng, {shoes['wrong']} lần nhầm hãng.",
        ]),
        *bullets([
            f"<b>Độ phủ:</b> {len(real)} phát hiện thương hiệu thật (chưa tính {len(overlays)} watermark và tên tài khoản "
            f"của nền tảng), {len(distinct)} thương hiệu đúng khác nhau. Cả 8 thương hiệu được nêu tên trong file mô tả "
            "đều được tìm thấy: OBL, AS Roma, Adidas, Toyota, Betsson, AC Milan, Emirates, Puma.",
            "<b>Nhiều hơn file mô tả:</b> ở 2 video file mô tả ghi \"không đủ rõ\", model vẫn tìm đúng 9 thương hiệu, "
            "ví dụ Liverpool, Standard Chartered, giày New Balance, áo Nike.",
            "<b>Nike và Adidas:</b> Adidas trên giày và quần áo không báo sai lần nào. Giày \"Nike\" là chỗ sai nhiều "
            "nhất: 2 đôi thực ra là Adidas ba sọc, 4 đôi không thấy rõ swoosh.",
            f"<b>Độ tin cậy có ý nghĩa:</b> mọi phát hiện mức high kiểm được đều đúng ({by_conf['high']['correct']}/"
            f"{by_conf['high']['correct'] + by_conf['high']['wrong']}); mức medium chỉ đúng {by_conf['medium']['correct']}/"
            f"{by_conf['medium']['correct'] + by_conf['medium']['wrong']}, và cả {bad} lỗi đều nằm ở mức này.",
            f"<b>Không nhận diện được:</b> model tự ghi {n_unidentified} logo \"thấy nhưng không nhận ra\"; ít nhất 2 trong "
            "số đó đọc được khi phóng to (LFP, FIBA Europe Cup). Một logo bị bỏ sót hẳn: tất Adidas ở video cidhbc.",
            f"<b>Chi phí:</b> {usd(cost, 3)} cho {n} video, khoảng {usd(cost / n)} mỗi video.",
        ]),

        P("Mục tiêu và phạm vi", "h1"),
        P("Câu hỏi: gpt-6-luna có nhận ra các thương hiệu nổi tiếng xuất hiện trong video thử thách (giày Nike, đồ tập "
          "Adidas, áo đấu câu lạc bộ, nhà tài trợ) không, đúng đến mức nào và tốn bao nhiêu."),
        *bullets([
            "<b>Model:</b> gpt-6-luna (OpenAI), model đứng đầu báo cáo mentor trên 13 video (F1 phát hiện cú dứt điểm "
            "0,96, vào/trượt 89 %). Không thử model khác.",
            f"<b>Dữ liệu:</b> {n} video của dự án JD26_AI-Sport, tổng {duration:.0f} s, khung dọc 576×1024.",
            "<b>Tham chiếu:</b> chưa có ground truth thương hiệu do người kiểm chứng. Mục Brand recognition trong file "
            "mô tả AI video analysis.docx được dùng làm tham chiếu ban đầu.",
        ]),

        P("Phương pháp", "h1"),
        *bullets([
            f"<b>Lấy frame:</b> mỗi giây 1 frame, giữ nguyên độ phân giải gốc 576×1024, bỏ frame gần trùng. Tổng "
            f"{frames} frame cho {n} video.",
            f"<b>Gọi API:</b> gpt-6-luna qua OpenAI Chat Completions, ảnh gửi với detail=high, mỗi request tối đa "
            f"{data.run['chunk_frames']} frame có nhãn thời gian. Tổng {requests} request.",
            "<b>Prompt:</b> liệt kê mọi thương hiệu, câu lạc bộ hoặc nhà tài trợ thực sự nhìn thấy; cấm suy đoán từ "
            "màu sắc hay kiểu dáng. Mỗi phát hiện ghi loại vật thể (giày, quần áo, bóng, sân…), dấu hiệu nhìn thấy, các "
            "mốc thời gian, khung toạ độ và độ tin cậy. Logo thấy nhưng không nhận ra được ghi riêng.",
            "<b>Gộp:</b> kết quả các request của cùng video được gộp theo (thương hiệu, loại vật thể).",
            "<b>Kiểm chứng:</b> mỗi phát hiện được cắt từ frame gốc theo khung toạ độ và kiểm bằng mắt (do Claude thực "
            "hiện, chưa có người kiểm lại), đồng thời đối chiếu với các thương hiệu được nêu tên trong file mô tả.",
        ]),
        P("Script: scripts/brand_probe.py (gọi API) và scripts/build_brand_report.py (báo cáo này); kết quả thô, nhãn "
          "kiểm chứng và ảnh cắt ở brand_results/.", "small"),

        P("Kết quả theo video", "h1"),
        P(f"Trên {n} video, model báo đúng {ok} trong {len(real)} phát hiện; {bad} sai đều là nhầm tên hãng, {unk} không "
          f"kiểm được vì logo quá nhỏ, mờ hoặc khung toạ độ lệch. Số đếm không tính watermark TikTok, Instagram và tên "
          f"tài khoản; {len(overlays)} mục này đều đúng."),
    ]
    rows = [["Video", "Bối cảnh", "Đúng / báo", "Thương hiệu đúng", "Sai hoặc không kiểm được", "File mô tả ghi"]]
    for vid, ctx, good, issues, ref in VIDEO_ROWS:
        vr = [r for r in real if r["video"] == vid]
        rows.append([vid, ctx, f"{sum(r['verdict'] == 'correct' for r in vr)} / {len(vr)}", good, issues, ref])
    story.append(table(rows, [15, 27, 14, 48, 38, 28]))

    story.append(P("Theo loại vật thể và độ tin cậy", "h1"))
    cats = Counter(r["category"] for r in real)
    rows = [["Loại vật thể", "Đúng", "Sai", "Không kiểm được", "Đúng / kiểm được"]]
    for c, _ in cats.most_common():
        k = Counter(r["verdict"] for r in real if r["category"] == c)
        rows.append([CATEGORY_VI[c], k["correct"], k["wrong"], k["unverifiable"],
                     f"{k['correct']}/{k['correct'] + k['wrong']} ({pct(k['correct'], k['correct'] + k['wrong'])})"])
    rows.append(["Tổng", ok, bad, unk, f"{ok}/{ok + bad} ({pct(ok, ok + bad)})"])
    story.append(table(rows, [52, 22, 22, 32, 42]))
    rows = [["Độ tin cậy model tự báo", "Đúng", "Sai", "Không kiểm được", "Đúng / kiểm được"]]
    for c, k in by_conf.items():
        rows.append([c, k["correct"], k["wrong"], k["unverifiable"],
                     f"{k['correct']}/{k['correct'] + k['wrong']}" if k["correct"] + k["wrong"] else "–"])
    story.append(table(rows, [52, 22, 22, 32, 42]))
    story.append(P("Mọi lỗi đều là nhầm tên hãng khi logo chỉ vài chục pixel: ba sọc Adidas trên giày đỏ bị gọi là Nike, "
                   "một swoosh Nike bị gọi là New Balance. Logo câu lạc bộ, nhà tài trợ và chữ in lớn trên áo không sai "
                   "lần nào."))

    illustrations = [  # placed after the text sections
        {"t": "pagebreak"},
        P("Hình minh hoạ", "h1"),
        P("Mỗi hình gồm frame gốc (trái) và vùng phóng to (phải); khung trắng trên frame gốc đánh dấu vùng được phóng to. "
          "Khung màu liền là khung toạ độ model trả về, khung nét đứt do người kiểm (Claude) vẽ. Màu khung: "
          "<b>xanh lá</b> đúng, <b>đỏ</b> sai, <b>vàng</b> không kiểm được, <b>xám</b> không nhận diện được. Dòng đầu "
          "của chú thích là điều model báo (thương hiệu · loại vật thể · độ tin cậy)."),
        P(f"Nhận diện đúng ({len(figs['correct'])} trong {ok} phát hiện đúng)", "h2"),
        P("Chọn đủ các loại vật thể, ưu tiên giày và quần áo Nike, Adidas."),
        figures(figs["correct"]),
        P(f"Nhận diện sai (cả {len(figs['wrong'])} trường hợp)", "h2"),
        P("Cả 5 lỗi đều ở mức medium; 4 trong 5 là giày hoặc bóng, nơi logo chỉ vài chục pixel."),
        figures(figs["wrong"]),
        P(f"Không kiểm được (cả {len(figs['unverifiable'])} trường hợp)", "h2"),
        P("Model nêu một thương hiệu nhưng ảnh không đủ rõ để xác nhận hay bác bỏ. Không tính vào tỷ lệ đúng."),
        figures(figs["unverifiable"]),
        P("Không nhận diện được", "h2"),
        P(f"Model ghi {n_unidentified} logo vào mục \"thấy nhưng không nhận ra\". 5 hình đầu là ví dụ: phần lớn thật sự "
          "không đọc được, nhưng LFP và FIBA Europe Cup đọc được khi phóng to. Hình cuối là logo model không nhắc tới."),
        figures(figs["unrecognized"]),
    ]
    story += [
        P("Chi phí và thời gian", "h1"),
        P(f"Cả {n} video tốn {usd(cost, 3)}, tức khoảng {usd(cost / n)} mỗi video hay {usd(cost / duration * 60)} mỗi phút "
          "video. Mức này rẻ hơn khoảng 3 lần so với pipeline phát hiện cú ném (khoảng $0,022 mỗi video)."),
        *bullets([
            f"{requests} request, {frames} frame; {tok_in / 1000:.0f} nghìn token vào (khoảng {tok_in / frames:.0f} token "
            f"mỗi frame ở detail=high), {tok_out / 1000:.0f} nghìn token ra ({tok_reason / 1000:.0f} nghìn là token suy "
            "luận).",
            f"Tổng thời gian chờ API {latency / 60:.0f} phút khi chạy tuần tự, trung bình {latency / requests:.0f} s mỗi "
            "request.",
            "Giá theo config/pricing.yaml của dự án (gpt-6-luna: $0,10 mỗi 1M token vào, $0,50 mỗi 1M token ra, kiểm "
            "17/10/2026). Đây là ước tính từ token, không phải hoá đơn.",
        ]),

        P("Hạn chế và khuyến nghị", "h1"),
        P("Kết quả đủ để dùng gpt-6-luna nhận diện áo đấu, nhà tài trợ và biển quảng cáo; với giày cần thêm bước xác "
          "minh."),
        P("<b>Hạn chế</b>"),
        *bullets([
            "Kiểm chứng do Claude nhìn ảnh cắt, chưa có người kiểm lại. Mục Hình minh hoạ ở cuối báo cáo có đủ mọi "
            "trường hợp sai và không kiểm được để kiểm lại nhanh.",
            "Mới đo độ chính xác của phát hiện. Tỷ lệ bỏ sót chỉ đối chiếu được với 8 thương hiệu nêu tên trong file mô "
            "tả; một lần bỏ sót thấy được là tất Adidas ở video cidhbc.",
            "Video 576×1024, logo trên giày chỉ vài chục pixel; chạy một lần, model không tất định.",
        ]),
        P("<b>Khuyến nghị</b>"),
        *bullets([
            "Tự động nhận các phát hiện mức high. Phát hiện mức medium (nhất là giày) và các logo model ghi là không nhận "
            "ra đưa qua bước xác minh: cắt ảnh theo khung toạ độ và hỏi lại model với ảnh phóng to, hoặc cho người duyệt.",
            "Chuẩn hoá tên trước khi đếm (NÜTRL và NUTRL, Earth và Earth Containers).",
            "Nếu cần đo bỏ sót, tạo ground truth thương hiệu do người gán nhãn cho 13 video.",
        ]),
    ]
    return story + illustrations


# ---------------------------------------------------------------- PDF renderer (reportlab)

FIG_W_MM = 80  # figure width in a 2-column grid (content width 170 mm)


def _hex(c) -> str:
    return c.hexval()[2:].upper()


def _caption(f: dict) -> list[str]:
    color, word = VERDICT[f["verdict"]]
    return [f"<b>{f['head']}</b>", f"{f['where']}. <font color='{color}'><b>{word}:</b></font> {f['note']}"]


def write_pdf(story: list[dict], out: Path, author: str) -> None:
    flow = []
    for b in story:
        kind = b["t"]
        if kind == "p":
            flow.append(Paragraph(b["text"], S[b["style"]]))
        elif kind == "bullet":
            flow.append(Paragraph(b["text"], S["bullet"], bulletText="•"))
        elif kind == "callout":
            t = Table([[[Paragraph(x, S["callout"]) for x in b["paras"]]]], colWidths=[170 * mm], hAlign="LEFT")
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NOTE_BG), ("LINEBEFORE", (0, 0), (0, -1), 2.5, ACCENT),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                                   ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
            flow += [t, Spacer(1, 6)]
        elif kind == "table":
            data = [[Paragraph(c, S["cellb" if r == 0 else "cell"]) for c in row] for r, row in enumerate(b["rows"])]
            t = Table(data, colWidths=[w * mm for w in b["widths"]], repeatRows=1, hAlign="LEFT")
            t.setStyle(TableStyle([
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT)]))
            flow += [t, Spacer(1, 8)]
        elif kind == "figures":
            cells = []
            for f in b["items"]:
                w, h = Image.open(f["path"]).size
                cells.append([RLImage(str(f["path"]), width=FIG_W_MM * mm, height=FIG_W_MM * mm * h / w), Spacer(1, 3),
                              *[Paragraph(x, S["cap"]) for x in _caption(f)]])
            if len(cells) % 2:
                cells.append("")
            t = Table([cells[i:i + 2] for i in range(0, len(cells), 2)], colWidths=[85 * mm, 85 * mm], hAlign="LEFT")
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 2),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
            flow.append(t)
        elif kind == "pagebreak":
            flow.append(PageBreak())
    kept, i = [], 0  # keep each heading with the flowable after it
    while i < len(flow):
        heading = isinstance(flow[i], Paragraph) and flow[i].style.name in ("h1", "h2") and i + 1 < len(flow)
        kept.append(KeepTogether(flow[i:i + 2]) if heading else flow[i])
        i += 2 if heading else 1

    def on_page(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Body", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 12 * mm, FOOTER)
        canvas.drawRightString(190 * mm, 12 * mm, f"Trang {doc.page}")
        canvas.setStrokeColor(RULE)
        canvas.line(20 * mm, 15 * mm, 190 * mm, 15 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=20 * mm, title=TITLE, author=author)
    doc.build(kept, onFirstPage=on_page, onLaterPages=on_page)


# ---------------------------------------------------------------- DOCX renderer (python-docx)

def write_docx(story: list[dict], out: Path, author: str) -> None:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    FONT = "Arial"
    SIZES = {"title": 17, "subtitle": 10.5, "h1": 13, "h2": 10.5, "body": 10, "bullet": 10, "small": 8, "callout": 10}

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
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear"), shd.set(qn("w:color"), "auto"), shd.set(qn("w:fill"), fill)
        cell._tc.get_or_add_tcPr().append(shd)

    def cell_borders(cell, **edges: tuple[int, str]) -> None:
        borders = OxmlElement("w:tcBorders")
        for edge in ("top", "left", "bottom", "right"):
            el = OxmlElement(f"w:{edge}")
            if edge in edges:
                size, color = edges[edge]
                el.set(qn("w:val"), "single"), el.set(qn("w:sz"), str(size)), el.set(qn("w:color"), color)
            else:
                el.set(qn("w:val"), "nil")
            borders.append(el)
        cell._tc.get_or_add_tcPr().append(borders)

    def fixed_layout(t, widths) -> None:
        t.autofit = False
        for i, w in enumerate(widths):
            t.columns[i].width = w
            for cell in t.columns[i].cells:
                cell.width = w

    def no_split(row) -> None:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))

    def add_runs(par, text: str, size: float, color: str = _hex(INK), bold_all: bool = False) -> None:
        bold, fcolor = False, None
        for tok in re.split(r"(</?b>|<font color='#[0-9a-fA-F]{6}'>|</font>)", text):
            if tok in ("<b>", "</b>"):
                bold = tok == "<b>"
                continue
            if tok.startswith("<font"):
                fcolor = tok[-8:-2]
                continue
            if tok == "</font>":
                fcolor = None
                continue
            if not tok:
                continue
            r = par.add_run(tok)
            r.bold = bold or bold_all
            r.font.size, r.font.name = Pt(size), FONT
            r.font.color.rgb = RGBColor.from_string((fcolor or color).upper())

    def para(container, text: str, style: str):
        p = container.add_paragraph(style="List Bullet" if style == "bullet" else None)
        color = {"subtitle": MUTED, "h1": ACCENT, "small": MUTED}.get(style, INK)
        add_runs(p, text, SIZES.get(style, 10), _hex(color), bold_all=style in ("title", "h1", "h2"))
        pf = p.paragraph_format
        if style in ("h1", "h2", "title"):
            pf.keep_with_next = True
            pf.space_before, pf.space_after = Pt({"h1": 12, "h2": 8, "title": 0}[style]), Pt(4)
        if style == "small":
            pf.space_after = Pt(3)
        return p

    def add_table(b: dict) -> None:
        rows = b["rows"]
        t = doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.alignment = WD_TABLE_ALIGNMENT.LEFT
        fixed_layout(t, [Mm(w) for w in b["widths"]])
        for r, row in enumerate(rows):
            no_split(t.rows[r])
            if r == 0:
                t.rows[r]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            for c, text in enumerate(row):
                cell = t.cell(r, c)
                p = cell.paragraphs[0]
                add_runs(p, text, 8, bold_all=r == 0)
                p.paragraph_format.space_after = Pt(0)
                if r == 0:
                    cell_borders(cell, bottom=(8, _hex(ACCENT)))
                    shade(cell, _hex(HEAD_BG))
                else:
                    cell_borders(cell, bottom=(3, _hex(RULE)))
        doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def add_callout(b: dict) -> None:
        t = doc.add_table(rows=1, cols=1)
        fixed_layout(t, [Mm(170)])
        cell = t.cell(0, 0)
        cell_borders(cell, left=(18, _hex(ACCENT)))
        shade(cell, _hex(NOTE_BG))
        for i, text in enumerate(b["paras"]):
            p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
            add_runs(p, text, SIZES["callout"])
            p.paragraph_format.space_after = Pt(3)
        doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def add_figures(b: dict) -> None:
        items = b["items"]
        t = doc.add_table(rows=(len(items) + 1) // 2, cols=2)
        fixed_layout(t, [Mm(85), Mm(85)])
        for i, f in enumerate(items):
            cell = t.cell(i // 2, i % 2)
            cell_borders(cell)
            p = cell.paragraphs[0]
            p.add_run().add_picture(str(f["path"]), width=Mm(FIG_W_MM))
            p.paragraph_format.space_after = Pt(2)
            for text in _caption(f):
                cp = cell.add_paragraph()
                add_runs(cp, text, 8)
                cp.paragraph_format.space_after = Pt(0)
            cell.paragraphs[-1].paragraph_format.space_after = Pt(8)
        for row in t.rows:
            no_split(row)
        if len(items) % 2:
            cell_borders(t.cell(len(items) // 2, 1))
        doc.add_paragraph().paragraph_format.space_after = Pt(2)

    for b in story:
        kind = b["t"]
        if kind in ("p", "bullet"):
            para(doc, b["text"], "bullet" if kind == "bullet" else b["style"])
        elif kind == "table":
            add_table(b)
        elif kind == "callout":
            add_callout(b)
        elif kind == "figures":
            add_figures(b)
        elif kind == "pagebreak":
            doc.add_page_break()

    fp = sec.footer.paragraphs[0]
    add_runs(fp, FOOTER + "   ·   Trang ", 7.5, _hex(MUTED))
    for tag, txt in (("begin", None), (None, " PAGE "), ("separate", None), (None, "1"), ("end", None)):
        run = fp.add_run()
        run.font.size, run.font.name = Pt(7.5), FONT
        run.font.color.rgb = RGBColor.from_string(_hex(MUTED))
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
    out_dir = RES / "report"
    ap.add_argument("--docx", default=str(out_dir / "bao_cao_thuong_hieu.docx"), help="DOCX output ('' to skip)")
    ap.add_argument("--pdf", default=str(out_dir / "bao_cao_thuong_hieu.pdf"), help="PDF output ('' to skip)")
    ap.add_argument("--author", default="ductrunglyn")
    args = ap.parse_args()
    data = Data()
    figs = make_figures(data, out_dir / "figures")
    story = build(data, figs)
    if args.docx:
        write_docx(story, Path(args.docx), args.author)
        print(f"Wrote {args.docx}")
    if args.pdf:
        write_pdf(story, Path(args.pdf), args.author)
        print(f"Wrote {args.pdf}")


if __name__ == "__main__":
    main()
