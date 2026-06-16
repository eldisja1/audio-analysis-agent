import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from audio_extractor import get_audio_metadata
from audio_quality import analyze_audio_quality
from issue_detector import detect_issues
from models import AudioMetadata, AudioQuality, AudioReport
from llm_analyzer import generate_insights, suggest_actions


def generate_report(file_path: str, output_dir: str = "outputs") -> AudioReport:
    path = Path(file_path)

    # Extract technical metadata from the audio file
    raw_meta = get_audio_metadata(file_path)
    metadata = AudioMetadata(**raw_meta)

    # Analyze audio quality metrics
    raw_quality = analyze_audio_quality(file_path, metadata.duration_seconds)
    quality = AudioQuality(**raw_quality)

    # Detect issues based on metadata and quality data
    issues = detect_issues(metadata, quality)

    # Build a serializable report dict and generate LLM insights and action suggestions
    report_dict = {
        "file_name": metadata.file_name,
        "duration_seconds": metadata.duration_seconds,
        "metadata": metadata.model_dump(),
        "audio_quality": quality.model_dump(),
        "issues": issues
    }
    insights = generate_insights(report_dict)
    actions  = suggest_actions(report_dict)

    # Assemble the final AudioReport object
    report = AudioReport(
        file_name=metadata.file_name,
        duration_seconds=metadata.duration_seconds,
        metadata=metadata,
        audio_quality=quality,
        issues=issues,
        llm_insights=insights,
        llm_actions=actions
    )

    # Save the report as a JSON file in the output directory
    output_path = Path(output_dir) / f"{path.stem}_report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w") as f:
        json.dump(report.model_dump(), f, indent=2)

    print(f"Report saved: {output_path}")
    return report


if __name__ == "__main__":
    from rich import print as rprint

    # Collect all mp3 and wav files from the samples directory
    samples_dir = Path("samples")
    files = list(samples_dir.glob("*.mp3")) + list(samples_dir.glob("*.wav"))

    for f in files:
        print(f"\n{'─'*50}")
        print(f"Processing: {f.name}")
        try:
            report = generate_report(str(f))
            rprint(report.model_dump())
        except Exception as e:
            print(f"Error on {f.name}: {e}")