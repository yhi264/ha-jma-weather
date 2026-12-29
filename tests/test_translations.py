"""翻訳ファイルの試験: 実行時に読まれるのは translations/<言語>.json だけ（strings.json は読まれない）。"""
import json
import pathlib
import re

import pytest
from homeassistant.helpers.translation import async_get_translations

from custom_components.jma_weather import const
from custom_components.jma_weather.const import DOMAIN, FEATURES

ROOT = pathlib.Path(__file__).parent.parent / "custom_components" / DOMAIN


def _load(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            out.update(_flat(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def test_en_is_strings_json():
    assert _load("translations/en.json") == _load("strings.json")


def test_every_language_has_the_same_keys_and_placeholders():
    en = _flat(_load("translations/en.json"))
    for path in sorted((ROOT / "translations").glob("*.json")):
        other = _flat(_load(f"translations/{path.name}"))
        assert other.keys() == en.keys(), path.name
        for key, text in en.items():
            assert other[key].strip(), (path.name, key)
            # Core-only references are not resolved for custom integrations
            assert "[%key:" not in other[key], (path.name, key)
            assert set(re.findall(r"{(\w+)}", other[key])) == set(re.findall(r"{(\w+)}", text)), (path.name, key)


def test_keys_match_the_code():
    en = _load("translations/en.json")
    conf_keys = {v for k, v in vars(const).items() if k.startswith("CONF_")} | {"latitude", "longitude"}
    source = (ROOT / "config_flow.py").read_text(encoding="utf-8")
    steps = {**en["config"]["step"], **en["options"]["step"]}
    assert set(steps) == set(re.findall(r'step_id="(\w+)"', source))
    for step, body in steps.items():
        assert set(body["data"]) <= conf_keys, step
        assert set(body.get("data_description", {})) <= set(body["data"]), step
    assert set(re.findall(r'reason="(\w+)"', source)) <= set(en["config"]["abort"])
    assert set(re.findall(r'translation_key="(\w+)"', source)) == set(en["selector"])
    assert set(en["selector"]["features"]["options"]) == set(FEATURES)


@pytest.mark.parametrize("language", ["en", "de"])
async def test_config_flow_text_falls_back_to_english(hass, language):
    """訳の無い言語でも、設定画面の題・項目名・中止の理由が英語で出る。"""
    config = await async_get_translations(hass, language, "config", {DOMAIN})
    base = f"component.{DOMAIN}.config"
    assert config[f"{base}.step.office.title"] == "Select forecast region"
    assert config[f"{base}.step.office.data.office_code"] == "Prefecture / region"
    assert config[f"{base}.abort.cannot_connect"] == "Could not connect to JMA data"
    options = await async_get_translations(hass, language, "options", {DOMAIN})
    assert options[f"component.{DOMAIN}.options.step.init.data.scan_interval"] == "Update interval (seconds)"
