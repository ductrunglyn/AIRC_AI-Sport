# API keys

Real keys are intentionally NOT stored on Drive or in the repository. Each user should create their own keys and put them in a
`.env` file in the project root (git-ignored). Template: `.env.example` in this folder.

| Variable | Provider | Used for | Where to create |
|---|---|---|---|
| `OPENAI_API_KEY` | OpenAI | gpt-6-luna (recommended configuration), GPT-5-mini | https://platform.openai.com/api-keys |
| `GEMINI_API_KEY` | Google AI Studio | Gemini 3.5 Flash-Lite | https://aistudio.google.com/apikey |
| `ANTHROPIC_API_KEY` | Anthropic | optional adapter, not used in the reported experiments | https://console.anthropic.com/ |

Notes from the experiments:
- Google AI Studio returned `403 PERMISSION_DENIED` for some accounts/projects; a key from a personal Google account
  with an active project worked.
- `gemini-2.5-flash-lite` is no longer available to new users; the benchmark used `gemini-3.5-flash-lite`.
- Cost of all experiments in the pilot: about US$1.4 (estimate from provider-reported tokens).

Never commit `.env` or paste keys into source files, issues or shared documents. If a key is ever exposed, revoke it
in the provider console and create a new one.
