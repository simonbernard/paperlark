# Was mit einer hochgeladenen Datei passiert

Fachlicher Ablauf in Pseudocode, ohne Programmierkenntnisse lesbar. Er
beschreibt, was der aktuelle Code tut; technische Details wie Sperren,
Transaktionen und Wiederholungsmechanik stehen nur dort, wo sie für das
Ergebnis wichtig sind. Bei Abweichungen gilt der Code.

Drei Begriffe vorab:

- **Inhalt** sind die Bytes einer Datei. Zwei Uploads mit exakt denselben Bytes
  haben denselben Inhalt; er wird nur einmal gespeichert, samt seinen
  technischen Daten und seiner Vorschau.
- **Auswertung** ist, was ein Lauf aus dem Inhalt liest: Text bzw.
  Bildbeschreibung, Merkmale und Suchvektoren. Jeder Lauf wertet neu aus, mit
  den Anweisungen seiner Bibliothek; Auswertungen werden nie geteilt.
- **Dokument** ist die Datei, wie der Nutzer sie sieht: mit Namen und Ordnern
  bzw. bei Fotos genau einem Ordner der Mediathek, und mit seiner aktuellen
  Auswertung. Zwei Uploads desselben Inhalts ergeben zwei Dokumente.

---

## 1. Datei annehmen

```text
WENN der Nutzer eine Datei hochlädt:

    Der Nutzer sagt, was die Datei ist:
        ENTWEDER eine neue Datei
            – für "Dokumente" oder "Fotos" (diese Wahl ist endgültig)
            – und optional, wo sie hin soll:
                  in einen vorhandenen Ordner der gewählten Bibliothek
                      (Dokumente und Fotos haben je eigene Ordner),
                  oder in den Eingang ("Inbox"):
                      bei Dokumenten soll Paperlark sie benennen und einsortieren,
                  oder ohne Angabe: Dokumente liegen dann lose in der Wurzel,
                                    Fotos in den Datumsordner ihres Aufnahmemonats
        ODER eine neue Fassung eines bekannten Dokuments
            – mit der Revision, die der Nutzer zuletzt gesehen hat
            – Name und Ordner des Dokuments bleiben dann, wie sie sind
            – sie läuft durch die Pipeline der Bibliothek des Dokuments
    Optional sagt er, wann er die Datei zuletzt geändert hat.

    WENN die Angaben widersprüchlich sind
        (z. B. Ordner und Eingang zugleich, oder eine neue Fassung mit Ordner):
        ablehnen, nichts speichern

    WENN die Datei größer als das Limit (50 MiB) ist oder unvollständig ankommt:
        ablehnen, nichts speichern

    Datei vollständig und dauerhaft im Eingangsordner ablegen

    WENN der Nutzer einen Ordner genannt hat, den es in dieser Bibliothek nicht gibt:
        ablehnen ("Ordner nicht gefunden"); die gespeicherte Datei wird wieder gelöscht

    WENN es eine neue Fassung ist:
        WENN das Dokument nicht existiert:              ablehnen ("nicht gefunden")
        WENN jemand das Dokument inzwischen geändert hat: ablehnen ("Konflikt")
        In beiden Fällen wird die gerade gespeicherte Datei wieder gelöscht.
        (Liegt das Dokument im Papierkorb, wird angenommen: die neue Fassung
         holt es zurück, siehe Schritt 6.)

    Eingang vermerken und einen Verarbeitungsauftrag anlegen
    Dem Nutzer bestätigen: "angenommen", mit dem Stand aller Schritte
```

Erst nach dieser Bestätigung gilt die Datei als angenommen. Kann der Eingang
wegen eines Datenbankfehlers nicht vermerkt werden, wird die gespeicherte Datei
gleich wieder gelöscht; der Nutzer bekommt einen Fehler und lädt erneut hoch.

---

## 2. Zwei Pipelines

Dokumente und Fotos durchlaufen getrennte Pipelines. Nur die ersten drei
Schritte – prüfen, archivieren, technische Daten – und der Suchindex am Ende
sind gleich; Auswertung und Ablage macht jede Bibliothek auf ihre Weise.

