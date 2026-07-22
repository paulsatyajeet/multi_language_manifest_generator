import re
from dataclasses import dataclass

_MEDIA_PREFIX = "#EXT-X-MEDIA:"
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9]+")


@dataclass(frozen=True)
class AudioTrack:
    line_number: int
    name: str
    language: str | None
    is_default: bool


def _parse_attributes(value: str) -> dict[str, str]:
    attributes: dict[str, str] = {}
    start = 0
    in_quotes = False
    parts: list[str] = []
    for index, character in enumerate(value):
        if character == '"':
            in_quotes = not in_quotes
        elif character == "," and not in_quotes:
            parts.append(value[start:index])
            start = index + 1
    parts.append(value[start:])

    for part in parts:
        key, separator, raw_value = part.partition("=")
        if separator:
            attributes[key.strip().upper()] = raw_value.strip().strip('"')
    return attributes


def audio_tracks(manifest: str) -> list[AudioTrack]:
    tracks: list[AudioTrack] = []
    for line_number, line in enumerate(manifest.splitlines()):
        if not line.startswith(_MEDIA_PREFIX):
            continue
        attributes = _parse_attributes(line[len(_MEDIA_PREFIX) :])
        if attributes.get("TYPE", "").upper() != "AUDIO":
            continue
        name = attributes.get("NAME") or attributes.get("LANGUAGE") or f"audio_{len(tracks) + 1}"
        tracks.append(
            AudioTrack(
                line_number=line_number,
                name=name,
                language=attributes.get("LANGUAGE"),
                is_default=attributes.get("DEFAULT", "NO").upper() == "YES",
            )
        )
    return tracks


def _set_default(line: str, enabled: bool) -> str:
    replacement = f"DEFAULT={'YES' if enabled else 'NO'}"
    pattern = re.compile(r"(?i)(?P<prefix>(?:^|,))DEFAULT=(?:YES|NO)(?=,|$)")
    if pattern.search(line):
        return pattern.sub(lambda match: f"{match.group('prefix')}{replacement}", line, count=1)
    return f"{line},{replacement}"


def safe_track_name(name: str) -> str:
    safe = _SAFE_FILENAME.sub("_", name).strip("_")
    return safe or "audio"


def default_variants(manifest: str) -> list[tuple[AudioTrack, str]]:
    """Return one manifest for each track that is not already the default.

    If the source has no declared default, every audio track receives a variant.
    All audio lines are normalized so exactly the selected track has DEFAULT=YES.
    """
    lines = manifest.splitlines()
    tracks = audio_tracks(manifest)
    has_default = any(track.is_default for track in tracks)
    targets = [track for track in tracks if not track.is_default] if has_default else tracks
    variants: list[tuple[AudioTrack, str]] = []

    for target in targets:
        output = list(lines)
        for track in tracks:
            output[track.line_number] = _set_default(
                output[track.line_number], track.line_number == target.line_number
            )
        variants.append((target, "\n".join(output) + "\n"))
    return variants
