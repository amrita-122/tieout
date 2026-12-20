"""MCP API keys (ADR 0056): a raw key is hashed and looked up in MCP_API_KEYS, which maps
SHA-256 hashes to roles: "<hash>:analyst,<hash>:public". Only hashes are stored.

    uv run python -m tieout.mcp.keys new --role public
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import re
import secrets

from tieout.api.session import ROLE_SCOPES

PREFIX = "tieout_"


class McpKeyError(RuntimeError):
    """The key is missing, unknown, or MCP_API_KEYS is malformed. Never holds key material."""


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def parse_keys(setting: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for i, item in enumerate(x.strip() for x in (setting or "").split(",") if x.strip()):
        h, _, role = item.partition(":")
        if not re.fullmatch(r"[0-9a-f]{64}", h) or role not in ROLE_SCOPES:
            raise McpKeyError(f"MCP_API_KEYS entry {i + 1} is not <sha256>:<role>")
        out[h] = role
    return out


def role_for(raw: str | None, setting: str | None) -> str:
    """The key's role. No key or an unknown key is an error, never the public role."""
    if not raw:
        raise McpKeyError("no API key: set TIEOUT_MCP_KEY")
    h, found = hash_key(raw), None
    for known, role in parse_keys(setting).items():
        if hmac.compare_digest(h, known):
            found = role
    if found is None:
        raise McpKeyError("unknown API key")
    return found


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["new"])
    p.add_argument("--role", choices=list(ROLE_SCOPES), default="public")
    a = p.parse_args()
    raw = PREFIX + secrets.token_urlsafe(32)
    print("Client key (shown once; goes in the client's TIEOUT_MCP_KEY):")
    print(f"  {raw}")
    print("Add to MCP_API_KEYS in .env (comma-separated):")
    print(f"  {hash_key(raw)}:{a.role}")


if __name__ == "__main__":
    main()
