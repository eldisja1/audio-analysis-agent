import sys
import json
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from report_generator import generate_report
from batch_processor import process_batch
from agent import run_agent_local
from models import AudioReport


SAMPLES_DIR = Path("samples")
BAD_AUDIO   = str(SAMPLES_DIR / "bad_audio.mp3")
GOOD_AUDIO  = str(SAMPLES_DIR / "moonlight-plaza.mp3")
OUTPUT_DIR  = "outputs/test_outputs"


# End-to-end tests covering the full pipeline: file input through metadata, quality, report, and LLM insights

class TestEndToEnd:

    def test_full_pipeline_bad_audio(self):
        report = generate_report(BAD_AUDIO, output_dir=OUTPUT_DIR)
        assert isinstance(report, AudioReport)
        assert report.file_name == "bad_audio.mp3"
        assert report.duration_seconds > 0
        assert report.metadata is not None
        assert report.audio_quality is not None
        assert isinstance(report.issues, list)

    def test_full_pipeline_good_audio(self):
        report = generate_report(GOOD_AUDIO, output_dir=OUTPUT_DIR)
        assert isinstance(report, AudioReport)
        assert report.file_name == "moonlight-plaza.mp3"
        assert report.issues == []

    def test_report_saved_to_disk(self):
        generate_report(BAD_AUDIO, output_dir=OUTPUT_DIR)
        output_file = Path(OUTPUT_DIR) / "bad_audio_report.json"
        assert output_file.exists()

    def test_report_json_is_valid(self):
        # Verify the saved JSON file contains the required top-level keys
        generate_report(BAD_AUDIO, output_dir=OUTPUT_DIR)
        output_file = Path(OUTPUT_DIR) / "bad_audio_report.json"
        with open(output_file) as f:
            data = json.load(f)
        assert "file_name"    in data
        assert "metadata"     in data
        assert "audio_quality" in data
        assert "issues"       in data

    def test_report_json_matches_schema(self):
        # Verify that nested metadata and audio_quality fields conform to the expected schema
        generate_report(BAD_AUDIO, output_dir=OUTPUT_DIR)
        output_file = Path(OUTPUT_DIR) / "bad_audio_report.json"
        with open(output_file) as f:
            data = json.load(f)
        meta = data["metadata"]
        assert "duration_seconds" in meta
        assert "bitrate_kbps"     in meta
        assert "sample_rate_hz"   in meta
        quality = data["audio_quality"]
        assert "silence_ratio"    in quality
        assert "clipping_detected" in quality
        assert "avg_volume_db"    in quality

    def test_llm_insights_present(self):
        report = generate_report(BAD_AUDIO, output_dir=OUTPUT_DIR)
        assert report.llm_insights is not None
        assert len(report.llm_insights) > 0

    def test_bad_audio_has_issues_good_does_not(self):
        # Bad audio should produce issues; good audio should produce none
        bad_report  = generate_report(BAD_AUDIO,  output_dir=OUTPUT_DIR)
        good_report = generate_report(GOOD_AUDIO, output_dir=OUTPUT_DIR)
        assert len(bad_report.issues) > 0
        assert len(good_report.issues) == 0


# Tests for batch processing multiple audio files concurrently

