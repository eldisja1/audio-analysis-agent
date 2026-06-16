import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import print as rprint

sys.path.insert(0, str(Path(__file__).parent / "src"))

from report_generator import generate_report
from batch_processor import process_batch
from agent import run_agent, run_agent_local
from models import AudioReport


console = Console()


def print_report_summary(report: AudioReport):
    # Determine status label and color based on whether issues were found
    status = "ISSUES FOUND" if report.issues else "CLEAN"
    color  = "red" if report.issues else "green"

    console.print(Panel(
        f"[bold]{report.file_name}[/bold]\n"
        f"Duration: {report.duration_seconds}s "
        f"({report.duration_seconds/60:.1f} min)  |  "
        f"Status: [{color}]{status}[/{color}]",
        title="Audio Analysis Report",
        border_style="blue"
    ))

    # Metadata table
    meta_table = Table(title="Metadata", show_header=True, header_style="bold cyan")
    meta_table.add_column("Field", style="dim")
    meta_table.add_column("Value")

    m = report.metadata
    meta_table.add_row("Codec",       m.codec)
    meta_table.add_row("Bitrate",     f"{m.bitrate_kbps} kbps")
    meta_table.add_row("Sample Rate", f"{m.sample_rate_hz} Hz")
    meta_table.add_row("Channels",    m.channel_layout)
    meta_table.add_row("File Size",   f"{m.file_size_mb} MB")

    console.print(meta_table)

    # Audio quality metrics table
    quality_table = Table(title="Audio Quality", show_header=True, header_style="bold cyan")
    quality_table.add_column("Metric", style="dim")
    quality_table.add_column("Value")

    q = report.audio_quality
    quality_table.add_row("Silence Ratio",   f"{q.silence_ratio:.1%}")
    quality_table.add_row("Total Silence",   f"{q.total_silence_seconds}s")
    quality_table.add_row("Silence Segments", str(len(q.silence_segments)))
    quality_table.add_row(
        "Clipping Detected",
        f"[red]Yes[/red]" if q.clipping_detected else "[green]No[/green]"
    )
    quality_table.add_row("Peak Level",      f"{q.peak_db} dB")
    quality_table.add_row("Avg Volume",      f"{q.avg_volume_db} dB")

    console.print(quality_table)

    # Print detected issues or a clean status message
    if report.issues:
        console.print("\n[bold red]Issues Detected:[/bold red]")
        for issue in report.issues:
            console.print(f"  [red]x[/red] {issue}")
    else:
        console.print("\n[bold green]No issues detected.[/bold green]")

    # Display LLM-generated insights and recommended actions if available
    if report.llm_insights:
        console.print(Panel(
            report.llm_insights,
            title="LLM Insights",
            border_style="yellow"
        ))

    if report.llm_actions:
        console.print(Panel(
            report.llm_actions,
            title="Recommended Actions",
            border_style="green"
        ))


def print_batch_summary(summary: dict):
    stats = summary.get("aggregate_stats", {})

    console.print(Panel(
        f"[bold]Batch Processing Complete[/bold]\n"
        f"Total: {summary['total_files']} files  |  "
        f"[green]Passed: {summary['successful']}[/green]  |  "
        f"[red]Failed: {summary['failed']}[/red]",
        title="Batch Summary",
        border_style="blue"
    ))

    # Aggregate statistics table across all processed files
    agg_table = Table(title="Aggregate Statistics", header_style="bold cyan")
    agg_table.add_column("Metric", style="dim")
    agg_table.add_column("Value")

    agg_table.add_row("Total Duration",      f"{stats.get('total_duration_seconds')}s ({stats.get('total_duration_minutes')} min)")
    agg_table.add_row("Total Silence",       f"{stats.get('total_silence_seconds')}s")
    agg_table.add_row("Avg Silence Ratio",   f"{stats.get('avg_silence_ratio', 0):.1%}")
    agg_table.add_row("Files with Clipping", str(stats.get('files_with_clipping')))
    agg_table.add_row("Avg Volume",          f"{stats.get('avg_volume_db')} dB")
    agg_table.add_row("Total Issues",        str(stats.get('total_issues_detected')))
    agg_table.add_row("Files with Issues",   str(stats.get('files_with_issues')))

    console.print(agg_table)

    # Per-file results table with clipping and issue status
    file_table = Table(title="Per File Results", header_style="bold cyan")
    file_table.add_column("File", style="dim")
    file_table.add_column("Duration")
    file_table.add_column("Silence")
    file_table.add_column("Clipping")
    file_table.add_column("Issues")

    for f in summary.get("per_file", []):
        clipping = "[red]Yes[/red]" if f["clipping_detected"] else "[green]No[/green]"
        issues   = f"[red]{f['issues_count']}[/red]" if f["issues_count"] > 0 else "[green]0[/green]"
        file_table.add_row(
            f["file_name"],
            f"{f['duration_seconds']}s",
            f"{f['silence_ratio']:.1%}",
            clipping,
            issues
        )

    console.print(file_table)

    # List any files that failed to process
    if summary.get("failed_files"):
        console.print("\n[bold red]Failed files:[/bold red]")
        for f in summary["failed_files"]:
            console.print(f"  [red]x[/red] {f}")


