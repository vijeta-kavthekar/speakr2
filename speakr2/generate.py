"""``speakr2 generate``: build each audio file from its recipe, only when its inputs changed.

For every row, language and variant, a recipe's steps become one audio file:
``say`` speaks text with the language's voice, ``pause`` adds silence, ``sound``
plays a sound file and ``repeat`` plays a sound several times at a fixed beat.
Everything is joined, levelled to the target loudness and encoded.

A file's *fingerprint* covers everything that shapes it: the spoken text, the
language, engine, voice, speed and word list, the sounds, the steps and the
audio settings. A file is rebuilt only when its fingerprint changes. Spoken
lines are cached by their own fingerprint, so a line shared by several files
(the same question at three thinking times) is spoken once.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from speakr2 import __version__, paths, template
from speakr2.audio import AudioError, encode, load_sound, resample
from speakr2.config import Config, PauseStep, RepeatStep, SayStep, SoundStep
from speakr2.engines import Engine, EngineError, get_engine
from speakr2.engines.base import Audio
from speakr2.jobs import Job, jobs_for, matches, say_columns
from speakr2.lexicon import Lexicon, load_lexicon
from speakr2.tables import Table, load_tables
from speakr2.validate import Report, validate

__all__ = [
    "FORMAT_VERSION",
    "Entry",
    "GenerateError",
    "Planned",
    "Result",
    "generate",
    "load_state",
    "missing_text",
    "plan_files",
    "save_state",
]

#: Bump when Speakr2 changes how files are assembled, so every file is rebuilt once.
FORMAT_VERSION = 1

Status = Literal["new", "changed", "unchanged", "missing-text", "failed", "preview"]


class GenerateError(Exception):
    """Generation cannot start, for example because validation found errors."""

    def __init__(self, message: str, report: Report | None = None) -> None:
        super().__init__(message)
        self.report = report


@dataclass
class Entry:
    """One file a run made, kept or could not make."""

    path: str
    recipe: str
    table: str
    row_id: str
    lang: str
    variant: str | None
    groups: dict[str, str]
    status: Status
    fingerprint: str = ""
    size: int = 0
    duration: float = 0.0
    location: str = ""
    error: str = ""


@dataclass
class Result:
    entries: list[Entry] = field(default_factory=list)
    #: Lines actually spoken this run (not taken from the line cache).
    spoken: int = 0
    warnings: int = 0

    def count(self, status: Status, lang: str | None = None) -> int:
        return sum(1 for e in self.entries if e.status == status and lang in (None, e.lang))

    @property
    def ok(self) -> bool:
        return self.count("failed") == 0

    def summary(self, langs: Iterable[str]) -> str:
        lines = []
        for lang in langs:
            counts = Counter(e.status for e in self.entries if e.lang == lang)
            parts = [f"{counts[s]} {s}" for s in _ORDER if counts[s]]
            lines.append(f"  {lang}: {', '.join(parts) or 'nothing to do'}")
        made = self.count("new") + self.count("changed") + self.count("preview")
        lines.append(f"Made {made} file(s); spoke {self.spoken} new line(s).")
        return "\n".join(lines)


_ORDER: list[Status] = ["new", "changed", "unchanged", "preview", "missing-text", "failed"]


# ---------------------------------------------------------------- fingerprints


def _digest(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _Context:
    """Everything shared by the files of one run: engines, word lists, sounds, caches."""

    def __init__(self, config: Config, langs: list[str]) -> None:
        self.config = config
        self.engines: dict[str, Engine] = {}
        self.lexicons: dict[str, Lexicon] = {}
        self.lexicon_digests: dict[str, str] = {}
        for lang in langs:
            spec = config.languages[lang]
            self.engines[lang] = get_engine(spec.engine)
            if spec.lexicon:
                path = config.resolve(spec.lexicon)
                self.lexicons[lang] = load_lexicon(path)
                self.lexicon_digests[lang] = _file_digest(path)
            else:
                self.lexicons[lang] = Lexicon()
                self.lexicon_digests[lang] = ""
        self.sound_digests = {
            name: _file_digest(config.resolve(file)) for name, file in config.sounds.items()
        }
        self._sounds: dict[tuple[str, int], Audio] = {}
        self.line_dir = paths.line_cache_dir(config)
        self.spoken = 0

    def voice_key(self, lang: str) -> dict[str, Any]:
        spec = self.config.languages[lang]
        return {
            "lang": lang,
            "engine": self.engines[lang].version,
            "voice": spec.voice,
            "speed": spec.speed,
            "lexicon": self.lexicon_digests[lang],
        }

    def line_key(self, lang: str, text: str) -> str:
        return _digest({"voice": self.voice_key(lang), "text": text})

    def speak(self, lang: str, text: str) -> Audio:
        """A spoken line, from the line cache when it was spoken before."""
        key = self.line_key(lang, text)
        cached = self.line_dir / f"{key}.npy"
        engine = self.engines[lang]
        rate = engine.limits().sample_rate
        if cached.is_file():
            return Audio(np.load(cached).astype(np.float32), rate)
        spec = self.config.languages[lang]
        audio = engine.say(
            text, lang=lang, voice=spec.voice, speed=spec.speed, lexicon=self.lexicons[lang]
        )
        self.line_dir.mkdir(parents=True, exist_ok=True)
        _atomic_save(cached, audio.samples)
        self.spoken += 1
        return audio

    def sound(self, name: str) -> Audio:
        """A sound effect, converted to the project's sample rate and channels."""
        audio = self.config.audio
        key = (name, audio.sample_rate)
        if key not in self._sounds:
            path = self.config.resolve(self.config.sounds[name])
            self._sounds[key] = load_sound(path, audio.sample_rate, audio.channels)
        return self._sounds[key]


