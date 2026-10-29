"""Augmente le délai Gemini de 2 à 5 minutes, sans remplacer le reste du fichier."""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
TARGET = PROJECT_ROOT / "src" / "daily_briefing" / "professional_newsletter.py"
BEFORE = b"timeout=120000, retry_options=types.HttpRetryOptions(attempts=1)"
AFTER = b"timeout=300000, retry_options=types.HttpRetryOptions(attempts=1)"


def main() -> int:
    if not TARGET.is_file():
        print("Fichier introuvable. Copie ce script à la racine du projet, à côté de lancer_dashboard.bat.")
        return 1
    original = TARGET.read_bytes()
    if original.count(AFTER) == 1 and BEFORE not in original:
        print("Correctif déjà appliqué : le délai est de 5 minutes par requête.")
        return 0
    if original.count(BEFORE) != 1:
        print("Le réglage attendu est absent ou ambigu. Aucune modification n'a été faite.")
        print("Vérifie que tu utilises la version réorganisée transmise précédemment.")
        return 1

    backup_dir = PROJECT_ROOT / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup = backup_dir / f"professional_newsletter_avant_gemini_504_{stamp}.py"
    shutil.copy2(TARGET, backup)
    mode = stat.S_IMODE(TARGET.stat().st_mode)
    fd, temp_name = tempfile.mkstemp(prefix=".gemini-fix-", suffix=".tmp", dir=TARGET.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(original.replace(BEFORE, AFTER, 1))
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, TARGET)
    finally:
        temporary.unlink(missing_ok=True)

    print("Correctif appliqué : délai Gemini de 5 minutes par requête.")
    print(f"Sauvegarde du fichier précédent : {backup}")
    print("Redémarre le serveur, puis relance ta campagne.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        print(f"Impossible d'appliquer le correctif : {error}", file=sys.stderr)
        sys.exit(1)
