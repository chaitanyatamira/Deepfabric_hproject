from app.config import load_env_file


def test_env_file(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# comment\nCT_A=1\nexport CT_B="two words"\nCT_C=keep\n\nnot a line\n', encoding="utf-8")
    monkeypatch.delenv("CT_A", raising=False)
    monkeypatch.delenv("CT_B", raising=False)
    monkeypatch.setenv("CT_C", "real")
    load_env_file(f)
    import os
    assert (os.environ["CT_A"], os.environ["CT_B"], os.environ["CT_C"]) == ("1", "two words", "real")
    for k in ("CT_A", "CT_B"):
        monkeypatch.delenv(k)
