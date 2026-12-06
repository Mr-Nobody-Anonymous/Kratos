"""Service-principal tokens and explicit role checks. Not an SSO or physical safety system."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

READ_ONLY = {
    "operation_catalog",
    "identity",
    "metrics",
    "catalog",
    "doctor",
    "files",
    "source",
    "recipe",
    "inspect",
    "maps",
    "load_map",
    "export_map",
    "preview",
    "intent",
    "dossier",
    "missions",
    "mission",
    "events",
    "replay",
    "report",
    "benchmark",
    "fleet_demo",
    "fleet_plan",
    "fleet_validate",
    "fleet_runs",
    "fleet_run",
    "fleet_events",
    "integrations",
    "model_suggest",
    "backups",
}
ADMIN_ONLY = {"bridge_approve", "backup_create", "vendor_rounds"}


class AccessPolicy:
    def __init__(self, bootstrap_token: str, path: Path | None = None):
        self.bootstrap = hashlib.sha256(bootstrap_token.encode()).hexdigest()
        self.accounts = []
        if path:
            if path.is_symlink() or path.stat().st_size > 32768:
                raise ValueError("Unsafe token file")
            raw = json.loads(path.read_text())
            if not isinstance(raw, list) or len(raw) > 64:
                raise ValueError("Expected at most 64 service principals")
            subjects = set()
            for account in raw:
                if not isinstance(account, dict) or set(account) - {
                    "subject",
                    "role",
                    "token_sha256",
                    "expires_at",
                }:
                    raise ValueError("Invalid principal")
                if (
                    not isinstance(account.get("subject"), str)
                    or not re.fullmatch("[A-Za-z0-9_-]{1,64}", account["subject"])
                    or account["subject"] in subjects
                ):
                    raise ValueError("Invalid/duplicate principal name")
                subjects.add(account["subject"])
                if account.get("role") not in {
                    "viewer",
                    "operator",
                    "admin",
                } or not re.fullmatch(
                    "[a-f0-9]{64}", str(account.get("token_sha256", ""))
                ):
                    raise ValueError("Invalid role/token digest")
                expiry = account.get("expires_at", 0)
                if type(expiry) not in (float, int) or not 0 <= expiry < 1e12:
                    raise ValueError("Invalid expiration")
                self.accounts.append(account)

    def identify(self, token: str):
        digest = hashlib.sha256(token.encode()).hexdigest()
        if hmac.compare_digest(digest, self.bootstrap):
            return {"subject": "bootstrap-admin", "role": "admin"}
        for account in self.accounts:
            if hmac.compare_digest(digest, account["token_sha256"]) and (
                not account.get("expires_at") or account["expires_at"] > time.time()
            ):
                return {"subject": account["subject"], "role": account["role"]}
        return None

    @staticmethod
    def allowed(identity, operation):
        if identity["role"] == "admin":
            return True
        if operation in ADMIN_ONLY:
            return False
        return identity["role"] == "operator" or operation in READ_ONLY


def create_principal(path: Path, subject: str, role: str):
    if not re.fullmatch("[A-Za-z0-9_-]{1,64}", subject) or role not in {
        "viewer",
        "operator",
        "admin",
    }:
        raise ValueError("Invalid principal or role")
    if path.is_symlink():
        raise ValueError("Token file may not be a symlink")
    records = json.loads(path.read_text()) if path.exists() else []
    if (
        not isinstance(records, list)
        or len(records) >= 64
        or any(r["subject"] == subject for r in records)
    ):
        raise ValueError("Duplicate principal or file limit")
    token = secrets.token_urlsafe(32)
    records.append(
        {
            "subject": subject,
            "role": role,
            "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    import os

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(records, file, indent=2)
    os.chmod(path, 0o600)
    return {
        "subject": subject,
        "role": role,
        "token": token,
        "note": "Store securely; only the digest was saved. Restart the dashboard to reload principals.",
    }
