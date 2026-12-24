import pytest

from bookgate import audit


@pytest.mark.parametrize("other,hits", [("无关", 1), ("目标目标", 3), ("目标", 2)])
def test_apply_only_unique_match(tmp_path, other, hits):
    out = tmp_path / "out_voice"
    out.mkdir()
    first, second = out / "a.md", out / "b.md"
    first.write_text("目标")
    second.write_text(other)
    result = audit.apply_fixes(tmp_path, [{"sid": "S01", "find": "目标", "replace": "修正"}])
    assert second.read_text() == other
    if hits == 1:
        assert first.read_text() == "修正"
        assert result == {"applied": 1, "rejected": []}
    else:
        assert first.read_text() == "目标"
        assert result["applied"] == 0
        assert result["rejected"][0]["hits"] == hits


def test_overlapping_hits_are_ambiguous(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("哈哈哈")
    result = audit.apply_fixes(tmp_path, [{"find": "哈哈", "replace": "笑"}], sub=".")
    assert result["rejected"][0]["hits"] == 2
    assert path.read_text() == "哈哈哈"
