# Publishing on a fixed link

Two ways are described here. Both run the same container, and keep the calls and the host's numbers on a small disk.

| | [Railway](#railway) | [Render](#render) |
|---|---|---|
| Cost, January 2027 | Free plan: $0, no card, $5 of usage a month | About $7.25 a month |
| Good to know | Sleeps after 5 to 10 idle minutes, so the first visitor then waits a little | Always awake |

The app used about 115 MB of memory with ten calls at once, measured against a stand-in for OpenAI.

## Railway

Everything is set on the website, because Railway's own settings file is being retired.

1. Sign in at [railway.com](https://railway.com) with GitHub and [verify the account](https://railway.com/verify). An unverified account has limited outbound network, and the call needs OpenAI.
2. Choose **New Project > Deploy from GitHub repo** and pick this repository. The `Dockerfile` is found by itself.
3. In the service's **Settings**, set the branch to `main` and the health check path to `/api/health`. Turn automatic deploys off: an update cuts the calls in progress.
4. Right-click the project canvas, add a **Volume**, connect it to the service, and mount it at `/srv/data`.
5. In **Variables**, add:

```
OPENAI_API_KEY=your key
LLM_CHAIN=openai
LIVE_CALLS=1
LOGS_DIR=/srv/data/logs
CLIENT_IP_HEADER=x-real-ip
KEEP_DAYS=7
CALLS_PER_HOUR=12
CONTACT_EMAIL=an address players may see
ADMIN_KEY=a long random password
```

6. In **Settings > Networking**, generate a domain. Leave Railway's CDN off, since it changes the header that tells visitors apart.
7. Open `/dashboard.html#` followed by your `ADMIN_KEY`, and keep that address to yourself. Opening it also leaves your own browser out of the numbers.

Keep one replica. The queue and the visitor limits live in the server's memory, and the minutes already used live on the volume.

### The bill at OpenAI

The voice costs $0.05 a minute, so the default total of 400 minutes is $20. The other agents use GPT-6 Luna on the same key for well under a cent a call. Turn **Auto recharge off** in the [billing page](https://platform.openai.com/settings/organization/billing): then the prepaid amount is the most you can ever pay, whatever the app does. The app also stops by itself at `BUDGET_USD`, 22 by default, counting the voice and the text models together. In OpenAI, set a **hard** [spend limit](https://developers.openai.com/api/docs/guides/spend-limits) on the project as well. A spend alert only sends a message and stops nothing. You can change the budget and the daily minutes later on the host page, without a restart. What you save there wins over these variables.

Before a busy day, set `LIVE_BIG_DAY` to its date, such as `2027-01-20`. When the minutes run out, players are offered to read and write with the caller instead.

## Render

`render.yaml` describes the whole setup for [Render](https://render.com): one small server and a 1 GB disk, about $7.25 a month in January 2027.

1. Sign in to Render with GitHub and add a card.
2. Choose **New > Blueprint**, pick this repository and the `main` branch.
3. Fill in what it asks for: `GEMINI_API_KEY`, `GROQ_API_KEY`, and `CONTACT_EMAIL`, which players see on the privacy page.
4. Wait for the first build, then open the link and make a call.
5. In **Environment**, copy `ADMIN_KEY` and open `/dashboard.html#` followed by it. Keep that address to yourself.

Use a paid Gemini key. Google may use free tier content to improve its products, and players did not agree to that.

## Before sharing the link

- From one phone, start one more call in an hour than `CALLS_PER_HOUR`. It must be refused.
- From a second network, a call must still start. If it is refused, the host reports every visitor with one address, and `CLIENT_IP_HEADER` needs changing.
- On an iPhone in Safari and on Android in Chrome: make a call, cut in while the caller talks, then mute, and switch to speaker.
- On each of them, leave for another app during a call. After ten seconds the call must have ended.
- Let the phone ring without answering. The call must show as missed, with a button to call back.

## Limits without the live call

| Setting | Here | Why |
|---|---|---|
| `CALLS_PER_DAY` | 60 | Caps the model bill at well under a dollar a day |
| `VOICED_CALLS_PER_DAY` | 3 | Groq's listed limit for the Saudi voice covers about four long calls a day. Later players are offered to read the caller, never the browser's voice. Raise it only after Groq raises yours |
| `CALLS_PER_HOUR` | 6 | For each visitor. People on one network share it |

Speech recognition on Groq is limited too. After about 16 calls a day the browser's own recognition takes over, or typing where there is none.

## Updating

Start updates by hand, because a restart cuts the calls in progress. Keep one instance: limits and reports in progress live in its memory.
