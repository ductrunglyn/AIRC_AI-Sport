# JD26 AI-Sport

Evaluation of multimodal LLMs (OpenAI, Gemini) for analyzing short sports challenge videos: detecting shot attempts,
made/missed outcome, release time and shooter, with accuracy measured against human-verified ground truth and cost
tracked per request. No model is trained; hosted models are called through their APIs.

## Highlights

- **Two strictly separated stages:** human-verified ground truth (Stage A) and LLM benchmark (Stage B). No model output
  is ever written into the ground truth; predictions are scored against `verified` annotations only.
- **Final pipeline** (`gpt-6-luna`, prompt v1.3): segmented detection, dense verification, shooter linking.
- **Dataset:** 13 videos (727 s): 7 basketball, 2 soccer shooting, 4 soccer juggling/skill; 86 annotated attempts.
  Fixed split: 9 tuning / 4 holdout videos.

| Metric (13 videos, mean of 3 runs) | Final pipeline | 1-stage baseline |
|---|---|---|
| Detection F1 | 0.96 | 0.93 |
| Made/missed accuracy | 89 % | 62 % |
| Release-time MAE | 0.06 s | n/a |
| Cost per video | about $0.018 | about $0.007 |

Pilot results on a small, partly hand-picked sample; differences are indicative only.

## Repository structure

```text
JD26_AI-Sport/
├── src/bball_bench/     video, annotation, llm (providers, runner, cache, pricing), evaluation, reporting
├── scripts/             command-line entry points
├── tests/               unit tests (external APIs mocked)
├── config/              pricing.yaml, split.yaml
├── ground_truth/schemas/
├── pyproject.toml  requirements.lock.txt  .env.example
│
│   Not in the repository (download from Google Drive, see below):
├── videos/              13 MP4 + SHA256SUMS.txt
├── ground_truth/        annotations/ (labels) and manifest.json
└── benchmark_results/   reports, metrics, predictions, cache/
```

## Installation

```bash
git clone https://github.com/ductrunglyn/JD26_AI-Sport.git && cd JD26_AI-Sport
conda create -n sport python=3.11 -y && conda activate sport      # Python >= 3.10
pip install -e ".[all]"
```

FFmpeg and a GPU are not required. The original experiments' exact versions are in `requirements.lock.txt`
(Python 3.12): `pip install -r requirements.lock.txt && pip install -e . --no-deps`.

## Data

Videos, labels and results are hosted on Google Drive:
**[Drive folder](https://drive.google.com/drive/folders/1gJgbjkjKQF-UM6atrqJQzI0MP8EA_PiE?usp=drive_link)**.
Copy each item to the same path in the project root (`D` is the downloaded folder):

```bash
cp -r $D/videos .
(cd videos && sha256sum -c SHA256SUMS.txt)          # all 13 must be OK
cp -r $D/ground_truth/annotations ground_truth/ && cp $D/ground_truth/manifest.json ground_truth/
cp -r $D/benchmark_results .                        # optional: includes the API response cache
cp .env.example .env                                # then set OPENAI_API_KEY (and GEMINI_API_KEY if used)
```

Annotations reference the videos by SHA-256, so do not re-encode them. The videos are social-media clips for research
use only. Never commit `.env`.

## Usage

```bash
python -m pytest                                    # offline, no API cost
python scripts/validate_annotations.py              # 13/13 verified
python scripts/generate_report.py --models openai:gpt-5-mini gemini:gemini-3.5-flash-lite openai:gpt-6-luna

# Final pipeline on the 13 videos (paid API calls, about $0.25-0.30)
python scripts/eval_analyze.py --dry-run            # plan and cost estimate, no API call
python scripts/eval_analyze.py --yes --videos <video_id>   # try one video first
python scripts/eval_analyze.py --yes

# Any new video
python scripts/analyze_video.py path/to/video.mp4 --dry-run
python scripts/analyze_video.py path/to/video.mp4 --yes
```

`analyze_video.py` prints every attempt (time, person, made/missed), a per-person scoreboard and the cost, and writes
`analysis_results/<video>/result.json`. Output is model prediction, not ground truth. The same pipeline is exposed to
other code as `bball_bench.analyze.analyze_video`, which validates its result against a versioned schema.

Other scripts: `run_benchmark.py` and `run_comparison.py` (benchmark and model comparison), `annotate_app.py`
(Streamlit annotation UI), `verify_annotation.py`, `scan_videos.py`, `extract_frames.py`.

## Configuration

Set `LLM_PROVIDER`, `LLM_MODEL` and the matching key in `.env`.

| Provider | Key | Modes |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | sampled / segmented frames |
| `gemini` | `GEMINI_API_KEY` | sampled / segmented frames, native video |
| `anthropic` | `ANTHROPIC_API_KEY` | sampled / segmented frames (optional) |

Keys are read from `.env` or the environment only and are redacted from logs. Responses are cached in
`benchmark_results/cache/` by video hash, model, prompt version and sampling settings, so re-runs are not billed again.
Costs are estimates from provider-reported tokens and `config/pricing.yaml`, not invoices.

## Limitations

- Timestamps assume a constant frame rate; 1 fps sampling bounds timing precision to roughly 0.3-0.5 s.
- 13 short clips, partly hand-picked, give no statistical significance.
