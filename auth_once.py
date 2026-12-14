import sys
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

channel = sys.argv[1].lower() if len(sys.argv) > 1 else "science"
out_file = f"token_{channel}.json"

flow = InstalledAppFlow.from_client_secrets_file("client_secrets.json", SCOPES)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

with open(out_file, "w", encoding="utf-8") as f:
    f.write(creds.to_json())

print(f"Saved {out_file} successfully!")