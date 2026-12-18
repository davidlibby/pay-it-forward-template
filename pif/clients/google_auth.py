"""Google OAuth for Gmail. One-time `pif auth google` on your Mac; the refresh token then lives in .env
(and, for the scheduled run, in GitHub Actions secrets)."""

from __future__ import annotations

import os

from pif.config import ROOT, env

SCOPES = [
    "https://www.googleapis.com/auth/gmail.compose",   # create drafts (send is blocked in code)
    "https://www.googleapis.com/auth/gmail.readonly",  # read Sent and replies for the feedback loop
]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def credentials():
    from google.oauth2.credentials import Credentials
    return Credentials(
        token=None,
        refresh_token=env("GOOGLE_REFRESH_TOKEN"),
        client_id=env("GOOGLE_CLIENT_ID"),
        client_secret=env("GOOGLE_CLIENT_SECRET"),
        token_uri=TOKEN_URI,
        scopes=SCOPES,
    )


def run_flow() -> str:
    """Opens a browser for consent and stores the refresh token in .env. Returns the account email."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    config = {"installed": {
        "client_id": env("GOOGLE_CLIENT_ID"), "client_secret": env("GOOGLE_CLIENT_SECRET"),
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    }}
    flow = InstalledAppFlow.from_client_config(config, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent",
                                  authorization_prompt_message="Opening your browser to approve Gmail access...")
    if not creds.refresh_token:
        raise RuntimeError("Google did not return a refresh token. Remove the app's access in your Google "
                           "account settings and run `pif auth google` again.")
    _set_env("GOOGLE_REFRESH_TOKEN", creds.refresh_token)
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(
        userId="me").execute()["emailAddress"]


def _set_env(key: str, value: str) -> None:
    # Its own file, so editing .env in a text editor can never wipe the token.
    path = ROOT / ".env.google"
    lines = path.read_text().splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        if line.startswith(f"{key}="):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n")
    path.chmod(0o600)
    os.environ[key] = value
