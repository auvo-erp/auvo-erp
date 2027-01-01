"""E-Rechnung: ZUGFeRD 2.5 (Profil EN 16931, im PDF/A-3) und XRechnung 3.0.2 (CII) beim
Festschreiben, geprüft mit dem KoSIT-Validator. Bis Rechnungen 0.10 das eigene Modul
`auvo-erp-erechnung`, übertragen aus dem Dolibarr-Modul AuVo E-Rechnung.

Aufbau: `model.py` (Eingaben → EN-16931-Modell, alle fachlichen Entscheidungen, ohne
Datenbank), `cii.py` (Modell → XML, Reihenfolge wie im XSD D16B), `validate.py` (Schema über
factur-x, KoSIT über HTTP), `service.py` (Daten lesen, Haken beim Festschreiben), `api.py`
(Stand des Prüfdienstes, Beispielrechnung).
"""
