import pytest

from codemap.config import ConfigError, find_root, load, matches


def write(tmp_path, text):
    (tmp_path / ".codemap.toml").write_text(text)
    return tmp_path


def test_load_defaults(tmp_path):
    cfg = load(write(tmp_path, '[[source]]\npath = "src/"\nlanguage = "java"\n'))
    assert cfg.name == tmp_path.name
    assert cfg.sources[0].path == "src"
    assert cfg.output_dir == ".codemap"
    assert cfg.max_index_lines == 300
    assert cfg.include_private is False


def test_typescript_gets_default_excludes(tmp_path):
    cfg = load(write(tmp_path, '[[source]]\npath = "web"\nlanguage = "typescript"\nexclude = ["x/**"]\n'))
    assert "**/*.test.ts" in cfg.sources[0].exclude
    assert "x/**" in cfg.sources[0].exclude


@pytest.mark.parametrize(
    "text, message",
    [
        ("[project]\nname='x'\n", "at least one"),
        ('[[source]]\nlanguage = "java"\n', "missing 'path'"),
        ('[[source]]\npath = "a"\nlanguage = "cobol"\n', "language must be"),
        ("not toml [", ".codemap.toml"),
    ],
)
def test_bad_config(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        load(write(tmp_path, text))


def test_missing_config(tmp_path):
    with pytest.raises(ConfigError, match="no .codemap.toml"):
        load(tmp_path)


def test_find_root_walks_up(tmp_path):
    write(tmp_path, "")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert find_root(deep) == tmp_path.resolve()


@pytest.mark.parametrize(
    "path, patterns, expected",
    [
        ("web/src/a.test.ts", ["**/*.test.ts"], True),
        ("a.test.ts", ["**/*.test.ts"], True),
        ("web/node_modules/x/y.ts", ["**/node_modules/**"], True),
        ("web/src/a.ts", ["**/*.test.ts"], False),
        ("src/gen/x.ts", ["src/gen/*"], True),
        ("src/gen/deep/x.ts", ["src/gen/*"], False),
    ],
)
def test_matches(path, patterns, expected):
    assert matches(path, patterns) is expected
