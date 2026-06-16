import subprocess
import json
import os
from pathlib import Path


def get_audio_metadata(file_path: str) -> dict:
    path = Path(file_path)

    # Verify the path exists and points to a file before invoking ffprobe
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")

    # Build the ffprobe command with JSON output and full stream and format info
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
        file_path
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"ffprobe timed out on file: {file_path}")
    except FileNotFoundError:
        raise RuntimeError("ffprobe not found. Make sure ffmpeg is installed.")

    # A non-zero return code indicates ffprobe could not process the file
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed on '{path.name}': {result.stderr.strip()}")

    # Parse the JSON output written to stdout by ffprobe
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"Failed to parse ffprobe output for: {file_path}")

    # Locate the first audio stream in the streams array.
    audio_stream = None
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "audio":
            audio_stream = stream
            break

    if audio_stream is None:
        raise ValueError(f"No audio stream found in file: {path.name}")

    # The format section contains container-level fields such as duration, overall bitrate, and file size
    fmt = data.get("format", {})

    # Extract and normalise all relevant fields into a flat dict
    metadata = {
        "file_name":        path.name,
        "file_path":        str(path.resolve()),
        "file_size_bytes":  int(fmt.get("size", 0)),
        "file_size_mb":     round(int(fmt.get("size", 0)) / (1024 * 1024), 2),
        "duration_seconds": round(float(fmt.get("duration", 0)), 2),
        "bitrate_kbps":     round(int(fmt.get("bit_rate", 0)) / 1000, 1),
        "codec":            audio_stream.get("codec_name", "unknown"),
        "sample_rate_hz":   int(audio_stream.get("sample_rate", 0)),
        "channels":         int(audio_stream.get("channels", 0)),
        "channel_layout":   audio_stream.get("channel_layout", "unknown"),
    }

    return metadata


if __name__ == "__main__":
    import sys
    from rich import print as rprint

    # Run this module directly to inspect all files in /samples.
    samples_dir = Path("samples")
    files = list(samples_dir.glob("*.mp3")) + list(samples_dir.glob("*.wav"))

    if not files:
        print("No audio files found in /samples")
        sys.exit(1)

    for f in files:
        print(f"\n{'─'*50}")
        try:
            meta = get_audio_metadata(str(f))
            rprint(meta)
        except Exception as e:
            print(f"Error on {f.name}: {e}")