from pathlib import Path

import pytest

from codemap.config import ConfigError, find_config, load_config

VALID = """
[project]
name = "toodoo"

[[source]]
path = "backend/src/main/java"
language = "java"

[[source]]
path = "web/src"
language = "typescript"
exclude = ["**/*.test.ts"]

[output]
max_index_lines = 200
"""


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / ".codemap.toml"
    p.write_text(text)
    return p


def test_load_valid_config(tmp_path):
    cfg = load_config(write(tmp_path, VALID))
    assert cfg.project_name == "toodoo"
    assert [s.language for s in cfg.sources] == ["java", "typescript"]
    assert cfg.sources[1].exclude == ("**/*.test.ts",)
    assert cfg.max_index_lines == 200
    assert cfg.min_type_coverage == 0.90  # default
    assert cfg.output_path == tmp_path.resolve() / ".codemap"
    assert cfg.languages == {"java", "typescript"}


def test_find_config_walks_up(tmp_path):
    write(tmp_path, VALID)
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert find_config(nested) == (tmp_path / ".codemap.toml").resolve()


def test_find_config_none(tmp_path):
    assert find_config(tmp_path) is None


@pytest.mark.parametrize(
    "text, message",
    [
        ('[[source]]\npath="x"\nlanguage="java"', "name is required"),
        ('[project]\nname="x"', "at least one [[source]]"),
        ('[project]\nname="x"\n[[source]]\npath="x"\nlanguage="cobol"', "not supported"),
        ('[project]\nname="x"\n[[source]]\nlanguage="java"', "needs a path"),
        ("[project\n", "invalid TOML"),
        ('[project]\nname="x"\n[[source]]\npath="/etc"\nlanguage="java"', "relative path inside the repo"),
        ('[project]\nname="x"\n[[source]]\npath="../other"\nlanguage="java"', "relative path inside the repo"),
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir="/tmp/x"', "inside the repo"),
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir="a/../../x"', "inside the repo"),
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir="."', "must name a subdirectory"),
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir="\\\\."', "inside the repo"),  # normalizes to "/." (absolute)
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir="./."', "must name a subdirectory"),
        ('[project]\nname="x"\n[[source]]\npath="s"\nlanguage="java"\n[output]\ndir=""', "must name a subdirectory"),
    ],
)
def test_invalid_configs(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message.replace("[", r"\[")):
        load_config(write(tmp_path, text))
