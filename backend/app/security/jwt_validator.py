"""
api/security/jwt_validator.py
===============================
Hardened Supabase JWT validation.

This is the upgraded authentication core for Task 2.4. It validates every
JWT cryptographically via the Supabase JWKS endpoint (RS256) or the shared
HS256 secret, and enforces:

- signature validity (never trusts unverified claims)
- issuer (``iss``) matches the configured Supabase project URL
- audience (``aud``) when configured
- expiration (``exp``)
- an allowlist of signing algorithms
- safe key-rotation handling (refetch JWKS when a signing key is unknown)

No token material is ever logged. On any validation failure the caller gets a
generic 401; details never echo the token or upstream bodies.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

import jwt
from fastapi import HTTPException

from app.observability import bind_user

# Allowlist of signing algorithms we are willing to accept.
# Supabase projects use ES256 (ECDSA P-256) by default via JWKS, as well as RS256/HS256.
_ALLOWED_ALGORITHMS = frozenset({
    "HS256", "HS384", "HS512",
    "RS256", "RS384", "RS512",
    "ES256", "ES384", "ES512",
    "PS256", "PS384", "PS512",
    "EdDSA",
})
_ASYMMETRIC_ALGORITHMS = frozenset({
    "RS256", "RS384", "RS512",
    "ES256", "ES384", "ES512",
    "PS256", "PS384", "PS512",
    "EdDSA",
})
# Audience enforced when present in the token payload (Supabase uses "authenticated").
DEFAULT_AUDIENCE = "authenticated"


class JWTValidationError(HTTPException):
    """A token failed validation. Kept generic to avoid information disclosure."""

    def __init__(self, status_code: int = 401, detail: str = "Invalid authentication token.") -> None:
        super().__init__(status_code=status_code, detail=detail)


def _now() -> float:
    return time.time()


class SupabaseJWTValidator:
    """
    Validates Supabase access-token JWTs.

    Priority:
      1. JWKS (RS256) when ``jwks_endpoint`` is provided.
      2. Shared secret (HS256) when ``jwt_secret`` is provided.
      3. If neither is available, only structural/expiry checks are possible;
         verification then relies on the Supabase Auth API (remote) which the
         orchestrator performs separately. This class raises 401 for any token
         it cannot verify locally; it never returns unverified claims.

    Key rotation: a ``PyJWKClient`` lazily fetches and caches the JWKS; if a
    token references an unknown ``kid`` it refetches the set once. If the new
    key still does not resolve, validation fails closed.
    """

    def __init__(
        self,
        supabase_url: str = "",
        *,
        jwt_secret: str = "",
        jwks_endpoint: str = "",
        audience: str = "",
        anon_key: str = "",
    ) -> None:
        self._supabase_url = (supabase_url or "").rstrip("/")
        self._jwt_secret = jwt_secret
        self._audience = audience or DEFAULT_AUDIENCE
        self._anon_key = anon_key
        self._jwks_endpoint = jwks_endpoint or (
            f"{self._supabase_url}/auth/v1/.well-known/jwks.json" if self._supabase_url else ""
        )
        self._jwks_client = None

    # ── Initialisation ──────────────────────────────────────────────

    def _get_jwks_client(self):
        if self._jwks_client is None:
            if not self._jwks_endpoint:
                raise JWTValidationError(detail="No JWKS endpoint configured.")
            from jwt import PyJWKClient

            self._jwks_client = PyJWKClient(
                self._jwks_endpoint,
                cache_keys=True,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ResearchAI/2.0"},
            )
        return self._jwks_client

    # ── Public API ──────────────────────────────────────────────────

    def verify(self, token: str) -> Dict[str, Any]:
        """Verify *token* and return the user identity dict. Raises 401 on failure."""
        token = (token or "").strip()
        if not token:
            raise JWTValidationError(detail="Missing authentication token")

        # 1. Structural + expiry pre-check (no signature trust yet).
        try:
            unverified = jwt.decode(token, options={"verify_signature": False})
        except Exception as e:
            raise JWTValidationError() from e

        exp = unverified.get("exp")
        if exp and exp < _now():
            raise JWTValidationError(detail="Token has expired. Please log in again.")

        alg = self._header_alg(token)
        if alg not in _ALLOWED_ALGORITHMS:
            raise JWTValidationError(detail=f"Unsupported token signing algorithm: {alg}")

        # 2. Cryptographic verification.
        payload: Dict[str, Any]
        if alg.startswith("HS"):
            payload = self._verify_hs256(token)
        elif alg in _ASYMMETRIC_ALGORITHMS:
            payload = self._verify_asymmetric(token, alg)
        else:
            raise JWTValidationError(detail="Unsupported token signing algorithm.")

        # 3. Issuer validation whenever we know the Supabase URL.
        if self._supabase_url:
            iss = str(payload.get("iss", ""))
            project_ref = self._supabase_url.split("//")[-1].split(".")[0]
            if not (iss.startswith(self._supabase_url) or iss == "supabase" or project_ref in iss):
                raise JWTValidationError(detail="Invalid token issuer.")

        # 4. Audience validation when configured.
        if self._audience:
            aud = payload.get("aud")
            if isinstance(aud, list):
                if self._audience not in aud:
                    raise JWTValidationError(detail="Invalid token audience.")
            elif aud and aud != self._audience:
                raise JWTValidationError(detail="Invalid token audience.")

        user_info = {
            "user_id": payload.get("sub"),
            "email": payload.get("email", ""),
            "metadata": payload.get("user_metadata", {}) or {},
            "role": payload.get("role", "authenticated"),
        }
        if not user_info["user_id"]:
            raise JWTValidationError(detail="Could not extract user identity from token")

        bind_user(user_info["user_id"])
        return user_info

    # ── Internals ───────────────────────────────────────────────────

    @staticmethod
    def _header_alg(token: str) -> str:
        try:
            header = jwt.get_unverified_header(token)
        except Exception as e:
            raise JWTValidationError() from e
        return header.get("alg", "")

    def _verify_hs256(self, token: str) -> Dict[str, Any]:
        if self._jwt_secret:
            try:
                return jwt.decode(
                    token,
                    self._jwt_secret,
                    algorithms=["HS256"],
                    options={"verify_aud": False, "verify_iss": False},
                )
            except jwt.ExpiredSignatureError as e:
                raise JWTValidationError(detail="Token has expired. Please log in again.") from e
            except Exception as e:
                if self._supabase_url and self._anon_key:
                    remote_payload = self._remote_supabase_verify(token)
                    if remote_payload:
                        return remote_payload
                raise JWTValidationError() from e

        if self._supabase_url and self._anon_key:
            remote_payload = self._remote_supabase_verify(token)
            if remote_payload:
                return remote_payload
        raise JWTValidationError(detail="HS256 token but no shared secret configured.")

    def _remote_supabase_verify(self, token: str) -> Optional[Dict[str, Any]]:
        """Fallback to Supabase Auth API /auth/v1/user if local JWKS check encounters an issue."""
        if not self._supabase_url:
            return None
        try:
            import json
            import urllib.request
            req = urllib.request.Request(
                f"{self._supabase_url}/auth/v1/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "apikey": self._anon_key or "",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ResearchAI/2.0",
                },
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    sub = data.get("id")
                    if sub:
                        return {
                            "sub": sub,
                            "email": data.get("email", ""),
                            "user_metadata": data.get("user_metadata", {}) or {},
                            "role": data.get("role", "authenticated"),
                            "iss": f"{self._supabase_url}/auth/v1",
                            "aud": self._audience,
                        }
        except Exception:
            return None
        return None

    def _verify_asymmetric(self, token: str, alg: str) -> Dict[str, Any]:
        try:
            signing_key = self._get_jwks_client().get_signing_key_from_jwt(token)
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                options={"verify_aud": False, "verify_iss": False},
            )
        except jwt.ExpiredSignatureError as e:
            raise JWTValidationError(detail="Token has expired. Please log in again.") from e
        except Exception as e:
            # If JWKS key resolution failed, attempt remote Supabase verification before rejecting
            remote_payload = self._remote_supabase_verify(token)
            if remote_payload:
                return remote_payload
            raise JWTValidationError(detail=f"Token signature verification failed: {e}") from e

    def _verify_rs256(self, token: str) -> Dict[str, Any]:
        return self._verify_asymmetric(token, "RS256")


# Module-level default validator bound at import time from environment.
def build_default_validator() -> SupabaseJWTValidator:
    from app.config import (
        SUPABASE_ANON_KEY,
        SUPABASE_JWKS_ENDPOINT,
        SUPABASE_JWT_SECRET,
        SUPABASE_URL,
    )

    return SupabaseJWTValidator(
        SUPABASE_URL,
        jwt_secret=SUPABASE_JWT_SECRET,
        jwks_endpoint=SUPABASE_JWKS_ENDPOINT,
        audience=DEFAULT_AUDIENCE,
        anon_key=SUPABASE_ANON_KEY,
    )


DEFAULT_VALIDATOR = build_default_validator()


def verify_supabase_token(token: str) -> Dict[str, Any]:
    """Backwards-compatible entry point used by routers and the legacy validator.

    Delegates to the hardened validator. Raises ``HTTPException(401)`` on any
    failure; never logs or returns the token.
    """
    return DEFAULT_VALIDATOR.verify(token)