```text
Dokumente:  1 Prüfen → 2 Archivieren → 3 Technische Daten
            → 4 Text lesen → 5 Merkmale → 6 Als Dokument anlegen
            → 7 In Ordner einsortieren → 8 Suchindex

Fotos:      1 Prüfen → 2 Archivieren → 3 Technische Daten
            → 4 Foto beschreiben → 5 Merkmale → 6 Als Foto anlegen
            → 7 Suchindex
```

Ein Hintergrundprozess arbeitet die Aufträge ab. Uploads haben dabei Vorrang
vor dem Ordnerabgleich (Abschnitt 6).

```text
FÜR jeden Verarbeitungsauftrag:
    Die Schritte der Pipeline seiner Bibliothek nacheinander ausführen.
    Ein Schritt läuft erst, wenn alle vorherigen erledigt sind.
    Schritte, die schon erledigt sind, werden übersprungen
        (so kann ein abgebrochener Auftrag später einfach weiterlaufen).

    WENN Schritt 1 die Datei ablehnt:
        Verarbeitung endet, der Upload gilt als gescheitert

    WENN ein Schritt an einem vorübergehenden Problem scheitert
        (z. B. Modell nicht erreichbar, Platte voll):
        Auftrag später erneut versuchen, mit wachsender Pause, höchstens 3 Versuche

    WENN ein Schritt an der Datei selbst scheitert
        (z. B. kaputtes PDF, Modell liefert zweimal unbrauchbare Antworten):
        nicht erneut versuchen

    WENN der letzte Versuch gescheitert ist:
        Datei aus dem Eingangsordner in den Ordner für Gescheitertes verschieben
        (oder einfach löschen, wenn sie schon sicher im Archiv liegt)
```

Ein Dokument gilt als **abgelegt**, sobald es einsortiert ist (Schritt 7),
ein Foto, sobald es angelegt ist (Schritt 6). Scheitert danach noch der
Suchindex, bleibt es trotzdem abgelegt.

### Schritt 1: Dateiart erkennen und prüfen (beide)

```text
Die Dateiart wird am Inhalt erkannt, nicht an der Endung.

WENN die Datei leer ist:                         ablehnen
WENN es ein PDF ist:
    WENN es passwortgeschützt, beschädigt, leer ist oder mehr als 200 Seiten hat: ablehnen
WENN es ein Word-, Excel-, PowerPoint- oder OpenOffice-Dokument ist:
    ablehnen (Paperlark kann seinen Inhalt noch nicht lesen)
WENN es ein Archiv ist (ZIP, 7z, RAR, …):        ablehnen
WENN es ein altes Office-Format, eine Outlook-Nachricht oder RTF ist: ablehnen
WENN es ein Bild ist:
    WENN das Format nicht unterstützt wird, es größer als 25 MiB oder 32 Megapixel
         ist oder sich nicht vollständig lesen lässt:  ablehnen
WENN es sich als Text lesen lässt (UTF-8 oder UTF-16, keine Binärzeichen):
    WENN es eine E-Mail ist oder XML:            ablehnen
    WENN es mit HTML-Tags beginnt:               als HTML annehmen (nur der sichtbare Text zählt)
    sonst als reinen Text annehmen
        – das gilt für Markdown, CSV, JSON, Notizen usw. gleichermaßen;
          sie werden nicht unterschieden, sondern alle als Text gelesen
sonst (weder bekanntes Format noch lesbarer Text): ablehnen

WENN die Datei für die Fotos ist und kein Bild ist: ablehnen

Grundsatz: Angenommen wird nur, was Paperlark inhaltlich versteht – also wovon
es technische Daten und Text gewinnen kann. Alles andere wird abgelehnt, statt
eine Datei abzulegen, die sich weder benennen, beschreiben noch finden lässt.

WENN abgelehnt:
    Grund vermerken
    Datei unverändert in den Ordner für Gescheitertes verschieben
```

### Schritt 2: Original sicher archivieren (beide)

