"""Point d’entrée historique Streamlit."""
from runpy import run_module

run_module("src.daily_briefing.legacy_streamlit", run_name="__main__")
