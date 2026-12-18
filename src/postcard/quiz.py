"""`postcard quiz`: turn a note (or a folder of notes) into a tap-to-reveal quiz, with the AI you choose.

Providers (set once with `postcard ai setup`, stored in `.postcard/config.toml` under [ai]; keys in Keychain):
  anthropic   Claude, through Anthropic's SDK. Key: Keychain, else ANTHROPIC_API_KEY or an `ant auth login` profile.
  openai      Anything that speaks the OpenAI chat API: OpenAI, Gemini, OpenRouter, Ollama (local, no key)…
              Key: Keychain, else OPENAI_API_KEY.

The quiz is a normal note next to the source (`<Note> — Quiz.md`, or `Quiz — <Folder>.md` inside a folder):
each question is a collapsed `> [!question]-` callout, so the answer stays hidden until you tap it, in Obsidian
and on the published page. Regenerating overwrites the quiz note, never your notes.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import lock as plock
from .config import Config, PostcardError
from .vault import split_frontmatter

KEYCHAIN = "postcard-ai-{provider}"
PROVIDERS = {
    "anthropic": {"label": "Claude (Anthropic)", "model": "claude-opus-5-5", "base_url": ""},
    "openai": {"label": "OpenAI-compatible (OpenAI, Gemini, OpenRouter, Ollama…)", "model": "",
               "base_url": "https://api.openai.com/v1"},
}
# Shortcuts for `postcard ai setup` → OpenAI-compatible endpoints.
OPENAI_COMPATIBLE = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}
MAX_CHARS = 600_000  # ~150k tokens of notes; beyond that, quiz a sub-folder instead
QUIZ_SUFFIX = " — Quiz"
QUIZ_PREFIX = "Quiz — "

SYSTEM = """You write study quizzes from a learner's own notes. The learner rereads their notes to build lasting memory, \
so the questions should make them retrieve and reason, not just recognise words.