def mode_single_file(args):
    file_path = args.file
    if not Path(file_path).exists():
        console.print(f"[red]File not found: {file_path}[/red]")
        sys.exit(1)

    console.print(f"\nAnalyzing: [bold]{Path(file_path).name}[/bold]")

    report = generate_report(file_path, output_dir=args.output)
    print_report_summary(report)


def mode_agent(args):
    file_path = args.file
    if not file_path:
        console.print("[red]--agent requires --file[/red]")
        sys.exit(1)

    if not Path(file_path).exists():
        console.print(f"[red]File not found: {file_path}[/red]")
        sys.exit(1)

    console.print(f"\nRunning agent on: [bold]{Path(file_path).name}[/bold]")

    # Attempt to run the LLM-backed agent; fall back to local agent on failure
    try:
        report = run_agent(file_path, output_dir=args.output)
    except Exception as e:
        console.print(f"[yellow]LLM agent failed ({e}), falling back to local agent[/yellow]")
        report = run_agent_local(file_path, output_dir=args.output)

    print_report_summary(report)


def mode_batch(args):
    input_dir = args.dir
    if not Path(input_dir).exists():
        console.print(f"[red]Directory not found: {input_dir}[/red]")
        sys.exit(1)

    console.print(f"\nBatch processing: [bold]{input_dir}[/bold]")

    summary = process_batch(
        input_dir=input_dir,
        output_dir=args.output,
        max_workers=2
    )

    print_batch_summary(summary)


def mode_mcp(args):
    # Launch the MCP server as a subprocess using stdio transport
    console.print("\nStarting MCP server...")
    console.print("Transport: stdio")
    console.print("Press Ctrl+C to stop.\n")

    import subprocess
    subprocess.run([sys.executable, "src/mcp_server.py"])


def main():
    parser = argparse.ArgumentParser(
        prog="audio-analysis-agent",
        description="AI-powered audio analysis for court deposition recordings"
    )

    parser.add_argument("--file",   type=str, help="Path to a single audio file")
    parser.add_argument("--dir",    type=str, help="Path to folder for batch processing")
    parser.add_argument("--output", type=str, default="outputs", help="Output directory (default: outputs)")
    parser.add_argument("--agent",  action="store_true", help="Use agentic pipeline")
    parser.add_argument("--mcp",    action="store_true", help="Start MCP server")

    args = parser.parse_args()

    # Route to the appropriate mode based on provided arguments
    if args.mcp:
        mode_mcp(args)

    elif args.agent and args.file:
        mode_agent(args)

    elif args.dir:
        mode_batch(args)

    elif args.file:
        mode_single_file(args)

    else:
        parser.print_help()
        console.print("\n[yellow]Examples:[/yellow]")
        console.print("  python main.py --file samples/bad_audio.mp3")
        console.print("  python main.py --file samples/bad_audio.mp3 --agent")
        console.print("  python main.py --dir samples")
        console.print("  python main.py --dir samples --output results")
        console.print("  python main.py --mcp")


if __name__ == "__main__":
    main()