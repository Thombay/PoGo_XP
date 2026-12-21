from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import MutableMapping

_IGNORED_MEDAL_IDS = {"total_xp", "platinum_medals"}
_NUMBER_RE = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d.,])")
_DATE_RE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
_DETAIL_RE = re.compile(
    r"(?i)(?:rewards|completed challenges|catch|register|evolve|hatch|visit|spin|"
    r"feed|defend|trade|cover|purify|refer|explore|defeat|earn |win |have |"
    r"complete |mega evolve|check.?in|/)"
)
_MEDAL_TITLE_ALIASES = {
    "normal": ("Schoolkid", "School Kid"),
    "fighting": ("Black Belt",),
    "flying": ("Bird Keeper",),
    "poison": ("Punk Girl",),
    "ground": ("Ruin Maniac",),
    "rock": ("Hiker",),
    "bug": ("Bug Catcher",),
    "ghost": ("Hex Maniac",),
    "steel": ("Rail Staff",),
    "fire": ("Kindler",),
    "water": ("Swimmer",),
    "grass": ("Gardener",),
    "electric": ("Rocker",),
    "ice": ("Skier",),
    "dragon": ("Dragon Tamer",),
    "dark": ("Delinquent",),
    "fairy": ("Fairy Tale Girl",),
    "life_of_a_party": ("Life of the Party",),
    "pokemon_ranger": ("Pokémon Ranger", "Pokemon Ranger"),
    "jumbo_pokemon_collector": ("Jumbo Pokémon Collector",),
    "tiny_pokemon_collector": ("Tiny Pokémon Collector",),
}


@dataclass
class MedalRecordingReport:
    filled: list[str] = field(default_factory=list)
    not_seen: list[str] = field(default_factory=list)
    rejected_below_last: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped_other_trainer: int = 0


def parse_medal_frame_text(text: str, medals: list[tuple[str, str]]) -> dict[str, float]:
    raw = _DATE_RE.sub(" ", "" if text is None else str(text))
    names = _medal_name_spans(raw, medals)
    numbers = _number_spans(raw, names)
    if _looks_like_detail_card(raw, names, numbers):
        return _assign_detail_counts(raw, names, numbers)
    return _assign_medal_counts(names, numbers)


def merge_medal_reads(reads: list[dict[str, float]]) -> dict[str, float]:
    seen: dict[str, list[float]] = {}
    for read in reads:
        for medal_id, value in read.items():
            seen.setdefault(medal_id, []).append(float(value))
    merged: dict[str, float] = {}
    for medal_id, values in seen.items():
        counts: dict[float, int] = {}
        last_index: dict[float, int] = {}
        for index, value in enumerate(values):
            counts[value] = counts.get(value, 0) + 1
            last_index[value] = index
        merged[medal_id] = max(counts, key=lambda value: (counts[value], last_index[value]))
    return merged


def apply_medal_recording_fills(
    values: Mapping[str, float],
    *,
    medal_date: date,
    account: str,
    medals: list[tuple[str, str]],
    session_state: MutableMapping[str, object],
    last_known: Mapping[str, float],
) -> MedalRecordingReport:
    filled: list[str] = []
    not_seen: list[str] = []
    rejected_below_last: list[str] = []
    warnings: list[str] = []
    for medal_id, display_name in _clean_medals(medals, skip_ignored=False):
        if medal_id not in values:
            not_seen.append(display_name)
            continue
        value = float(values[medal_id])
        last = float(last_known.get(medal_id, 0))
        if value < last:
            rejected_below_last.append(display_name)
            warnings.append(
                f"{display_name}: {value:g} is below the last saved {last:g}, so it was left unchanged."
            )
            continue
        session_state[_medal_value_key(medal_date, account, medal_id)] = _format_medal_value(value)
        filled.append(display_name)
    return MedalRecordingReport(
        filled=filled,
        not_seen=not_seen,
        rejected_below_last=rejected_below_last,
        warnings=warnings,
    )


