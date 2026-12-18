"""postcard quiz / ai setup, against local fake AI servers (no real API calls, no cost)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from postcard import cli, lock as plock, quiz as pquiz
from postcard.config import load_config, set_section

from .test_folders import FOLDER, deployment, run  # noqa: F401  (fixtures)

NOTE = "Travel/Vietnam Micro Blog.md"
QUESTIONS = {"questions": [{"q": "Where did the trip start?", "a": "Hanoi.\nThen south."},
                           {"q": "What is a  VPC?\nExplain.", "a": "A private network."}]}


@pytest.fixture
def fake_ai(monkeypatch):
    """One server answering both Anthropic's /v1/messages and OpenAI-style /v1/chat/completions."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            if self.path.endswith("/messages"):
                out = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                       "content": [{"type": "text", "text": json.dumps(QUESTIONS)}],
                       "stop_reason": "end_turn", "stop_sequence": None,
                       "usage": {"input_tokens": 10, "output_tokens": 10}}
            else:
                out = {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(QUESTIONS)}}]}
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    store = {}
    monkeypatch.setattr(plock, "keychain_get", lambda a: store.get(a))
    monkeypatch.setattr(plock, "keychain_set", lambda a, p: store.update({a: p}))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    yield url, seen, store
    srv.shutdown()


def long_note(cfg):
    p = cfg.vault / NOTE
    p.write_text(p.read_text() + "\n" + "Hanoi is the capital. " * 20 + "%%private thought%%\n")


def test_quiz_with_claude(cfg, run, fake_ai):
    url, seen, store = fake_ai
    long_note(cfg)
    store["postcard-ai-anthropic"] = "sk-test"
    set_section(load_config(cfg.vault), "ai", {"provider": "anthropic", "model": "claude-opus-5-5"})
    r = run("quiz", NOTE, "--count", "5")
    assert r.exit_code == 0, r.output

    path, headers, body = seen[-1]
    assert path == "/v1/messages" and "sk-test" in (headers.get("x-api-key", "") + headers.get("authorization", ""))
    assert "server-side-fallback-2026-07-01" in headers["anthropic-beta"] and body["fallbacks"] == "default"
    assert body["model"] == "claude-opus-5-5" and body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "medium"
    prompt = body["messages"][0]["content"]
    assert "Write 5 quiz questions" in prompt and "Hanoi is the capital" in prompt
    assert "private thought" not in prompt  # Obsidian %%comments%% never leave the Mac

    quiz = (cfg.vault / "Travel" / "Vietnam Micro Blog — Quiz.md").read_text()
    assert "> [!question]- 1. Where did the trip start?" in quiz
    assert "> Hanoi.\n> Then south." in quiz
    assert "> [!question]- 2. What is a VPC? Explain." in quiz  # one-line callout title
    assert 'postcard_quiz_of: "[[Travel/Vietnam Micro Blog|Vietnam Micro Blog]]"' in quiz


def test_quiz_with_openai_compatible_and_folder(cfg, deployment, run, fake_ai):
    url, seen, store = fake_ai
    for p in (cfg.vault / FOLDER).rglob("*.md"):
        p.write_text(p.read_text() + "\nSome study text about networks. " * 10)
    set_section(load_config(cfg.vault), "ai", {"provider": "openai", "model": "llama3.1", "base_url": url + "/v1"})
    r = run("quiz", FOLDER)
    assert r.exit_code == 0, r.output
    path, headers, body = seen[-1]
    assert path == "/v1/chat/completions" and "authorization" not in headers  # Ollama: no key
    assert body["model"] == "llama3.1" and body["response_format"] == {"type": "json_object"}
    assert "## 002-Network" in body["messages"][1]["content"]
    out = cfg.vault / FOLDER / "Quiz — Deployment.md"
    assert out.exists()
    # quizzing again overwrites the quiz, and never feeds the old quiz back in
    run("quiz", FOLDER)
    assert "Quiz — Deployment" not in seen[-1][2]["messages"][1]["content"]


def test_quiz_needs_setup_and_never_overwrites_your_notes(cfg, run, fake_ai):
    long_note(cfg)
    with pytest.raises(Exception, match="ai setup"):
        run("quiz", NOTE)
    set_section(load_config(cfg.vault), "ai", {"provider": "anthropic", "model": "claude-opus-5-5"})
    (cfg.vault / "Travel" / "Vietnam Micro Blog — Quiz.md").write_text("my own note, not a quiz")
    with pytest.raises(Exception, match="not overwriting"):
        run("quiz", NOTE)


def test_ai_setup_saves_config_and_keychain(cfg, run, fake_ai, monkeypatch):
    url, seen, store = fake_ai
    answers = iter(["claude-opus-5-5", "sk-secret"])
    monkeypatch.setattr(cli.IntPrompt, "ask", lambda *a, **k: 1)
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: next(answers))
    r = run("ai", "setup")
    assert r.exit_code == 0, r.output
    assert store == {"postcard-ai-anthropic": "sk-secret"}
    text = (cfg.vault / ".postcard" / "config.toml").read_text()
    assert '[ai]\nprovider = "anthropic"\nmodel = "claude-opus-5-5"\n' in text and "sk-secret" not in text
    assert load_config(cfg.vault).index_path is None or True  # rest of the config still parses
    # running it again replaces the section, doesn't duplicate it
    answers2 = iter(["llama3.1"])
    monkeypatch.setattr(cli.IntPrompt, "ask", lambda *a, **k: 5)
    monkeypatch.setattr(cli.Prompt, "ask", lambda *a, **k: next(answers2))
    run("ai", "setup")
    text = (cfg.vault / ".postcard" / "config.toml").read_text()
    assert text.count("[ai]") == 1 and 'base_url = "http://localhost:11434/v1"' in text


def test_missing_claude_key_is_explained(cfg, run, fake_ai):
    long_note(cfg)
    set_section(load_config(cfg.vault), "ai", {"provider": "anthropic", "model": "claude-opus-5-5"})
    with pytest.raises(Exception, match="No Claude key found"):
        run("quiz", NOTE)
