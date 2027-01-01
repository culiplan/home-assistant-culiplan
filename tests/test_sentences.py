"""The sentences we add must not get in the way of Home Assistant's own."""

from __future__ import annotations

from pathlib import Path
import re

from hassil.intents import Intents
from hassil.recognize import recognize_all
import pytest
import yaml

import custom_components.culiplan as culiplan

FILES = Path(culiplan.__file__).parent / "intents"
LANGUAGES = ("en", "nl", "de", "fr", "es")

TIMERS = {
    "en": ["set a timer for 5 minutes", "cancel the timer", "start the pizza timer"],
    "nl": ["zet een timer voor 5 minuten", "stop de timer", "annuleer de pizza timer"],
    "de": ["setze einen Timer für 5 Minuten", "stoppe den Pizza Timer"],
    "fr": ["mettre un minuteur pour 5 minutes", "annuler le minuteur pizza"],
    "es": ["poner un temporizador para 5 minutos", "cancelar el temporizador pizza"],
}


@pytest.mark.parametrize("lang", LANGUAGES)
def test_every_list_exists(lang: str) -> None:
    """One missing list stops the whole voice assistant on a sentence like it."""
    data = yaml.safe_load((FILES / f"{lang}.yaml").read_text())
    for name, intent in data["intents"].items():
        for block in intent["data"]:
            for sentence in block["sentences"]:
                used = {s.split(":")[0] for s in re.findall(r"\{([^}]+)\}", sentence)}
                assert used <= data["lists"].keys(), (name, sentence)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_timers_are_left_to_home_assistant(lang: str) -> None:
    intents = Intents.from_dict(yaml.safe_load((FILES / f"{lang}.yaml").read_text()))
    for sentence in TIMERS[lang]:
        assert list(recognize_all(sentence, intents)) == []


async def test_sentences_go_away_with_the_last_account(hass, tmp_path) -> None:
    from unittest.mock import patch

    with patch.object(hass.config, "config_dir", str(tmp_path)):
        await culiplan._async_sync_custom_sentences(hass)
        files = sorted((tmp_path / "custom_sentences").rglob("*.yaml"))
        assert len(files) == len(LANGUAGES)
        files[0].write_text("changed by somebody")
        await culiplan._async_remove_custom_sentences(hass)
        await culiplan._async_remove_custom_sentences(hass)  # nothing left to do
    assert [f.exists() for f in files] == [True, False, False, False, False]
