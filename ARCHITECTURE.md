# Architecture

This document describes the internal design of the Audio Analysis Agent — how its modules are organized, how data flows through the pipeline, and why key technical decisions were made.

---

## High-Level Overview

The system is built around a core analysis pipeline that takes an audio file as input and produces a structured JSON report as output. The pipeline is composed of four distinct layers: extraction, quality analysis, issue detection, and LLM interpretation. Each layer is implemented as an independent module with a well-defined interface, making the system easy to extend and test in isolation.

`models.py` acts as a shared schema layer used across all other layers — it is not part of any single processing stage but is depended on by every module that produces or consumes structured data.

Three execution modes are supported: a standard single-file pipeline, a parallel batch processor, and an agentic pipeline where an LLM orchestrates tool calls dynamically. All three modes share the same underlying analysis functions and produce reports that conform to the same Pydantic schema.

---

## Architecture Diagram

![Architecture Diagram](docs/Architecture_Audio-Analysis-Agent.png)

The system is organized into five vertical layers, each with a clearly scoped responsibility:

| Layer | Modules | Responsibility |
|---|---|---|
| CLI Layer | `main.py` | Entry point; parses arguments and routes to the appropriate pipeline mode |
| Processor Layer | `report_generator.py`, `batch_processor.py`, `agent.py`, `mcp_server.py` | Orchestrates execution across single-file, batch, agentic, and MCP modes |
| Core Engine Layer | `audio_extractor.py`, `audio_quality.py`, `issue_detector.py` | Performs all audio analysis via ffprobe and ffmpeg |
| LLM Layer | `llm_analyzer.py` | Interprets analysis results and generates insights and action plans |
| Output Layer | `outputs/*.json`, terminal | Persists structured reports and renders formatted output |

`models.py` is represented as a vertical component spanning all layers, as its Pydantic schemas are shared across the entire pipeline.

---

## Pipeline Flow

![Pipeline Flow](docs/Pipeline-Flow_Audio-Analysis-Agent.png)

Each audio file passes through a linear sequence of processing steps: metadata extraction via `ffprobe`, silence and volume analysis via `ffmpeg` filters, issue detection via a rules engine, LLM interpretation, and finally a structured JSON report saved to `outputs/`.

| Step | Module | Output |
|---|---|---|
| 1. Metadata extraction | `ffprobe` via `audio_extractor.py` | `AudioMetadata` |
| 2. Silence detection | `silencedetect` filter via `audio_quality.py` | `silence_segments` |
| 3. Volume analysis | `volumedetect` filter via `audio_quality.py` | `avg_volume_db` |
| 4. Issue detection | `issue_detector.py` | `issues[]` |
| 5. LLM interpretation | `llm_analyzer.py` | `llm_insights` |
| 6. Report output | `report_generator.py` | `AudioReport` (JSON) |

---

## Module Map

```
src/
├── agent.py                  
├── audio_extractor.py        
├── audio_quality.py          
├── batch_processor.py        
├── issue_detector.py         
├── llm_analyzer.py           
├── mcp_server.py             
├── models.py                 
└── report_generator.py     
```

---

## Module Reference

### audio_extractor.py

Calls `ffprobe` as a subprocess with the flags `-v quiet -print_format json -show_streams -show_format`. The JSON output is parsed and the first audio stream is extracted. If the file does not exist, is not a valid audio file, or contains no audio stream, a descriptive exception is raised immediately so failures are caught before any ffmpeg processing begins.

**Key function:** `get_audio_metadata(file_path: str) -> dict`

**Returns:** `file_name`, `file_path`, `file_size_bytes`, `file_size_mb`, `duration_seconds`, `bitrate_kbps`, `codec`, `sample_rate_hz`, `channels`, `channel_layout`

---

### audio_quality.py

Runs ffmpeg filter operations to extract quality metrics. All three functions invoke ffmpeg as a subprocess and parse the output from stderr, which is where ffmpeg writes filter metadata.

| Function | ffmpeg Filter | What it detects |
|---|---|---|
| `detect_silence()` | `silencedetect=noise=-40dB:d=2.0` | Silence segments with start, end, and duration |
| `get_volume_stats()` | `volumedetect` | Mean and peak volume in dBFS |
| `detect_clipping()` | derived from `volumedetect` | Whether peak volume exceeds -1.0 dBFS |

Clipping detection reuses the `volumedetect` result rather than running a separate ffmpeg pass. This was a deliberate choice after observing that the `astats` filter reports per-segment peak values that can be misleadingly low for files where most segments are quiet. The `max_volume` field from `volumedetect` reflects the true peak across the entire file.

All thresholds are defined as module-level constants and can be adjusted without touching any other part of the codebase:

```python
SILENCE_THRESHOLD_DB    = -40.0   # lower is more sensitive to silence
SILENCE_MIN_DURATION    = 2.0     # minimum seconds for a segment to qualify
LOW_VOLUME_THRESHOLD_DB = -40.0   # average volume below this is flagged
CLIPPING_THRESHOLD_DB   = -1.0    # peak above this is flagged as clipping
```

---

### issue_detector.py

A pure rules engine with no external dependencies. It receives an `AudioMetadata` and `AudioQuality` object and evaluates each against a set of thresholds, returning a list of human-readable issue strings. Each issue message includes the relevant value and threshold so the reader understands exactly why it was flagged.

| Rule | Threshold | Severity |
|---|---|---|
| Silence segment too long | duration > 30s | WARNING |
| High overall silence ratio | ratio > 30% | WARNING |
| Clipping detected | peak >= -1.0 dB | CRITICAL |
| Unusually low average volume | avg < -40 dB | WARNING |
| Low bitrate | < 64 kbps | WARNING |
| Low sample rate | < 16000 Hz | INFO |

