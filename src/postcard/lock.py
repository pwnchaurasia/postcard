"""Locked pages: the page is encrypted on the Mac and decrypted in the reader's browser (WebCrypto, AES-GCM).

Two kinds:
    key       a random 256-bit key travels in the link's #fragment (`…/id/slug#k=…`). Browsers never send the
              fragment to the server, so the server (and its logs) only ever see scrambled bytes.
    password  the key is derived from a password (PBKDF2-SHA256). The password is kept in the macOS Keychain so
              Airmail can republish without asking.

Images of a locked page are encrypted too (`<hash>.enc`) and decrypted into blob: URLs by the page script.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import subprocess
from dataclasses import dataclass


from .config import PostcardError

PBKDF2_ITERATIONS = 600_000
KEYCHAIN_SERVICE = "postcard"
FRAGMENT_RE = re.compile(r"#k=([A-Za-z0-9_-]{43})$")
# A key fragment must never end up inside another published page's HTML.
ANY_FRAGMENT_RE = re.compile(r"#k=[A-Za-z0-9_-]{20,}")


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@dataclass
class Lock:
    mode: str  # "key" | "password"
    key: bytes
    salt: bytes | None = None

    @property
    def fragment(self) -> str:
        return f"#k={b64u(self.key)}" if self.mode == "key" else ""

    def encrypt(self, data: bytes) -> bytes:
        iv = os.urandom(12)
        return iv + _aesgcm(self.key).encrypt(iv, data, None)

    def decrypt(self, blob: bytes) -> bytes:  # for tests and sanity checks
        return _aesgcm(self.key).decrypt(blob[:12], blob[12:], None)


    def envelope(self, html: str, mimes: dict[str, str]) -> str:
        """JSON the page script decrypts. `mimes`: encrypted asset path -> MIME type."""
        blob = self.encrypt(html.encode("utf-8"))
        env = {"v": 1, "mode": self.mode, "data": b64u(blob), "mimes": mimes}
        if self.mode == "password":
            env |= {"salt": b64u(self.salt or b""), "iter": PBKDF2_ITERATIONS}
        # Safe inside <script type="application/json">: no "<" can appear.
        return json.dumps(env).replace("<", "\\u003c")


def _aesgcm(key: bytes):
    # Imported here, not at the top: only sealed pages need it, so every other command keeps working even if
    # an update's new dependency isn't installed yet.
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ModuleNotFoundError:
        raise PostcardError("Sealed pages need the `cryptography` package, which isn't installed.\n"
                            "  → run `postcard update` (it reinstalls Postcard with everything it needs).") from None
    return AESGCM(key)


def new_key_lock() -> Lock:
    return Lock("key", os.urandom(32))


def key_lock_from_url(url: str | None) -> Lock | None:
    m = FRAGMENT_RE.search(str(url or ""))
    return Lock("key", unb64u(m.group(1))) if m else None


def password_lock(password: str, salt: bytes | None = None) -> Lock:
    if len(password) < 6:
        raise PostcardError("Use a password of at least 6 characters.")
    salt = salt or os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS, dklen=32)
    return Lock("password", key, salt)


def strip_fragment(url: str) -> str:
    return ANY_FRAGMENT_RE.sub("", url)


# --- Keychain (macOS) ---------------------------------------------------------------

def keychain_get(page_id: str) -> str | None:
    p = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", page_id, "-w"],
                       capture_output=True, text=True)
    return p.stdout.rstrip("\n") if p.returncode == 0 else None


def keychain_set(page_id: str, password: str) -> None:
    p = subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", page_id,
                        "-l", f"Postcard page {page_id}", "-w", password], capture_output=True, text=True)
    if p.returncode != 0:
        raise PostcardError(f"Couldn't save the password in Keychain: {p.stderr.strip()}")


LOCK_JS = r"""
(function () {
  var sealed = document.getElementById("postcard-sealed");
  if (!sealed) return;
  var env = JSON.parse(sealed.textContent), id = location.pathname.split("/")[1];
  var box = document.getElementById("postcard-lock"), msg = document.getElementById("postcard-lock-msg");
  var form = document.getElementById("postcard-lock-form"), pw = document.getElementById("postcard-pw");
  function b64(s) { s = s.replace(/-/g, "+").replace(/_/g, "/"); while (s.length % 4) s += "=";
    var bin = atob(s), out = new Uint8Array(bin.length); for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }
  function dec(key, bytes) { return crypto.subtle.decrypt({ name: "AES-GCM", iv: bytes.slice(0, 12) }, key, bytes.slice(12)); }
  function open(key) {
    return dec(key, b64(env.data)).then(function (plain) {
      var tpl = document.createElement("template");
      tpl.innerHTML = new TextDecoder().decode(plain);  // a <template> doesn't load images yet
      var jobs = Array.prototype.map.call(tpl.content.querySelectorAll("[src$='.enc']"), function (el) {
        var src = el.getAttribute("src"); el.removeAttribute("src");
        return fetch(src).then(function (r) { return r.arrayBuffer(); }).then(function (buf) { return dec(key, new Uint8Array(buf)); })
          .then(function (img) { el.setAttribute("src", URL.createObjectURL(new Blob([img], { type: env.mimes[src] || "" }))); })
          .catch(function () {});
      });
      box.replaceWith(tpl.content);
      window.postcardKey = key;  // the folder search file is sealed with the same key
      document.dispatchEvent(new Event("postcard:unlocked"));  // scripts outside the seal (e.g. the index) start now
      document.title = (document.querySelector(".inline-title, h1") || {}).textContent || document.title;
      try { crypto.subtle.exportKey("raw", key).then(function (raw) {
        sessionStorage.setItem("postcard-key-" + id, btoa(String.fromCharCode.apply(null, new Uint8Array(raw)))); }); } catch (e) {}
      return Promise.all(jobs);
    });
  }
  function importRaw(raw) { return crypto.subtle.importKey("raw", raw, "AES-GCM", true, ["decrypt"]); }
  function fail(text) { msg.textContent = text; }
  if (!window.crypto || !crypto.subtle) return fail("This browser can't open sealed postcards (needs HTTPS and a modern browser).");
  var saved = null; try { saved = sessionStorage.getItem("postcard-key-" + id); } catch (e) {}
  var first = saved ? importRaw(Uint8Array.from(atob(saved), function (c) { return c.charCodeAt(0); })).then(open) : Promise.reject();
  first.catch(function () {
    if (env.mode === "key") {
      var m = location.hash.match(/k=([A-Za-z0-9_-]+)/);
      if (!m) return fail("This postcard is sealed. The link you were given should end with #k=…");
      return importRaw(b64(m[1])).then(open).catch(function () { fail("This link's key doesn't open this postcard."); });
    }
    form.hidden = false; pw.focus();
    form.addEventListener("submit", function (e) {
      e.preventDefault(); fail("Opening…"); msg.className = "";
      crypto.subtle.importKey("raw", new TextEncoder().encode(pw.value), "PBKDF2", false, ["deriveKey"])
        .then(function (base) { return crypto.subtle.deriveKey({ name: "PBKDF2", salt: b64(env.salt), iterations: env.iter, hash: "SHA-256" },
          base, { name: "AES-GCM", length: 256 }, true, ["decrypt"]); })
        .then(open).catch(function () { fail("Wrong password. Try again."); msg.className = "err"; pw.select(); });
    });
  });
})();
"""


def sealed_html(lock: Lock, inner_html: str, mimes: dict[str, str], title: str = "Sealed postcard") -> str:
    prompt = "Enter the password to open it." if lock.mode == "password" else "Opening…"
    return (
        '<div class="postcard-lock" id="postcard-lock"><div class="postcard-lock-card">'
        f'<div class="postcard-lock-icon">🔒</div><div class="postcard-lock-title">{html.escape(title)}</div>'
        f'<p id="postcard-lock-msg">{prompt}</p>'
        '<form id="postcard-lock-form" hidden><input type="password" id="postcard-pw" placeholder="Password" '
        'autocomplete="current-password" required><button type="submit">Open</button></form></div></div>'
        f'<script id="postcard-sealed" type="application/json">{lock.envelope(inner_html, mimes)}</script>'
        f"<script>{LOCK_JS}</script>"
    )
