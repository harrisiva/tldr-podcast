#!/usr/bin/env python3
"""Publish an episode to the private podcast feed in Google Cloud Storage.

  python3 feed.py --bucket NAME --mp3 FILE --date 2026-12-18 --title "..." [--notes shownotes.txt]

Needs the uploader service-account JSON in GCS_SA_KEY (environment variable) and the gcloud CLI.
Files live under a long random path so only someone with the exact link can fetch them.
The feed is marked itunes:block so directories never list it.
"""
import argparse, datetime, hashlib, email.utils, json, os, secrets, subprocess, sys, tempfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "feed_state.json")
KEEP_DAYS = 30


def gcloud(*args):
    env = dict(os.environ)
    env.pop("CLOUDSDK_AUTH_ACCESS_TOKEN", None)
    r = subprocess.run(["gcloud", *args], capture_output=True, text=True, env=env)
    if r.returncode:
        sys.exit(f"gcloud {' '.join(args[:3])} failed: {r.stderr.strip()[-600:]}")
    return r.stdout


def login():
    key = os.environ.get("GCS_SA_KEY", "").strip()
    if not key:
        sys.exit("GCS_SA_KEY is not set")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(key)
    try:
        gcloud("auth", "activate-service-account", "--key-file", f.name)
    finally:
        os.remove(f.name)


def state_uri(bucket):
    """Where the feed's state lives in the bucket: a path derived from the uploader key, so it can't be guessed."""
    key = json.loads(os.environ["GCS_SA_KEY"])["private_key"].encode()
    name = os.environ.get("FEED_NAME", "")   # set FEED_NAME=test to publish to a separate throwaway feed
    return f"gs://{bucket}/state{name}-{hashlib.sha256(key + name.encode()).hexdigest()[:40]}.json"


def load_state(bucket):
    env = dict(os.environ); env.pop("CLOUDSDK_AUTH_ACCESS_TOKEN", None)
    r = subprocess.run(["gcloud", "storage", "cat", state_uri(bucket)], capture_output=True, text=True, env=env)
    if r.returncode == 0 and r.stdout.strip():
        return json.loads(r.stdout)
    if "matched no objects" not in r.stderr and "No URLs matched" not in r.stderr and "not found" not in r.stderr.lower() and "404" not in r.stderr:
        sys.exit(f"could not read feed state: {r.stderr.strip()[-400:]}")   # never start a new feed by accident
    if os.path.exists(STATE) and not os.environ.get("FEED_NAME"):
        return json.load(open(STATE))
    return {"token": secrets.token_urlsafe(32), "episodes": []}


def save_state(bucket, state):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(state, f, indent=1)
    try:
        gcloud("storage", "cp", f.name, state_uri(bucket), "--content-type=application/json", "--cache-control=no-store")
    finally:
        os.remove(f.name)
    try:
        if not os.environ.get("FEED_NAME"):
            json.dump(state, open(STATE, "w"), indent=1)
    except OSError:
        pass


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return int(float(r.stdout.strip()))


def make_cover(path, show):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x1f2a44:s=1400x1400",
                    "-vf", f"drawtext=text='{show}':fontcolor=white:fontsize=170:x=(w-text_w)/2:y=(h-text_h)/2",
                    "-frames:v", "1", path], check=True)


def build_feed(state, base, show):
    items = []
    for e in sorted(state["episodes"], key=lambda e: e["date"], reverse=True):
        pub = email.utils.format_datetime(datetime.datetime.fromisoformat(e["date"] + "T15:00:00+00:00"))  # episode day, 10 AM Toronto
        h, rem = divmod(e["seconds"], 3600)
        items.append(f"""    <item>
      <title>{escape(e['title'])}</title>
      <description>{escape(e.get('notes', ''))}</description>
      <guid isPermaLink="false">{e['guid']}</guid>
      <pubDate>{pub}</pubDate>
      <enclosure url="{base}/{e['file']}" length="{e['bytes']}" type="audio/mpeg"/>
      <itunes:duration>{h:02d}:{rem // 60:02d}:{rem % 60:02d}</itunes:duration>
      <itunes:explicit>false</itunes:explicit>
    </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:googleplay="http://www.google.com/schemas/play-podcasts/1.0">
  <channel>
    <title>{escape(show)}</title>
    <link>{base}/feed.xml</link>
    <language>en</language>
    <description>A private daily two-host rundown of the TLDR newsletters. AI-generated.</description>
    <itunes:author>{escape(show)}</itunes:author>
    <itunes:image href="{base}/{state['cover']}"/>
    <image><url>{base}/{state['cover']}</url><title>{escape(show)}</title><link>{base}/feed.xml</link></image>
    <itunes:category text="Technology"/>
    <itunes:explicit>false</itunes:explicit>
    <itunes:block>Yes</itunes:block>
    <googleplay:block>yes</googleplay:block>
{chr(10).join(items)}
  </channel>
</rss>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--mp3", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--notes")
    a = ap.parse_args()
    show = json.load(open(os.path.join(HERE, "config.json")))["show_name"]

    login()
    state = load_state(a.bucket)
    state["bucket"] = a.bucket
    base = f"https://storage.googleapis.com/{a.bucket}/{state['token']}"
    dest = f"gs://{a.bucket}/{state['token']}"

    now = datetime.datetime.now(datetime.timezone.utc)
    fname = f"ep/tldr-daily-{a.date}-{secrets.token_hex(3)}.mp3"   # new name each publish so apps never serve a stale copy
    gcloud("storage", "cp", a.mp3, f"{dest}/{fname}", "--content-type=audio/mpeg", "--cache-control=public, max-age=86400")
    cutoff = (now - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    state["episodes"] = [e for e in state["episodes"] if e["date"] != a.date and e["published"] > cutoff]
    state["episodes"].append({
        "date": a.date, "title": f"{a.date}: {a.title}", "file": fname, "bytes": os.path.getsize(a.mp3),
        "seconds": duration(a.mp3), "published": now.isoformat(), "guid": f"tldr-daily-{a.date}",
        "notes": open(a.notes).read() if a.notes else "",
    })

    with tempfile.TemporaryDirectory() as tmp:
        cover = os.path.join(HERE, "cover.jpg")          # replace this file to change the artwork
        if not os.path.exists(cover):
            cover = os.path.join(tmp, "cover.jpg")
            make_cover(cover, show)
        tag = hashlib.sha256(open(cover, "rb").read()).hexdigest()[:8]
        if state.get("cover") != f"cover-{tag}.jpg":      # new name when the art changes, so apps refresh it
            state["cover"] = f"cover-{tag}.jpg"
            gcloud("storage", "cp", cover, f"{dest}/{state['cover']}", "--content-type=image/jpeg")
        feed = os.path.join(tmp, "feed.xml")
        open(feed, "w").write(build_feed(state, base, show))
        gcloud("storage", "cp", feed, f"{dest}/feed.xml", "--content-type=application/rss+xml; charset=utf-8",
               "--cache-control=no-cache, max-age=0")
    save_state(a.bucket, state)
    print(json.dumps({"feed_url": f"{base}/feed.xml", "episode_url": f"{base}/{fname}", "episodes": len(state["episodes"])}))


if __name__ == "__main__":
    main()
