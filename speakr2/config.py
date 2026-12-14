"""Load and check a Speakr2 project config (one YAML file per project).

The schema follows the ``Project config`` section of SPEC.md. Loading checks the
shape of every part and how parts refer to each other (recipes to tables,
sounds and variants; path templates to languages and variants). Checks that need
the data table itself, such as whether a column exists, belong to ``validate``.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from speakr2 import template

__all__ = [
    "AudioSpec",
    "Config",
    "ConfigError",
    "LanguageSpec",
    "PauseStep",
    "RecipeSpec",
    "RepeatSpec",
    "RepeatStep",
    "SayStep",
    "SoundStep",
    "SourceSpec",
    "StorageSpec",
    "TableSpec",
    "load_config",
    "missing_files",
]

LANG_CODE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
PROJECT_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
RESERVED_NAMES = frozenset({"lang"})
SECRET_KEY = re.compile(r"secret|password|passwd|token|credential|access_key|key_id", re.I)
ENV_VARS_HINT = "SPEAKR2_S3_ENDPOINT, SPEAKR2_S3_KEY_ID and SPEAKR2_S3_SECRET"


class ConfigError(Exception):
    """A config file could not be read or does not match the schema."""

    def __init__(self, path: Path | str, problems: list[str]) -> None:
        self.path = Path(path)
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{self.path}: {len(problems)} problem(s)\n{lines}")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


# ---------------------------------------------------------------- source


class TableSpec(_Model):
    """One logical table: an Excel tab, or the whole of a CSV or JSON file."""

    id: str = Field(min_length=1, description="Column holding each row's unique id.")
    tab: str | None = Field(None, description="Excel tab name. Not used for CSV or JSON.")
    file: str | None = Field(None, description="Overrides source.file for this table only.")
    skip_when: dict[str, str | list[str]] = Field(
        default_factory=dict, description="Skip a row when a column holds one of these values."
    )


class SourceSpec(_Model):
    file: str = Field(min_length=1)
    layout: Literal["wide", "long", "tabs"] = "wide"
    language_column: str = Field(
        "Language", min_length=1, description="Column naming each row's language (long layout)."
    )
    tables: dict[str, TableSpec] = Field(min_length=1)

    @field_validator("tables")
    @classmethod
    def _table_names(cls, tables: dict[str, TableSpec]) -> dict[str, TableSpec]:
        for name in tables:
            _check_name(name, "table")
        return tables


# ---------------------------------------------------------------- languages and audio


class LanguageSpec(_Model):
    engine: str = Field(min_length=1)
    voice: str = Field(min_length=1)
    speed: float = Field(1.0, gt=0, le=3)
    lexicon: str | None = None
    optional: bool = Field(
        False, description="Missing text in an optional language is a warning, not an error."
    )


class AudioSpec(_Model):
    format: Literal["mp3", "wav", "ogg"] = "mp3"
    bitrate: str = Field("64k", pattern=r"^[1-9][0-9]*k$")
    channels: Literal[1, 2] = 1
    sample_rate: Literal[8000, 16000, 22050, 24000, 32000, 44100, 48000] = 24000
    loudness: float = Field(-16.0, ge=-40, le=0, description="Target loudness in LUFS.")


# ---------------------------------------------------------------- recipes


class SayStep(_Model):
    say: str = Field(min_length=1)

    @field_validator("say")
    @classmethod
    def _say(cls, value: str) -> str:
        template.parse(value)
        return value


class PauseStep(_Model):
    pause: float = Field(ge=0, le=60, description="Seconds of silence.")


class SoundStep(_Model):
    sound: str = Field(
        min_length=1,
        description="A name from sounds; may use the variant placeholder, as 'ticks-{think}s'.",
    )

    @field_validator("sound")
    @classmethod
    def _sound(cls, value: str) -> str:
        template.parse(value)
        return value


class RepeatSpec(_Model):
    sound: str = Field(
        min_length=1, description="A name from sounds; may use the variant placeholder."
    )
    times: int | str = Field(description="A count, or one placeholder such as '{think}'.")
    every: float = Field(
        gt=0, le=60, description="Seconds from the start of one sound to the next."
    )

    @field_validator("sound")
    @classmethod
    def _sound(cls, value: str) -> str:
        template.parse(value)
        return value

    @field_validator("times")
    @classmethod
    def _times(cls, value: int | str) -> int | str:
        if isinstance(value, int):
            if value < 0:
                raise ValueError("must be 0 or more")
            return value
        parts = template.parse(value)
        if len(parts) != 1 or not isinstance(parts[0], template.Placeholder):
            raise ValueError("must be a whole number or a single placeholder such as '{think}'")
        return value


class RepeatStep(_Model):
    repeat: RepeatSpec


Step = SayStep | PauseStep | SoundStep | RepeatStep
_STEP_TYPES: dict[str, type[_Model]] = {
    "say": SayStep,
    "pause": PauseStep,
    "sound": SoundStep,
    "repeat": RepeatStep,
}


class RecipeSpec(_Model):
    table: str = Field(min_length=1)
    for_each_variant: str | None = None
    steps: list[Step] = Field(min_length=1)
    path: str = Field(min_length=1)

    @field_validator("steps", mode="before")
    @classmethod
    def _steps(cls, raw: Any) -> Any:
        if not isinstance(raw, list):
            return raw
        steps: list[Any] = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict) or len(item) != 1:
                raise ValueError(f"step {i + 1} must have exactly one of: {', '.join(_STEP_TYPES)}")
            (kind,) = item
            if kind not in _STEP_TYPES:
                raise ValueError(
                    f"step {i + 1} has unknown kind {kind!r}; use one of: {', '.join(_STEP_TYPES)}"
                )
            try:
                steps.append(_STEP_TYPES[kind].model_validate(item))
            except ValidationError as exc:
                detail = "; ".join(_format_error(e) for e in exc.errors())
                raise ValueError(f"step {i + 1} ({kind}): {detail}") from None
        return steps

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        literal = "".join(p if isinstance(p, str) else "x" for p in template.parse(value))
        if literal.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", literal):
            raise ValueError("must be a relative path")
        if "\\" in literal:
            raise ValueError("use '/' between folders")
        if ".." in PurePosixPath(literal).parts:
            raise ValueError("must not contain '..'")
        return value

    def templates(self) -> list[str]:
        """Every template string in this recipe."""
        found = [self.path]
        for step in self.steps:
            if isinstance(step, SayStep):
                found.append(step.say)
            elif isinstance(step, RepeatStep) and isinstance(step.repeat.times, str):
                found.append(step.repeat.times)
        return found + self.sound_names()

    def sound_names(self) -> list[str]:
        names = []
        for step in self.steps:
            if isinstance(step, SoundStep):
                names.append(step.sound)
            elif isinstance(step, RepeatStep):
                names.append(step.repeat.sound)
        return names


# ---------------------------------------------------------------- storage


class StorageSpec(_Model):
    kind: Literal["s3"]
    bucket: str = Field(min_length=3, max_length=63, pattern=r"^[a-z0-9][a-z0-9.-]+[a-z0-9]$")
    public_base_url: str = Field(pattern=r"^https?://[^\s/]+(/[^\s]*)?$")
    prefix: str = Field("", description="Folder inside the bucket that every path goes under.")
    cache_control: str = Field(
        "public, max-age=86400",
        min_length=1,
        pattern=r"^[ -~]+$",
        description=(
            "Cache-Control header for uploaded files. An edited row is remade at the same "
            "address, so this is how long a listener can keep hearing the old clip. Shorter "
            "means edits show sooner; longer means fewer downloads."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _no_secrets(cls, raw: Any) -> Any:
        if isinstance(raw, dict):
            leaked = [k for k in raw if isinstance(k, str) and SECRET_KEY.search(k)]
            if leaked:
                raise ValueError(
                    f"{', '.join(leaked)}: storage keys must never be in a config; "
                    f"set {ENV_VARS_HINT} as environment variables instead"
                )
        return raw

    @field_validator("public_base_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        return value.rstrip("/")


# ---------------------------------------------------------------- whole config


class Config(_Model):
    project: str = Field(pattern=PROJECT_NAME.pattern)
    source: SourceSpec
    languages: dict[str, LanguageSpec] = Field(min_length=1)
    audio: AudioSpec = Field(default_factory=AudioSpec)
    sounds: dict[str, str] = Field(default_factory=dict)
    variants: dict[str, list[int | float | str]] = Field(default_factory=dict)
    recipes: dict[str, RecipeSpec] = Field(min_length=1)
    groups: list[str] = Field(default_factory=list)
    storage: StorageSpec | None = None

    _base_dir: Path = PrivateAttr(default_factory=Path.cwd)

    @field_validator("languages")
    @classmethod
    def _language_codes(cls, languages: dict[str, LanguageSpec]) -> dict[str, LanguageSpec]:
        for code in languages:
            if not LANG_CODE.match(code):
                raise ValueError(f"{code!r} is not a language code such as 'en', 'hi' or 'pt-BR'")
        return languages

    @field_validator("sounds", "recipes")
    @classmethod
    def _names(cls, value: dict[str, Any]) -> dict[str, Any]:
        for name in value:
            _check_name(name, "name")
        return value

    @field_validator("variants")
    @classmethod
    def _variants(
        cls, variants: dict[str, list[int | float | str]]
    ) -> dict[str, list[int | float | str]]:
        for name, values in variants.items():
            _check_name(name, "variant")
            if not values:
                raise ValueError(f"variant {name!r} needs at least one value")
            if len(set(map(str, values))) != len(values):
                raise ValueError(f"variant {name!r} has repeated values")
        return variants

    @field_validator("groups")
    @classmethod
    def _groups(cls, groups: list[str]) -> list[str]:
        if len(set(groups)) != len(groups):
            raise ValueError("a group is listed twice")
        if any(g in RESERVED_NAMES for g in groups):
            raise ValueError("language is always the first group; do not list 'lang'")
        return groups

    @model_validator(mode="after")
    def _cross_references(self) -> Config:
        problems: list[str] = []
        for name, recipe in self.recipes.items():
            where = f"recipes.{name}"
            if recipe.table not in self.source.tables:
                problems.append(f"{where}.table: no table {recipe.table!r} in source.tables")
            variant = recipe.for_each_variant
            if variant is not None and variant not in self.variants:
                problems.append(f"{where}.for_each_variant: no variant {variant!r} in variants")
            for sound in recipe.sound_names():
                names = {p.name for p in template.placeholders(sound)}
                if not names:
                    if sound not in self.sounds:
                        problems.append(f"{where}: no sound {sound!r} in sounds")
                elif names - {variant}:
                    # Sounds are files named in the config, so only a variant can pick one;
                    # validate checks a sound exists for every variant value.
                    problems.append(
                        f"{where}: sound {sound!r} can only use the variant placeholder"
                        + (f" {{{variant}}}" if variant else ", and the recipe has no variant")
                    )
            used = {p.name for t in recipe.templates() for p in template.placeholders(t)}
            for other in sorted(used & self.variants.keys()):
                if other != variant:
                    problems.append(
                        f"{where}: uses {{{other}}} but for_each_variant is not {other!r}"
                    )
            path_names = {p.name for p in template.placeholders(recipe.path)}
            if "lang" not in path_names and len(self.languages) > 1:
                problems.append(
                    f"{where}.path: must include {{lang}} so each language gets its own file"
                )
            if variant is not None and variant not in path_names:
                problems.append(
                    f"{where}.path: must include {{{variant}}} so each variant gets its own file"
                )
            if not recipe.path.lower().endswith("." + self.audio.format):
                problems.append(
                    f"{where}.path: must end in .{self.audio.format} to match audio.format"
                )
        if problems:
            raise ValueError("\n".join(problems))
        return self

    @property
    def base_dir(self) -> Path:
        """Folder the config file lives in; relative paths in the config start here."""
        return self._base_dir

    def resolve(self, path: str) -> Path:
        """Turn a path written in the config into a real path."""
        p = Path(path)
        return p if p.is_absolute() else self._base_dir / p


def _check_name(name: str, what: str) -> None:
    if not NAME.match(name):
        raise ValueError(
            f"{what} name {name!r} must start with a letter and use only letters, "
            "digits, '_' and '-'"
        )
    if name in RESERVED_NAMES:
        raise ValueError(f"{what} name {name!r} is reserved")


def _format_error(err: Any) -> str:
    loc = ""
    for part in err.get("loc", ()):
        loc += f"[{part}]" if isinstance(part, int) else (f".{part}" if loc else str(part))
    msg = str(err.get("msg", "invalid"))
    msg = msg.removeprefix("Value error, ")
    if err.get("type") == "extra_forbidden":
        msg = "unknown setting"
    elif err.get("type") == "missing":
        msg = "required setting is missing"
    return f"{loc}: {msg}" if loc else msg


def load_config(path: str | Path) -> Config:
    """Read a YAML config, check it, and remember where it lives."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(path, ["file not found"]) from None
    except OSError as exc:
        raise ConfigError(path, [f"cannot read file: {exc.strerror or exc}"]) from None
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"line {mark.line + 1}: " if mark is not None else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ConfigError(path, [f"{where}not valid YAML ({problem})"]) from None
    if not isinstance(raw, dict):
        raise ConfigError(path, ["the file must be a YAML mapping (key: value pairs)"])
    try:
        config = Config.model_validate(raw)
    except ValidationError as exc:
        problems: list[str] = []
        for err in exc.errors():
            text_ = _format_error(err)
            # Cross-reference problems arrive as one multi-line message.
            problems.extend(line for line in text_.split("\n") if line)
        raise ConfigError(path, problems) from None
    config._base_dir = path.resolve().parent
    return config


def missing_files(config: Config) -> list[str]:
    """Files the config names that do not exist, as readable problems."""
    problems = []
    named: list[tuple[str, str]] = [("source.file", config.source.file)]
    named += [
        (f"source.tables.{n}.file", t.file) for n, t in config.source.tables.items() if t.file
    ]
    named += [
        (f"languages.{c}.lexicon", s.lexicon) for c, s in config.languages.items() if s.lexicon
    ]
    named += [(f"sounds.{n}", f) for n, f in config.sounds.items()]
    for where, file in named:
        if not config.resolve(file).is_file():
            problems.append(f"{where}: file not found: {file}")
    return problems