```text
Fingerabdruck (SHA-256) der Bytes berechnen

WENN es diesen Inhalt schon im Archiv gibt:
    prüfen, dass er wirklich byte-gleich ist, und ihn mitbenutzen
SONST:
    Original unverändert ins Archiv schreiben (nie überschreiben)

Upload mit dem Inhalt verknüpfen
DANACH die Datei aus dem Eingangsordner löschen (sie ist jetzt eine überflüssige Kopie)
```

### Schritt 3: Technische Daten und Vorschau (beide)

```text
(gehören zu den Bytes und werden beim Inhalt gespeichert)

Bild:  Größe, Farben, Ausrichtung, Aufnahmezeit aus den Bilddaten,
       Vorschaubild des ersten Bildes, richtig gedreht
PDF:   Seitenzahl, Seitengrößen, eingebettete Angaben (Titel, Autor …),
       Vorschaubild der ersten Seite
Text:  Zeichensatz, Zeichen- und Zeilenzahl, Textvorschau (die ersten 4000 Zeichen)

Der Name, unter dem die Datei hochgeladen wurde, fließt hier nicht ein:
die technischen Daten gelten für jeden Upload derselben Bytes.
(Der Originalname selbst bleibt dauerhaft beim Eingang gespeichert.)
```

---

## 3. Die Dokumentpipeline

### Dokumente, Schritt 4: Text lesen

```text
PDF:   Seiten mit echtem Text direkt übernehmen;
       Seiten ohne Text (Scans) als Bild an das Bildmodell geben
Bild:  an das Bildmodell geben
Text, HTML: direkt übernehmen (bei HTML nur der sichtbare Text)

Das Bildmodell bekommt die Anweisung, eine Dokumentseite zu lesen, und liefert:
    den sichtbaren Text, wörtlich
    eine kurze Beschreibung dessen, was außer Text zu sehen ist (Logo, Stempel …)

Text je Seite speichern
```

### Dokumente, Schritt 5: Merkmale bestimmen

```text
Das Textmodell bekommt:
    den Text (höchstens 12 000 Zeichen),
    die Beschreibung des Eigentümers aus den Einstellungen,
    die bekannten Merkmalsarten (mit Beschreibung)
    und die häufigsten Schlagwörter der Dokumente
Es bekommt NICHT: den Dateinamen oder das Datum des Uploads

Das Modell antwortet mit:
    Dokumentart      – Rechnung, Vertrag, Brief, …
    Dokumentdatum    – nur ein Datum, das auf dem Dokument steht; sonst keins
    weitere Merkmale – Partner (mit wem das Dokument zu tun hat, nie der Eigentümer),
                       Betrag, Nummern, Zeitraum, Personen, Orte …
    Schlagwörter     – bis zu fünf Themen
    Dateiname        – "Datum Partner Dokumentart Detail"
                       (genutzt nur für Dokumente im Eingang)

Paperlark prüft die Antwort:
    nur bekannte Merkmalsarten oder neue mit Beschreibung werden übernommen
    eine Währung ohne Betrag fällt weg
    unbrauchbare Dateinamen werden nicht akzeptiert
WENN die Antwort nicht passt:
    einmal neu fragen und dabei sagen, was falsch war
    WENN es wieder nicht passt: Schritt scheitert

Merkmale speichern
```

### Dokumente, Schritt 6: Als Dokument anlegen

Die Bibliothek, die der Nutzer gewählt hat, ist endgültig. Paperlark verschiebt
nie selbst zwischen Dokumenten und Fotos. Uploads legen keine Dokumentordner
an; das geht nur über die Ordnerverwaltung.