def _atomic_save(path: Path, samples: np.ndarray[Any, Any]) -> None:
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".npy.part")
    with os.fdopen(handle, "wb") as f:
        np.save(f, samples)
    Path(temp).replace(path)


# ---------------------------------------------------------------- recipes


@dataclass(frozen=True)
class _Plan:
    """One file to make: its resolved steps and fingerprint."""

    job: Job
    path: str
    steps: list[tuple[str, Any]]
    fingerprint: str


def _plan(config: Config, ctx: _Context, job: Job) -> _Plan:
    recipe = config.recipes[job.recipe]
    values = job.values()
    steps: list[tuple[str, Any]] = []
    for step in recipe.steps:
        if isinstance(step, SayStep):
            steps.append(("say", " ".join(template.render(step.say, values).split())))
        elif isinstance(step, PauseStep):
            steps.append(("pause", step.pause))
        elif isinstance(step, SoundStep):
            steps.append(("sound", template.render(step.sound, values)))
        elif isinstance(step, RepeatStep):
            times = step.repeat.times
            count = int(float(template.render(times, values))) if isinstance(times, str) else times
            sound = template.render(step.repeat.sound, values)
            steps.append(("repeat", (sound, count, step.repeat.every)))
    sounds = {
        name: ctx.sound_digests[name]
        for kind, arg in steps
        if kind in ("sound", "repeat")
        for name in [arg if kind == "sound" else arg[0]]
    }
    fingerprint = _digest(
        {
            "format": FORMAT_VERSION,
            "voice": ctx.voice_key(job.lang),
            "steps": steps,
            "sounds": sounds,
            "audio": config.audio.model_dump(),
        }
    )
    return _Plan(job, template.render(recipe.path, values), steps, fingerprint)


def _frames(samples: np.ndarray[Any, Any], channels: int) -> np.ndarray[Any, Any]:
    """Samples as ``(frames, channels)``: a mono line is played on every channel."""
    if samples.ndim == 1:
        samples = samples[:, None]
    if samples.shape[1] != channels:
        samples = np.repeat(samples[:, :1], channels, axis=1)
    return samples


def _assemble(ctx: _Context, plan: _Plan) -> Audio:
    """Join a file's steps at the project's sample rate and channels."""
    rate = ctx.config.audio.sample_rate
    channels = ctx.config.audio.channels
    parts: list[np.ndarray[Any, Any]] = []
    for kind, arg in plan.steps:
        if kind == "say":
            line = resample(ctx.speak(plan.job.lang, arg), rate)
            parts.append(_frames(line.samples, channels))
        elif kind == "pause":
            parts.append(np.zeros((round(arg * rate), channels), dtype=np.float32))
        elif kind == "sound":
            parts.append(_frames(ctx.sound(arg).samples, channels))
        else:
            name, times, every = arg
            if times <= 0:
                continue
            sound = _frames(ctx.sound(name).samples, channels)
            step = round(every * rate)
            length = max(times * step, (times - 1) * step + len(sound))
            track = np.zeros((length, channels), dtype=np.float32)
            for i in range(times):
                track[i * step : i * step + len(sound)] += sound
            parts.append(track)
    joined = np.concatenate(parts) if parts else np.zeros((0, channels), dtype=np.float32)
    samples = joined[:, 0] if channels == 1 else joined
    return Audio(np.clip(samples, -1.0, 1.0).astype(np.float32), rate)


# ---------------------------------------------------------------- state


