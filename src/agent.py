import json
import logging
import sys
import requests
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from audio_extractor import get_audio_metadata
from audio_quality import detect_silence, detect_clipping, get_volume_stats
from issue_detector import detect_issues
from models import AudioMetadata, AudioQuality, AudioReport
from llm_analyzer import generate_insights, suggest_actions


# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger(__name__)

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
OPENROUTER_URL     = "https://openrouter.ai/api/v1/chat/completions"
MODEL              = "mistralai/mistral-7b-instruct:free"


# Tool definitions
# Each tool corresponds to an analysis function in audio_extractor.py or audio_quality.py

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_audio_metadata",
            "description": "Extract technical metadata from an audio file: duration, bitrate, sample rate, channels, codec, file size.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Absolute or relative path to the audio file"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "detect_silence",
            "description": "Detect silence segments in an audio file. Returns list of segments with start, end, duration, and timestamp range.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the audio file"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "detect_clipping",
            "description": "Detect audio clipping by checking peak volume levels. Returns clipping status and peak dB.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the audio file"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_volume_stats",
            "description": "Get average and max volume statistics from an audio file in dB.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Path to the audio file"
                    }
                },
                "required": ["file_path"]
            }
        }
    }
]



# Tool executor

def execute_tool(tool_name: str, tool_input: dict) -> dict:
    file_path = tool_input.get("file_path")
    log.info(f"Executing tool: {tool_name}({file_path})")

    if tool_name == "get_audio_metadata":
        return get_audio_metadata(file_path)

    elif tool_name == "detect_silence":
        segments = detect_silence(file_path)
        return {"silence_segments": segments, "count": len(segments)}

    elif tool_name == "detect_clipping":
        return detect_clipping(file_path)

    elif tool_name == "get_volume_stats":
        return get_volume_stats(file_path)

    else:
        raise ValueError(f"Unknown tool: {tool_name}")



# Agentic pipeline — LLM-driven tool-calling loop

def run_agent(file_path: str, output_dir: str = "outputs") -> AudioReport:
    path = Path(file_path)
    log.info(f"Agent started for: {path.name}")

    # Seed the conversation with the analysis task
    messages = [
        {
            "role": "user",
            "content": (
                f"Analyze this court deposition audio file: {file_path}\n\n"
                "Use the available tools to extract all necessary information, then "
                "compose a complete quality assessment. Call tools in a logical order: "
                "start with metadata, then analyze silence, clipping, and volume."
            )
        }
    ]

    tool_results_collected = {}
    max_iterations = 10
    iteration = 0

    # Tool-calling loop: continues until the LLM signals stop or max iterations reached
    while iteration < max_iterations:
        iteration += 1
        log.info(f"Agent iteration {iteration}")

        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/audio-analysis-agent",
            "X-Title": "Audio Analysis Agent"
        }

        payload = {
            "model": MODEL,
            "max_tokens": 1000,
            "tools": TOOLS,
            "tool_choice": "auto",
            "messages": messages
        }

        response = requests.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
            timeout=60
        )

        # Handle transient rate limiting by waiting before retrying
        if response.status_code == 429:
            import time
            retry_after = (
                response.json()
                .get("error", {})
                .get("metadata", {})
                .get("retry_after_seconds", 20)
            )
            log.info(f"Rate limited. Waiting {retry_after}s before retry...")
            time.sleep(retry_after + 1)
            continue

        if response.status_code != 200:
            raise RuntimeError(f"OpenRouter error {response.status_code}: {response.text}")

        data   = response.json()
        choice = data["choices"][0]
        finish = choice["finish_reason"]
        msg    = choice["message"]

        log.info(f"finish_reason: {finish}")

        # Append the assistant's response to the message history
        messages.append({"role": "assistant", "content": msg.get("content") or ""})

        # Check whether the LLM requested any tool calls
        tool_calls = msg.get("tool_calls", [])

        if not tool_calls or finish == "stop":
            log.info("Agent finished tool-calling loop")
            break

        # Execute each requested tool call and collect results
        tool_results_message = []
        for tc in tool_calls:
            tool_name  = tc["function"]["name"]
            tool_input = json.loads(tc["function"]["arguments"])
            tool_id    = tc["id"]

            log.info(f"Tool called: {tool_name} | input: {tool_input}")

            try:
                result = execute_tool(tool_name, tool_input)
                log.info(
                    f"Tool result: {tool_name} -> "
                    f"{list(result.keys()) if isinstance(result, dict) else result}"
                )
            except Exception as e:
                result = {"error": str(e)}
                log.error(f"Tool error: {tool_name} -> {e}")

            tool_results_collected[tool_name] = result

            # Each tool result is appended as a separate tool role message
            tool_results_message.append({
                "role": "tool",
                "tool_call_id": tool_id,
                "content": json.dumps(result)
            })

        messages.extend(tool_results_message)

    log.info(f"Tools collected: {list(tool_results_collected.keys())}")

    # Assemble the report from collected tool results.
    # Fall back to direct function calls for any tool the LLM did not invoke.
    raw_meta = tool_results_collected.get("get_audio_metadata") or get_audio_metadata(file_path)
    metadata = AudioMetadata(**raw_meta)

    silence_raw = tool_results_collected.get("detect_silence", {}).get("silence_segments", [])
    clipping    = tool_results_collected.get("detect_clipping") or detect_clipping(file_path)
    volume      = tool_results_collected.get("get_volume_stats") or get_volume_stats(file_path)

    # Derive clipping status from the volumedetect max_volume field
    from audio_quality import CLIPPING_THRESHOLD_DB
    max_peak          = volume.get("max_volume_db")
    clipping_detected = max_peak >= CLIPPING_THRESHOLD_DB if max_peak is not None else False

    total_silence = sum(s.get("duration_seconds", 0) or 0 for s in silence_raw)
    silence_ratio = (
        round(total_silence / metadata.duration_seconds, 4)
        if metadata.duration_seconds > 0 else 0
    )

    raw_quality = {
        "silence_segments":        silence_raw,
        "silence_ratio":           silence_ratio,
        "total_silence_seconds":   round(total_silence, 2),
        "clipping_detected":       clipping_detected,
        "peak_db":                 max_peak,
        "clipping_segments_count": 1 if clipping_detected else 0,
        "avg_volume_db":           volume.get("avg_volume_db"),
        "max_volume_db":           max_peak,
        "low_volume_detected":     volume.get("low_volume_detected", False),
    }

    quality = AudioQuality(**raw_quality)
    issues  = detect_issues(metadata, quality)

    # Build the report dict used as the LLM prompt context
    report_dict = {
        "file_name":        metadata.file_name,
        "duration_seconds": metadata.duration_seconds,
        "metadata":         metadata.model_dump(),
        "audio_quality":    quality.model_dump(),
        "issues":           issues
    }

    insights = generate_insights(report_dict)
    actions  = suggest_actions(report_dict)

    report = AudioReport(
        file_name=metadata.file_name,
        duration_seconds=metadata.duration_seconds,
        metadata=metadata,
        audio_quality=quality,
        issues=issues,
        llm_insights=insights,
        llm_actions=actions
    )

    # Persist the report to disk
    output_path = Path(output_dir) / f"{path.stem}_agent_report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w") as f:
        json.dump(report.model_dump(), f, indent=2)

    log.info(f"Report saved: {output_path}")
    return report



