# AuVo ERP – Modul Märkte

Verkauf am Marktstand für [AuVo ERP](../../README.md) (GPL-3.0), seit 0.79. Braucht das Modul
[Artikel](../artikel/README.md). Änderungen: [`CHANGELOG.md`](../../CHANGELOG.md).

Kassiert wird nur in der App **PayPal POS** (früher Zettle/iZettle), bar und mit Karte. Sie ist die
Kasse und bringt die in Deutschland nötige TSE mit. Das ERP ist keine Kasse: Es holt die fertigen
Verkäufe über die API und rechnet damit weiter.

- **Verbindung:** eigener API-Schlüssel aus my.zettle.com → Integrationen → API-Schlüssel, mit den
  Rechten `READ:PURCHASE`, `READ:FINANCE`, `READ:PRODUCT` und `WRITE:PRODUCT`. Das ERP prüft ihn vor
  dem Speichern, legt ihn verschlüsselt ab und zeigt ihn nicht mehr an.
- **Märkte:** Name, Ort, Tage, Standgebühr. Die Tage zweier Märkte überschneiden sich nicht.
- **Sortiment:** was mitkommt, in welcher Menge und zu welchem Marktpreis (ohne: Artikelpreis), mit
  Haken „gepackt“ und dem Bestand, wenn das Modul Lager aktiv ist. Ein früheres Sortiment lässt sich
  übernehmen.
- **In die App übertragen:** nur per Knopf. Jeder Artikel wird ein Produkt mit Nummer, EAN, Preis und
  Steuersatz (Kleinunternehmer: 0 %), dazu „Sonstiges“ und „Anzahlung“ ohne festen Preis.
  Übertragen wird nur, was neu oder geändert ist. In der App löscht das ERP kein Produkt; Produkte,
  die es nicht selbst angelegt hat, ändert es nicht.
- **Varianten** (seit 0.82): Die Varianten eines Artikels sind in der App ein Produkt, ausgewählt über
  ihre Merkmale, z. B. Größe und Farbe. Es enthält genau die Varianten aus dem Sortiment des zuletzt
  übertragenen Markts. Erlaubt sind 3 Merkmale und 99 Varianten; passt ein Artikel nicht, wird jede
  Variante ein eigenes Produkt. Bis 0.81 einzeln übertragene Varianten nennt das ERP, gelöscht
  werden sie in der App von Hand.
- **Drucken:** Packliste, Preisschilder, nummerierte Bestellzettel und Notbelege für den Ausfall der
  App als PDF. Die Vorlagen (`maerkte.*`) lassen sich ersetzen, zwei Felder des Bestellzettels unter
  System → Module → Märkte benennen (seit 0.91).
- **Verkäufe holen:** nur per Knopf. Es zählen alle Verkäufe der Markttage (deutsche Zeit) und bis 90
  Tage danach deren Erstattungen. Schon übernommene bleiben unverändert.
- **Zuordnung:** über das übertragene Produkt, sonst die Artikelnummer (SKU) oder die EAN. Alles andere, etwa freie Beträge,
  ordnest du von Hand zu oder lässt es ohne Artikel.

Rabatte auf den ganzen Verkauf werden nach Wert auf die Zeilen verteilt; die Zeilen ergeben immer
genau den kassierten Betrag.

## Abschluss (seit 0.81)

- **Kasse je Tag:** Wechselgeld, dazugelegtes und herausgenommenes Geld und den gezählten Bestand
  eintragen; das ERP rechnet mit den Barverkäufen der App den Sollbestand und die Differenz aus.
  Dazu gibt es einen Kassenbericht als PDF. Ein Markt mit Abgleich lässt sich nicht mehr löschen.
- **Lager:** verkaufte Artikel per Knopf abbuchen, nur soweit noch nicht geschehen; lässt sich
  zurücknehmen. Braucht das Modul Lager.
- **Anzahlungen:** Den Betrag kassierst du in der App über das Produkt „Anzahlung“, mit der Nummer
  des Bestellzettels als Beschreibung. Im ERP legst du Auftrag und Abschlagsrechnung an und ordnest
  ihr die Zeile zu. Sie ist damit bezahlt, die Schlussrechnung zieht sie ab, und der Betrag zählt
  nicht mehr als Umsatz des Markts. Braucht das Modul Rechnungen und das Recht
  `rechnungen.payments`.
- **EÜR:** Umsatz und Gebühren der Kartenzahlungen stehen am Tag des Verkaufs in der EÜR (Modul
  Buchhaltung). Auszahlungen von PayPal und eingezahltes Bargeld gehören in der Bank auf das Konto
  1360 „Geldtransit“, sonst zählen sie doppelt. Die Standgebühr kommt aus ihrer Rechnung.
- **Ergebnis:** Umsatz abzüglich Wareneinsatz (Einkaufspreise von heute), Gebühren und Standgebühr;
  für Kleinunternehmer brutto.

## Rechte

`maerkte.read` (ansehen), `maerkte.write` (anlegen, übertragen, holen,
zuordnen, abschließen, verbinden).