def fill_medal_inputs_from_recording(
    video_files: list[tuple[str, bytes]],
    *,
    medal_date: date,
    account: str,
    known_accounts: list[str],
    medals: list[tuple[str, str]],
    session_state: MutableMapping[str, object],
    last_known: Mapping[str, float],
    ocr_fn: Callable[[bytes], str] | None = None,
    frame_extractor: Callable[[bytes], tuple[list[bytes], list[str]]] | None = None,
) -> MedalRecordingReport:
    if frame_extractor is None:
        frame_extractor = extract_medal_settled_frames
    if ocr_fn is None:
        ocr_fn = ocr_medal_image_bytes

    extractor_warnings: list[str] = []
    reads: list[dict[str, float]] = []
    skipped_other_trainer = 0
    other_trainer_patterns = _other_trainer_patterns(account, known_accounts)
    for source_name, video_bytes in video_files:
        name = str(source_name or "recording").strip() or "recording"
        try:
            frames, frame_warnings = frame_extractor(video_bytes)
        except Exception as exc:
            extractor_warnings.append(f"{name}: {exc}")
            continue
        extractor_warnings.extend(frame_warnings)
        if not frames:
            extractor_warnings.append(f"{name}: no settled frames to read.")
        for frame_bytes in frames:
            try:
                text = ocr_fn(frame_bytes)
            except Exception as exc:
                extractor_warnings.append(f"{name}: {exc}")
                continue
            if _names_other_trainer(text, other_trainer_patterns):
                skipped_other_trainer += 1
                continue
            reads.append(parse_medal_frame_text(text, medals))

    report = apply_medal_recording_fills(
        merge_medal_reads(reads),
        medal_date=medal_date,
        account=account,
        medals=medals,
        session_state=session_state,
        last_known=last_known,
    )
    report.skipped_other_trainer = skipped_other_trainer
    report.warnings = extractor_warnings + _other_trainer_warning(skipped_other_trainer) + report.warnings
    return report


def select_medal_settled_frame_indexes(
    frames: Sequence[object],
    *,
    settle_mad: float = 12.0,
    duplicate_mad: float = 2.0,
) -> list[int]:
    regions = [_medal_title_region(frame) for frame in frames]
    settled: list[int] = []
    for index in range(1, len(regions)):
        previous_mad = _mean_absolute_difference(regions[index], regions[index - 1])
        next_mad = (
            _mean_absolute_difference(regions[index], regions[index + 1])
            if index + 1 < len(regions)
            else float("inf")
        )
        if previous_mad <= settle_mad or next_mad <= settle_mad:
            settled.append(index)
    kept: list[int] = []
    for index in settled:
        if not kept or _mean_absolute_difference(regions[index], regions[kept[-1]]) > duplicate_mad:
            kept.append(index)
    return kept


def select_medal_frames_by_titles(titles: Sequence[str]) -> list[int]:
    kept: list[int] = []
    last = ""
    for index, title in enumerate(titles):
        key = _title_key(title)
        if len(key) < 4:
            continue
        if key != last:
            kept.append(index)
            last = key
        elif kept:
            kept[-1] = index
    return kept


