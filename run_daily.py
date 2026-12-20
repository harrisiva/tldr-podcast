#!/usr/bin/env python3
"""One daily run: write and voice the episode, publish it to the feed, and prepare the email.

  python3 run_daily.py --date 2026-12-21 --editions "TLDR,TLDR AI,TLDR Dev" [--work DIR]

Always writes <work>/result.json:
  {"status": "ok" | "error", "subject": "...", "html": "...", "detail": "..."}
The caller only has to email subject + html to the listener. Nothing else is printed that matters.
Needs GEMINI_API_KEY and GCS_SA_KEY in the environment, plus ffmpeg and gcloud.
"""
import argparse, datetime, html, json, os, subprocess, sys, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = "tldr-daily-podcast"


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr.strip() or r.stdout.strip())[-900:])
    return r.stdout


def explain(err):
    e = err.lower()
    if "prepayment credits are depleted" in e or "402" in e:
        return "Gemini is out of prepaid credit. Add credit at https://aistudio.google.com/billing and the next run will work."
    if "429" in e or "quota" in e or "resource_exhausted" in e:
        return "Gemini refused the request because a rate or spending limit was reached. Check your limits and budget at https://aistudio.google.com/."
    if "gcs_sa_key" in e or "gcloud" in e or "storage" in e:
        return "The episode could not be uploaded to Google Cloud Storage. The uploader key or bucket permissions may have changed."
    if "gemini_api_key" in e or "api key" in e or "401" in e or "403" in e:
        return "The Gemini API key was rejected or missing."
    return "Something unexpected went wrong."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--editions", required=True)
    ap.add_argument("--work", default=os.path.expanduser("~/tldr-run"))
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    result_path = os.path.join(a.work, "result.json")
    if os.path.exists(result_path):
        os.remove(result_path)
    day = datetime.date.fromisoformat(a.date).strftime("%A, %B %-d")
    try:
        if not a.editions.strip():
            raise RuntimeError("No TLDR editions were found in Gmail for this date.")
        out = run([sys.executable, os.path.join(HERE, "tldrpod.py"), "--date", a.date, "--editions", a.editions, "--out", a.work])
        info = json.loads(out.strip().splitlines()[-1])
        script = json.load(open(os.path.join(a.work, a.date, "script.json")))
        unread = script.get("_urls_unread") or []
        pub = json.loads(run([sys.executable, os.path.join(HERE, "feed.py"), "--bucket", BUCKET, "--mp3", info["mp3_hq"],
                              "--date", a.date, "--title", info["title"], "--notes", info["shownotes"]]).strip().splitlines()[-1])
        k = script.get("kural")
        parts = [f"<p>Good morning! Today's <b>TLDR Daily</b> is ready: <b>{html.escape(info['title'])}</b> "
                 f"({info['minutes']:.0f} minutes, {day}).</p>",
                 f"<p><a href=\"{pub['episode_url']}\"><b>Listen now</b></a>, or open Apple Podcasts, where it's waiting in TLDR Daily.</p>"]
        if k:
            parts.append(f"<p><b>Today's Thirukkural ({k['n']})</b><br>{html.escape(k['tamil'])}<br><i>{html.escape(k['meaning'])}</i></p>")
        hl = script.get("highlights") or [s.get("headline", "") for s in script.get("stories", [])[:7]]
        parts.append("<p><b>In this episode</b></p><ul>" + "".join(f"<li>{html.escape(h)}</li>" for h in hl if h) + "</ul>")
        if unread:
            parts.append("<p>Note: Gemini could not read these editions, so they are not covered: " + html.escape(", ".join(unread)) + "</p>")
        parts.append("<p>The script and voices are AI-generated from the newsletters, so check the original edition before relying on a specific number.</p>")
        result = {"status": "ok", "subject": f"Good morning! TLDR Daily for {day}: {info['title']}", "html": "\n".join(parts),
                  "detail": f"{info['minutes']} min, {pub['episodes']} episodes in feed"}
    except Exception as e:  # report every failure by email rather than dying silently
        err = f"{e}\n{traceback.format_exc()[-600:]}"
        result = {"status": "error", "subject": f"TLDR Daily for {day} did not publish",
                  "html": f"<p>Good morning. Today's TLDR Daily episode ({day}) could not be made.</p>"
                          f"<p><b>What went wrong:</b> {html.escape(explain(err))}</p>"
                          f"<p>Technical detail:</p><pre>{html.escape(str(e)[-700:])}</pre>",
                  "detail": err}
    json.dump(result, open(result_path, "w"), indent=1)
    print(result["status"], result["detail"][:300])


if __name__ == "__main__":
    main()
