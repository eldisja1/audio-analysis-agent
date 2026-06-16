# Audio Analysis Agent

An AI-powered system for analyzing court deposition audio recordings. The system extracts technical metadata, detects audio quality issues, and produces structured JSON reports enriched with LLM-generated insights and actionable recommendations.

---

## Overview

Court deposition recordings are critical legal artifacts. Poor audio quality — clipping, excessive silence, low bitrate — can compromise transcription accuracy and admissibility in legal proceedings. This system automates quality analysis using `ffmpeg` and `ffprobe`, then augments the results with an LLM layer that interprets findings in a legal context and suggests concrete remediation steps.

### What it does

- Extracts audio metadata: duration, bitrate, sample rate, channels, codec, and file size
- Detects silence segments with precise timestamps using the `silencedetect` filter
- Detects audio clipping and volume anomalies using the `volumedetect` filter
- Flags quality issues against configurable thresholds via a rules engine
- Produces a validated, structured JSON report per file
- Generates human-readable insights and a prioritized action plan via LLM
- Supports single-file, batch, and agentic pipeline modes
- Exposes all analysis tools as an MCP server via FastMCP

---

## Architecture

![Architecture Diagram](docs/Architecture_Audio-Analysis-Agent.png)

The system is organized into six layers. `models.py` acts as a shared schema layer used across all other layers, represented as a vertical component on the left. The full architectural breakdown is documented in [ARCHITECTURE.md](ARCHITECTURE.md).

### Pipeline Flow

![Pipeline Flow](docs/Pipeline-Flow_Audio-Analysis-Agent.png)

Each audio file passes through a linear sequence of processing steps: metadata extraction via `ffprobe`, silence and volume analysis via `ffmpeg` filters, issue detection via a rules engine, LLM interpretation, and finally a structured JSON report saved to `outputs/`. The full pipeline flow is documented in detail in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Project Structure

```
audio-analysis-agent/
├── src/
│   ├── agent.py                  
│   ├── audio_extractor.py        
│   ├── audio_quality.py          
│   ├── batch_processor.py        
│   ├── issue_detector.py         
│   ├── llm_analyzer.py           
│   ├── mcp_server.py             
│   ├── models.py                 
│   └── report_generator.py       
├── tests/
│   ├── test_unit.py              
│   ├── test_integration.py       
│   └── test_mcp_client.py        
├── samples/
│   ├── bad_audio.mp3             
│   └── moonlight-plaza.mp3       
├── outputs/
│   └── examples/
│       ├── bad_audio_report.json
│       ├── bad_audio_agent_report.json
│       ├── moonlight-plaza_report.json
│       ├── moonlight-plaza_agent_report.json
│       ├── batch_summary.json
│       └── llm_insights_example.txt
├── docs/
│   ├── Architecture_Audio-Analysis-Agent.png
│   └── Pipeline-Flow_Audio-Analysis-Agent.png
├── .env.example
├── .gitignore
├── .dockerignore
├── Dockerfile
├── docker-compose.yml
├── main.py
├── requirements.txt
├── README.md
└── ARCHITECTURE.md
```

---

## Prerequisites

### Docker (Recommended)

