#!/usr/bin/env python3
"""TLDR Daily: turn the day's TLDR editions into a two-host podcast MP3.

Gemini does the reading, the writing and the voices; this script only glues it together.

Usage:
  python3 tldrpod.py --date 2026-12-18 --editions tech,ai,infosec,... [--out DIR]
  python3 tldrpod.py --date 2026-12-18 --text-dir DIR_OF_EMAIL_TXT       (fallback)

Needs GEMINI_API_KEY in the environment (or a file path in GEMINI_API_KEY_FILE), and ffmpeg.
"""
import argparse, base64, json, os, re, subprocess, sys, time, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Gmail display name -> tldr.tech archive slug
EDITION_SLUGS = {
    "TLDR": "tech", "TLDR AI": "ai", "TLDR Hardware": "hardware", "TLDR InfoSec": "infosec",
    "TLDR IT": "it", "TLDR Founders": "founders", "TLDR Design": "design", "TLDR Dev": "dev",
    "TLDR DevOps": "devops", "TLDR Marketing": "marketing", "TLDR Product": "product",
    "TLDR Crypto": "crypto", "TLDR Fintech": "fintech", "TLDR Data": "data",
}


def key():
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    if not k and os.environ.get("GEMINI_API_KEY_FILE"):
        k = open(os.environ["GEMINI_API_KEY_FILE"]).read().strip()
    if not k:
        sys.exit("GEMINI_API_KEY is not set")
    return k


def gemini(model, body, tries=6):
    req = urllib.request.Request(
        API.format(model=model), data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key()})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                wait = min(90, 10 * 2 ** i)
                print(f"  {model}: HTTP {e.code}, retrying in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"{model}: HTTP {e.code}: {msg}")
        except (urllib.error.URLError, TimeoutError) as e:
            if i < tries - 1:
                time.sleep(10)
                continue
            raise


def text_of(resp):
    parts = resp.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def write_script(cfg, date, urls=None, texts=None):
    h = cfg["hosts"]
    words = int(cfg["target_minutes"] * 150)
    src = ("Read every one of these TLDR newsletter editions from " + date + ":\n" + "\n".join(urls)
           if urls else "Here are today's TLDR newsletter editions:\n\n" + "\n\n=====\n\n".join(texts))
    prompt = f"""{src}

Write the script for today's episode of "{cfg['show_name']}", a podcast hosted by {h[0]['name']} and {h[1]['name']}.
Listener: {cfg['listener']}
Tone: {cfg['style']}
Structure: {cfg['structure']}
Editorial focus: {cfg.get('focus', 'none')}

Rules:
- Between {int(words*0.92)} and {int(words*1.08)} words of dialogue in total (roughly {cfg['target_minutes']} minutes spoken). Stay inside that range: cut stories rather than run long.
- Use contractions everywhere (I'm, it's, let's, we're), the way people actually talk.
- The hosts only know what is in the newsletters plus general background knowledge. They never claim to have watched, attended, tested or listened to anything.
- Pick the biggest stories across ALL editions; merge duplicates that appear in several editions.
- Get facts, numbers and names exactly right from the newsletters; never invent details.
- Skip sponsor and advertising sections entirely.
- Write for the ear: short sentences, contractions, natural interruptions. No URLs, no emoji, no stage directions, no markdown.
- Say the date naturally in the intro.

Return ONLY JSON, no code fences, in this shape:
{{"title": "episode title", "highlights": ["5 to 7 one-line teasers of the main stories, plain text, under 110 characters each"], "stories": [{{"headline": "...", "edition": "TLDR AI", "url": "link if known"}}],
  "turns": [{{"speaker": "{h[0]['name']}", "text": "..."}}, {{"speaker": "{h[1]['name']}", "text": "..."}}]}}"""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.9, "maxOutputTokens": 32000}}
    if urls:
        body["tools"] = [{"url_context": {}}]
    else:
        body["generationConfig"]["responseMimeType"] = "application/json"
    resp = gemini(cfg["script_model"], body)
    raw = text_of(resp).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group(0) if m else raw)
    if urls:
        c0 = resp.get("candidates", [{}])[0]
        m0 = c0.get("urlContextMetadata") or c0.get("url_context_metadata") or {}
        meta = m0.get("urlMetadata") or m0.get("url_metadata") or []
        status = {(u.get("retrievedUrl") or u.get("retrieved_url")): str(u.get("urlRetrievalStatus") or u.get("url_retrieval_status")) for u in meta}
        data["_url_status"] = status
        data["_urls_unread"] = [u for u in urls if "SUCCESS" not in status.get(u, "")]
        if len(data["_urls_unread"]) == len(urls):
            raise RuntimeError("Gemini could not read any of today's TLDR editions, so no episode was made (no editions today, or tldr.tech was unreachable).")
        if data["_urls_unread"]:
            print("  WARNING: Gemini did not confirm reading: " + ", ".join(data["_urls_unread"]), file=sys.stderr)
    names = {x["name"] for x in h}
    data["turns"] = [{"speaker": t["speaker"], "text": contract(t["text"].strip())}
                     for t in data["turns"] if t.get("speaker") in names and t.get("text", "").strip()]
    return data