```text
WENN der Upload eine neue Fassung eines bekannten Dokuments ist:
    WENN das Dokument inzwischen zu den Fotos verschoben wurde: Schritt scheitert endgültig
    WENN das Dokument inzwischen geändert wurde:                 Schritt scheitert endgültig
    WENN das Dokument im Papierkorb liegt:
        wiederherstellen – Bearbeiten gewinnt gegen Löschen (z. B. hat ein
        Sync-Client eine Datei bearbeitet, die anderswo gelöscht wurde);
        es kommt zurück in seine Ordner (bzw. Wurzel oder Datumsordner)
    dem Dokument den neuen Inhalt geben, Revision hochzählen
    Name und Ordner bleiben unverändert

SONST neues Dokument:
    Name:
        WENN im Eingang: der Namensvorschlag aus Schritt 5,
                         z. B. "2024-12-03 Telekom Rechnung 4711.pdf"
        SONST:           der Name, unter dem der Nutzer die Datei hochgeladen hat (ohne Pfad)
    Ort:
        WENN der Nutzer einen Ordner genannt hat:
            in diesen Ordner, als Zuordnung des Nutzers
            WENN der Ordner inzwischen gelöscht wurde: Schritt scheitert endgültig
        WENN im Eingang:
            vorerst in den Eingang; Schritt 7 sortiert es in Ordner
            oder legt es in die Wurzel
        SONST:
            in die Wurzel
    WENN der Name am Ort schon vergeben ist (im Ordner bzw. in der Wurzel):
        " (2)", " (3)" … vor der Endung anhängen

Die Auswertung dieses Laufs wird die aktuelle des Dokuments
    (eine frühere Auswertung wird gelöscht)
    – außer das Dokument wurde inzwischen gelöscht, verschoben oder hat neuen
      Inhalt bekommen: dann passt die Auswertung nicht mehr und wird nicht
      übernommen (der Schritt gilt als übersprungen)

Ordnerabgleich anstoßen
```

### Dokumente, Schritt 7: In passende Ordner einsortieren

```text
WENN das Dokument im Papierkorb liegt
     oder die Auswertung dieses Laufs nicht übernommen wurde (Schritt 6):
    überspringen

Das Textmodell bekommt:
    alle Dokumentordner des Nutzers mit Beschreibung,
    was der Nutzer bisher von Hand in diese Ordner gelegt hat
        (häufige Partner, Dokumentarten, Schlagwörter, letzte Dateinamen),
    eine Kurzfassung des Dokuments
Es sagt je Ordner: passt sicher / passt vielleicht / passt nicht
und schlägt evtl. einen neuen Ordner vor.

Paperlark entscheidet:
    sicher passende Ordner        → Dokument wird automatisch hineingelegt
        – aber nie in Ordner, aus denen der Nutzer es entfernt hat
        – je Zweig nur der tiefste ("Auto/Versicherung" statt "Auto")
    vielleicht passende Ordner    → nur Vorschlag (höchstens 5)
    neuer Ordner                  → nur Vorschlag, und nur wenn nichts sicher passt

    Von Hand gesetzte Zuordnungen des Nutzers werden nie verändert.
    Frühere automatische Zuordnungen, die nicht mehr passen, fallen weg.

WENN sich während der Modellfrage die Ordner oder das Dokument geändert haben:
    Antwort verwerfen, der Hintergrundabgleich prüft das Dokument erneut
SONST:
    Zuordnungen und Vorschläge speichern
    Dokument verlässt den Eingang (ohne passenden Ordner liegt es in der Wurzel)
```

### Dokumente, Schritt 8: Für die Bedeutungssuche vorbereiten

Siehe Fotos, Schritt 7 – der Schritt ist in beiden Pipelines derselbe.

---

## 4. Die Fotopipeline

### Fotos, Schritt 4: Foto beschreiben

```text
Das erste Bild, richtig gedreht, an das Bildmodell geben.
Das Bildmodell bekommt die Anweisung, ein Foto zu beschreiben, und liefert:
    eine Beschreibung in wenigen Sätzen: Motiv, Szene oder Anlass, Ort,
        auffällige Dinge, Menschen nur nach dem, was sie tun (nie, wer sie sind)
    sichtbaren Text, z. B. auf Schildern oder Tickets

Beschreibung und Text speichern
```

### Fotos, Schritt 5: Merkmale bestimmen

