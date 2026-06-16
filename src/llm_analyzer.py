import os
import json
import requests
from pathlib import Path


OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
OPENROUTER_URL     = "https://openrouter.ai/api/v1/chat/completions"
MODEL              = "anthropic/claude-3-haiku"

# System prompt establishes the LLM's role and instructs it to produce grounded, severity-classified output rather than generic assessments
SYSTEM_PROMPT = """You are an expert audio forensics analyst specializing in legal court deposition recordings.
Your job is to analyze audio quality reports and provide actionable insights for legal teams.

When analyzing, you must:
- Reference specific timestamps when mentioning silence or quality issues
- Classify each issue by severity: [CRITICAL], [WARNING], or [INFO]
- Be concise but specific — avoid generic statements
- Base all observations strictly on the provided data
- Suggest concrete, actionable remediation steps"""


def _call_llm(prompt: str, max_tokens: int = 1000) -> str:
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/audio-analysis-agent",
        "X-Title": "Audio Analysis Agent"
    }

    payload = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": prompt}
        ]
    }

    response = requests.post(
        OPENROUTER_URL,
        headers=headers,
        json=payload,
        timeout=60
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"OpenRouter API error {response.status_code}: {response.text}"
        )

    data = response.json()
    return data["choices"][0]["message"]["content"]


def generate_insights(report: dict) -> str:
    # Extract all relevant fields from the report dict to build the prompt
    # Silence segments are formatted as a human-readable list with timestamps
    file_name    = report["file_name"]
    duration     = report["duration_seconds"]
    metadata     = report["metadata"]
    quality      = report["audio_quality"]
    issues       = report["issues"]
    silence_segs = quality["silence_segments"]

    silence_detail = "\n".join([
        f"  - {s['timestamp_range']} ({s['duration_seconds']}s)"
        for s in silence_segs
    ]) or "  None detected"

    # The prompt includes all metadata, quality metrics, silence timestamps, and detected issues so the LLM response is grounded in the actual data
    prompt = f"""Analyze this audio quality report for a court deposition recording:

FILE: {file_name}
DURATION: {duration}s ({duration/60:.1f} minutes)

TECHNICAL METADATA:
- Codec: {metadata['codec']}
- Bitrate: {metadata['bitrate_kbps']} kbps
- Sample rate: {metadata['sample_rate_hz']} Hz
- Channels: {metadata['channel_layout']}
- File size: {metadata['file_size_mb']} MB

AUDIO QUALITY METRICS:
- Silence ratio: {quality['silence_ratio']:.1%} of total audio
- Total silence: {quality['total_silence_seconds']}s
- Clipping detected: {quality['clipping_detected']}
- Peak level: {quality['peak_db']} dB
- Average volume: {quality['avg_volume_db']} dB
- Max volume: {quality['max_volume_db']} dB
- Low volume flag: {quality['low_volume_detected']}

SILENCE SEGMENTS:
{silence_detail}

DETECTED ISSUES:
{chr(10).join(f'  - {issue}' for issue in issues) if issues else '  None'}

Provide:
1. SUMMARY: 2-3 sentence overall assessment of this recording's quality and usability
2. ISSUES: For each detected issue, classify severity and explain impact on legal usability
3. RECOMMENDATIONS: Specific actions to fix or prevent each issue"""

    try:
        return _call_llm(prompt, max_tokens=1000)
    except Exception as e:
        return _fallback_insights(report, error=str(e))


def suggest_actions(report: dict) -> str:
    issues   = report["issues"]
    quality  = report["audio_quality"]
    metadata = report["metadata"]

    # Skip the LLM call entirely if no issues were detected
    if not issues:
        return "No critical actions required. Audio meets minimum quality standards for court use."

    # The action prompt focuses on remediation rather than analysis, and explicitly requests a priority-ordered numbered list
    prompt = f"""Based on this court deposition audio analysis, provide a prioritized action plan:

FILE: {report['file_name']}
ISSUES FOUND: {json.dumps(issues, indent=2)}

CONTEXT:
- Clipping: {quality['clipping_detected']} (peak: {quality['peak_db']} dB)
- Silence ratio: {quality['silence_ratio']:.1%}
- Bitrate: {metadata['bitrate_kbps']} kbps
- Sample rate: {metadata['sample_rate_hz']} Hz

Return a numbered action list ordered by priority (most critical first).
Each action must be specific and actionable — include tool names or settings where relevant.
Maximum 5 actions."""

    try:
        return _call_llm(prompt, max_tokens=600)
    except Exception:
        return _fallback_actions(report)


