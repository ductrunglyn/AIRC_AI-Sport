# Environment setup

Tested on Ubuntu 24.04 (Linux x86_64) with **Python 3.12.3**. No FFmpeg or GPU needed (OpenCV wheels decode the videos).

```bash
git clone <YOUR-REPO-URL> AI_Sport
cd AI_Sport
python3.12 -m venv .venv && source .venv/bin/activate      # or: uv venv .venv
pip install -r requirements.lock.txt                        # exact versions used in the experiments
pip install -e . --no-deps                                  # the project package itself

# data from the Drive folder
cp /path/to/drive-folder/videos/*.MP4 .
cp -r /path/to/drive-folder/ground_truth/annotations ground_truth/ && cp /path/to/drive-folder/ground_truth/manifest.json ground_truth/
cp -r /path/to/drive-folder/benchmark_results .     # reports + cache/
sha256sum -c /path/to/drive-folder/videos/SHA256SUMS.txt        # run inside the project root after copying

# API keys (see API_KEYS.md)
cp .env.example .env    # then fill in your keys

# check
python -m pytest                                            # no network
python scripts/validate_annotations.py
python scripts/generate_report.py --models openai:gpt-5-mini gemini:gemini-3.5-flash-lite openai:gpt-6-luna
```

Optional tools: `streamlit run scripts/annotate_app.py` (annotation UI), `python scripts/build_mentor_report.py`
(PDF/DOCX report; needs the Noto Sans fonts in /usr/share/fonts/truetype/noto for the PDF).
