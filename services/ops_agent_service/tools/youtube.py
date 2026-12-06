"""Reliable multi-language YouTube transcript tool (Hebrew, English, auto-generated)."""

from __future__ import annotations

import json
import re

from services.ops_agent_service.output_budget import budget_tool_output

_YT_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})")


def extract_youtube_video_id(video_url: str) -> str:
    raw = video_url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    match = _YT_ID_RE.search(raw)
    if match:
        return match.group(1)
    raise ValueError(f"Invalid YouTube URL or video ID: {video_url}")


@budget_tool_output()
def get_youtube_transcript(video_url: str, languages: str = "he,iw,en") -> str:
    """Fetch a YouTube video transcript in Hebrew, English, or any available caption language."""
    try:
        video_id = extract_youtube_video_id(video_url)
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return json.dumps({"error": "youtube-transcript-api is not installed"}, ensure_ascii=False)

    pref_langs = [lang.strip() for lang in languages.split(",") if lang.strip()] or ["he", "iw", "en"]
    api = YouTubeTranscriptApi()
    try:
        fetched = api.fetch(video_id, languages=pref_langs)
    except Exception:
        try:
            transcript_list = api.list(video_id)
            first = next(iter(transcript_list), None)
            if first is None:
                return json.dumps({"video_id": video_id, "error": "No captions available"}, ensure_ascii=False)
            fetched = first.fetch()
        except Exception as exc:
            return json.dumps({"video_id": video_id, "error": str(exc)}, ensure_ascii=False)

    lines = [f"[{int(seg.start // 60):02d}:{int(seg.start % 60):02d}] {seg.text}" for seg in fetched if seg.text]
    return json.dumps(
        {
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "segments": len(lines),
            "transcript": "\n".join(lines),
        },
        ensure_ascii=False,
    )