def extract_medal_settled_frames(video_bytes: bytes, *, max_frames: int = 400) -> tuple[list[bytes], list[str]]:
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError(
            "Recording frame extraction needs imageio-ffmpeg. "
            "Install it with: pip install -r requirements-localhost.txt"
        ) from exc

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    warnings: list[str] = []
    with tempfile.TemporaryDirectory() as temp_dir:
        directory = Path(temp_dir)
        (directory / "recording.mp4").write_bytes(video_bytes)
        command = [
            ffmpeg,
            "-y",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            "recording.mp4",
            "-vf",
            "fps=2",
            "-q:v",
            "3",
            "frame_%05d.jpg",
        ]
        run_kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        result = subprocess.run(
            command,
            cwd=temp_dir,
            capture_output=True,
            check=False,
            **run_kwargs,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed ({result.returncode}): {stderr}")
        encoded: list[bytes] = []
        arrays: list[object] = []
        for frame_path in sorted(directory.glob("frame_*.jpg")):
            encoded.append(frame_path.read_bytes())
            arrays.append(_load_frame_array(frame_path))
        titles = [_ocr_medal_title_bytes(frame_bytes) for frame_bytes in encoded]
        indexes = select_medal_frames_by_titles(titles)
        if not indexes:
            indexes = select_medal_settled_frame_indexes(arrays)
        if len(indexes) > max_frames:
            indexes = indexes[:max_frames]
            warnings.append(f"Recording was truncated to {max_frames} settled frames.")
        kept = [encoded[index] for index in indexes]
    return kept, warnings


def ocr_medal_image_bytes(image_bytes: bytes) -> str:
    from io import BytesIO

    from PIL import Image

    from webapp.profile_screenshot import ocr_image_bytes

    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    width, height = image.size
    full = image.resize((width * 3, height * 3), Image.Resampling.LANCZOS)
    crop = image.crop(
        (
            int(width * 0.18),
            int(height * 0.26),
            int(width * 0.82),
            int(height * 0.64),
        )
    )
    crop = crop.resize((crop.width * 5, crop.height * 5), Image.Resampling.LANCZOS)
    parts = [ocr_image_bytes(_jpeg_bytes(full)), ocr_image_bytes(_jpeg_bytes(crop))]
    return "\n".join(part for part in parts if part)


def _clean_medals(
    medals: Sequence[tuple[str, str]],
    *,
    skip_ignored: bool,
) -> list[tuple[str, str]]:
    cleaned: list[tuple[str, str]] = []
    for medal_id, display_name in medals:
        medal_key = str(medal_id).strip()
        label = str(display_name).strip()
        if not medal_key or not label:
            continue
        if skip_ignored and medal_key.casefold() in _IGNORED_MEDAL_IDS:
            continue
        cleaned.append((medal_key, label))
    return cleaned


def _medal_labels(medal_id: str, display_name: str) -> list[str]:
    labels = [display_name]
    for alias in _MEDAL_TITLE_ALIASES.get(medal_id.casefold(), ()):
        if alias not in labels:
            labels.append(alias)
    if "pokemon" in display_name.casefold() and "Pokémon" not in display_name:
        labels.append(re.sub(r"Pokemon", "Pokémon", display_name, flags=re.IGNORECASE))
    return labels


def _flexible_name_pattern(name: str) -> re.Pattern[str]:
    chars = [char for char in name if char.isalnum() or char in "éÉ"]
    body = r"\W*".join(re.escape(char) for char in chars)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def _medal_name_spans(text: str, medals: Sequence[tuple[str, str]]) -> list[tuple[int, int, str]]:
    ordered: list[tuple[int, int, str, str]] = []
    for index, (medal_id, display_name) in enumerate(_clean_medals(medals, skip_ignored=True)):
        for label in _medal_labels(medal_id, display_name):
            ordered.append((len(label), index, medal_id, label))
    ordered.sort(key=lambda item: (-item[0], item[1]))
    occupied: list[tuple[int, int, str]] = []
    for _length, _index, medal_id, label in ordered:
        pattern = _flexible_name_pattern(label)
        for match in pattern.finditer(text):
            start, end = match.span()
            if _followed_by_type(text, end) or _overlaps(start, end, occupied):
                continue
            occupied.append((start, end, medal_id))
    occupied.sort(key=lambda item: item[0])
    return occupied


def _followed_by_type(text: str, end: int) -> bool:
    return re.match(r"[\s\-]*type\b", text[end:], flags=re.IGNORECASE) is not None


def _overlaps(start: int, end: int, spans: Sequence[tuple[int, int, str]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end, _medal_id in spans)


def _number_spans(
    text: str,
    names: Sequence[tuple[int, int, str]] | None = None,
) -> list[tuple[int, int, float]]:
    spans: list[tuple[int, int, float]] = []
    name_spans = list(names or [])
    for match in _NUMBER_RE.finditer(text):
        start, end = match.span()
        if _is_description_number(text, start, end, name_spans):
            continue
        spans.append((start, end, _parse_medal_number(match.group(0))))
    return spans


def _parse_medal_number(raw: str) -> float:
    text = str(raw).strip()
    if re.fullmatch(r"\d{1,3}\.\d{3}", text):
        return float(text.replace(".", ""))
    return float(text.replace(",", ""))


def _is_description_number(
    text: str,
    start: int,
    end: int,
    names: Sequence[tuple[int, int, str]],
) -> bool:
    if start > 0 and text[start - 1] in {"/", "+"}:
        return True
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    line = text[line_start:line_end]
    if not re.search(r"[A-Za-z]", line):
        return False
    return not any(name_start < line_end and name_end > line_start for name_start, name_end, _medal_id in names)


def _looks_like_detail_card(
    text: str,
    names: Sequence[tuple[int, int, str]],
    numbers: Sequence[tuple[int, int, float]],
) -> bool:
    if _DETAIL_RE.search(text):
        return True
    raw_numbers = list(_NUMBER_RE.finditer(text))
    return bool(names) and len(raw_numbers) > len(numbers)


def _assign_detail_counts(
    text: str,
    names: Sequence[tuple[int, int, str]],
    numbers: Sequence[tuple[int, int, float]],
) -> dict[str, float]:
    chosen: dict[str, float] = {}
    for index, (_name_start, name_end, medal_id) in enumerate(names):
        next_start = names[index + 1][0] if index + 1 < len(names) else len(text)
        candidates = [
            (number_start, value)
            for number_start, _number_end, value in numbers
            if name_end <= number_start < next_start
        ]
        value = _choose_detail_count(text, candidates)
        if value is not None:
            chosen[medal_id] = value
    return chosen


def _choose_detail_count(text: str, candidates: Sequence[tuple[int, float]]) -> float | None:
    if not candidates:
        return None
    for start, value in candidates:
        after = text[start:]
        if re.match(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*/", after):
            return value
    substantial = [value for _start, value in candidates if abs(value) >= 10 or not float(value).is_integer()]
    if substantial:
        return substantial[0]
    return candidates[0][1]


def _assign_medal_counts(
    names: Sequence[tuple[int, int, str]],
    numbers: Sequence[tuple[int, int, float]],
) -> dict[str, float]:
    candidates: list[tuple[int, int, int, int, int, int, str, float]] = []
    for name_index, (name_start, name_end, medal_id) in enumerate(names):
        for number_index, (number_start, number_end, value) in enumerate(numbers):
            located = _locate_number(name_start, name_end, number_start, number_end)
            if located is None:
                continue
            distance, after_penalty, gap_start, gap_end = located
            if _gap_contains_other_name(gap_start, gap_end, names, name_index):
                continue
            candidates.append(
                (distance, after_penalty, name_start, number_start, name_index, number_index, medal_id, value)
            )
    candidates.sort()
    used_names: set[int] = set()
    used_numbers: set[int] = set()
    chosen: dict[str, tuple[int, float]] = {}
    for _distance, _after_penalty, name_start, _number_start, name_index, number_index, medal_id, value in candidates:
        if name_index in used_names or number_index in used_numbers:
            continue
        used_names.add(name_index)
        used_numbers.add(number_index)
        previous = chosen.get(medal_id)
        if previous is None or name_start >= previous[0]:
            chosen[medal_id] = (name_start, value)
    return {medal_id: value for medal_id, (_name_start, value) in chosen.items()}


def _locate_number(
    name_start: int,
    name_end: int,
    number_start: int,
    number_end: int,
) -> tuple[int, int, int, int] | None:
    if number_start >= name_end:
        return (number_start - name_end, 0, name_end, number_start)
    if number_end <= name_start:
        return (name_start - number_end, 1, number_end, name_start)
    return None


def _gap_contains_other_name(
    gap_start: int,
    gap_end: int,
    names: Sequence[tuple[int, int, str]],
    skip_index: int,
) -> bool:
    for index, (name_start, name_end, _medal_id) in enumerate(names):
        if index == skip_index:
            continue
        if name_start < gap_end and name_end > gap_start:
            return True
    return False


def _format_medal_value(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number).replace(",", "")


def _medal_value_key(medal_date: date, account: str, medal_id: str) -> str:
    return f"medal_value_input_{medal_date.isoformat()}_{account}_{medal_id}"


def _other_trainer_patterns(account: str, known_accounts: Sequence[str]) -> list[re.Pattern[str]]:
    selected = str(account).strip().casefold()
    patterns: list[re.Pattern[str]] = []
    seen: set[str] = set()
    for raw_name in known_accounts:
        name = str(raw_name).strip()
        folded = name.casefold()
        if not name or folded == selected or folded in seen:
            continue
        seen.add(folded)
        patterns.append(re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE))
    return patterns


def _names_other_trainer(text: str, patterns: Sequence[re.Pattern[str]]) -> bool:
    raw = "" if text is None else str(text)
    return any(pattern.search(raw) for pattern in patterns)


def _other_trainer_warning(skipped: int) -> list[str]:
    if skipped <= 0:
        return []
    if skipped == 1:
        return ["Skipped 1 frame that named another trainer."]
    return [f"Skipped {skipped} frames that named another trainer."]


def _medal_title_region(frame: object) -> object:
    import numpy as np

    array = np.asarray(frame)
    if array.ndim < 2 or array.shape[0] < 2:
        return array
    start = int(array.shape[0] * 0.08)
    end = int(array.shape[0] * 0.28)
    if end <= start:
        return array
    return array[start:end]


def _mean_absolute_difference(left: object, right: object) -> float:
    import numpy as np

    before = np.asarray(left)
    after = np.asarray(right)
    if before.shape != after.shape or before.size == 0:
        return float("inf")
    delta = np.abs(before.astype(np.float64) - after.astype(np.float64))
    return float(np.mean(delta))


def _load_frame_array(frame_path: Path) -> object:
    import numpy as np
    from PIL import Image

    with Image.open(frame_path) as image:
        return np.array(image.convert("RGB"))


def _ocr_medal_title_bytes(image_bytes: bytes) -> str:
    from io import BytesIO

    from PIL import Image

    from webapp.profile_screenshot import ocr_image_bytes

    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    width, height = image.size
    crop = image.crop((0, int(height * 0.05), width, int(height * 0.24)))
    crop = crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
    return ocr_image_bytes(_jpeg_bytes(crop))


def _title_key(text: str) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    joined = "".join(lines[:2])
    return re.sub(r"[^a-z0-9]+", "", joined.casefold())


def _jpeg_bytes(image: object) -> bytes:
    from io import BytesIO

    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()
