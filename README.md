# TLDR Daily

A private, AI-generated two-host podcast of the day's TLDR newsletters, delivered to Apple Podcasts through an unlisted RSS feed.

## How it works

![TLDR Daily architecture](docs/architecture.svg)

In short: `run_daily.py` runs one day end to end. Gemini reads the day's TLDR editions and writes a two-host script, opening with a short Thirukkural verse. Gemini TTS voices it, ffmpeg makes the MP3, and `feed.py` uploads it to a Google Cloud Storage bucket under a secret path and rewrites `feed.xml`. Apple Podcasts (and so CarPlay) follows that feed, and a good-morning email with the episode's highlights goes out. If anything fails, the email explains what went wrong instead.

| File | What it does |
| --- | --- |
| `run_daily.py` | One daily run: calls `tldrpod.py`, then `feed.py`, then writes `result.json` with the email subject and HTML (good-morning highlights, or a plain-English failure notice). The caller sends that email. |
| `tldrpod.py` | Builds one episode: script with the Gemini script model, voices with the Gemini TTS model, MP3 with ffmpeg. Writes `script.json`, the MP3s and `shownotes.txt` to `../episodes/<date>/`. Opens with a 90 to 130 word Thirukkural cold open (verse picked by date from `kural.json`; turn off with `"kural_opening": false` in config). Fails clearly if Gemini can't read any edition. Reruns resume from whatever is already there. |
| `feed.py` | Publishes an MP3 to a GCS bucket under a secret path and rewrites `feed.xml`. Keeps the last 30 days. |
| `kural.json` | All 1,330 Thirukkural verses (Tamil, transliteration, English meaning). The opener uses verses 1 to 1080. |
| `config.json` | Show name, hosts and voices, listener profile, tone, structure, editorial focus, models, length and bitrate. Edit this to change how the show sounds. |
| `cover.jpg` | Podcast artwork (3000×3000). Replace it to change the art; the feed picks up the new file automatically. |
| `.env.example` | Every setting the project uses, with blank values. Reference only. |
| `docs/architecture.svg` | The diagram above. |

## Setup

Requirements: Python 3.10+, `ffmpeg`/`ffprobe`, and the `gcloud` CLI. No Python packages beyond the standard library.

Environment variables (never commit these). `.env.example` lists them for reference:

| Variable | Used by | What it is |
| --- | --- | --- |
| `GEMINI_API_KEY` | `tldrpod.py` | Gemini API key. Or set `GEMINI_API_KEY_FILE` to a file containing it. |
| `GCS_SA_KEY` | `feed.py` | The uploader service account's JSON key, as a string. |

The scripts read these from the environment; they don't load `.env` on their own. `.env.example` also lists the bucket name and feed token for reference, though the scripts don't read those from the environment.

`feed.py` makes the feed's secret path (the token) on the first publish. It keeps that token and the episode list in a state file inside the bucket, at a path derived from the uploader key so it can't be guessed, and also writes a local `feed_state.json` copy when it can. Both are kept out of git. Anyone with the token can find the feed, so treat it like a password. If the bucket's state can't be read, `feed.py` stops rather than start a new feed by accident.

Set `FEED_NAME=test` to publish to a separate throwaway feed with its own token, for testing.

## Running

The daily run, which is what the cloud session does:

```bash
python3 run_daily.py --date 2026-12-21 --editions "TLDR,TLDR AI,TLDR Dev"
```

It works in `~/tldr-run` (change with `--work`) and always writes `result.json` there with the email to send.

Or run the steps yourself. Make an episode from the day's editions:

```bash
python3 tldrpod.py --date 2026-12-18 --editions tech,ai,infosec,dev,data
```

Fallback, from saved email bodies (a folder of `.txt` files):

```bash
python3 tldrpod.py --date 2026-12-18 --text-dir ./emails
```

Add `--script-only` to stop after writing the script.

Publish it:

```bash
python3 feed.py --bucket YOUR_BUCKET --mp3 ../episodes/2026-12-18/tldr-daily-2026-12-18-hq.mp3 \
  --date 2026-12-18 --title "Episode title" --notes ../episodes/2026-12-18/shownotes.txt
```

It prints the feed URL, which contains the secret token, so don't paste its output anywhere public. In Apple Podcasts, use Library → ⋯ → Follow a Show by URL.

## Notes

- To cut off everyone who has the link, delete `feed_state.json` (after noting the episode list) so the next publish makes a new token, then re-follow the new URL.
- This is for personal use. The episodes are built from TLDR's content, so keep the feed to yourself or a few people.
