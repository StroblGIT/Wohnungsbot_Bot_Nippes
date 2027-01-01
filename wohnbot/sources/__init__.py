"""Quellen-Adapter. Jedes Modul registriert sich per @register("name")."""
from . import (  # noqa: F401
    apartmentsb2b, cakan, citak, cloudberry, engelvoelkers, gag, immobiliende, kampmeyer, ksk, manual, ohnemakler,
    onoffice, phoenix_neubau, sparkasse, vonovia, vonpoll, wvm, zeitwohnen, zvg,
)
from .base import REGISTRY, Http  # noqa: F401
