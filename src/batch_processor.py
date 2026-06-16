import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from report_generator import generate_report
from models import AudioReport


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger(__name__)


def process_single_file(file_path: str, output_dir: str) -> dict:
    name = Path(file_path).name
    try:
        log.info(f"Processing: {name}")
        report = generate_report(file_path, output_dir)
        log.info(f"Done: {name}")
        return {"status": "success", "file": name, "report": report}
    except Exception as e:
        log.error(f"Failed: {name} -> {e}")
        return {"status": "failed", "file": name, "error": str(e)}


def process_batch(
    input_dir: str = "samples",
    output_dir: str = "outputs",
    max_workers: int = 2
) -> dict:
    input_path = Path(input_dir)

    # Collect all supported audio formats from the input directory
    files = (
        list(input_path.glob("*.mp3")) +
        list(input_path.glob("*.wav")) +
        list(input_path.glob("*.flac")) +
        list(input_path.glob("*.m4a"))
    )

    if not files:
        log.warning(f"No audio files found in: {input_dir}")
        return {}

    log.info(f"Batch started: {len(files)} file(s) found in {input_dir}")
    log.info(f"Running with max_workers={max_workers}")

    results = []
    failed  = []

    # Submit all files to the thread pool concurrently.
    # Each file is processed independently so a failure in one file does not affect the remaining files.
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(process_single_file, str(f), output_dir): f
            for f in files
        }

        total = len(futures)
        done  = 0

        # Collect results as each future completes, regardless of submission order
        for future in as_completed(futures):
            result = future.result()
            done  += 1
            log.info(f"Progress: {done}/{total} files completed")

            if result["status"] == "success":
                results.append(result)
            else:
                failed.append(result)

    # Extract the AudioReport objects from successful results for aggregation
    successful_reports = [r["report"] for r in results]

    summary = _build_summary(successful_reports, failed, input_dir)

    # Persist the batch summary alongside the individual file reports
    summary_path = Path(output_dir) / "batch_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    log.info(f"Batch summary saved: {summary_path}")
    return summary


def _build_summary(reports: list, failed: list, input_dir: str) -> dict:
    # Return a minimal structure if no files were processed successfully
    if not reports:
        return {
            "total_files":     len(failed),
            "successful":      0,
            "failed":          len(failed),
            "failed_files":    [f["file"] for f in failed],
            "aggregate_stats": {}
        }

    # Compute aggregate statistics across all successful reports
    total_duration    = sum(r.duration_seconds for r in reports)
    total_silence     = sum(r.audio_quality.total_silence_seconds for r in reports)
    avg_silence_ratio = round(
        sum(r.audio_quality.silence_ratio for r in reports) / len(reports), 4
    )
    clipping_count    = sum(1 for r in reports if r.audio_quality.clipping_detected)
    avg_volume        = round(
        sum(
            r.audio_quality.avg_volume_db for r in reports
            if r.audio_quality.avg_volume_db is not None
        ) / len(reports), 2
    )
    total_issues      = sum(len(r.issues) for r in reports)
    files_with_issues = sum(1 for r in reports if r.issues)

    # Build a per-file breakdown for easy reference in the summary output
    per_file = []
    for r in reports:
        per_file.append({
            "file_name":         r.file_name,
            "duration_seconds":  r.duration_seconds,
            "silence_ratio":     r.audio_quality.silence_ratio,
            "clipping_detected": r.audio_quality.clipping_detected,
            "avg_volume_db":     r.audio_quality.avg_volume_db,
            "issues_count":      len(r.issues),
            "issues":            r.issues
        })

    return {
        "input_directory": input_dir,
        "total_files":     len(reports) + len(failed),
        "successful":      len(reports),
        "failed":          len(failed),
        "failed_files":    [f["file"] for f in failed],
        "aggregate_stats": {
            "total_duration_seconds": round(total_duration, 2),
            "total_duration_minutes": round(total_duration / 60, 2),
            "total_silence_seconds":  round(total_silence, 2),
            "avg_silence_ratio":      avg_silence_ratio,
            "files_with_clipping":    clipping_count,
            "avg_volume_db":          avg_volume,
            "total_issues_detected":  total_issues,
            "files_with_issues":      files_with_issues,
        },
        "per_file": per_file
    }


if __name__ == "__main__":
    from rich import print as rprint

    summary = process_batch(
        input_dir="samples",
        output_dir="outputs",
        max_workers=2
    )

    print("\nBatch Summary:")
    rprint(summary)