The recommended way to run this project is via Docker. Docker bundles Python, ffmpeg, and all dependencies into a single container — no local installation required.

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows / macOS)
- [Docker Engine](https://docs.docker.com/engine/install/) (Linux)

### Without Docker

If you prefer to run locally, you will need Python 3.11+ and ffmpeg installed on your system.

**macOS:**
```bash
brew install ffmpeg
```

**Ubuntu / Debian:**
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg
```

**Windows:**
1. Download the latest build from https://ffmpeg.org/download.html
2. Extract and add the `bin/` folder to your system `PATH`
3. Verify installation: `ffmpeg -version`

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/your-username/audio-analysis-agent.git
cd audio-analysis-agent
```

### 2. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and add your OpenRouter API key:

```env
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxx
```

Get a free API key at https://openrouter.ai/keys

### 3. Build the Docker image

```bash
docker compose build
```

### 4. Place audio files in the samples folder

```bash
cp your_deposition.mp3 samples/
```

---

## Usage

All commands are run via `docker compose run --rm app`.

### Single file analysis

Analyze one audio file and produce a structured JSON report with LLM insights:

```bash
docker compose run --rm app python main.py --file samples/bad_audio.mp3
```

### Agentic pipeline

Run the analysis through an agent that dynamically decides which tools to invoke and in what order:

```bash
docker compose run --rm app python main.py --file samples/bad_audio.mp3 --agent
```

### Batch processing

Process all audio files in a folder in parallel and produce an aggregate summary:

```bash
docker compose run --rm app python main.py --dir samples
```

### Custom output directory

```bash
docker compose run --rm app python main.py --dir samples --output results
```

### MCP server

Start the MCP server to expose all analysis tools to any MCP-compatible client:

```bash
docker compose run --rm app python main.py --mcp
```

Or run directly:

```bash
docker compose run --rm app python src/mcp_server.py
```

The server runs with `stdio` transport and exposes four tools:
`get_audio_metadata`, `detect_silence`, `detect_clipping`, and `get_volume_stats`.

### View all options

```bash
docker compose run --rm app python main.py --help
```

---

## Output

Each analyzed file produces a JSON report in the `outputs/` directory. The report follows this structure:

```json
{
  "file_name": "bad_audio.mp3",
  "duration_seconds": 121.21,
  "metadata": {
    "codec": "mp3",
    "bitrate_kbps": 47.2,
    "sample_rate_hz": 16000,
    "channels": 1,
    "channel_layout": "mono",
    "file_size_mb": 0.68
  },
  "audio_quality": {
    "silence_ratio": 0.134,
    "total_silence_seconds": 16.24,
    "silence_segments": [
      {
        "start_seconds": 32.47,
        "end_seconds": 39.43,
        "duration_seconds": 6.95,
        "timestamp_range": "00:32 - 00:39"
      }
    ],
    "clipping_detected": true,
    "peak_db": -0.4,
    "avg_volume_db": -16.6,
    "max_volume_db": -0.4,
    "low_volume_detected": false
  },
  "issues": [
    "Audio clipping detected in 1 segment(s) (peak: -0.4 dB)",
    "Low bitrate: 47.2 kbps (recommended minimum: 64.0 kbps)"
  ],
  "llm_insights": "...",
  "llm_actions": "..."
}
```

Batch processing additionally produces `outputs/batch_summary.json` with aggregate statistics across all processed files. Example outputs are available in `outputs/examples/`.

---

## Running Tests

Run the full unit and integration test suite:

```bash
docker compose run --rm app python -m pytest tests/test_unit.py tests/test_integration.py -v
```

Run MCP tool verification separately:

```bash
docker compose run --rm app python tests/test_mcp_client.py
```

The test suite covers 34 test cases across unit tests, integration tests, end-to-end pipeline tests, batch processing, and agent loop tests with mock tools.

---

## Technical Decisions

### ffmpeg over third-party audio libraries

`ffmpeg` and `ffprobe` were chosen over Python audio libraries such as `librosa` or `pydub` for several reasons. ffmpeg is a battle-tested, production-grade tool with native support for virtually all audio formats. It runs as a subprocess with JSON output, making integration straightforward and results reliable. Libraries like `librosa` carry heavy dependencies such as numpy and scipy, and require additional codec support that complicates Docker builds significantly.

### OpenRouter as the LLM gateway

The LLM layer uses OpenRouter as the API gateway, routing to `claude-3-haiku` for generating insights and action plans. OpenRouter was chosen because it provides access to multiple models under a single API with an OpenAI-compatible message format, and offers a free tier suitable for development and evaluation. A rules-based fallback is included so the system remains fully functional if the LLM API is unavailable, rate-limited, or returns an error.

### Agentic design with local fallback

The agent in `agent.py` implements a tool-calling loop where the LLM decides which analysis tools to invoke and in what order. The agentic design demonstrates extensibility — future tools such as speaker diarization or noise classification can be added to the tool registry and the LLM will incorporate them automatically without changes to the orchestration logic. A local fallback agent (`run_agent_local`) ensures the pipeline always completes regardless of LLM availability.

### FastMCP for tool exposure

FastMCP was chosen to expose ffmpeg analysis functions as MCP tools. This allows the analysis capabilities to be consumed by any MCP-compatible client or AI assistant, enabling integration into broader automated workflows without requiring code changes to the core analysis modules.

### Pydantic for schema validation

All data flowing through the pipeline is validated by Pydantic v2 models. This catches malformed ffprobe or ffmpeg output at the boundary between extraction and processing, ensures JSON reports conform to a consistent schema, and produces clear error messages when unexpected data is encountered.

---

## MCP Server

The MCP server exposes the following tools:

| Tool | Description |
|---|---|
| `get_audio_metadata` | Extract duration, bitrate, sample rate, channels, and codec via ffprobe |
| `detect_silence` | Detect silence segments with configurable threshold and minimum duration |
| `detect_clipping` | Detect audio clipping based on peak volume level |
| `get_volume_stats` | Get average and maximum volume statistics in dB |

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | Yes | API key from https://openrouter.ai/keys |