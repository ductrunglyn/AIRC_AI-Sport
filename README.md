# AIRC AI-Sport

Analysis of short sports-challenge videos with hosted multimodal LLMs (OpenAI gpt-6-luna by default; Gemini and
Claude supported). No model is trained: frames are sent to the provider's API, and every result is measured against
human-verified labels with its cost tracked per request.

The repository has three parts:

| Part | What it does | Code |
|---|---|---|
| Shot benchmark and pipeline | Finds shot attempts in basketball and football videos: release time, made or missed, shooter | `src/bball_bench/` (`analyze.py`, `llm/`, `evaluation/`) |
| AgonUp AI service | The four AI modules of the AgonUp backoffice, a queue worker on its `ai_analyses` table, skill scores, challenge rules and a real-time demo page | `src/bball_bench/agonup/` |
| Juggling counter | Counts juggling touches with a pretrained detector on the local GPU (no API) | `src/bball_bench/juggling/` |

Ground truth and model output are kept strictly apart: no output of a compared model is ever written into a label file,
and predictions are scored only against labels that a person has marked `verified`. An assistant that is not one of the
compared models may fill in a draft from the frames; its `annotator` field then ends in `(pre-label)`, and
`annotate_app.py` asks for the name of the person who checked it before the label counts.

## Results

Final shot pipeline (gpt-6-luna, prompt v1.3: segmented detection, dense verification, shooter linking), one run on
the 28 verified videos (06/11/2026), tolerance 1 s:

| Metric | 13 original videos | 15 client videos | All 28 |
|---|---|---|---|
| Attempts in the labels | 86 | 54 | 140 |
| Detection precision / recall / F1 | 0.93 / 0.94 / 0.94 | 0.96 / 0.91 / 0.93 | 0.94 / 0.93 / 0.94 |
| Made/missed accuracy | 88 % | 92 % | 89 % |
| Shooter accuracy | 95 % | 82 % | 91 % |
| Release-time error (mean) | 0.06 s | 0.06 s | 0.05 s |
| Cost | $0.29 | $0.15 | $0.44 (about $0.016 per video) |

On the 13 original videos the mean of 3 earlier runs was F1 0.96 and made/missed 89 %, against 62 % for a one-stage
baseline. The prompt was tuned on the original videos; the client videos were not used for tuning. These are small,
partly hand-picked samples, so the figures are indicative only. Results of the AgonUp service (modules, per-player
scores, rules, real-time latency) are in [docs/agonup/DICH_VU_AI.md](docs/agonup/DICH_VU_AI.md) (Vietnamese).

**Benchmark v1.2 (28/12/2026)**, every configuration on the same 33 labelled videos, 161 attempts; the test videos (22, 89
attempts) share no account, venue or series with the tuning ones ([benchmark/v1.2](benchmark/v1.2/README.md)):

| Configuration | F1 (95 % interval) | F1, test videos | Made/missed | Cost per video |
|---|---|---|---|---|
| gpt-6-luna, 3 stages | 0.938 (0.889–0.973) | 0.920 | 90 % | $0.015 |
| gpt-6-luna, real-time path as deployed for AgonUp | 0.966 (0.935–0.988) | 0.955 | 92 % | $0.017 |
| gemini-3.5-flash-lite, 3 stages | 0.828 (0.758–0.881) | 0.805 | 66 % | $0.077 |
| gemini-3.1-flash-lite, 3 stages | 0.762 (0.721–0.807) | 0.773 | 59 % | $0.085 |

Both Gemini models are clearly behind the default on both measures (95 % intervals of the paired differences in
[intervals.md](benchmark/v1.2/intervals.md)). [Version 1.0](benchmark/v1.0/README.md) of 23/12 scored 28 of these videos and holds the
shot runs that all versions use; [version 1.1](benchmark/v1.1/README.md) of 24/12 has the same shot scores as 1.2.

Brands on the same 33 videos, against 126 brands signed by a person: gpt-6-luna F1 0.876 (precision 0.880, recall 0.873),
gemini-3.1-flash-lite 0.739, gemini-3.5-flash-lite 0.707. The Gemini models are more precise (0.97) but find under 60 % of the
brands. Recall is against what the three models found together.