- Mix question types: recall a fact or definition, explain why or how something works, compare two ideas, and apply \
an idea to a small new situation.
- Use only what the notes say. If the notes are thin on a topic, ask fewer questions about it rather than adding \
outside facts.
- Each answer is short (one to four sentences), correct according to the notes, and readable on a phone.
- Write in the same language as the notes. Plain text; inline `code` is fine; no headings or tables.
- Spread the questions across the whole material, roughly in the order it appears."""

SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"q": {"type": "string"}, "a": {"type": "string"}},
                "required": ["q", "a"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}


@dataclass
class AISettings:
    provider: str
    model: str
    base_url: str = ""

    @property
    def label(self) -> str:
        return f"{self.model} ({'Claude' if self.provider == 'anthropic' else self.base_url})"


def settings(cfg: Config) -> AISettings:
    ai = cfg.extra.get("ai", {})
    provider = ai.get("provider")
    if not provider:
        raise PostcardError("No AI connected yet. Run `postcard ai setup` once (it asks which AI and for its key).")
    if provider not in PROVIDERS:
        raise PostcardError(f'[ai] provider = "{provider}" isn\'t supported. Use "anthropic" or "openai".')
    model = ai.get("model") or PROVIDERS[provider]["model"]
    if not model:
        raise PostcardError("No model set in [ai] → postcard ai setup")
    return AISettings(provider, model, (ai.get("base_url") or PROVIDERS[provider]["base_url"]).rstrip("/"))


def api_key(provider: str) -> str | None:
    return plock.keychain_get(KEYCHAIN.format(provider=provider))


# --- source text -----------------------------------------------------------------------

def is_quiz(path: Path) -> bool:
    return path.stem.endswith(QUIZ_SUFFIX) or path.stem.startswith(QUIZ_PREFIX)


def gather(target: Path, vault: Path) -> tuple[str, str, Path]:
    """(title, notes text for the model, where the quiz note goes)."""
    if target.is_dir():
        notes = sorted(p for p in target.rglob("*.md") if not is_quiz(p) and not any(s.startswith(".") for s in p.parts))
        if not notes:
            raise PostcardError(f"No notes in {target.name}.")
        parts = [f"## {p.relative_to(target).with_suffix('')}\n\n{_body(p)}" for p in notes]
        title, out = target.name, target / f"{QUIZ_PREFIX}{target.name}.md"
    else:
        if is_quiz(target):
            raise PostcardError(f"{target.name} is already a quiz.")
        parts = [_body(target)]
        title, out = target.stem, target.with_name(f"{target.stem}{QUIZ_SUFFIX}.md")
    text = "\n\n---\n\n".join(parts).strip()
    if len(text) < 200:
        raise PostcardError(f"{title} is too short to make a quiz from.")
    if len(text) > MAX_CHARS:
        raise PostcardError(f"{title} is too long for one quiz ({len(text):,} characters). Quiz a sub-folder instead.")
    return title, text, out


def _body(note: Path) -> str:
    _, body = split_frontmatter(note.read_text(encoding="utf-8"))
    return re.sub(r"%%.*?%%", "", body, flags=re.S).strip()  # Obsidian comments are private


# --- generation ------------------------------------------------------------------------

def generate(ai: AISettings, title: str, text: str, count: int) -> list[dict]:
    prompt = (f"Write {count} quiz questions with answers from these notes titled \"{title}\".\n\n"
              f"<notes>\n{text}\n</notes>")
    raw = _claude(ai, prompt) if ai.provider == "anthropic" else _openai_compatible(ai, prompt)
    try:
        questions = json.loads(raw)["questions"]
        out = [{"q": str(x["q"]).strip(), "a": str(x["a"]).strip()} for x in questions if x.get("q") and x.get("a")]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise PostcardError("The AI's answer wasn't a quiz (unexpected format). Try again, or another model.") from None
    if not out:
        raise PostcardError("The AI returned no questions. Try again, or another model.")
    return out


def _claude(ai: AISettings, prompt: str) -> str:
    try:
        import anthropic
    except ModuleNotFoundError:
        raise PostcardError("Claude needs the `anthropic` package, which isn't installed → postcard update") from None
    key = api_key("anthropic")
    # No key in Keychain: the SDK finds ANTHROPIC_API_KEY or an `ant auth login` profile by itself.
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=ai.model,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            # If a safety check declines the request, Anthropic retries it on its recommended fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise PostcardError("Claude rejected the API key → postcard ai setup") from None
    except anthropic.PermissionDeniedError:
        raise PostcardError(f"This API key can't use {ai.model} → postcard ai setup (pick another model)") from None
    except anthropic.NotFoundError:
        raise PostcardError(f'Claude doesn\'t know the model "{ai.model}" → postcard ai setup') from None
    except anthropic.RateLimitError:
        raise PostcardError("Claude says: rate limited. Try again in a minute.") from None
    except anthropic.APIStatusError as e:
        raise PostcardError(f"Claude API error {e.status_code}: {e.message}") from None
    except anthropic.APIConnectionError:
        raise PostcardError("Couldn't reach Claude (network).") from None
    except TypeError as e:  # the SDK found no key, no ANTHROPIC_API_KEY and no `ant auth login` profile
        if "authentication" not in str(e):
            raise
        raise PostcardError("No Claude key found → postcard ai setup (or run `ant auth login`)") from None
    if response.stop_reason == "refusal":
        raise PostcardError("Claude declined to write a quiz from these notes.")
    if response.stop_reason == "max_tokens":
        raise PostcardError("The quiz got cut off. Ask for fewer questions (--count).")
    return next((b.text for b in response.content if b.type == "text"), "")


def _openai_compatible(ai: AISettings, prompt: str) -> str:
    """Raw HTTP to an OpenAI-style /chat/completions endpoint (OpenAI, Gemini, OpenRouter, Ollama, LM Studio…)."""
    import os
    key = api_key("openai") or os.environ.get("OPENAI_API_KEY")
    body = {
        "model": ai.model,
        "messages": [{"role": "system", "content": SYSTEM + '\n\nReply with JSON only: {"questions": [{"q": "...", "a": "..."}]}'},
                     {"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
    }
    headers = {"Content-Type": "application/json", "User-Agent": "postcard"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(f"{ai.base_url}/chat/completions", data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        hint = " → postcard ai setup" if e.code in (401, 403, 404) else ""
        raise PostcardError(f"{ai.base_url} answered {e.code}: {detail}{hint}") from None
    except OSError as e:
        raise PostcardError(f"Couldn't reach {ai.base_url}: {e}") from None
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise PostcardError("The quiz got cut off. Ask for fewer questions (--count).")
        return choice["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise PostcardError(f"Unexpected answer from {ai.base_url}.") from None


# --- the quiz note ---------------------------------------------------------------------

def _callout(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in text.splitlines())


def render(title: str, source_link: str, questions: list[dict], ai: AISettings) -> str:
    lines = [
        "---",
        f"postcard_quiz_of: {json.dumps(source_link)}",
        f"postcard_quiz_model: {json.dumps(ai.model)}",
        f"postcard_quiz_made: {datetime.now():%Y-%m-%d %H:%M}",
        "---",
        f"# Quiz: {title}",
        "",
        f"Tap a question to see the answer. Made from {source_link} by {ai.model}; "
        "it can be wrong, so check against your notes.",
        "",
    ]
    for i, item in enumerate(questions, 1):
        q = " ".join(item["q"].split())  # a callout title is one line
        lines += [f"> [!question]- {i}. {q}", _callout(item["a"]), ""]
    return "\n".join(lines)


def check_writable(out: Path) -> None:
    """Before spending anything on the AI: never overwrite a note that isn't a Postcard quiz."""
    if out.exists() and "postcard_quiz_of:" not in out.read_text(encoding="utf-8"):
        raise PostcardError(f"{out.name} exists and isn't a Postcard quiz; not overwriting it.")


def write(out: Path, text: str) -> None:
    check_writable(out)
    out.write_text(text, encoding="utf-8")