CONTRACTIONS = [
    (r"\b(I) am\b", r"\1'm"), (r"\b(Let) us\b", r"\1's"), (r"\b(let) us\b", r"\1's"),
    (r"\b(it|that|there|here|what|who|he|she)\s+is\b(?!\s*(?:not\b|[.,?!;:)]|$))", r"\1's"),
    (r"\b(we|you|they)\s+are\b(?!\s*(?:not\b|[.,?!;:)]|$))", r"\1're"), (r"\b(we|you|they|I)\s+have\b(?= (?:been|got|seen|also|just|already)\b)", r"\1've"),
    (r"\b(we|you|they|I|it|that)\s+will\b(?!\s*(?:not\b|[.,?!;:)]|$))", r"\1'll"),
    (r"\b(do|does|did|is|are|was|were|has|have|had|would|could|should)\s+not\b", r"\1n't"),
    (r"\bcan\s?not\b", "can't"), (r"\bCan\s?not\b", "Can't"), (r"\bwill not\b", "won't"), (r"\bWill not\b", "Won't"),
]


def contract(text):
    """Gemini sometimes ignores the 'use contractions' rule; fix the common cases so the voices sound natural."""
    for pat, rep in CONTRACTIONS:
        text = re.sub(pat, rep, text, flags=re.I if pat.startswith(r"\b(it|") or pat.startswith(r"\b(we|") or pat.startswith(r"\b(do|") else 0)
    return text


def opening_turns(cfg, date):
    """A short non-tech cold open: one Thirukkural verse (picked by date from kural.json), explained briefly."""
    import random
    kurals = json.load(open(os.path.join(HERE, "kural.json")))
    k = random.Random(date).choice([x for x in kurals if x["n"] <= 1080])   # virtue and wealth sections
    h = cfg["hosts"]
    prompt = f"""Write a short cold open (90 to 130 words, 4 to 6 turns) for the podcast "{cfg['show_name']}", hosted by {h[0]['name']} and {h[1]['name']}.
It comes BEFORE the show's welcome, so do not say the date, do not welcome listeners to the show, and do not mention any news.
Content: a warm good-morning, then today's verse from the Thirukkural, the classical Tamil text by Thiruvalluvar.
Verse number {k['n']}. Its meaning, which you must convey faithfully and not embellish: "{k['meaning']}"
Say that it's kural number {k['n']}, give the meaning in plain modern English, add one brief, down-to-earth thought on how it applies to an ordinary day (nothing about technology or work software), and keep it light and cheerful, with at most one gentle joke.
Do not quote any Tamil and do not invent other verses. End with a one-line handoff such as "Alright, on to the news."
Tone: {cfg['style']}
Use contractions. No stage directions, no emoji.
Return ONLY JSON: {{"turns": [{{"speaker": "{h[0]['name']}", "text": "..."}}]}}"""
    resp = gemini(cfg["script_model"], {"contents": [{"parts": [{"text": prompt}]}],
                                        "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"}})
    names = {x["name"] for x in h}
    turns = [{"speaker": t["speaker"], "text": contract(t["text"].strip())}
             for t in json.loads(text_of(resp))["turns"] if t.get("speaker") in names and t.get("text", "").strip()]
    return k, turns


def chunks(turns, limit):
    cur, n = [], 0
    for t in turns:
        w = len(t["text"].split())
        if cur and n + w > limit:
            yield cur
            cur, n = [], 0
        cur.append(t)
        n += w
    if cur:
        yield cur


def tts(cfg, turns):
    """Voice one chunk of dialogue. Returns (audio bytes, mime type)."""
    h = cfg["hosts"]
    speech = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
        {"speaker": x["name"], "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": x["voice"]}}} for x in h]}}
    if cfg.get("tts_per_turn_speaker", True):
        # Newer TTS models (gemini-3.x-flash-tts): one part per turn, tagged with its speaker.
        parts = [{"text": t["text"], "speechMetadata": {"speaker": t["speaker"]}} for t in turns]
    else:
        # Older preview models (gemini-2.5-*-preview-tts): one "Name: line" transcript with a style lead-in.
        convo = "\n".join(f"{t['speaker']}: {t['text']}" for t in turns)
        parts = [{"text": f"Perform this podcast conversation. Tone: {cfg['style']}\n\n{convo}"}]
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech}}
    resp = gemini(cfg["tts_model"], body)
    cand = resp["candidates"][0]
    blobs = [p["inlineData"] for p in cand.get("content", {}).get("parts", []) if "inlineData" in p]
    audio = b"".join(base64.b64decode(b["data"]) for b in blobs)
    if not audio or cand.get("finishReason") not in (None, "STOP"):
        raise ChunkFailed(f"TTS finishReason={cand.get('finishReason')} bytes={len(audio)}")
    return audio, blobs[0].get("mimeType", "")


class ChunkFailed(Exception):
    pass