gpt-5-mini, compared in November on 9 videos, has been withdrawn by OpenAI.

## Data

| Set | Videos | Labels |
|---|---|---|
| Original | 13 TikTok clips, 727 s: 7 basketball, 2 football shooting, 4 football juggling/skill | Shot labels, all verified. Fixed split: 9 tuning / 4 holdout (`config/split.yaml`) |
| Client (AgonUp `Data/`) | 20 basketball clips, 8–60 s | 20 verified. 15 were labelled by the team in `sport-project`, commit de09ff3. The other 5 (21 attempts) were filled in by Claude from the frames, then checked and signed by a person; do not score a Claude model on these 5 |
| AgonUp module labels | 24 videos (9 original + 15 client) | `ground_truth/agonup_modules/labels_draft.json`: setting and people from the verified shot labels; context and activity are drafts awaiting review |
| Juggling touches | 4 original juggling clips | Not labelled yet (`scripts/juggle_label_server.py`) |

Videos, labels and results are not in git, except the frozen copies in `benchmark/` and the runs of the other models in
`analysis_results_models/`. The original set is on Google Drive:
**[Drive folder](https://drive.google.com/drive/folders/1gJgbjkjKQF-UM6atrqJQzI0MP8EA_PiE?usp=drive_link)**.
Copy each item to the same path in the project root (`D` is the downloaded folder):

```bash
cp -r $D/videos .
(cd videos && sha256sum -c SHA256SUMS.txt)          # all 13 must be OK
cp -r $D/ground_truth/annotations ground_truth/ && cp $D/ground_truth/manifest.json ground_truth/
cp -r $D/benchmark_results .                        # optional: includes the API response cache
cp .env.example .env                                # then set OPENAI_API_KEY
```

The client videos go in `videos/Data/<video_id>.mp4` (renamed from their upload names; `source_filename` in
`ground_truth/manifest.json` keeps the original name). Labels reference every video by SHA-256, so never re-encode a
file. All videos are for research use only; do not publish them. Never commit `.env`.

## Installation

```bash
git clone https://github.com/ductrunglyn/AIRC_AI-Sport.git && cd AIRC_AI-Sport
conda create -n sport python=3.11 -y && conda activate sport      # Python >= 3.10
pip install -e ".[all,agonup]"            # add ",juggling" for the juggling counter (pulls in torch)
```

`ffmpeg` is needed for the real-time demo (it cuts the video into chunks) and to read videos that OpenCV cannot decode (AV1
with some builds). A GPU is needed only for the juggling counter, with the weights at `weights/yolo11m.pt`. Exact versions
of the original experiments are in `requirements.lock.txt` (Python 3.12).

## Usage

### Shot pipeline and benchmark

```bash
python -m pytest                                    # offline, no API cost
python scripts/validate_annotations.py              # 33 files: 33 verified

python scripts/eval_analyze.py --dry-run            # plan and cost estimate, no API call
python scripts/eval_analyze.py --yes --videos <video_id>   # try one video first
python scripts/eval_analyze.py --yes                # all verified videos (cached videos cost nothing)

python scripts/build_benchmark.py --version 1.2 --check     # do the videos and labels still match v1.2?
python scripts/build_benchmark.py --version 1.2 --realtime benchmark/v1.0/runs/realtime_aws_2026-12-23.json   # build it from finished runs
python scripts/benchmark_intervals.py --version 1.2 --realtime benchmark/v1.0/runs/realtime_aws_2026-12-23.json   # 95 % intervals
python scripts/realtime_start_options.py benchmark/v1.0/runs/realtime_aws_2026-12-23*.json --only Data   # playback after a fixed delay
python scripts/realtime_repeats.py benchmark/v1.0/runs/realtime_aws_2026-12-23*.json   # the same videos measured three times

python scripts/analyze_video.py path/to/video.mp4 --dry-run
python scripts/analyze_video.py path/to/video.mp4 --yes
```

`analyze_video.py` prints every attempt (time, person, made/missed), a per-person scoreboard and the cost, and writes
`analysis_results/<video>/result.json`. The same pipeline is available to other code as
`bball_bench.analyze.analyze_video`, which checks its result against a versioned schema.

### AgonUp AI service

AgonUp is a video-challenge app; its backoffice and API are built by the client in Laravel. This service fills the
backoffice's four AI modules, in the exact `attributes_json` format of the client's `ClaudeVisionAnalyzer`, from the
whole video rather than one thumbnail:

| Module | Values |
|---|---|
| `environment` | `setting`: indoor, outdoor, unknown · `context`: court, gym, home, street, field, pool, studio, other, unknown |
| `products_brands` | `brands`, `products`: lists (platform watermarks and low-confidence brands dropped) |
| `people` | `participation`: solo, multiple, unknown · `count`: number or null |
| `activity` | `activity`: one value of a fixed vocabulary (basketball shooting, football juggling…) or unknown |

Model output is normalised and checked against these enums before it is written. On top of the modules, the
service scores skills (score 0–100 = 100 × made ÷ max(attempts, attempts required); total points = made shots or
touches; per player, numbered by first appearance) and checks 8 rule templates with a ±1 grey zone. Football
shooting and juggling are counted but reported as Unknown until their accuracy is validated.

```bash
# The four modules for local files (no database); about $0.003-0.015 per video, cached
python scripts/agonup_analyze.py videos/<file>.mp4

# Queue worker on the backoffice table ai_analyses (AGONUP_DB_* in .env); videos read from a local folder
python scripts/agonup_worker.py --s3-bucket agonup-media --loop   # production: videos from the backoffice S3 bucket
python scripts/agonup_worker.py --media-root videos               # local folder: empty the queue, then stop

# Local MySQL test database with the client's schema, videos queued
python scripts/agonup_seed_demo_db.py --schema ../agonup-backoffice/database/schema/agonup-baseline.sql --videos videos/*.MP4

# Measure the real-time path and evaluate everything on the labelled videos (24: 9 original + 15 client)
python scripts/agonup_realtime_bench.py --fresh                  # the 9 original videos
python scripts/agonup_realtime_bench.py --fresh --batch data15   # the 15 labelled client videos
python scripts/agonup_eval.py                                    # per batch and overall, no API call
```

The worker claims rows like the client's PHP worker (`FOR UPDATE SKIP LOCKED`, at most 3 attempts), analyses the four
modules of one video together, puts rows stuck in `processing` back in the queue and writes only while a row is
still `processing`. Its MySQL tests run when `AGONUP_TEST_DB_HOST` (and `AGONUP_TEST_DB_PASSWORD`) point to a
MySQL 8.4 server.

### Real-time demo page

```bash
python scripts/agonup_demo.py              # http://localhost:8791/
```

An English page in the AgonUp backoffice style (dark, gold accent). Pick or upload a video, choose the challenge
type and rules, and press Analyze. The page shows a processing screen while the service works ahead of playback
(video cut at keyframes into chunks of up to 9.5 s then 12.5 s, 8 analysed in parallel), then plays the video with a live scoreboard
(points go up at each made shot or touch), an event track, rule verdicts and the four modules. A video already
analysed is replayed from the cache at no cost.

Measured start delay for shooting videos on the client's test server: median 22 s, at most 29 s (33 videos, 23/12/2026; before:
48 s and 108 s on 20 of them). Two more passes of those 20 gave the same median (23 s) and at most 31 s; 17 of the 60 playbacks
paused, 9 of them for more than 2 s, the longest 19 s. The two answers of the model for the first segment take about that long, so the 10 s target is
not met. Juggling runs on the local GPU and starts after about 4 s.

