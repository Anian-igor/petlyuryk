import importlib

import pytest

MODULES = [
    "petlyuryk",
    "petlyuryk.__main__",
    "petlyuryk.config",
    "petlyuryk.logging",
    "petlyuryk.pipeline",
    "petlyuryk.bot",
    "petlyuryk.storage",
    "petlyuryk.http",
    "petlyuryk.resources",
    "petlyuryk.handlers.rules",
    "petlyuryk.handlers.russian",
    "petlyuryk.handlers.intents",
    "petlyuryk.handlers.dunno",
    "petlyuryk.features.market",
    "petlyuryk.features.alert",
    "petlyuryk.features.warship",
    "petlyuryk.features.age",
    "petlyuryk.features.stats",
    "petlyuryk.check_config",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name: str) -> None:
    importlib.import_module(name)
