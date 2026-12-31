# API keys

The project never ships with keys. You use your own, and they stay in a `.env` file on your computer that Git ignores.

**The quick way:** run `python start.py`. It asks for each key, shows where to get it, checks that it works and saves it. This page has the same steps in more detail.

## Which keys do I need?

| Key | Needed for | Cost | Priority |
|---|---|---|---|
| [Gemini](#1-gemini) | The agents: planning, talking, watching, reviewing | Free tier, no card | **Start here** |
| [Groq](#2-groq) | The Saudi voice, and understanding what you say | Free tier, no card | **Recommended** |
| [OpenRouter](#3-openrouter-optional) | A backup when Gemini is slow or out of quota | Paid credit | Optional |
| [Claude](#4-claude-optional) | Another backup | Paid credit | Optional |

- **Gemini only:** calls work. In Edge, the browser's own Arabic voice speaks and its own recognition listens.
- **Groq only:** calls work too. Groq also provides a model that can run the agents.
- **No keys:** `python start.py --demo` runs with written lines.

---

## 1. Gemini

1. Open **https://aistudio.google.com/app/apikey** and sign in with a Google account.
2. Click **Create API key**. If you are asked for a project, pick one or create a new one.
3. Copy the key and paste it when `start.py` asks for **Google Gemini**.

**By hand:** `GEMINI_API_KEY=your-key` in `.env`.

**Limits.** They depend on your account, and are shown in AI Studio. In December 2026 our free account had 15 requests a minute and 500 a day for each model. A call uses roughly 20 to 30 requests. The limit belongs to the Google project, so a second key in the same project adds nothing. The daily count resets at midnight Pacific time. More: https://ai.google.dev/gemini-api/docs/rate-limits

**Privacy.** Google may use free tier content to improve its products. Do not say real personal details in a call.

---

## 2. Groq

One key covers three things. The model names are already in the project, so there is nothing to add or download:

| Model on Groq | Used for | Extra step |
|---|---|---|
| `canopylabs/orpheus-arabic-saudi` | The Saudi voice | **Accept its terms once**, as shown below |
| `whisper-large-v3` | Understanding the player's speech | None |
| `whisper-large-v3-turbo` | Takes over when the first Whisper is slow or over its limit | None |
| `qwen/qwen3.8-27b` | Backup for the conversation | None |

### Create the key

1. Open **https://console.groq.com/keys** and sign in or create an account.
2. Click **Create API Key** and give it any name, such as `meen-maay`.
3. Copy it right away, because it is shown once. It starts with `gsk_`.
4. Paste it when `start.py` asks for **Groq**.

**By hand:** `GROQ_API_KEY=your-key` in `.env`.

### Turn on the Saudi voice

The voice model has its own terms. Until they are accepted, the key works for everything except the voice.

1. Open the model in the Groq playground, signed in with the **same account**:
   **https://console.groq.com/playground?model=canopylabs%2Forpheus-arabic-saudi**
2. Accept the terms when the page shows them. This is needed once per account.
3. Return to the terminal and press Enter. `start.py` tries the voice again.

Test it at any time:

```bash
python -m app.check voice
```

It speaks one Arabic sentence, transcribes it back and prints what it heard.

**Limits.** Yours are at https://console.groq.com/settings/limits. In December 2026 the free voice allowed 3,600 tokens a day, which was about four long calls. After that, Edge's built-in Arabic voice takes over by itself. To save the quota, turn on **صوت المتصفح** in the Settings app of the simulated phone.

---

## 3. OpenRouter (optional)

1. Sign in at **https://openrouter.ai**.
2. Add a small credit at **https://openrouter.ai/settings/credits**.
3. Open **https://openrouter.ai/settings/keys** and create a key. You can set a spending limit on it, which is a good idea.
4. Copy it and paste it when `start.py` asks for **OpenRouter**.

**By hand:** `OPENROUTER_API_KEY=your-key` in `.env`.

---

## 4. Claude (optional)

1. Sign in at **https://platform.claude.com**. This account is separate from a claude.ai subscription.
2. Add credit at **https://platform.claude.com/settings/billing**.
3. Open **https://platform.claude.com/keys/api-keys**, click **Create key**, name it and copy it.
4. Paste it when `start.py` asks for **Claude**.

**By hand:** `ANTHROPIC_API_KEY=your-key` and add `claude` to `LLM_CHAIN` in `.env`.

---

## Changing keys later

```bash
python start.py --setup
```

Enter keeps a key as it is, and pasting a new one replaces it. Your other settings are not touched.

To write the file yourself instead, copy `.env.example` to `.env` and fill in the lines you need. `LLM_CHAIN` is the order the models are tried in, for example `LLM_CHAIN=gemini,groq`.

## When a key does not work

| What you see | What it means | What to do |
|---|---|---|
| `the service refused this key` | A missing character, or a deleted key | Copy it again, or create a new one |
| `could not reach the service` | No internet, or a network that blocks the service | Try another network |
| Nothing appears while pasting | Normal, the input is hidden | Press Enter |
| Pasting does nothing on Windows | Some terminals do not accept Ctrl+V here | Right-click to paste |
| `one step is missing` | The Groq voice terms are not accepted | Follow [Turn on the Saudi voice](#turn-on-the-saudi-voice) |
| `http 429` in `python -m app.check` | A limit was reached | Wait, or add a second provider |

## Keeping keys safe

- Never put a key in code, a screenshot, a chat or a commit. `.env` is the only place for it.
- Before publishing a copy of the project, check that `git status` does not list `.env`.
- If a key leaks, delete it on the page that created it and make a new one. Removing it from a file is not enough.
