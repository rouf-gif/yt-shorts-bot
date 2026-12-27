import argparse
import base64
import subprocess
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", required=True, help="Channel key from main.py, e.g. doomsday")
    parser.add_argument("--secrets", default="client_secrets.json", help="OAuth client JSON file for this Google Cloud project")
    args = parser.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(args.secrets, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")

    out_file = Path(f"token_{args.channel}.json")
    out_file.write_text(creds.to_json(), encoding="utf-8")

    b64 = base64.b64encode(out_file.read_bytes()).decode("ascii")
    secret_name = f"YT_TOKEN_{args.channel.upper()}_B64"

    try:
        subprocess.run("clip", input=b64, text=True, check=True)
        print(f"\nSaved {out_file} and copied Base64 to clipboard.")
    except Exception:
        print(f"\nSaved {out_file}. Base64 value:\n{b64}")

    print(f"GitHub Secret name: {secret_name}\n")


if __name__ == "__main__":
    main()