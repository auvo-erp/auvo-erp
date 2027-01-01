# Änderungen – Modul buchhaltung

Neueste Version oben. **Bis hier war das Modul ein eigenes Repository mit eigener Version.** Ab 0.41 haben Kern und Module eine gemeinsame Version; Änderungen stehen in [`CHANGELOG.md`](../../CHANGELOG.md) im Wurzelordner.

## 0.2.0 – braucht Kern 0.39

Menü „EÜR“ (`/buchhaltung`) als Hauptpunkt, „Konten“ (`/buchhaltung/konten`, Recht `buchhaltung.konten.read`) als Unterpunkt statt Tabs (`tabs.ts` entfällt). CI gegen gleichnamige Branches, `EINGANGSRECHNUNGEN_REF` wieder `main`.

## 0.1.0 – braucht Kern 0.37; Eingangsrechnungen ab 0.11, Artikel ab 0.7, Bank ab 0.7 für die Kontierung dort

Konten und EÜR in einem Modul, Menüeintrag „Buchhaltung“ (Finanzen) mit Tabs EÜR (`/buchhaltung`) und Konten (`/buchhaltung/konten`), Suchleiste aus dem Kern, Rückfrage beim Löschen eines Jahreswerts über `useDialog`. Umzug aus Konten und EÜR (`replaces`, `replace_paths`), Test der Zuordnungen in `tests/test_ersetzt.py`. CI nur für Pull Requests. Testkunden mit Rechnungsformat „Nur PDF“ (Rechnungen ab 0.11 erzeugen sonst ZUGFeRD und brauchen den KoSIT-Prüfdienst), Firmendaten mit USt-IdNr.
