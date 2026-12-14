from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from speakr2.config import (
    ConfigError,
    PauseStep,
    SayStep,
    SoundStep,
    load_config,
    missing_files,
)

WriteConfig = Callable[[dict[str, Any]], Path]


def problems_for(write_config: WriteConfig, data: dict[str, Any]) -> str:
    with pytest.raises(ConfigError) as info:
        load_config(write_config(data))
    return "\n".join(info.value.problems)


def test_spec_example_loads(quiz_dir: Path) -> None:
    config = load_config(quiz_dir / "quiz.yaml")

    assert config.project == "quiz-demo"
    assert list(config.languages) == ["en", "hi", "es"]
    assert config.languages["en"].speed == 0.92
    assert config.languages["hi"].speed == 1.0
    assert config.audio.bitrate == "40k"
    assert config.variants["think"] == [3, 5, 8]
    assert config.groups == ["Topic", "Level"]
    assert config.storage is not None
    assert config.storage.public_base_url == "https://audio.example.com"
    steps = config.recipes["question"].steps
    assert [type(s) for s in steps] == [
        SayStep,
        PauseStep,
        SoundStep,
        SoundStep,
        SayStep,
        PauseStep,
        SayStep,
    ]
    assert steps[2] == SoundStep(sound="ticks-{think}s")
    assert config.base_dir == quiz_dir.resolve()
    assert config.resolve("sounds/tick.wav") == quiz_dir.resolve() / "sounds/tick.wav"
    assert missing_files(config) == []


def test_adding_french_is_one_block(write_config: WriteConfig, quiz_raw: dict[str, Any]) -> None:
    quiz_raw["languages"]["fr"] = {"engine": "kokoro", "voice": "ff_siwis"}
    config = load_config(write_config(quiz_raw))
    assert list(config.languages) == ["en", "hi", "es", "fr"]


def test_defaults(write_config: WriteConfig) -> None:
    config = load_config(
        write_config(
            {
                "project": "tiny",
                "source": {"file": "t.csv", "tables": {"rows": {"id": "ID"}}},
                "languages": {"en": {"engine": "fake", "voice": "v1"}},
                "recipes": {
                    "line": {"table": "rows", "steps": [{"say": "{Text}"}], "path": "{ID}.mp3"}
                },
            }
        )
    )
    assert config.source.layout == "wide"
    assert config.source.language_column == "Language"
    assert config.audio.format == "mp3"
    assert config.audio.loudness == -16
    assert config.storage is None
    assert config.groups == []


def test_missing_files_listed(quiz_dir: Path) -> None:
    (quiz_dir / "sounds" / "chime.wav").unlink()
    config = load_config(quiz_dir / "quiz.yaml")
    assert missing_files(config) == ["sounds.chime: file not found: sounds/chime.wav"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d.pop("project"), "project: required setting is missing"),
        (lambda d: d.update(colour="blue"), "colour: unknown setting"),
        (lambda d: d["languages"]["hi"].update(speed=0), "languages.hi.speed"),
        (
            lambda d: d["languages"].update(Hindi={"engine": "kokoro", "voice": "x"}),
            "'Hindi' is not a language code",
        ),
        (lambda d: d["source"].update(layout="diagonal"), "source.layout"),
        (lambda d: d["audio"].update(bitrate="40"), "audio.bitrate"),
        (lambda d: d["audio"].update(channels=6), "audio.channels"),
        (lambda d: d["variants"].update(think=[]), "variant 'think' needs at least one value"),
        (lambda d: d["variants"].update(think=[3, 3]), "variant 'think' has repeated values"),
        (lambda d: d.update(groups=["Topic", "Topic"]), "a group is listed twice"),
        (lambda d: d.update(groups=["lang", "Topic"]), "language is always the first group"),
    ],
)
def test_shape_errors(
    write_config: WriteConfig, quiz_raw: dict[str, Any], change: Any, expected: str
) -> None:
    change(quiz_raw)
    assert expected in problems_for(write_config, quiz_raw)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda r: r.update(table="answers"),
            "recipes.question.table: no table 'answers' in source.tables",
        ),
        (
            lambda r: r.update(for_each_variant="wait"),
            "recipes.question.for_each_variant: no variant 'wait' in variants",
        ),
        (
            lambda r: r["steps"].append({"sound": "buzzer"}),
            "recipes.question: no sound 'buzzer' in sounds",
        ),
        (
            lambda r: r["steps"].append({"repeat": {"sound": "gong", "times": 2, "every": 1}}),
            "recipes.question: no sound 'gong' in sounds",
        ),
        (
            lambda r: r.update(path="audio/{Topic|slug}/{ID}-t{think}.mp3"),
            "must include {lang}",
        ),
        (
            lambda r: r.update(path="audio/{lang}/{ID}.mp3"),
            "must include {think}",
        ),
        (
            lambda r: r.update(path="audio/{lang}/{ID}-t{think}.wav"),
            "must end in .mp3",
        ),
        (lambda r: r.update(path="/abs/{lang}/{ID}-{think}.mp3"), "must be a relative path"),
        (lambda r: r.update(path="../{lang}/{ID}-{think}.mp3"), "must not contain '..'"),
        (lambda r: r.update(path="audio/{lang|camel}/{think}.mp3"), "unknown filter 'camel'"),
        (lambda r: r["steps"].append({"say": "{Question"}), "unmatched '{'"),
        (lambda r: r["steps"].append({"shout": "hi"}), "unknown kind 'shout'"),
        (lambda r: r["steps"].append({"say": "a", "pause": 1}), "exactly one of"),
        (lambda r: r["steps"].append({"pause": -1}), "step 8 (pause)"),
        (
            lambda r: r["steps"].append(
                {"repeat": {"sound": "tick", "times": "x{think}", "every": 1}}
            ),
            "single placeholder",
        ),
        (lambda r: r.update(steps=[]), "recipes.question.steps"),
    ],
)
def test_recipe_errors(
    write_config: WriteConfig, quiz_raw: dict[str, Any], change: Any, expected: str
) -> None:
    change(quiz_raw["recipes"]["question"])
    assert expected in problems_for(write_config, quiz_raw)


