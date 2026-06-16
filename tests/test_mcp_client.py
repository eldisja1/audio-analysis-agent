import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from audio_extractor import get_audio_metadata
from audio_quality import detect_silence, detect_clipping, get_volume_stats


# Collect all mp3 and wav sample files to be tested
SAMPLE_FILES = list(Path("samples").glob("*.mp3")) + list(Path("samples").glob("*.wav"))

def print_result(tool_name: str, result: dict):
    print(f"\n  Tool: {tool_name}")
    print(f"  Result: {json.dumps(result, indent=4)}")

def test_all_tools(file_path: str):
    print(f"\n{'='*60}")
    print(f"Testing all MCP tools on: {Path(file_path).name}")
    print(f"{'='*60}")

    # Test 1: verify metadata extraction returns required fields
    print("\n[1/4] get_audio_metadata")
    result = get_audio_metadata(file_path)
    print_result("get_audio_metadata", result)
    assert "duration_seconds" in result
    assert "bitrate_kbps" in result
    assert "sample_rate_hz" in result
    print("  PASSED")

    # Test 2: verify silence detection returns a valid segment list with summary stats
    print("\n[2/4] detect_silence")
    segments = detect_silence(file_path)
    result = {
        "silence_segments": segments,
        "count": len(segments),
        "total_silence_seconds": round(
            sum(s["duration_seconds"] for s in segments if s["duration_seconds"]), 2
        )
    }
    print_result("detect_silence", result)
    assert isinstance(segments, list)
    print("  PASSED")

    # Test 3: verify clipping detection returns expected fields
    print("\n[3/4] detect_clipping")
    result = detect_clipping(file_path)
    print_result("detect_clipping", result)
    assert "clipping_detected" in result
    assert "peak_db" in result
    print("  PASSED")

    # Test 4: verify volume stats returns average and max volume fields
    print("\n[4/4] get_volume_stats")
    result = get_volume_stats(file_path)
    print_result("get_volume_stats", result)
    assert "avg_volume_db" in result
    assert "max_volume_db" in result
    print("  PASSED")

    print(f"\nAll tools passed for: {Path(file_path).name}")


if __name__ == "__main__":
    if not SAMPLE_FILES:
        print("No audio files found in /samples")
        sys.exit(1)

    passed = 0
    failed = 0

    # Run all tool tests for each sample file and track pass/fail counts
    for f in SAMPLE_FILES:
        try:
            test_all_tools(str(f))
            passed += 1
        except AssertionError as e:
            print(f"  FAILED: {e}")
            failed += 1
        except Exception as e:
            print(f"  ERROR: {e}")
            failed += 1

    print(f"\n{'='*60}")
    print(f"Results: {passed} passed, {failed} failed")
    print(f"{'='*60}")