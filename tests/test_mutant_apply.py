import json

import pytest

from evaltrust import mutant_apply as ma


def test_replace_and_not_applicable(tmp_path):
    (tmp_path / "app").mkdir()
    f = tmp_path / "app" / "page.tsx"
    f.write_text("const a = useChatRuntime({ adapters });\n")
    ma.apply_mutant({"edit": [{"op": "replace", "file": "app/page.tsx", "find": "{ adapters }", "with": "{}"}]}, tmp_path)
    assert "{}" in f.read_text()
    with pytest.raises(ma.NotApplicable):
        ma.apply_mutant({"edit": [{"op": "replace", "file": "app/page.tsx", "find": "nope"}]}, tmp_path)


def test_regex_write_delete_json(tmp_path):
    (tmp_path / "a.ts").write_text("x = 1\ny = 2\n")
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"ai": "1", "zod": "2"}}))
    spec = {
        "edit": [
            {"op": "regex", "file": "a.ts", "pattern": r"^y = \d+$", "with": "y = 0"},
            {"op": "write", "file": "new/b.ts", "text": "export {}\n"},
            {"op": "json_del", "file": "package.json", "path": ["dependencies", "zod"]},
            {"op": "delete", "file": "a.ts"},
        ],
        "reinstall": True,
    }
    (tmp_path / "node_modules").mkdir()
    done = ma.apply_mutant(spec, tmp_path)
    assert not (tmp_path / "a.ts").exists()
    assert (tmp_path / "new" / "b.ts").is_file()
    assert "zod" not in json.loads((tmp_path / "package.json").read_text())["dependencies"]
    assert not (tmp_path / "node_modules").exists()
    assert len(done) == 5


def test_path_escape_rejected(tmp_path):
    with pytest.raises(ma.NotApplicable):
        ma.apply_mutant({"edit": [{"op": "write", "file": "../evil", "text": ""}]}, tmp_path)


def test_bracketed_route_paths_are_literal(tmp_path):
    from evaltrust.mutant_apply import apply_mutant

    route = tmp_path / "app" / "api" / "[..._path]"
    route.mkdir(parents=True)
    (route / "route.test.ts").write_text("x")
    apply_mutant({"edit": [{"op": "delete", "file": "app/api/[..._path]/route.test.ts"}]}, tmp_path)
    assert not (route / "route.test.ts").exists()
