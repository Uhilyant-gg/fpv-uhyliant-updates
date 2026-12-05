"""Removes secrets from everything the test-day kit saves.

Three layers:
- every secret the kit itself used (a camera password) is replaced wherever it appears;
- ``key = value`` / ``key: value`` / ``"key": "value"`` where the key says password, secret, token, psk or
  auth loses its value;
- private key blocks and HTTP auth headers are cut out.

Public things stay (addresses, MACs, ZeroTier network ids, public keys): they are what the evidence is for.
"""

from __future__ import annotations

import re

MASK = "***"
SECRET_KEY = r"[\w.\-]*(?:pass(?:word|wd)?|pwd|secret|token|psk|passphrase|auth(?:token|key)?|api[_-]?key|private[_-]?key)[\w.\-]*"
_KEY_VALUE = re.compile(
    r"(?P<key>\"?" + SECRET_KEY + r"\"?)(?P<sep>\s*[:=]\s*)(?P<value>\"[^\"]*\"|'[^']*'|[^\s,;}]+)",
    re.IGNORECASE,
)
_PRIVATE_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)
_HEADER = re.compile(r"(?im)^(\s*(?:authorization|x-zt1-auth|cookie)\s*:\s*).+$")
_URL_LOGIN = re.compile(r"(?P<scheme>\b[a-z][a-z0-9+.\-]*://)(?P<user>[^:/@\s]+):(?P<pw>[^@/\s]+)@", re.IGNORECASE)


def _mask_value(match: re.Match) -> str:
    value = match.group("value")
    quote = value[0] if value[:1] in ("'", '"') else ""
    if value.lower() in ("true", "false", "null", "none", '""', "''"):
        return match.group(0)
    return f"{match.group('key')}{match.group('sep')}{quote}{MASK}{quote}"


def clean(text: str, secrets: tuple | list | set = ()) -> str:
    """The text without secrets. ``secrets``: exact values the kit used (passwords) — replaced everywhere."""
    if not text:
        return text or ""
    for secret in sorted({s for s in secrets if s and len(s) >= 4}, key=len, reverse=True):
        text = text.replace(secret, MASK)
    text = _PRIVATE_BLOCK.sub("-----PRIVATE KEY REMOVED-----", text)
    text = _HEADER.sub(lambda m: m.group(1) + MASK, text)
    text = _URL_LOGIN.sub(lambda m: f"{m.group('scheme')}{m.group('user')}:{MASK}@", text)
    return _KEY_VALUE.sub(_mask_value, text)


def clean_obj(value, secrets=()):
    """The same for JSON-like data: keys that name a secret lose their value, strings are cleaned."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if re.fullmatch(SECRET_KEY, str(key), re.IGNORECASE) and isinstance(item, (str, bytes)) and item:
                out[key] = MASK
            else:
                out[key] = clean_obj(item, secrets)
        return out
    if isinstance(value, (list, tuple)):
        return [clean_obj(item, secrets) for item in value]
    if isinstance(value, str):
        return clean(value, secrets)
    return value


def leaks(text: str, secrets) -> list:
    """Which of these secrets still appear in the text (the kit's last check before it finishes)."""
    return [s for s in secrets if s and len(s) >= 4 and s in (text or "")]