---

### models.py

Defines four Pydantic v2 models that validate all data flowing through the pipeline. Using Pydantic ensures that malformed ffprobe or ffmpeg output is caught at the boundary between the extraction layer and the rest of the system, rather than propagating as silent errors into downstream processing.

- `SilenceSegment` — a single detected silence interval with start, end, duration, and a formatted timestamp range
- `AudioMetadata` — technical file properties from ffprobe
- `AudioQuality` — quality metrics from ffmpeg filters, including the full list of silence segments
- `AudioReport` — the root report object that combines metadata, quality, issues, and LLM output into a single serializable structure

---

### llm_analyzer.py

Sends structured prompts to the OpenRouter API and parses the responses. Two functions serve distinct purposes.

`generate_insights()` constructs a prompt that includes all metadata fields, quality metrics, silence segment timestamps, and detected issues. It instructs the LLM to produce a three-section response — SUMMARY, ISSUES with severity classifications, and RECOMMENDATIONS — and to reference specific timestamps when discussing silence or quality problems. This ensures the output is grounded in the actual data rather than being a generic assessment.

`suggest_actions()` constructs a separate, shorter prompt focused on remediation. It asks the LLM to return a numbered action list ordered by priority, with specific tool names and settings where relevant.

Both functions include a rules-based fallback (`_fallback_insights`, `_fallback_actions`) that produces a structured response without any API call. The fallback activates automatically on any API error — authentication failure, rate limit, connection error, or insufficient credits — so the pipeline always completes and always produces a usable report.

---

### agent.py

Implements the agentic pipeline using the OpenRouter chat completions API with the `tools` parameter. Tool definitions follow the OpenAI function-calling schema, with each tool corresponding directly to an analysis function in `audio_quality.py` or `audio_extractor.py`.

The tool-calling loop runs for a maximum of ten iterations. In each iteration, the full message history — including all previous tool results — is sent to the LLM. The loop exits when the LLM returns `finish_reason: stop`, indicating it has gathered sufficient information to compose the report.

A retry mechanism handles transient rate limit responses (HTTP 429) by reading the `retry_after_seconds` field from the error metadata and waiting before retrying. If the LLM agent fails for any reason, `run_agent_local()` takes over and executes the same four tools in a deterministic sequence, ensuring the pipeline always produces output.

---

### batch_processor.py

Uses `concurrent.futures.ThreadPoolExecutor` to process multiple files in parallel. The default `max_workers=2` reflects a conservative choice — each worker runs multiple ffmpeg subprocesses, and increasing concurrency beyond the number of available CPU cores tends to produce diminishing returns while increasing memory pressure.

Each file is processed independently by `process_single_file()`, which wraps `generate_report()` in a try-except block. Failures are isolated: if one file fails, the remaining files continue processing. After all futures complete, `_build_summary()` computes aggregate statistics across all successful reports.

---

### mcp_server.py

Built with FastMCP 3.4.x. The server wraps the four core analysis functions as MCP tools with typed parameters and docstrings that serve as tool descriptions for any consuming LLM. It runs with `stdio` transport, meaning it communicates over stdin/stdout rather than a network socket. This makes it straightforward to integrate with any MCP client that can spawn a subprocess.

The JSON validation error messages that appear when the server is run directly from a terminal without a connected client are expected and harmless — they occur because the server receives empty stdin rather than valid JSON-RPC messages.

---

## Error Handling

Each layer of the pipeline handles errors at the appropriate boundary and either raises a typed exception or falls back gracefully, depending on whether the failure is recoverable.

| Layer | Error Type | Handling |
|---|---|---|
| `audio_extractor` | File not found | Raises `FileNotFoundError` immediately |
| `audio_extractor` | No audio stream found | Raises `ValueError` with filename |
| `audio_extractor` | ffprobe timeout | Raises `RuntimeError` |
| `audio_quality` | ffmpeg timeout | Raises `RuntimeError` |
| `llm_analyzer` | API unavailable or rate limited | Falls back to rules-based output |
| `llm_analyzer` | Insufficient credits | Falls back to rules-based output |
| `batch_processor` | Per-file failure | Logged and counted in `failed[]`, processing continues |
| `agent` | LLM tool-call failure | Falls back to `run_agent_local()` |

---

## Testing Strategy

The test suite is organized into two files covering distinct scopes.

`tests/test_unit.py` tests each module in isolation. Audio extraction, silence detection, clipping detection, Pydantic schema validation, and issue detection rules are each verified against both the real sample files and synthetic inputs constructed directly in the test.

`tests/test_integration.py` tests the system end-to-end. It verifies that the full pipeline from file path to saved JSON report works correctly, that the batch processor handles multiple files and produces accurate aggregate statistics, and that the agent loop calls all expected tools and returns a valid report. Mock tool tests use `unittest.mock.patch` to verify that the agent calls each tool exactly once without executing real ffmpeg processes.

To run the full test suite:

```bash
docker compose run --rm app python -m pytest tests/test_unit.py tests/test_integration.py -v
```

---

## Extending the System

The system is designed to accommodate new analysis capabilities with minimal changes.

To add a new ffmpeg analysis function, implement it in `audio_quality.py` following the same subprocess pattern, add the corresponding field to `AudioQuality` in `models.py`, and add a detection rule in `issue_detector.py` if applicable.

To expose the new function as an MCP tool, add a decorated function in `mcp_server.py`. The FastMCP framework handles schema generation and routing automatically.

To make the new function available to the agent, add a tool definition to the `TOOLS` list in `agent.py` and add the corresponding case to `execute_tool()`. The LLM will incorporate the new tool into its decision-making automatically on the next run.