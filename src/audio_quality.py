import subprocess
import re
import os
from pathlib import Path
import sys


# Configurable thresholds for all quality detection functions.
# These values can be adjusted here without modifying any other module.
SILENCE_THRESHOLD_DB    = -40     # lower is more sensitive to silence
SILENCE_MIN_DURATION    = 2.0     # minimum seconds for a segment to qualify
LOW_VOLUME_THRESHOLD_DB = -40     # average volume below this is flagged
CLIPPING_THRESHOLD_DB   = -1.0    # peak above this is flagged as clipping


def detect_silence(file_path: str,
                    threshold_db: float = SILENCE_THRESHOLD_DB,
                    min_duration: float = SILENCE_MIN_DURATION) -> dict:
    cmd = [
        "ffmpeg",
        "-i", file_path,
        "-af", f"silencedetect=noise={threshold_db}dB:d={min_duration}",
        "-f", "null",
        "-"
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg timed out on: {file_path}")

    # ffmpeg writes silencedetect filter output to stderr, not stdout
    output = result.stderr

    # Extract all silence_start, silence_end, and silence_duration values using regex against the raw stderr text
    starts    = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", output)]
    ends      = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", output)]
    durations = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", output)]

    # If the file ends while still in a silence period, ffmpeg may not emit a silence_end line, so end and duration are treated as optional
    segments = []
    for i, start in enumerate(starts):
        end      = ends[i]      if i < len(ends)      else None
        duration = durations[i] if i < len(durations) else None
        segments.append({
            "start_seconds":    round(start, 2),
            "end_seconds":      round(end, 2) if end else None,
            "duration_seconds": round(duration, 2) if duration else None,
            "timestamp_range":  f"{_fmt_time(start)} – {_fmt_time(end) if end else '?'}"
        })

    return segments


def detect_clipping(file_path: str,
                    threshold_db: float = CLIPPING_THRESHOLD_DB) -> dict:
    cmd = [
        "ffmpeg",
        "-i", file_path,
        "-af", "volumedetect",
        "-f", "null",
        "-"
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg timed out on: {file_path}")

    output = result.stderr

    # Extract the max_volume value reported by the volumedetect filter.
    max_match = re.search(r"max_volume:\s*([-\d.]+)\s*dB", output)

    if not max_match:
        return {
            "clipping_detected":       False,
            "peak_db":                 None,
            "clipping_segments_count": 0
        }

    max_peak          = float(max_match.group(1))
    clipping_detected = max_peak >= threshold_db

    return {
        "clipping_detected":       clipping_detected,
        "peak_db":                 round(max_peak, 2),
        "clipping_segments_count": 1 if clipping_detected else 0
    }


def get_volume_stats(file_path: str,
                        low_volume_threshold: float = LOW_VOLUME_THRESHOLD_DB) -> dict:
    cmd = [
        "ffmpeg",
        "-i", file_path,
        "-af", "volumedetect",
        "-f", "null",
        "-"
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffmpeg timed out on: {file_path}")

    output = result.stderr

    # Parse mean_volume and max_volume from the volumedetect filter output
    mean_match = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", output)
    max_match  = re.search(r"max_volume:\s*([-\d.]+)\s*dB",  output)

    mean_db = float(mean_match.group(1)) if mean_match else None
    max_db  = float(max_match.group(1))  if max_match  else None

    return {
        "avg_volume_db":      mean_db,
        "max_volume_db":      max_db,
        "low_volume_detected": mean_db < low_volume_threshold if mean_db is not None else False
    }


def analyze_audio_quality(file_path: str, duration_seconds: float) -> dict:
    silence_segments = detect_silence(file_path)
    volume           = get_volume_stats(file_path)

    # Derive clipping status from the volumedetect max_volume result rather than running a separate ffmpeg pass with the astats filter
    max_peak          = volume["max_volume_db"]
    clipping_detected = max_peak >= CLIPPING_THRESHOLD_DB if max_peak is not None else False

    total_silence = sum(
        s["duration_seconds"] for s in silence_segments
        if s["duration_seconds"] is not None
    )
    silence_ratio = round(total_silence / duration_seconds, 4) if duration_seconds > 0 else 0

    return {
        "silence_segments":        silence_segments,
        "silence_ratio":           silence_ratio,
        "total_silence_seconds":   round(total_silence, 2),
        "clipping_detected":       clipping_detected,
        "peak_db":                 max_peak,
        "clipping_segments_count": 1 if clipping_detected else 0,
        "avg_volume_db":           volume["avg_volume_db"],
        "max_volume_db":           max_peak,
        "low_volume_detected":     volume["low_volume_detected"],
    }


def _fmt_time(seconds: float) -> str:
    if seconds is None:
        return "?"
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}:{s:02d}"


if __name__ == "__main__":
    from pathlib import Path
    from rich import print as rprint

    samples_dir = Path("samples")
    files = list(samples_dir.glob("*.mp3")) + list(samples_dir.glob("*.wav"))

    if not files:
        print("No audio files found in /samples")
        exit(1)

    for f in files:
        print(f"\n{'─'*50}")
        print(f"Analyzing: {f.name}")
        try:
            # Fetch the real duration from audio_extractor before running quality analysis
            sys.path.insert(0, str(Path(__file__).parent))
            from audio_extractor import get_audio_metadata

            meta   = get_audio_metadata(str(f))
            result = analyze_audio_quality(str(f), duration_seconds=meta["duration_seconds"])
            rprint(result)
        except Exception as e:
            print(f"Error: {e}")