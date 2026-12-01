"""Twitch user-token handling: authenticated requests, validation and refresh.

Twitch user access tokens expire after a few hours. This class refreshes them
with the refresh token when Twitch returns 401, or when the hourly validation
shows the token is invalid or about to expire. New tokens are written back to
the env file, because Twitch may issue a new refresh token on each refresh.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import requests
from dotenv import set_key

TOKEN_URL = "https://id.twitch.tv/oauth2/token"  # noqa: S105 (a URL, not a secret)
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"

# Refresh ahead of time when validation shows less than this many seconds left.
REFRESH_MARGIN_SECONDS = 15 * 60


class TwitchAuth:
    """Holds the current tokens and makes authenticated Helix requests.

    Args:
        client_id: Twitch app client ID.
        access_token: Current user access token (an "oauth:" prefix is removed).
        refresh_token: Refresh token from get_tokens.py. Without it, the bot
            cannot recover from an expired token.
        client_secret: Only needed for confidential Twitch apps.
        env_path: Env file to update with new tokens. None disables saving.
        http: Object with `request()` and `post()` like the `requests` module
            (replaceable in tests).
    """

    def __init__(
        self,
        client_id: str,
        access_token: str,
        refresh_token: str = "",
        client_secret: str = "",
        env_path: str | Path | None = None,
        http: Any = requests,
    ) -> None:
        self.client_id = client_id
        self.access_token = access_token.removeprefix("oauth:")
        self.refresh_token = refresh_token
        self.client_secret = client_secret
        self.env_path = Path(env_path) if env_path else None
        self._http = http
        self._lock = threading.Lock()

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Client-Id": self.client_id,
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    # ---------- requests ----------

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Send a Helix request; on 401, refresh the token once and retry."""
        token_used = self.access_token
        r = self._http.request(method, url, headers=self.headers, **kwargs)
        if r.status_code != 401:
            return r
        if self.refresh(stale_token=token_used):
            r = self._http.request(method, url, headers=self.headers, **kwargs)
        return r

    # ---------- validation & refresh ----------

    def validate(self) -> int | None:
        """Return seconds until the token expires, or None if Twitch rejects it."""
        r = self._http.request(
            "GET",
            VALIDATE_URL,
            headers={"Authorization": f"OAuth {self.access_token}"},
            timeout=15,
        )
        if r.status_code == 401:
            return None
        r.raise_for_status()
        return int(r.json().get("expires_in", 0))

    def ensure_fresh(self) -> bool:
        """Validate the token and refresh it if invalid or close to expiring.

        Returns:
            True if the token is usable afterwards.
        """
        expires_in = self.validate()
        # expires_in == 0 means a token that doesn't expire.
        if expires_in is None or 0 < expires_in < REFRESH_MARGIN_SECONDS:
            return self.refresh()
        return True

    def refresh(self, stale_token: str | None = None) -> bool:
        """Get a new access token with the refresh token.

        Args:
            stale_token: The token that just failed. If another thread already
                replaced it, no second refresh is made.

        Returns:
            True if a usable new token is in place.
        """
        with self._lock:
            if stale_token is not None and stale_token != self.access_token:
                return True  # someone else refreshed while we waited
            if not self.refresh_token:
                print(
                    "[auth] Twitch token expired and no TWITCH_REFRESH_TOKEN is set. "
                    "Run `python get_tokens.py` to get new tokens."
                )
                return False

            data = {
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
                "client_id": self.client_id,
            }
            if self.client_secret:
                data["client_secret"] = self.client_secret
            try:
                r = self._http.post(TOKEN_URL, data=data, timeout=15)
            except requests.RequestException as e:
                print(f"[auth] Token refresh failed (network): {e}")
                return False
            if r.status_code != 200:
                print(
                    f"[auth] Token refresh failed ({r.status_code}). "
                    "Run `python get_tokens.py` to get new tokens."
                )
                return False

            tokens = r.json()
            self.access_token = tokens["access_token"]
            self.refresh_token = tokens.get("refresh_token") or self.refresh_token
            self._save()
            print("[auth] Twitch token refreshed.")
            return True

    def _save(self) -> None:
        """Write the current tokens to the env file, keeping everything else."""
        if not self.env_path or not self.env_path.exists():
            return
        try:
            for key, value in (
                ("TWITCH_ACCESS_TOKEN", self.access_token),
                ("TWITCH_REFRESH_TOKEN", self.refresh_token),
            ):
                set_key(str(self.env_path), key, value, quote_mode="never")
        except OSError as e:
            print(f"[auth] Could not save new tokens to {self.env_path}: {e}")
