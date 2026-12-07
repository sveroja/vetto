"""Einstiegspunkt: python run.py (Einstellungen in .env, siehe .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

# utf-8-sig: Windows-Editoren speichern teils mit BOM
load_dotenv(Path(__file__).resolve().parent / ".env", encoding="utf-8-sig")

from app import create_app  # noqa: E402

app = create_app(
    BACKUP_DIR=os.environ.get("BACKUP_DIR", "").strip(),
    BACKUP_ANZAHL=int(os.environ.get("BACKUP_ANZAHL") or 30),
)
app.extensions["sicherung"].starten()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT") or 5050))
    # Nach Strg + C noch die letzten Änderungen sichern
    app.extensions["sicherung"].sichern()
