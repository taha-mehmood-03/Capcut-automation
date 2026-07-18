import json
from pathlib import Path
import re

profiles = [
    "browser_profile",
    "browser_profile_2",
    "browser_profile_3",
    "browser_profile_4",
    "browser_profile_5",
    "browser_profile_6",
    "browser_profile_ai_studio"
]

root = Path("e:/Capcut Automation")

for p in profiles:
    pref_path = root / p / "Default" / "Preferences"
    if not pref_path.exists():
        # Maybe it's not "Default" but directly inside, or named differently?
        # Typically Chrome/Playwright stores it in Default/Preferences
        print(f"{p}: {pref_path} does not exist")
        continue
    
    try:
        content = pref_path.read_text(encoding="utf-8", errors="ignore")
        # Try to find anything looking like an email address or containing tahamehmood
        emails = re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", content)
        # Unique emails
        unique_emails = list(set(emails))
        
        # Let's search for specific keys in JSON
        pref_json = json.loads(content)
        google_services = pref_json.get("profile", {}).get("google_services_username", None)
        sync_username = pref_json.get("sync", {}).get("username", None)
        
        print(f"{p}:")
        print(f"  Google Services Username: {google_services}")
        print(f"  Sync Username: {sync_username}")
        print(f"  Found email patterns in file: {unique_emails}")
    except Exception as e:
        print(f"{p}: Failed to read/parse: {e}")
