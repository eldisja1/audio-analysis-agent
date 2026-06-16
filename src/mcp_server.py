import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fastmcp import FastMCP
from audio_extractor import get_audio_metadata as _get_audio_metadata
from audio_quality import detect_silence as _detect_silence
from audio_quality import detect_clipping as _detect_clipping
from audio_quality import get_volume_stats as _get_volume_stats


# Initialize the MCP server instance with a descriptive agent name
mcp = FastMCP(name="audio-analysis-agent")


# Tool to extract technical metadata from an audio file
@mcp.tool()
def get_audio_metadata(file_path: str) -> dict:
    # Returns duration, bitrate, sample_rate, channels, codec, and file_size
    # file_path: Absolute or relative path to the audio file
    return _get_audio_metadata(file_path)


# Tool to detect silence segments in an audio file using ffmpeg silencedetect filter
@mcp.tool()
def detect_silence(
    file_path: str,
    threshold_db: float = -40.0,
    min_duration: float = 2.0
) -> dict:
    # file_path: Path to the audio file
    # threshold_db: Volume threshold in dB below which audio is considered silence (default: -40.0)
    # min_duration: Minimum duration in seconds for a segment to qualify as silence (default: 2.0)
    segments = _detect_silence(file_path, threshold_db, min_duration)
    return {
        "silence_segments": segments,
        "count": len(segments),
        # Sum all valid segment durations and round to 2 decimal places
        "total_silence_seconds": round(
            sum(s["duration_seconds"] for s in segments if s["duration_seconds"]), 2
        )
    }


# Tool to detect audio clipping using ffmpeg volumedetect filter
@mcp.tool()
def detect_clipping(
    file_path: str,
    threshold_db: float = -1.0
) -> dict:
    # Clipping is flagged when peak volume exceeds the given threshold
    # file_path: Path to the audio file
    # threshold_db: Peak level in dB above which clipping is flagged (default: -1.0)
    return _detect_clipping(file_path, threshold_db)


# Tool to retrieve average and peak volume statistics from an audio file
@mcp.tool()
def get_volume_stats(
    file_path: str,
    low_volume_threshold: float = -40.0
) -> dict:
    # Uses ffmpeg volumedetect to compute volume metrics
    # file_path: Path to the audio file
    # low_volume_threshold: Average volume below this value is flagged as low (default: -40.0)
    return _get_volume_stats(file_path, low_volume_threshold)



if __name__ == "__main__":
    mcp.run()