def _fallback_insights(report: dict, error: str = None) -> str:
    # Rules-based fallback that produces structured output without any API call
    # Activated automatically when the LLM API is unavailable for any reason
    issues   = report["issues"]
    quality  = report["audio_quality"]
    metadata = report["metadata"]
    lines    = []

    if error:
        lines.append(f"[Fallback mode — LLM unavailable: {error}]\n")

    if not issues:
        lines.append(
            f"SUMMARY: {report['file_name']} appears to be in good condition. "
            f"No significant quality issues detected across {report['duration_seconds']}s of audio."
        )
        return "\n".join(lines)

    lines.append(f"SUMMARY: {len(issues)} issue(s) detected in {report['file_name']}.")

    # Assign severity labels based on keyword matching against the issue text
    lines.append("\nISSUES:")
    for issue in issues:
        if "clipping" in issue.lower():
            lines.append(f"  [CRITICAL] {issue} — may render audio inadmissible.")
        elif "bitrate" in issue.lower():
            lines.append(f"  [WARNING] {issue} — audio intelligibility may be reduced.")
        elif "silence" in issue.lower():
            lines.append(f"  [WARNING] {issue} — review for missing testimony.")
        else:
            lines.append(f"  [INFO] {issue}")

    # Generate recommendations only for the issues that are actually present
    lines.append("\nRECOMMENDATIONS:")
    if quality["clipping_detected"]:
        lines.append("  - Reduce recording input gain to prevent clipping in future sessions.")
    if quality["silence_ratio"] > 0.2:
        lines.append("  - Review silence segments for missing audio or recording gaps.")
    if metadata["bitrate_kbps"] < 64:
        lines.append("  - Re-encode at minimum 128 kbps for archival quality.")

    return "\n".join(lines)


def _fallback_actions(report: dict) -> str:
    # Rules-based fallback for action suggestions when the LLM call fails
    actions  = []
    quality  = report["audio_quality"]
    metadata = report["metadata"]

    if quality["clipping_detected"]:
        actions.append("1. [CRITICAL] Reduce microphone input gain by 6-10 dB to eliminate clipping.")
    if metadata["bitrate_kbps"] < 64:
        actions.append(f"2. [WARNING] Re-encode file at 128 kbps minimum using: ffmpeg -i input.mp3 -b:a 128k output.mp3")
    if quality["silence_ratio"] > 0.2:
        actions.append("3. [WARNING] Manually review silence segments for missing testimony.")
    if not actions:
        actions.append("1. [INFO] No immediate actions required.")

    return "\n".join(actions)


if __name__ == "__main__":
    # Sample report used for quick testing of both LLM and fallback paths
    sample_report = {
        "file_name": "bad_audio.mp3",
        "duration_seconds": 121.21,
        "metadata": {
            "file_name": "bad_audio.mp3",
            "file_path": "/app/samples/bad_audio.mp3",
            "file_size_bytes": 715068,
            "file_size_mb": 0.68,
            "duration_seconds": 121.21,
            "bitrate_kbps": 47.2,
            "codec": "mp3",
            "sample_rate_hz": 16000,
            "channels": 1,
            "channel_layout": "mono"
        },
        "audio_quality": {
            "silence_segments": [
                {"start_seconds": 32.47, "end_seconds": 39.43,
                    "duration_seconds": 6.95, "timestamp_range": "00:32 - 00:39"}
            ],
            "silence_ratio": 0.134,
            "total_silence_seconds": 16.24,
            "clipping_detected": True,
            "peak_db": -0.4,
            "clipping_segments_count": 1,
            "avg_volume_db": -16.6,
            "max_volume_db": -0.4,
            "low_volume_detected": False
        },
        "issues": [
            "Audio clipping detected in 1 segment(s) (peak: -0.4 dB)",
            "Low bitrate: 47.2 kbps (recommended minimum: 64.0 kbps)"
        ]
    }

    print("--- INSIGHTS ---")
    print(generate_insights(sample_report))

    print("\n--- ACTIONS ---")
    print(suggest_actions(sample_report))