def load_state(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    files = data.get("files", {}) if isinstance(data, dict) else {}
    return files if isinstance(files, dict) else {}


def save_state(path: Path, files: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"speakr2": __version__, "format": FORMAT_VERSION, "files": dict(sorted(files.items()))}
    temp = path.with_name(path.name + ".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


# ---------------------------------------------------------------- generate


@dataclass
class Planned:
    """Every file in scope, with the recipe steps and fingerprint of each one that has text."""

    ctx: _Context
    report: Report
    files: list[tuple[Entry, _Plan | None]]


def plan_files(
    config: Config,
    langs: Iterable[str] | None = None,
    where: dict[str, str] | None = None,
    sample: int | None = None,
) -> Planned:
    """Validate, then list the files a run covers. Used by both generate and upload."""
    wanted = list(langs) if langs is not None else list(config.languages)
    where = where or {}
    report = validate(config, wanted)
    if not report.ok:
        raise GenerateError(f"validation found {len(report.of('error'))} error(s)", report)

    tables = load_tables(config, wanted)
    for column in where:
        if not any(column in t.columns for t in tables.values()):
            raise GenerateError(f"--where: no table has a column {column!r}")
    ctx = _Context(config, wanted)
    files: list[tuple[Entry, _Plan | None]] = []
    per_lang: Counter[str] = Counter()
    for name, recipe in config.recipes.items():
        table = tables[recipe.table]
        spoken_columns = say_columns(config, recipe)
        for job in jobs_for(config, name, table, wanted):
            row = job.row
            if row.skip_reason or (where and not matches(row, where)):
                continue
            if sample and per_lang[row.lang] >= sample:
                continue
            entry = _entry(config, table, job)
            if missing_text(config, row.lang, row, spoken_columns):
                entry.status = "missing-text"
                files.append((entry, None))
                continue
            plan = _plan(config, ctx, job)
            entry.path = plan.path
            entry.fingerprint = plan.fingerprint
            per_lang[row.lang] += 1
            files.append((entry, plan))
    return Planned(ctx, report, files)


def generate(
    config: Config,
    langs: Iterable[str] | None = None,
    where: dict[str, str] | None = None,
    sample: int | None = None,
    force: bool = False,
    workers: int | None = None,
) -> Result:
    """Make every file whose fingerprint changed; return what happened to each file."""
    planned = plan_files(config, langs, where, sample)
    ctx = planned.ctx
    result = Result(warnings=len(planned.report.of("warning")))
    state_path = paths.state_file(config)
    state = load_state(state_path)
    out_dir = paths.preview_dir(config) if sample else paths.files_dir(config)

    todo: list[tuple[_Plan, Entry]] = []
    for entry, plan in planned.files:
        result.entries.append(entry)
        if plan is None:
            continue
        previous = state.get(plan.path)
        target = out_dir / plan.path
        if sample:
            entry.status = "preview"
        elif force or not previous or not target.is_file():
            entry.status = "new" if not previous else "changed"
        elif previous.get("fingerprint") != plan.fingerprint:
            entry.status = "changed"
        else:
            entry.status = "unchanged"
            entry.size = int(previous.get("size", 0))
            entry.duration = float(previous.get("duration", 0.0))
            continue
        todo.append((plan, entry))

    # Speak every needed line first, one at a time: espeak-ng is not thread-safe, and
    # the voice model already uses every CPU core for each line.
    for plan, entry in todo:
        try:
            for kind, arg in plan.steps:
                if kind == "say":
                    ctx.speak(plan.job.lang, arg)
        except (EngineError, OSError) as exc:
            entry.status = "failed"
            entry.error = str(exc)

    # Then join and encode files in parallel: ffmpeg runs as separate processes.
    def build(item: tuple[_Plan, Entry]) -> None:
        plan, entry = item
        if entry.status == "failed":
            return
        target = out_dir / plan.path
        try:
            audio = _assemble(ctx, plan)
            temp = target.with_name(target.stem + ".part" + target.suffix)
            encode(audio, temp, config.audio)
            temp.replace(target)
        except (AudioError, EngineError, OSError) as exc:
            entry.status = "failed"
            entry.error = str(exc)
            return
        entry.size = target.stat().st_size
        entry.duration = round(audio.seconds, 3)

    with ThreadPoolExecutor(max_workers=workers or os.cpu_count() or 2) as pool:
        list(pool.map(build, todo))

    result.spoken = ctx.spoken
    if not sample:
        for entry in result.entries:
            if entry.status in ("new", "changed", "unchanged"):
                kept = {k: v for k, v in state.get(entry.path, {}).items() if k == "uploaded"}
                state[entry.path] = {
                    **kept,
                    "fingerprint": entry.fingerprint,
                    "size": entry.size,
                    "duration": entry.duration,
                    "recipe": entry.recipe,
                    "row_id": entry.row_id,
                    "lang": entry.lang,
                    "status": entry.status,
                }
        save_state(state_path, state)
    return result


def _entry(config: Config, table: Table, job: Job) -> Entry:
    row = job.row
    try:
        path = template.render(config.recipes[job.recipe].path, job.values())
    except template.TemplateError:
        path = ""
    groups = {g: str(row.text(g) or "") for g in config.groups if g in table.columns}
    variant = f"{job.variant[0]}={job.variant[1]}" if job.variant else None
    return Entry(
        path=path,
        recipe=job.recipe,
        table=table.name,
        row_id=row.id,
        lang=row.lang,
        variant=variant,
        groups=groups,
        status="new",
        location=row.location,
    )


def missing_text(config: Config, lang: str, row: Any, columns: list[str]) -> bool:
    """Rows validate let through with empty text: none at all, or partly in an optional language."""
    empty = [c for c in columns if row.text(c) is None]
    if not empty:
        return False
    return len(empty) == len(columns) or config.languages[lang].optional
