"""Kundenstamm (Kern): Parteien, Ansprechpartner, Adressen."""

from .api import router
from .models import Address, Contact, Party

__all__ = ["Address", "Contact", "Party", "router"]