```text
Das Textmodell bekommt:
    die Beschreibung und den sichtbaren Text,
    die Beschreibung des Eigentümers aus den Einstellungen,
    die bekannten Merkmalsarten (mit Beschreibung)
    und die häufigsten Schlagwörter der Fotos
Es bekommt NICHT: den Dateinamen oder das Datum des Uploads

Das Modell antwortet mit:
    Merkmale     – Motiv, Anlass, Ort, genannte Personen …
    Schlagwörter – ein bis fünf Themen (mindestens eins, sie machen Fotos auffindbar),
                   z. B. Landschaft, eine Reise oder ein Hobby
Keine Dokumentart, kein Dokumentdatum, kein Namensvorschlag:
    wann das Foto aufgenommen wurde, steht in den Bilddaten (Schritt 6),
    und Fotos behalten ihren Namen.

Prüfen, einmal neu fragen, speichern – wie bei Dokumenten
```

### Fotos, Schritt 6: Als Foto anlegen

```text
WENN der Upload eine neue Fassung eines bekannten Fotos ist:
    wie bei Dokumenten (Schritt 6); scheitert, wenn es inzwischen
    zu den Dokumenten verschoben wurde

SONST neues Foto:
    Aufnahmetag:
        das Aufnahmedatum aus den Bilddaten (EXIF, XMP, PNG-Text),
        SONST das Änderungsdatum, das der Nutzer beim Upload mitgeschickt hat,
        SONST der Tag des Uploads

    Name:
        der Name, unter dem der Nutzer die Datei hochgeladen hat (ohne Pfad);
        Paperlark benennt Fotos nie um, auch nicht aus dem Eingang

    Ort:
        WENN der Nutzer einen Fotoordner genannt hat:
            in diesen Ordner
            WENN der Ordner inzwischen gelöscht wurde: Schritt scheitert endgültig
            WENN der Ordner ein Datumsordner ist: der Aufnahmetag wird auf dessen Monat gesetzt
        SONST (auch aus dem Eingang):
            in den Datumsordner des Aufnahmetags, z. B. "2024/2024-08";
            fehlt er, wird er angelegt (der einzige Ordner, den ein Upload anlegt)

    WENN der Name am Ort schon vergeben ist:
        " (2)", " (3)" … vor der Endung anhängen

Die Auswertung dieses Laufs wird die aktuelle – wie bei Dokumenten
Kein Ordnerabgleich: Fotos werden nie automatisch einsortiert.
```

**Später: Fotos verschieben (nur durch den Nutzer)**

```text
Ein Foto liegt immer in genau einem Ordner der Mediathek. Datumsordner
("2024/2024-08") sind normale Ordner; der Nutzer kann sie auch leer anlegen.

WENN der Nutzer ein Foto in einen anderen Fotoordner legt:
    es verlässt seinen bisherigen Ordner
    WENN der neue Ordner ein Datumsordner ist:
        der Aufnahmetag wird auf diesen Monat korrigiert
        (gleicher Tag, höchstens der letzte Tag des Monats)
WENN der Nutzer es aus seinem Ordner herausnehmen will:
    nicht möglich; er kann es nur verschieben oder löschen
WENN der Nutzer einen Fotoordner löscht:
    die Fotos darin kommen in den Papierkorb (wie Dokumente)
WENN der Nutzer ein solches Foto wiederherstellt:
    es kommt in seinen Datumsordner (der bei Bedarf angelegt wird)
Leer gewordene Ordner bleiben bestehen.
```

### Fotos, Schritt 7 (Dokumente, Schritt 8): Für die Bedeutungssuche vorbereiten

```text
Text jeder Seite samt Bildbeschreibung in Abschnitte von höchstens 1500
Zeichen teilen, mit etwas Überlappung, möglichst an Absatz- oder Satzenden;
ein Abschnitt reicht nie über eine Seite hinaus
je Abschnitt einen Bedeutungsvektor berechnen und speichern
WENN es keinen Text gibt: überspringen
```

---

## 5. Zwischen den Bibliotheken verschieben

Nur der Nutzer verschiebt zwischen Dokumenten und Fotos. Die Datei wird dann
von der Pipeline ihrer neuen Bibliothek neu ausgewertet, als wäre sie dort
hochgeladen worden.

