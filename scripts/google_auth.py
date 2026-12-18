"""One-time Google sign-in for the tracker. Stores the result straight into the GOOGLE_OAUTH_JSON repo secret.

    uv run python scripts/google_auth.py path/to/client_secret.json [--repo Ayush-Kmr/ai-job-application-agent]

The client JSON is a "Desktop app" OAuth client from Google Cloud Console (see README). A browser opens; sign in
with the Google account that should own the tracker sheet. Only the drive.file scope is requested: the agent can
touch only the files it creates. The token is piped to `gh secret set` and never printed.
"""
import argparse
import json
import subprocess
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("client_secret")
    ap.add_argument("--repo", default="Ayush-Kmr/ai-job-application-agent")
    args = ap.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secret, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    if not creds.refresh_token:
        print("Google returned no refresh token; remove the app's access at myaccount.google.com/permissions and retry.")
        return 1
    payload = json.dumps({"client_id": creds.client_id, "client_secret": creds.client_secret,
                          "refresh_token": creds.refresh_token})
    subprocess.run(["gh", "secret", "set", "GOOGLE_OAUTH_JSON", "--repo", args.repo], input=payload, text=True, check=True)
    print("Saved GOOGLE_OAUTH_JSON to the repo secrets (value not shown).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
