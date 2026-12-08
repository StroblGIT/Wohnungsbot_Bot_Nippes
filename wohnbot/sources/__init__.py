"""Quellen-Adapter. Jedes Modul registriert sich per @register("name")."""
from . import (  # noqa: F401
    apartmentsb2b, citak, engelvoelkers, gag, kampmeyer, ksk, manual, ohnemakler, onoffice, sparkasse,
    vonpoll, zeitwohnen, zvg,
)
from .base import REGISTRY, Http  # noqa: F401