def test_variant_used_without_for_each(write_config: WriteConfig, quiz_raw: dict[str, Any]) -> None:
    quiz_raw["recipes"]["intro"] = {
        "table": "items",
        "steps": [{"say": "Think for {think} seconds"}],
        "path": "audio/{lang}/intro.mp3",
    }
    assert "uses {think} but for_each_variant is not 'think'" in problems_for(
        write_config, quiz_raw
    )


def test_every_problem_is_reported_at_once(
    write_config: WriteConfig, quiz_raw: dict[str, Any]
) -> None:
    quiz_raw["recipes"]["question"]["table"] = "nope"
    quiz_raw["recipes"]["question"]["steps"].append({"sound": "buzzer"})
    problems = problems_for(write_config, quiz_raw)
    assert "no table 'nope'" in problems
    assert "no sound 'buzzer'" in problems


@pytest.mark.parametrize(
    "key", ["secret", "access_key_id", "SECRET_ACCESS_KEY", "token", "password"]
)
def test_storage_keys_are_refused(
    write_config: WriteConfig, quiz_raw: dict[str, Any], key: str
) -> None:
    quiz_raw["storage"][key] = "abc123"
    problems = problems_for(write_config, quiz_raw)
    assert "storage keys must never be in a config" in problems
    assert "SPEAKR2_S3_SECRET" in problems
    assert "abc123" not in problems


def test_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_config(tmp_path / "nope.yaml")


def test_bad_yaml(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("project: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(path)


def test_not_a_mapping(tmp_path: Path) -> None:
    path = tmp_path / "list.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML mapping"):
        load_config(path)


def test_unicode_config(write_config: WriteConfig, quiz_raw: dict[str, Any]) -> None:
    quiz_raw["source"]["tables"]["items"]["skip_when"] = {"Status": "बदलना है"}
    config = load_config(write_config(quiz_raw))
    assert config.source.tables["items"].skip_when == {"Status": "बदलना है"}


def test_cache_control(write_config: WriteConfig, quiz_raw: dict[str, Any]) -> None:
    config = load_config(write_config(quiz_raw))
    assert config.storage is not None
    assert config.storage.cache_control == "public, max-age=86400"
    quiz_raw["storage"]["cache_control"] = "public, max-age=3600"
    config = load_config(write_config(quiz_raw))
    assert config.storage is not None
    assert config.storage.cache_control == "public, max-age=3600"
    quiz_raw["storage"]["cache_control"] = "no-cache\nX-Other: 1"
    with pytest.raises(ConfigError, match=r"storage\.cache_control"):
        load_config(write_config(quiz_raw))
