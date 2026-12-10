"""Point d'entree pour la mise en ligne publique : le serveur habituel, derriere un login.

Lancement : uvicorn src.daily_briefing.public_app:app --host 127.0.0.1 --port 8765
"""
from .server import app as _dashboard
from .auth import AuthMiddleware

app = AuthMiddleware(_dashboard)
