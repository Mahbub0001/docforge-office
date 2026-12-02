import os

from docforge_entry import build_uvicorn_config, parse_args


def test_docforge_entry_config_defaults_and_desktop_runtime(monkeypatch):
    monkeypatch.delenv("DOCFORGE_RUNTIME", raising=False)
    args = parse_args(["--host", "127.0.0.1", "--port", "45123"])
    assert args.host == "127.0.0.1"
    assert args.port == 45123

    cfg = build_uvicorn_config(port=args.port, host=args.host)
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 45123
    assert os.environ.get("DOCFORGE_RUNTIME") == "desktop"