```text
WENN der Nutzer ein Dokument in die andere Bibliothek verschiebt
     (in einen Ordner der anderen Bibliothek, oder nur die Bibliothek wechselt):
    WENN es zu den Fotos soll und kein Bild ist: ablehnen

    sofort umziehen:
        der Name bleibt
        Ordner, Vorschläge und Auswertung der alten Bibliothek fallen weg
        Ort: der gewählte Ordner,
             SONST bei Dokumenten die Wurzel,
                   bei Fotos der Datumsordner (Aufnahmetag aus den Bilddaten,
                   sonst der Tag, an dem das Dokument angelegt wurde)
        bis die neue Auswertung fertig ist, wird es nicht einsortiert

    DANN einen Lauf der neuen Pipeline anstoßen, ab Schritt 4
        (Prüfen, Archivieren und technische Daten sind schon erledigt):
        Text lesen bzw. Foto beschreiben, Merkmale bestimmen,
        anlegen (das Dokument ist schon da: nur die Auswertung wird übernommen),
        bei Dokumenten einsortieren (Zuordnungen des Nutzers bleiben),
        Suchindex
```

---

## 6. Ordnerabgleich im Hintergrund

Hält die Zuordnung aller Dokumente aktuell, wenn sich etwas an den Ordnern
oder an dem ändert, was Paperlark aus Handablagen gelernt hat.

```text
WENN der Nutzer Dokumentordner anlegt, umbenennt, beschreibt, verschiebt oder löscht,
     Dokumente einsortiert, entfernt, umbenennt, löscht oder wiederherstellt,
     einen Vorschlag annimmt oder verwirft,
     ODER ein Upload als Dokument angelegt wurde:
    Abgleich anstoßen
    (mehrere Anstöße kurz hintereinander ergeben einen einzigen Abgleich;
     die eigenen Änderungen des Abgleichs stoßen keinen neuen an)

ABGLEICH:
    Welche Dokumente müssen neu geprüft werden?
    (nur ausgewertete; ein gerade verschobenes Dokument wartet auf seinen Lauf)
        alle, die noch nie geprüft wurden
        alle, wenn sich Ordner selbst geändert haben (Name, Lage, Beschreibung)
        nur die noch nicht einsortierten, wenn sich nur das Gelernte geändert hat
            (eingeordnete Dokumente gelten als entschieden)
    Nicht einsortierte zuerst.

    FÜR jedes dieser Dokumente:
        WENN inzwischen ein Upload wartet:
            Abgleich unterbrechen, den Upload zuerst verarbeiten lassen,
            danach weitermachen
        Dokument prüfen wie in Schritt 7
```

Ein Upload wartet so höchstens auf die eine Modellfrage, die gerade läuft.

---

## 7. Aufräumen nach Abstürzen

Normalerweise verlässt jede Datei den Eingangsordner von selbst: Schritt 2
löscht sie nach dem Archivieren, ein endgültig gescheiterter Auftrag verschiebt
sie in den Ordner für Gescheitertes. Nur ein Absturz genau dazwischen lässt
Reste liegen; die räumt der Hintergrundprozess alle 10 Minuten weg.

```text
FÜR jede Datei im Eingangsordner, die seit über einer Stunde liegt:
    WENN zu ihr kein Eingang vermerkt ist
         (die API stürzte zwischen Speichern und Vermerken ab):  löschen
    WENN ihr Inhalt schon sicher archiviert ist
         (Absturz zwischen Schritt 2 und dem Löschen):            löschen
    WENN ihre Verarbeitung endgültig gescheitert ist
         (der Worker starb im letzten Versuch):                   in den Ordner für Gescheitertes
    SONST:                                                        liegen lassen (wird noch bearbeitet)
    (Eine Datei, die sich nicht aufräumen lässt, hält die anderen nicht auf.)
```

---

## 8. Wo am Ende was liegt

```text
Eingangsordner             nur bis das Original sicher archiviert ist
Ordner für Gescheitertes    abgelehnte und endgültig gescheiterte Dateien, unverändert
Archiv                      jedes Original genau einmal, dazu seine Vorschau
Datenbank                   alles andere: Läufe mit Schrittstand, je Lauf eine
                            Auswertung (Text, Merkmale, Suchvektoren), Dokumente mit
                            ihrer aktuellen Auswertung, Ordner, Zuordnungen, Vorschläge
```
