# Publishing on a fixed link

`render.yaml` describes the whole setup for [Render](https://render.com): one small server and a 1 GB disk, about $7.25 a month in January 2027.

## Steps

1. Sign in to Render with GitHub and add a card.
2. Choose **New > Blueprint**, pick this repository and the `main` branch.
3. Fill in what it asks for: `GEMINI_API_KEY`, `GROQ_API_KEY`, and `CONTACT_EMAIL`, which players see on the privacy page.
4. Wait for the first build, then open the link and make a call.
5. In **Environment**, copy `ADMIN_KEY` and open `/dashboard.html#` followed by it. Keep that address to yourself.

Use a paid Gemini key. Google may use free tier content to improve its products, and players did not agree to that.

## Before sharing the link

- From one phone, start seven calls in an hour. The seventh must be refused.
- From a second network, a call must still start. If it is refused, the host reports every visitor with one address, and `CLIENT_IP_HEADER` needs changing.
- Make one call on an iPhone in Safari and one on Android in Chrome.

## Limits

| Setting | Here | Why |
|---|---|---|
| `CALLS_PER_DAY` | 60 | Caps the model bill at well under a dollar a day |
| `VOICED_CALLS_PER_DAY` | 3 | Groq's listed limit for the Saudi voice covers about four long calls a day. Later players are offered to read the caller, never the browser's voice. Raise it only after Groq raises yours |
| `CALLS_PER_HOUR` | 6 | For each visitor. People on one network share it |

Speech recognition on Groq is limited too. After about 16 calls a day the browser's own recognition takes over, or typing where there is none.

## Updating

Updates are started by hand with **Manual Deploy**, because a restart cuts the calls in progress. Keep one instance: limits and reports in progress live in its memory.