To share the demo outside the machine, run it in public mode behind a tunnel:

```bash
python scripts/agonup_demo.py --public                          # prints the link with the access key
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8791  # prints https://<random>.trycloudflare.com
```

Share `https://<random>.trycloudflare.com/k/<AGONUP_DEMO_KEY>` (the key sits in the path because chat apps such as
Zalo rewrite the query string of shared links; `/?key=` also works, and a visitor without the key gets a form to
type it). In public mode every request needs the key (kept in an HttpOnly cookie after the first visit), at most 2 jobs run at once, videos are limited to 180 s and uploads to
95 MB, and only the client videos (`videos/Data/`) and uploads are offered. Anyone with the link can start paid jobs,
so share it only with the people who need it. The trycloudflare address changes each time the tunnel restarts.

### Juggling counter (no API)

Counts juggling touches, ground contacts and streaks per person from the ball's path, using a COCO-pretrained
detector as is. Needs `pip install -e ".[juggling]"`.

```bash
python scripts/juggle_count.py --overlay            # the 4 juggling videos; writes juggle_results/<video>/
python scripts/juggle_eval.py                       # after labelling, compares with ground_truth/juggling/
python scripts/juggle_label_server.py               # labelling page at http://localhost:8790/ (Vietnamese UI)
```

Labels are made by a person (press Space at each touch); model output is never used as a label.

