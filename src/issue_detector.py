from models import AudioMetadata, AudioQuality


SILENCE_SEGMENT_THRESHOLD    = 30.0     # Minimum silence segment duration in seconds before it is flagged as an issue
LOW_BITRATE_THRESHOLD_KBPS   = 64.0     # Minimum acceptable bitrate in kbps for intelligible speech recordings
LOW_SAMPLE_RATE_THRESHOLD_HZ = 16000    # Minimum acceptable sample rate in Hz for legal deposition recordings


def detect_issues(metadata: AudioMetadata, quality: AudioQuality) -> list[str]:
    issues = []

    # Flag any individual silence segment that exceeds the duration threshold.
    for seg in quality.silence_segments:
        if seg.duration_seconds and seg.duration_seconds >= SILENCE_SEGMENT_THRESHOLD:
            issues.append(
                f"Long silence detected at {seg.timestamp_range} "
                f"({seg.duration_seconds:.1f}s)"
            )

    # Flag files where silence makes up more than 30% of the total duration.
    if quality.silence_ratio > 0.3:
        issues.append(
            f"High silence ratio: {quality.silence_ratio:.1%} of total audio is silence"
        )

    # Flag clipping detected by the volumedetect filter.
    if quality.clipping_detected:
        issues.append(
            f"Audio clipping detected in {quality.clipping_segments_count} segment(s) "
            f"(peak: {quality.peak_db} dB)"
        )

    # Flag recordings where the average volume is below the low volume threshold
    if quality.low_volume_detected:
        issues.append(
            f"Unusually low average volume: {quality.avg_volume_db} dB"
        )

    # Flag an extremely low peak level, which may indicate a silent, empty, or corrupted audio file rather than a genuine recording
    if quality.peak_db is not None and quality.peak_db < -60:
        issues.append(
            f"Extremely low peak level: {quality.peak_db} dB — possible empty or corrupt audio"
        )

    # Flag recordings encoded at a bitrate below the recommended minimum, as low bitrates introduce audible compression artifacts in speech
    if metadata.bitrate_kbps < LOW_BITRATE_THRESHOLD_KBPS:
        issues.append(
            f"Low bitrate: {metadata.bitrate_kbps} kbps "
            f"(recommended minimum: {LOW_BITRATE_THRESHOLD_KBPS} kbps)"
        )

    # Flag recordings captured at a sample rate below the minimum threshold
    if metadata.sample_rate_hz < LOW_SAMPLE_RATE_THRESHOLD_HZ:
        issues.append(
            f"Low sample rate: {metadata.sample_rate_hz} Hz "
            f"(recommended minimum: {LOW_SAMPLE_RATE_THRESHOLD_HZ} Hz)"
        )

    return issues