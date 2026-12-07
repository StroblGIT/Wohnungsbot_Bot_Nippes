"""Quellen-Adapter. Jedes Modul registriert sich per @register("name")."""
from . import engelvoelkers, gag, ksk, manual, ohnemakler, sparkasse, vonpoll, zvg  # noqa: F401
from .base import REGISTRY, Http  # noqa: F401