### Other scripts

`run_benchmark.py`, `run_comparison.py`, `run_verification.py`, `generate_report.py` (model benchmark and report),
`brand_probe.py` (brand detection probe), `annotate_app.py` (Streamlit annotation UI), `verify_annotation.py`,
`validate_annotations.py`, `scan_videos.py` (manifest), `extract_frames.py`.

## Repository structure

```text
AIRC_AI-Sport/
├── src/bball_bench/
│   ├── analyze.py, llm/, evaluation/, video/, annotation/, reporting/   shot pipeline and benchmark
│   ├── agonup/        modules, analyzer, worker, performance (scores, rules), realtime, demo_server, evalset
│   └── juggling/      juggling counter and its labelling server
├── scripts/           command-line entry points, agonup_demo.html (demo page), juggle_label.html
├── tests/             unit tests (external APIs mocked; MySQL tests opt-in)
├── benchmark/         versioned benchmark: frozen dataset and labels, results, comparison table
├── config/            pricing.yaml, split.yaml (October), split_v2.yaml (by source; the benchmark's)
├── docs/agonup/       AI service report and the skill score / rules proposal (Vietnamese)
├── ground_truth/schemas/
├── pyproject.toml  requirements.lock.txt  .env.example
│
│   Not in git:
├── videos/            original MP4s + SHA256SUMS.txt; Data/ holds the client videos
├── ground_truth/      annotations/, manifest.json, agonup_modules/, juggling/
├── analysis_results/  per-video results of the shot pipeline
├── agonup_results/    AgonUp caches, real-time chunks, evaluation output
└── benchmark_results/, juggle_results/, demo_uploads/
```

## Configuration

`.env` (copy `.env.example`); keys are read from `.env` or the environment only and are redacted from logs.

| Variable | Used for |
|---|---|
| `LLM_PROVIDER`, `LLM_MODEL` | Provider and model for the benchmark scripts (`run_benchmark.py`…). `analyze_video.py`, `eval_analyze.py` and the AgonUp service use `openai` / `gpt-6-luna` unless `--provider` / `--model` say otherwise |
| `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | Provider keys (only the one in use is needed) |
| `AGONUP_DB_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_NAME` | Backoffice MySQL database for the worker |
| `AGONUP_DEMO_KEY` | Access key of the public demo (empty: a new random key at each start) |

Responses are cached by video hash, model, prompt version and sampling settings, so re-runs are not billed again.
Costs are estimates from provider-reported tokens and `config/pricing.yaml`, not invoices.

## Limitations

- Small samples (33 verified videos, mostly basketball), partly hand-picked: no statistical significance.
- Football made/missed accuracy is still well below basketball, so football scores and count rules return Unknown.
- The juggling counter has not been measured against human labels yet.
- Real-time scoring of shooting videos needs a start delay of about 23 s (at most 31 s), not the 10 s target.
- The AgonUp worker reads videos from S3 (`--s3-bucket`, AWS credential chain) or a local folder. For a backoffice
  that stores S3 objects under its local `root` path, pass that path as `--s3-prefix`.
- Timestamps assume a constant frame rate; 1 fps sampling bounds timing precision to roughly 0.3–0.5 s.