# Local agent — deterministic fallback without LLM orchestration

def run_agent_local(file_path: str, output_dir: str = "outputs") -> AudioReport:
    path = Path(file_path)
    log.info(f"Local agent started for: {path.name}")

    # Execute all tools in a fixed, logical sequence
    log.info("Tool called: get_audio_metadata")
    raw_meta = execute_tool("get_audio_metadata", {"file_path": file_path})
    log.info(f"Tool result: get_audio_metadata -> {list(raw_meta.keys())}")

    log.info("Tool called: detect_silence")
    silence_result = execute_tool("detect_silence", {"file_path": file_path})
    log.info(f"Tool result: detect_silence -> {silence_result['count']} segments found")

    log.info("Tool called: detect_clipping")
    clipping_result = execute_tool("detect_clipping", {"file_path": file_path})
    log.info(f"Tool result: detect_clipping -> clipping={clipping_result['clipping_detected']}")

    log.info("Tool called: get_volume_stats")
    volume_result = execute_tool("get_volume_stats", {"file_path": file_path})
    log.info(f"Tool result: get_volume_stats -> avg={volume_result['avg_volume_db']}dB")

    # Assemble the AudioReport from the collected tool results
    metadata    = AudioMetadata(**raw_meta)
    silence_raw = silence_result.get("silence_segments", [])

    from audio_quality import CLIPPING_THRESHOLD_DB
    max_peak          = volume_result.get("max_volume_db")
    clipping_detected = max_peak >= CLIPPING_THRESHOLD_DB if max_peak is not None else False

    total_silence = sum(s.get("duration_seconds", 0) or 0 for s in silence_raw)
    silence_ratio = (
        round(total_silence / metadata.duration_seconds, 4)
        if metadata.duration_seconds > 0 else 0
    )

    raw_quality = {
        "silence_segments":        silence_raw,
        "silence_ratio":           silence_ratio,
        "total_silence_seconds":   round(total_silence, 2),
        "clipping_detected":       clipping_detected,
        "peak_db":                 max_peak,
        "clipping_segments_count": 1 if clipping_detected else 0,
        "avg_volume_db":           volume_result.get("avg_volume_db"),
        "max_volume_db":           max_peak,
        "low_volume_detected":     volume_result.get("low_volume_detected", False),
    }

    quality = AudioQuality(**raw_quality)
    issues  = detect_issues(metadata, quality)

    report_dict = {
        "file_name":        metadata.file_name,
        "duration_seconds": metadata.duration_seconds,
        "metadata":         metadata.model_dump(),
        "audio_quality":    quality.model_dump(),
        "issues":           issues
    }

    log.info("Generating LLM insights...")
    insights = generate_insights(report_dict)
    actions  = suggest_actions(report_dict)

    report = AudioReport(
        file_name=metadata.file_name,
        duration_seconds=metadata.duration_seconds,
        metadata=metadata,
        audio_quality=quality,
        issues=issues,
        llm_insights=insights,
        llm_actions=actions
    )

    output_path = Path(output_dir) / f"{path.stem}_agent_report.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w") as f:
        json.dump(report.model_dump(), f, indent=2)

    log.info(f"Report saved: {output_path}")
    return report



# Entry point — runs both agents on all files in /samples

if __name__ == "__main__":
    from rich import print as rprint

    samples_dir = Path("samples")
    files = list(samples_dir.glob("*.mp3")) + list(samples_dir.glob("*.wav"))

    if not files:
        print("No audio files found in /samples")
        sys.exit(1)

    for f in files:
        print(f"\n{'─'*50}")
        print(f"Running agent on: {f.name}")
        try:
            # Attempt the LLM-driven agent first, fall back to local agent on failure
            try:
                report = run_agent(str(f))
            except Exception as e:
                log.warning(f"LLM agent failed ({e}), falling back to local agent")
                report = run_agent_local(str(f))
            rprint(report.model_dump())
        except Exception as e:
            log.error(f"Agent failed on {f.name}: {e}")