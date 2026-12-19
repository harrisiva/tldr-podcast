# TLDR Daily

A private, AI-generated two-host podcast of the day's TLDR newsletters, delivered to Apple Podcasts through an unlisted RSS feed.

## How it works

![TLDR Daily architecture](docs/architecture.svg)

In short: Gemini reads the day's TLDR editions and writes a two-host script, Gemini TTS voices it, ffmpeg makes the MP3, `feed.py` uploads it to a Google Cloud Storage bucket under a secret path and rewrites `feed.xml`, and Apple Podcasts (and so CarPlay) follows that feed.

| File | What it does |
| --- | --- |
| `tldrpod.py` | Builds one episode: script with the Gemini script model, voices with the Gemini TTS model, MP3 with ffmpeg. Writes `script.json`, the MP3s and `shownotes.txt` to `../episodes/<date>/`. Reruns resume from whatever is already there. |
| `feed.py` | Publishes an MP3 to a GCS bucket under a secret path and rewrites `feed.xml`. Keeps the last 30 days. |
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

`feed.py` makes the feed's secret path (the token) on the first publish and keeps it, with the episode list, in `feed_state.json` next to the script. That file is git-ignored. Anyone with the token can find the feed, so treat it like a password, and keep the file: lose it and the next publish starts a new feed at a new URL.

## Running

Make an episode from the day's editions:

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