class TestBatchProcessing:

    def test_batch_processes_all_files(self):
        summary = process_batch(
            input_dir="samples",
            output_dir=OUTPUT_DIR,
            max_workers=2
        )
        assert summary["total_files"] == 2
        assert summary["successful"]  == 2
        assert summary["failed"]      == 0

    def test_batch_summary_has_aggregate_stats(self):
        # Ensure the batch summary includes all expected aggregate statistic keys
        summary = process_batch(
            input_dir="samples",
            output_dir=OUTPUT_DIR,
            max_workers=2
        )
        stats = summary["aggregate_stats"]
        assert "total_duration_seconds" in stats
        assert "avg_silence_ratio"      in stats
        assert "files_with_clipping"    in stats
        assert "total_issues_detected"  in stats

    def test_batch_summary_saved_to_disk(self):
        process_batch(input_dir="samples", output_dir=OUTPUT_DIR)
        summary_file = Path(OUTPUT_DIR) / "batch_summary.json"
        assert summary_file.exists()

    def test_batch_per_file_results(self):
        # Each processed file should appear by name in the per_file results list
        summary = process_batch(
            input_dir="samples",
            output_dir=OUTPUT_DIR
        )
        assert len(summary["per_file"]) == 2
        file_names = [f["file_name"] for f in summary["per_file"]]
        assert "bad_audio.mp3"       in file_names
        assert "moonlight-plaza.mp3" in file_names

    def test_batch_aggregate_values_correct(self):
        summary = process_batch(
            input_dir="samples",
            output_dir=OUTPUT_DIR
        )
        stats = summary["aggregate_stats"]
        assert stats["total_duration_seconds"] > 0
        assert stats["files_with_clipping"]    == 1
        assert stats["total_issues_detected"]  == 2

    def test_batch_invalid_dir(self):
        # Processing a nonexistent directory should return an empty summary
        summary = process_batch(
            input_dir="nonexistent_dir",
            output_dir=OUTPUT_DIR
        )
        assert summary == {}


# Tests for the local agent loop, including mock-based tool isolation

class TestAgentLoop:

    def test_local_agent_returns_report(self):
        report = run_agent_local(BAD_AUDIO, output_dir=OUTPUT_DIR)
        assert isinstance(report, AudioReport)
        assert report.file_name == "bad_audio.mp3"

    def test_local_agent_report_has_all_fields(self):
        report = run_agent_local(BAD_AUDIO, output_dir=OUTPUT_DIR)
        assert report.metadata      is not None
        assert report.audio_quality is not None
        assert report.issues        is not None
        assert report.llm_insights  is not None

    def test_local_agent_saved_report(self):
        run_agent_local(BAD_AUDIO, output_dir=OUTPUT_DIR)
        output_file = Path(OUTPUT_DIR) / "bad_audio_agent_report.json"
        assert output_file.exists()
    
    def test_local_agent_saved_report_good_audio(self):
        run_agent_local(GOOD_AUDIO, output_dir=OUTPUT_DIR)
        output_file = Path(OUTPUT_DIR) / "moonlight-plaza_agent_report.json"
        assert output_file.exists()

    def test_agent_with_mock_tools(self):
        # Patch all audio tool dependencies to isolate agent logic from real file I/O
        with patch("agent.get_audio_metadata") as mock_meta, \
                patch("agent.detect_silence")     as mock_silence, \
                patch("agent.detect_clipping")    as mock_clipping, \
                patch("agent.get_volume_stats")   as mock_volume:

            mock_meta.return_value = {
                "file_name": "bad_audio.mp3",
                "file_path": BAD_AUDIO,
                "file_size_bytes": 715068,
                "file_size_mb": 0.68,
                "duration_seconds": 121.21,
                "bitrate_kbps": 47.2,
                "codec": "mp3",
                "sample_rate_hz": 16000,
                "channels": 1,
                "channel_layout": "mono"
            }
            mock_silence.return_value = []
            mock_clipping.return_value = {
                "clipping_detected": False,
                "peak_db": -3.0,
                "clipping_segments_count": 0
            }
            mock_volume.return_value = {
                "avg_volume_db": -20.0,
                "max_volume_db": -3.0,
                "low_volume_detected": False
            }

            report = run_agent_local(BAD_AUDIO, output_dir=OUTPUT_DIR)

            # Confirm each tool was called exactly once during the agent run
            mock_meta.assert_called_once()
            mock_silence.assert_called_once()
            mock_clipping.assert_called_once()
            mock_volume.assert_called_once()

            assert isinstance(report, AudioReport)