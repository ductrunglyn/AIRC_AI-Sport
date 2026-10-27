# Data hosted on Google Drive

Folder: https://drive.google.com/drive/folders/1gJgbjkjKQF-UM6atrqJQzI0MP8EA_PiE?usp=drive_link

The GitHub repository holds the code and ground-truth annotations. This folder contains what is deliberately NOT in the repository.

| Folder | Contents |
|---|---|
| `videos/` | The 13 source videos (727.3 s, 576x1024, ~30 fps) + `SHA256SUMS.txt`. Copy them into the repository root unchanged; annotations reference them by SHA-256. |
| `benchmark_results/` | Reports, metrics, predictions, usage and `cache/` (86 cached API responses). Copy to `benchmark_results/` in the project root. |
| `ground_truth/` | `annotations/` (13 label files) and `manifest.json`. Copy to `ground_truth/` in the project root. |
| `bao_cao_mentor.docx` | Mentor report (Vietnamese). |

**Model weights:** none. The project calls hosted models (OpenAI gpt-6-luna / GPT-5-mini, Google Gemini 3.5 Flash-Lite)
through their APIs; no local model or weight file is used.

**Regenerable, not included:** `frames/` (342 MB of extracted frames – recreate with `scripts/extract_frames.py` and
the benchmark runner) and `.venv/` (659 MB, not portable – recreate from `requirements.lock.txt`).

## Videos

| File | Duration (s) | Frames | Size (MB) |
|---|---|---|---|
| v09044g40000c5m6nbrc77ud9rlcedv0.MP4 | 37.4 | 1123 | 11.5 |
| v09044g40000cq65denog65jhcgk22sg.MP4 | 32.2 | 966 | 6.0 |
| v0f044gc0000ch0h30jc77u3rqs89t00.MP4 | 90.1 | 2703 | 16.1 |
| v0f044gc0000ci5g55rc77u58d6e9evg.MP4 | 82.5 | 2474 | 8.5 |
| v0f044gc0000cidhbcbc77u2orus7psg.MP4 | 83.2 | 2497 | 24.3 |
| v0f044gc0000co9tos7og65hojegei6g.MP4 | 93.7 | 2812 | 23.9 |
| v0f044gc0000cs6inh7og65j0vm10l40.MP4 | 68.1 | 2042 | 15.0 |
| v15044gf0000cvg9l7fog65iptvclogg.MP4 | 48.3 | 1449 | 7.0 |
| v24044gl0000ctcr7kfog65sa9b0c0n0.MP4 | 15.1 | 453 | 1.2 |
| v24044gl0000d44ar8vog65ie7v4hucg.MP4 | 78.6 | 2358 | 17.1 |
| v24044gl0000d4afq9nog65rl2dka06g.MP4 | 44.7 | 1341 | 6.7 |
| v24044gl0000d61mb07og65ot1q06t60.MP4 | 31.6 | 948 | 7.7 |
| v26044gc0000d9urcu7og65oufpig7h0.MP4 | 21.7 | 650 | 8.2 |

The videos are short-form social-media clips used for research only; keep this folder's sharing restricted.
