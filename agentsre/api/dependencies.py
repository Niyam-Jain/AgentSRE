"""
agentsre/api/dependencies.py

FastAPI dependency injection functions shared by main.py and routes.py.
Keeping these here avoids the circular import that would arise if routes.py
imported from main.py and main.py imported from routes.py.
"""

from functools import lru_cache

from agentsre.config import Settings


@lru_cache
def get_settings() -> Settings:
    """
    Return a cached Settings instance.

    lru_cache ensures Settings() is called once per process, not at import
    time, so missing env vars only fail when the first request arrives rather
    than crashing the import.
    """
    return Settings()