def to_wav(audio, mime, path):
    """Normalise whatever the model returned to 24 kHz mono 16-bit WAV."""
    src = ["-f", "s16le", "-ar", "24000", "-ac", "1"] if ("L16" in mime or "pcm" in mime) and audio[:4] != b"RIFF" else []
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *src, "-i", "pipe:0", "-ar", "24000", "-ac", "1",
                    "-c:a", "pcm_s16le", path], input=audio, check=True)


def tts_safe(cfg, turns, path):
    """Voice a chunk into `path`; if the model cuts a chunk short, split it in two and retry."""
    try:
        audio, mime = tts(cfg, turns)
        to_wav(audio, mime, path)
        return [path]
    except ChunkFailed as e:
        if len(turns) < 2:
            raise
        print(f"  splitting chunk after: {e}", file=sys.stderr)
        mid = len(turns) // 2
        return tts_safe(cfg, turns[:mid], path[:-4] + "a.wav") + tts_safe(cfg, turns[mid:], path[:-4] + "b.wav")


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--editions", help="comma list of slugs (tech,ai,...) or Gmail display names")
    ap.add_argument("--text-dir", help="fallback: folder of .txt email bodies")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "episodes"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--script-only", action="store_true")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    out = os.path.abspath(os.path.join(a.out, a.date))
    os.makedirs(out, exist_ok=True)

    script_path = os.path.join(out, "script.json")
    if os.path.exists(script_path):
        data = json.load(open(script_path))
        print("Reusing existing script.json")
    else:
        if a.text_dir:
            texts = [open(os.path.join(a.text_dir, f)).read() for f in sorted(os.listdir(a.text_dir)) if f.endswith(".txt")]
            data = write_script(cfg, a.date, texts=texts)
        else:
            slugs = [EDITION_SLUGS.get(e.strip(), e.strip().lower()) for e in a.editions.split(",") if e.strip()]
            urls = [f"https://tldr.tech/{s}/{a.date}" for s in slugs]
            data = write_script(cfg, a.date, urls=urls)
        if cfg.get("kural_opening", True):
            data["kural"], opening = opening_turns(cfg, a.date)
            data["turns"] = opening + data["turns"]
        json.dump(data, open(script_path, "w"), indent=1, ensure_ascii=False)
    nwords = sum(len(t["text"].split()) for t in data["turns"])
    print(f"Script: {data.get('title')!r}, {len(data['turns'])} turns, {nwords} words (~{nwords/150:.0f} min)")
    if a.script_only:
        return

    wavs = []
    for i, c in enumerate(chunks(data["turns"], cfg["tts_chunk_words"])):
        part = os.path.join(out, f"part{i:02d}.wav")
        done = sorted(f for f in os.listdir(out) if f.startswith(f"part{i:02d}") and f.endswith(".wav"))
        if done:
            wavs += [os.path.join(out, f) for f in done]
            continue
        print(f"  voicing part {i+1} ({sum(len(t['text'].split()) for t in c)} words)", flush=True)
        wavs += tts_safe(cfg, c, part)
    lst = os.path.join(out, "parts.txt")
    open(lst, "w").write("".join(f"file '{w}'\n" for w in wavs))
    mp3 = os.path.join(out, f"tldr-daily-{a.date}.mp3")
    full = os.path.join(out, "full.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", full], check=True)
    # Pick the highest standard bitrate that keeps the file under the email attachment limit.
    fit = cfg.get("max_mp3_mb", 7.0) * 8 * 1024 * 1024 / duration(full) / 1000
    want = int(str(cfg["mp3_bitrate"]).rstrip("k"))
    kbps = max([k for k in (24, 32, 40, 48, 56, 64, 80, 96) if k <= min(fit, want)] or [24])
    wavs.append(full)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", full,
                    "-b:a", f"{kbps}k", "-metadata", f"title={data.get('title', a.date)}",
                    "-metadata", f"artist={cfg['show_name']}", mp3], check=True)
    # Full-quality copy for the podcast feed, which has no size limit.
    hq = os.path.join(out, f"tldr-daily-{a.date}-hq.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", full, "-b:a", cfg["mp3_bitrate"],
                    "-metadata", f"title={data.get('title', a.date)}", "-metadata", f"artist={cfg['show_name']}", hq], check=True)
    secs = duration(mp3)
    for f in wavs + [lst]:
        os.remove(f)
    notes = os.path.join(out, "shownotes.txt")
    with open(notes, "w") as f:
        f.write(f"{data.get('title')}\n{cfg['show_name']}, {a.date}, {secs/60:.0f} min\n\n")
        if data.get("kural"):
            f.write(f"Today's Thirukkural ({data['kural']['n']}): {data['kural']['tamil']}\n{data['kural']['meaning']}\n\n")
        f.write("Stories:\n")
        for s in data.get("stories", []):
            f.write(f"- {s.get('headline')} ({s.get('edition', '')}) {s.get('url', '')}\n")
    print(json.dumps({"mp3": mp3, "mp3_hq": hq, "email_kbps": kbps, "minutes": round(secs / 60, 1), "bytes": os.path.getsize(mp3),
                      "title": data.get("title"), "shownotes": notes}))


if __name__ == "__main__":
    main()
