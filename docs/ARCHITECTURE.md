# Architektur: Paperlark

> Architekturentwurf für ein KI-gestütztes Dokumenten- und Fotoarchiv zu Hause.
> Der Abschnitt „Aktueller Stand“ beschreibt Implementiertes; alle weiteren
> Abschnitte beschreiben das Ziel oder ausdrücklich offene Entscheidungen.
> Die umsetzbaren Schritte stehen im [Implementierungsplan](IMPLEMENTATION.md).

## 1. Ziel und Grundsätze

Dokumente und Fotos gelangen per Web-Upload oder über eine
plattformübergreifende App (macOS, Windows, Linux) in die
Hintergrundverarbeitung und werden indiziert und durchsuchbar. Die App
synchronisiert einen lokalen Ordner und bietet eine Schnellsuche per globalem
Tastenkürzel. Die Ordnerstruktur gehört dem Nutzer; Paperlark füllt seine
Ordner selbstständig, ohne eine eigene Struktur vorzugeben (Abschnitt 6).
Fotos liegen in einer nach Datum geordneten Mediathek. Volltext- und
Bedeutungssuche sowie Fragen mit überprüfbaren Quellen sind vorgesehen.

- **Zuhause zuerst:** Docker Compose, PostgreSQL und optional lokale Modelle;
  keine verpflichtende externe Suche oder zusätzliche Queue.
- **Originalbytes erhalten:** Im Hash-Archiv gespeicherte Inhalte sind
  unveränderlich. Eingänge werden erst nach erfolgreicher, überprüfter
  Archivierung aus dem Upload-Bereich entfernt. Eine Nutzerbearbeitung ersetzt den
  aktuellen Inhalt; Versionshistorie ist nicht vorgesehen.
- **Generisch erfassen, später spezifisch suchen:** Die Indizierung soll keine
  vollständige Liste zukünftiger Fragen oder Kategorien voraussetzen.
- **Ordner sind Fragen:** Der Name eines Ordners beschreibt, was hineingehört.
  Paperlark ordnet passende Dokumente automatisch zu, auch in mehrere Ordner,
  und lernt aus dem, was der Nutzer ablegt oder entfernt. Paperlark benennt
  keine Ordner und gibt keine Taxonomie vor; dadurch entfällt auch jede
  Übersetzung von Ordnernamen.
- **Automatisieren, aber nichts Ungeprüftes erfinden:** Jede automatische
  Zuordnung hat eine Begründung und lässt sich durch Entfernen korrigieren;
  Fehler und Unsicherheit sind sichtbar.
- **Reproduzierbarkeit:** Abgeleitete Daten tragen Herkunft und Version und
  können erneut erzeugt werden. Modellantworten und Dokumentinhalte sind
  unzuverlässige Eingaben, keine Anweisungen an das System.
- **Ordner sind keine Zugriffsrechte.** Zugriffsschutz muss separat erfolgen.

## 2. Aktueller Stand

Der Stand ist ein lokaler Entwicklungsstack, keine produktionsreife,
authentifizierte Anwendung:

- Compose startet Proxy, FastAPI-App, PostgreSQL und Worker; ein Ollama-Profil
  ist optional. Der Proxy ist an `localhost` gebunden. API und Worker verwenden
  dasselbe Backend-Image mit unterschiedlichen Startbefehlen.
- Die API führt Alembic-Migrationen beim Start aus; der Worker wartet auf das
  aktuelle Schema. PostgreSQL dient als Job-Queue mit Leases, begrenzten
  Wiederholungen und Wiederaufnahme.
- Die frühere Inbox-Fotopipeline ist entfernt; ihre Bildanalyse ist in
  Stufe 5 der neuen Pipeline aufgegangen. Dateien gelangen nur noch über den
  Upload ins System.
- Die einfache Oberfläche lädt Dateien hoch, zeigt die letzten Uploads mit
  Zustand und Ablageort, erlaubt zur Entwicklung den Start einzelner Stufen und
  pflegt die Einstellungen.
- Suche, selbstfüllende Ordner, die Mediathek nach Datum, die App für
  Synchronisation und Schnellsuche sowie Authentifizierung sind **noch nicht
  implementiert**. Das PostgreSQL-Image
  enthält pgvector; daraus folgt nicht, dass Vektorsuche bereits eingerichtet
  ist.
- `POST /api/uploads` speichert begrenzte Uploads dauerhaft unter
  `data/uploads/<upload-id>/`, registriert die Empfangsreferenz und reiht in
  derselben Transaktion einen Job ein, den der Worker Stufe für Stufe
  abarbeitet. Ohne Authentifizierung ist die API standardmäßig deaktiviert
  (`DEV_API_ENABLED`). Neue Uploads nennen ihre Bibliothek (`library`); ohne
  Ordner werden sie darin automatisch einsortiert (Inbox), mit `folder` landen
  sie in diesem Ordner, wenn es ihn gibt. Stufe 2 erkennt und validiert Formate mit begrenzten
  Strukturprüfungen, persistiert das Ergebnis und verschiebt abgelehnte Uploads
  unmittelbar und idempotent nach `data/failed/uploads/<upload-id>/`.
  Stufe 3 speichert unveränderte Originalbytes in der gemeinsamen Hash-Ablage
  und verwendet geprüfte bytegleiche Originale erneut. Upload-Dateien bleiben
  bis zur späteren Integration erhalten.
  Stufe 4 liest technische Bild-, PDF- und Textmetadaten und erzeugt begrenzte
  JPEG- beziehungsweise Klartextvorschauen neben dem Archivoriginal, ohne OCR
  oder Modellaufrufe. Jede Stufe ist eine Klasse in `pipeline/steps/` mit
  Abhängigkeiten, Laden, Verarbeitung ohne Datenbank und Speichern; ein
  gemeinsamer Runner (`pipeline/runner.py`) prüft Abhängigkeiten, verwendet
  Ergebnisse bytegleicher Uploads bei gleichem Modell wieder, sperrt je Upload
  und Inhalt und protokolliert Fehler. Formatspezifisches liegt in einer
  Registry unter `pipeline/formats/` (`image.py`, `pdf.py`, `text.py`).
  Ergebnisse liegen im Datenmodell aus Abschnitt 4.3: `uploads`,
  `step_runs` und `contents`, nicht in JSON-Sidecars. Stufe 5 speichert Text je
  Seite in `content_pages`: PDF-Textebene direkt, Bilder und PDF-Seiten ohne
  Textebene über einen Vision-Modellaufruf je Seite, Text und HTML dekodiert.
  Bytegleiche Uploads übernehmen vorhandenen Text. Derselbe Vision-Aufruf
  unterscheidet bei Bildern Dokument und Foto (`contents.kind`). Stufe 6 lässt
  mit einem Textmodell Partner, Dokumentart, Datum, Attribute und Tags sowie
  einen Dateinamen bestimmen. Stufe 7 registriert das Dokument in Ordner,
  Wurzel, Inbox oder Mediathek, Stufe 8 ordnet es den passenden Ordnern zu
  (Abschnitt 6), Stufe 9 bettet Textabschnitte je Seite für die
  Bedeutungssuche ein. Der Worker führt alle Stufen als Job aus; Ordner-
  änderungen lösen einen Abgleichjob aus. Ordner-, Dokument-, Mediathek-,
  Snapshot- und Änderungsfeed-APIs sind vorhanden; die Sync-App noch nicht.

Details zur lokalen Nutzung stehen in der [README](../README.md).

## 3. Dienste und Datenfluss

```text
Web-Upload / später App über API
             |
             v
      Worker + Job-Queue <---- PostgreSQL
        |       |                  ^
        |       +---- Modell(e)    |
        v                          |
      Archiv                  API / Frontend
```

Die API stellt Status, Archiv, Ordner und Suche bereit. Der Worker übernimmt
langlaufende Verarbeitung, Extraktion, Indexierung und Ordnerabgleich. Teure
Modellaufrufe laufen außerhalb offener Datenbanktransaktionen.

| Dienst | Aufgabe |
|---|---|
| `proxy` | lokale Oberfläche und Weiterleitung an die API |
| `app` | FastAPI, Migrationen und fachliche Schnittstellen |
| `worker` | Quelladapter, Pipeline und Hintergrundjobs |
| `db` | PostgreSQL, Job-Queue und künftige Fachdaten und Suchindizes |
| `ollama-cpu` | optionales lokales Modell |

Der Web-Upload stellt Dateien in die Hintergrundverarbeitung; sie ist bis zur
Authentifizierung nur lokal freigeschaltet. Die plattformübergreifende App
soll später einen lokalen Ordner über die API synchronisieren (Abschnitt 6.4).
WebDAV ist nicht vorgesehen. Öffentlicher oder geteilter Zugriff setzt
Authentifizierung, Rechte und einen geeigneten sicheren Transport voraus.

Der [Quell- und API-Vertrag im Implementierungsplan](IMPLEMENTATION.md#quellen-ereignisse-und-server-api)
unterscheidet Quellbeobachtungen, Serveroperationen und die Anforderungen an
einen späteren Sync-Vertrag.

## 4. Ablage und Datenmodell

### 4.1 Physisches Archiv

```text
data/
├── uploads/               abgeschlossene Uploads, bis zur Ablage
├── archive/
│   ├── ab/                erste zwei Hex-Zeichen des Inhalts-Hash
│   │   ├── ab<rest>.original.pdf
│   │   └── ab<rest>.technical-preview.jpg
│   └── cd/
│       ├── cd<rest>.original.txt
│       └── cd<rest>.technical-preview.txt
└── failed/uploads/        abgewiesene Uploads
```

`ab<rest>` und `cd<rest>` stehen für den jeweils vollständigen SHA-256-Hash
der Originalbytes. Fotos und Dokumente teilen sich denselben Speicher; der
Pfad enthält weder Dateikategorie, Datum, Person, Firma noch ein fachliches
Thema. Die ersten zwei Hash-Zeichen ergeben 256 technische Verzeichnisse.
Die Archiv-Endung und die vorhandenen abgeleiteten Dateien hängen vom erkannten
Format beziehungsweise der Verarbeitung ab; eine Vorschau ist nicht für jede
Datei vorhanden. Der ursprüngliche Name einschließlich Endung steht in den
Metadaten.

Der Hash ist nicht die Identität des logischen Dateieintrags. Das heutige
Modell speichert den Hash direkt am Dateieintrag; künftig sollen logische
Einträge und inhaltsadressierte Objekte getrennt werden. So können bytegleiche
Originale denselben gespeicherten Inhalt nutzen, ohne fachliche Zuordnungen
oder Eingangsvorgänge zu verlieren. Wird eine bekannte lokale Datei bearbeitet,
bleibt ihr Eintrag bestehen und verweist nach sicherer Übernahme auf den neuen
Inhalt. Eine Versionshistorie ist nicht vorgesehen; alte Inhalte dürfen erst
bereinigt werden, wenn sie nicht mehr benötigt oder anderweitig referenziert
werden. Kollisionen und abweichende vorhandene Inhalte dürfen nicht
überschrieben werden.

Archivierung und Wiederaufnahme müssen gegen Abstürze, doppelte Jobs und
Änderungen an Eingangsdateien abgesichert sein. Sidecars sichern die zur
Wiederherstellung nötigen Metadaten; der genaue Wiederherstellungsvertrag ist
vor seiner Implementierung festzulegen. Das Eingangsdatum und, soweit bekannt,
das Dokument- oder Aufnahmedatum werden als Metadaten gespeichert und können
für Suche und virtuelle Sichten dienen, bestimmen aber nicht den physischen
Pfad.

**Bisherige Entwicklungsdaten:** Fotos unter
`archive/photos/YYYY/YYYY-MM/` beziehungsweise `photos/unknown/` werden nicht
migriert und erscheinen nicht in der neuen Übersicht. Daten werden deshalb aber
nicht automatisch gelöscht.

### 4.2 Ordner, Mitgliedschaften und lokale Projektion

Die Ordner des Nutzers und die Zuordnung der Dokumente zu ihnen liegen in der
Datenbank. Das Hash-Archiv bildet diese Struktur nicht ab. Ein Dokument hat
keinen einzelnen Hauptablageort, sondern beliebig viele Mitgliedschaften in
Ordnern; Fotos liegen stattdessen in der Mediathek nach Datum. Der lokale
Ordner der App ist eine Projektion dieses Modells: Jede Mitgliedschaft ist
dort ein Dateiname, mehrere Namen desselben Dokuments sind Hardlinks auf eine
Datei. Ordner, Mitgliedschaften, Mediathek und Synchronisationsvertrag
beschreibt Abschnitt 6.

### 4.3 Datenmodell

Das vollständige Schema entsteht in einer einzigen initialen Migration
(`backend/migrations/versions/20261222_0001_initial.py`), ergänzt um den
Umbau der Presets (`20261222_0002_localized_presets.py`,
`20261222_0003_english_guides.py`), die Mediathek
(`20261222_0004_media_library.py`) die Eigentümerbeschreibung
(`20261222_0005_settings_profile.py`) und das Merkmalsmodell
(`20261222_0006_facts.py`, `20261222_0007_strict_localized.py`,
`20261222_0008_attributes_and_drafts.py`, `20261222_0009_generic_keys.py`),
das Presets und Ordnertabellen wieder ersetzt, sowie die feste Ablage
(`20261222_0010_place_documents.py`) und die Vektordimension
(`20261222_0011_embeddings.py`), Herkunft und Dateinamensvorschlag am
Inhalt (`20261222_0012_content_provenance.py`) sowie Ordner,
Mitgliedschaften und Mediathek (`20261222_0013` bis `20261222_0015`) sowie
Ordnerwissen und Vorschläge (`20261226_0016`). Tabellen für spätere
Stufen existieren bereits, werden aber erst mit diesen Stufen befüllt.

Leitlinien:

- **Inhalt und Dokument sind getrennt.** `contents` steht für eindeutige
  Originalbytes (SHA-256). Alles, was sich allein aus den Bytes ableitet –
  technische Daten, Text, Suchindex, Embeddings – hängt am Inhalt und wird für
  bytegleiche Uploads nur einmal erzeugt; dazu gehören auch Partner,
  Attribute und Tags. `documents` ist die Datei, wie Nutzer sie sehen: Ordner,
  Dateiname, Revision. Bearbeitet
  jemand eine bekannte Datei, verweist dasselbe Dokument auf neuen Inhalt.
- **Ein Upload ist ein Pipelinedurchlauf.** Neue Dateien und Änderungen
  bekannter Dokumente (`document_id` mit `expected_revision`) sind Uploads;
  `step_runs` hält je Stufe Status, Fehler und eine kleine JSONB-Zusammenfassung.
- **Merkmale und Ordner sind getrennt.** Merkmale des Modells hängen am Inhalt
  und dürfen sich durch neue Extraktion ändern. Ordner und Dateinamen gehören
  dem Nutzer; Paperlark ändert nur automatische Mitgliedschaften
  (Abschnitt 6.2).
- **Text gehört nicht in JSONB.** Seitentext steht in `content_pages.text`;
  eine generierte `tsvector`-Spalte mit GIN-Index ersetzt eine eigene
  Indexierungsstufe. JSONB bleibt formatabhängigen technischen Daten,
  Attribut-Bezeichnungen und Stufenzusammenfassungen vorbehalten.
- Empfänger und Absender werden nicht gesondert gespeichert; sie bleiben im
  Volltext auffindbar. Partner, Dokumentart, Attribute und Tags dienen Suche,
  Filtern und dem Abgleich mit Ordnern.

| Tabelle | Inhalt | Stufe |
|---|---|---|
| `jobs` | PostgreSQL-Job-Queue mit Leases | Infrastruktur |
| `uploads` | Originalname, Größe, deklarierter MIME-Typ, Quellpfad, Zielrevision, Zustand, Verweise auf Inhalt und Dokument | 1–7 |
| `step_runs` | Status, Fehler und Zusammenfassung je Upload und Stufe | alle |
| `settings` | Sprache der Dateinamen und Beschreibung des Eigentümers (optional, eine Zeile) | Einrichtung |
| `partners` | Andere Parteien der Dokumente mit Name und Alternativnamen | 6 |
| `attribute_keys` | Gemeinsamer Wortschatz der Attribute: Key, Typ, Beschreibung, Bezeichnung je Sprache | 6 |
| `contents` | Hash, Größe, Format, MIME-Typ, Archivpfad, technische Daten, Vorschau, Art (`document`/`photo`), Partner | 3–6 |
| `content_pages` | Text und gegebenenfalls Bildbeschreibung je Seite, Herkunft (`text_layer`, `vision`, `plain`, `html`), Modell, Suchvektor | 5 |
| `documents` | Bibliothek (`documents`/`photos`), bestätigte Bibliothek, Dateiname, aktueller Inhalt, Revision, Inbox-Zustand, Aufnahmetag (Fotos), Fingerabdrücke des letzten Ordnerabgleichs, Löschzeitpunkt | 7 |
| `folders` | Ordner des Nutzers: Name, Elternordner, Beschreibung | Nutzer |
| `suggestions` | Vorschläge des letzten Abgleichs je Dokument: bestehender Ordner oder neuer Pfad, Begründung | 8 |
| `dismissed_folder_paths` | Vom Nutzer verworfene neue Ordnerpfade | Nutzer |
| `memberships` | Dokument je Ordner: manuell, automatisch oder abgelehnt, Name im Ordner, Begründung | 7–8 |
| `changes` | Lückenloser Änderungsfeed für Dokumente, Mitgliedschaften und Ordner | alle |
| `content_attributes` | Attribute je Inhalt einschließlich Dokumentart, Datum, Betrag und Währung, zusätzlich als Datum oder Zahl; Herkunft Modell oder Nutzer | 6 |
| `content_tags` | Tags je Inhalt | 6 |
| `content_chunks` | Textabschnitte je Seite mit Embedding (`vector(1024)`, HNSW-Index für Kosinus) und Modell | 8 |

Ordner und Mitgliedschaften entstehen mit `20261222_0015_library.py`,
Fingerabdrücke, Vorschläge und der gebündelte Bibliotheksjob mit
`20261226_0016_folder_knowledge.py`. Jede Transaktion, die die Bibliothek
ändert, nimmt zuerst eine gemeinsame Sperre, damit Einträge im Änderungsfeed
in ID-Reihenfolge sichtbar werden, und stößt den Bibliotheksjob an. Die
Übernahme alter Fotodaten ist nicht vorgesehen. Die Datenbank ist maßgeblich; Sidecars werden
für die neue Pipeline nicht geschrieben, ein Wiederherstellungsvertrag ist
noch festzulegen.

## 5. Eingang und Verarbeitung

Die neue Pipeline nimmt ausschließlich dauerhaft abgeschlossene API-Uploads
entgegen, zunächst aus dem Web und später von der App.
Der Upload-Endpunkt garantiert die vollständige, unveränderliche Bereitstellung;
die Pipeline benötigt weder Server-Watching noch Stabilitätswartezeit. Bei der
späteren lokalen Synchronisation dürfen Offline-Quellen und unvollständige
Scans keine Löschungen auslösen.

### 5.1 Generische Zielpipeline

Der vollständige Stufenablauf und seine Abhängigkeiten stehen im
[Implementierungsplan](IMPLEMENTATION.md#zielablauf-und-abhängigkeiten).
Kurzfassung: abgeschlossenen Upload annehmen, MIME-Typ und Format erkennen, Inhalt
prüfen, hashen und im Archiv sichern; anschließend technische Daten,
Vorschauen und Text abhängig vom Format extrahieren. Ein Modellaufruf liest
Partner, Merkmale und einen Dateinamensvorschlag aus dem Text; danach wird
das Dokument mit den Ordnern abgeglichen und automatischen Mitgliedschaften
hinzugefügt oder aus ihnen entfernt (Abschnitt 6.2). Der
Volltextindex entsteht automatisch aus dem gespeicherten Text;
optionale Embeddings laufen als eigene Stufe. Nicht anwendbare Stufen werden
mit Grund übersprungen.

Import, Eingabestand, Stufenausführung und technischer Job besitzen getrennte
Zustände. Wiederholungen und verlorene Leases dürfen keine überholten
Ergebnisse übernehmen. Bei einer Bearbeitung bleibt dasselbe Dokument
bestehen; die Pipeline läuft für den neuen Inhalt erneut, weil er sich
grundlegend geändert haben kann. Name und manuelle Ordner bleiben erhalten. Identische Eingänge können Inhalte teilen.
Eine verbesserte OCR oder ein Modellwechsel kann eine erneute Extraktion
beziehungsweise Indexierung erfordern; vorhandener Text soll dafür nach
Möglichkeit wiederverwendet werden.

Die Formatprioritäten, Extraktionsverfahren und Limits sind in
[Schritt 1.2](IMPLEMENTATION.md#12-dateiformate-und-textextraktion-festlegen--erledigt)
festgehalten. E-Mails mit Anhängen und allgemeine Archivdateien sollen nach
sicherer Erkennung unmittelbar unverändert nach `failed` gelangen, ohne
Modellaufruf oder ausgeschöpfte Retries. ZIP-basierte Dokumentformate und
eingebettetes ZUGFeRD-Rechnungs-XML sind davon zu unterscheiden. Der
Stufe 2 setzt dies bereits um.

### 5.2 Fotos

Bilder werden in Stufe 5 der neuen Pipeline analysiert. Weitere Fotometadaten, separate OCR, Ortsauflösung,
Beinahe-Duplikate und Bild-Embeddings sind mögliche spätere Erweiterungen, nicht
Bestandteil der heutigen Beschreibung. Die JPEG-Vorschau ist abgeleitet; das
Original bleibt unverändert.

Stufe 5 übergibt dem Vision-Modell bei jedem Bild einschließlich
Screenshots das erste Bild, EXIF-korrigiert und höchstens 2048 Pixel groß, in
einem einzigen Aufruf. Er liefert den lesbaren Text in Originalsprache und eine
kurze Beschreibung; beides steht in `content_pages` und ist durchsuchbar. Tags
werden nicht erzeugt. Das Modell kann Text übersehen oder falsch wiedergeben;
eine Qualitätsprüfung ist nicht implementiert. Bytegleiche Uploads übernehmen
das vorhandene Ergebnis; eine gezielte Neuverarbeitung gibt es noch nicht.

## 6. Selbstfüllende Ordner und Mediathek

### 6.1 Merkmale

Paperlark lässt das Modell keine Ordnerstruktur entwerfen; das war mit kleinen
Modellen unzuverlässig. Stattdessen liest es Merkmale aus dem Dokument, die
sich zuverlässig erkennen lassen:

- **Partner:** die andere Partei, nicht der Eigentümer. Kunde oder Lieferant
  spielt keine Rolle; dieselbe Firma ist derselbe Partner.
- **Dokumentart und Datum** als Pflichtfelder der Antwort (die Dokumentart aus
  einer festen Liste), gespeichert wie alle anderen Attribute. Betrag und
  Währung sind gewöhnliche Attribute; ein Betrag ohne gültige Währung wird
  nicht übernommen.
- **Attribute** als Key-Value-Paare mit kontrolliertem Wortschatz: Das Modell
  sieht alle Keys mit Beschreibung und verwendet sie wieder; neue Keys legt es
  nur mit Beschreibung, Typ und Bezeichnung je Sprache an.
- **Tags** für Themen über Partner hinweg, etwa ein Projekt oder ein Ereignis.

Merkmale dienen Suche, Filtern und dem Abgleich mit Ordnern; sie bestimmen
keinen festen Ablageort. `settings.language` bestimmt die Sprache von
Dateinamensvorschlägen und Tags, `settings.profile` beschreibt frei, wem das
Archiv gehört. Beides ist optional. Eigennamen von Partnern werden nicht
übersetzt; Attribut-Keys haben Bezeichnungen je Sprache, Dokumentarten
übersetzt das Frontend.

### 6.2 Ordner sind Fragen

Die Ordnerstruktur gehört dem Nutzer. Er legt Ordner an, benennt und
verschachtelt sie, in seiner Sprache. Paperlark benennt keine Ordner und
kennt keine vorgegebene Taxonomie.

- **Name als Definition:** Der Name eines Ordners, optional ergänzt um eine
  Beschreibung, legt fest, was hineingehört, etwa `Auto`, `Steuer 2024` oder
  `Kinder Schule`. Ein neuer Ordner füllt sich mit passenden Dokumenten aus
  dem Archiv; neue Dokumente kommen automatisch hinzu.
- **Mehrere Ordner je Dokument:** Eine Kfz-Versicherungsrechnung kann
  zugleich in `Auto`, `Versicherungen` und `Steuer 2024` liegen. Jede
  Mitgliedschaft ist *manuell* (der Nutzer hat die Datei dort abgelegt),
  *automatisch* (Paperlark hat sie zugeordnet) oder *abgelehnt* (der Nutzer
  hat sie dort entfernt).
- **Lernen aus Nutzeraktionen:** Manuelle Mitglieder sind positive,
  abgelehnte negative Beispiele des Ordners. Eine abgelehnte Mitgliedschaft
  wird nie wieder automatisch angelegt. Aus den manuellen Mitgliedern leitet
  Paperlark ein Ordnerprofil ab (Abschnitt 6.5).
- **Konsistent in beide Richtungen:** Paperlark fügt automatische
  Mitgliedschaften hinzu und entfernt sie wieder, wenn ein Dokument nach einer
  Inhaltsänderung oder ein Ordner nach einer Umbenennung nicht mehr passt.
  Manuelle und abgelehnte Mitgliedschaften ändert Paperlark nie. Das
  automatische Entfernen kann später per Einstellung abschaltbar werden.
- **Abgleich:** Ein Modellaufruf erhält Kurzfassung und Merkmale des
  Dokuments sowie alle Ordnerpfade mit Beschreibung, Profil und einigen
  Beispiel-Dateinamen. Das Modell nennt passende Ordner mit Begründung und
  unterscheidet „passt sicher“ von „könnte passen“ (Abschnitt 6.5). Neue und
  geänderte Dokumente werden so am Ende der Dokumentpipeline abgeglichen;
  nach neuen, umbenannten und verschobenen Ordnern gleicht ein Job alle
  Dokumente erneut ab (Abschnitt 6.5). Embedding-Vorfilter für sehr große Archive
  sind möglich, aber nicht vorgesehen, solange ein Aufruf alle Ordner sieht.
- **Unterster Treffer:** Der Pfad gibt einem Unterordner seine Bedeutung
  (`Auto/Versicherung`). Wählt das Modell `Auto` und `Auto/Versicherung`,
  wird nur der unterste Ordner des Zweigs Mitglied; mehrere Zweige bleiben
  möglich.
- **Wurzel als Wartebereich:** Ein Dokument ohne Ordnermitgliedschaft liegt
  in der Wurzel des Dokumentbereichs. Passt es zu einem bestehenden oder
  später angelegten Ordner, wird es dort automatisch Mitglied und verlässt die
  Wurzel; verliert es seine letzte automatische Mitgliedschaft, fällt es in die
  Wurzel zurück. Einen Ordner „Unsortiert“ gibt es nicht.
- **Inbox:** Dokumentbereich und Mediathek haben je eine Inbox für Nutzer, die
  nicht selbst einsortieren wollen. Eine Datei in der Inbox wird verarbeitet,
  erhält den vorgeschlagenen Dateinamen aus Stufe 6 und wird einsortiert:
  Dokumente in die passenden Ordner, sonst in die Wurzel; Fotos nach Datum in
  die Mediathek. Bis dahin bleibt sie in der Inbox. Die App legt die Inbox
  lokal an und benennt sie einmalig in der Sprache des Nutzers; der Server
  kennt nur das Merkmal „kam über die Inbox“. Ein Web-Upload ohne Ordner
  entspricht der Inbox.
- **Dateiname:** Er gehört dem Dokument und ist in allen Ordnern gleich.
  Paperlark behält den Namen, den der Nutzer vergeben hat; nur Dateien aus der
  Inbox erhalten den Namensvorschlag aus Stufe 6.

### 6.3 Mediathek

Fotos sind ausschließlich nach Datum organisiert: `JJJJ/JJJJ-MM/` nach
Aufnahmezeit. Quellen in dieser Reihenfolge: Aufnahmedatum aus den
Bildmetadaten (EXIF, bei PNG auch eXIf-, Text- und XMP-Angaben), sonst das
Änderungsdatum der Datei, das der Client beim Upload in seiner lokalen Zeit
mitgibt (Sync-App und Browser kennen es), sonst das Eingangsdatum. Alle
Angaben gelten als lokale Uhrzeit wie bei EXIF; sie werden nicht nach UTC
umgerechnet, damit sich der Tag nicht verschiebt. Screenshots haben meist nur das
Änderungsdatum. Gespeichert wird nur der
Aufnahmetag; der Ordner wird daraus abgeleitet, und der Server liefert ihn als
`path` mit, damit die App die Regel nicht nachbauen muss. Namen sind je Monat
eindeutig. Verschiebt der Nutzer ein Foto in einen anderen Monatsordner, ist
das eine Korrektur des Aufnahmedatums: Der Tag im Monat bleibt, gekürzt auf
das Monatsende. Fotos aus der Inbox erhalten
einen Namen aus Aufnahmedatum und kurzer Beschreibung in der eingestellten
Sprache, etwa `2024-08-14 Wanderung Allgäu.jpg`. Sie nehmen nicht an
selbstfüllenden Ordnern teil und haben keine Mehrfachablage. Die App zeigt die
Mediathek als Galerie wie auf einem Telefon: Zeitleiste, Vorschaubilder,
Vollbild und Suche, auch über die Bildbeschreibung.

**Der Ort gehört dem Nutzer, die Einordnung dem Inhalt.** Das Bildmodell
stuft jedes Bild als Dokument oder Foto ein; ein Screenshot eines Dokuments
(Ticket, Bestätigung, Rechnung) ist ein Dokument, andere Screenshots sind
Fotos.

- **Inbox:** Beide Inboxen ordnen nach Inhalt, in beide Richtungen gleich.
  Dokumente (auch PDF, Text, HTML) kommen zu den Dokumenten, sichere Fotos
  (Foto mit höchstens 200 Zeichen erkanntem Text) in die Mediathek, jeweils
  weiter wie eine Datei aus deren Inbox. Im Zweifel bleibt die gewählte
  Bibliothek.
- **Außerhalb der Inbox** bleibt jede Datei, wo der Nutzer sie abgelegt hat.
  Ein Bild in einem Dokumentordner bleibt dort und erscheint nicht in der
  Galerie.
- **Dokumentbilder in der Mediathek** (Kassenzettel aus der Kamerarolle,
  Screenshot einer Buchung) sind *offen* (Abschnitt 6.5): Paperlark gleicht sie
  mit den Ordnern ab, ordnet aber nie automatisch zu, sondern schlägt vor. Sie
  erscheinen unter „Nicht zugeordnet“. Annehmen verschiebt die Datei zu den
  Dokumenten in den gewählten Ordner (manuelle Mitgliedschaft); sie verlässt
  die Mediathek und erhält wie eine Inbox-Datei den Namensvorschlag aus
  Stufe 6. „Bleibt Foto“ ist eine Entscheidung
  des Nutzers über die Bibliothek; danach wird das Bild nicht mehr
  vorgeschlagen.

### 6.4 Lokale Synchronisation

Die App synchronisiert je einen ausgewählten lokalen Ordner für Dokumente und
für die Mediathek; sie übersetzt das in die Bibliothek (`library`) beim
Server, der keine Namen dieser Hauptordner kennt. Der Dokumentordner ist eine
Projektion des Archivs: Jede Mitgliedschaft eines Dokuments ist dort ein
Dateiname, alle Namen desselben Dokuments sind **Hardlinks** auf eine Datei.
Ein Dokument in drei Ordnern belegt also nur einmal Speicherplatz, und es gibt
kein „Original“ und keine „Verknüpfung“: Alle Namen sind gleichwertig.
Änderungen über einen Namen sind über alle sichtbar; eine Datei verschwindet
erst mit ihrem letzten Namen.

Beim Einrichten prüft die App, dass im gewählten Ordner Hardlinks
funktionieren und dass er nicht in einem Cloud-Sync-Ordner (Dropbox,
OneDrive, iCloud und ähnliche) liegt; andernfalls lehnt sie ihn ab. Die
Dokument-ID steht zusätzlich in den Metadaten der Datei (erweiterte
Attribute beziehungsweise Alternate Data Stream), damit die App Dokumente
auch nach Verschieben, Wiederherstellen oder Neuanlegen wiedererkennt.
Automatische Änderungen führt die App lokal aus; ihre eigenen Operationen
behandelt sie nicht erneut als Nutzeraktion.

| Aktion des Nutzers (in beliebigem Ordner) | Behandlung |
|---|---|
| Neue Datei in einen Ordner legen | Neues Dokument, manuelles Mitglied dieses Ordners. Die Pipeline läuft; passende weitere Ordner erhalten automatisch einen Namen derselben Datei. |
| Neue Datei in die Wurzel legen | Neues Dokument ohne Ordner; passt es zu einem Ordner, wird es dorthin einsortiert und verlässt die Wurzel. |
| Neue Datei in die Inbox legen | Verarbeitung, neuer Dateiname, Einsortierung in passende Ordner, sonst in die Wurzel; Fotos in die Mediathek nach Datum. |
| Datei bearbeiten und speichern | Neuer Inhalt desselben Dokuments; die Pipeline läuft erneut, auch der Ordnerabgleich. Speichert eine Anwendung durch Ersetzen der Datei, ist die Verbindung zu den übrigen Namen getrennt: Die App ersetzt sie durch Hardlinks auf die neue Version. |
| Datei in einem von mehreren Ordnern löschen | Die Mitgliedschaft dort wird abgelehnt; die übrigen Namen bleiben. |
| Letzten Namen einer Datei löschen | Das Dokument wird weich gelöscht und landet im Papierkorb der App, vorerst ohne Frist. Taucht die Datei wieder auf, etwa aus dem Papierkorb des Betriebssystems oder einem Backup, wird die Löschung anhand der Dokument-ID aufgehoben. |
| Datei umbenennen | Das Dokument wird umbenannt, in allen Ordnern. Ist der Name in einem Ordner belegt, erhält er dort „ (2)“. |
| Datei in einen anderen Ordner verschieben | Im Quellordner abgelehnt, im Zielordner manuell. Andere Ordner bleiben unberührt. |
| Foto in einen anderen Monatsordner der Mediathek verschieben | Das Aufnahmedatum wird korrigiert (gleicher Tag im Zielmonat, höchstens Monatsende). Ist der Name dort belegt, erhält es „ (2)“. Andere Ziele in der Mediathek sind ungültig; die App legt das Foto an seinen Platz zurück. |
| Datei zwischen Mediathek und Dokumentbereich verschieben | Die Bibliothek wechselt. In einem Dokumentordner wird die Datei manuelles Mitglied (in der Wurzel ohne Ordner); in einem Monatsordner der Mediathek wird sie ein Foto mit diesem Monat als Aufnahmedatum. Gleich wie „Vorschlag annehmen“ in der Web-App. |
| Datei kopieren | Gleicher Name und gleicher Inhalt: dasselbe Dokument, die Kopie wird zum Hardlink und manuelles Mitglied des Zielordners. Anderer Name (etwa „Kopie“): ein neues, unabhängiges Dokument; der Server speichert die Bytes trotzdem nur einmal. |
| Ordner anlegen | Die Ordnerpipeline füllt ihn mit passenden Dokumenten. |
| Ordner umbenennen | Derselbe Ordner mit neuer Definition; manuelle Mitglieder bleiben, automatische werden neu abgeglichen. |
| Ordner löschen | Ordner und seine Mitgliedschaften entfallen; Dokumente ohne weiteren Ordner kommen in den Papierkorb. Betrifft das viele Dokumente, fragt die App vorher. |
| Dieselbe Datei auf zwei Geräten vor dem Abgleich ändern | Die zuletzt beim Server eingetroffene Version gewinnt; die andere geht verloren, weil es keine Versionshistorie gibt. |
| Ordner nicht erreichbar, App lief nicht | Fehlende Dateien gelten nie als gelöscht; nur von der laufenden App beobachtete Löschungen zählen. |

Die Schnellsuche öffnet sich über ein konfigurierbares globales
Tastenkürzel, kombiniert Volltext, Bedeutungssuche und Merkmalsfilter und
öffnet Treffer direkt aus dem lokalen Ordner.

### 6.5 Lernen, Vorschläge und neue Ordner

Paperlark ordnet nur zu, was sicher passt; alles Unsichere wird ein Vorschlag
an den Nutzer. Jede Entscheidung des Nutzers ist eine manuelle oder
abgelehnte Mitgliedschaft und damit zugleich Lernmaterial. Es gibt keinen
weiteren Zustand für „angenommen“ oder „verworfen“.

- **Ordnerprofil:** Aus den manuellen Mitgliedern eines Ordners leitet
  Paperlark ab, was typischerweise darin liegt: häufige Partner,
  Dokumentarten und Tags. Das Profil wird bei jedem Abgleich aus den Daten
  berechnet, nicht gespeichert und nicht vom Modell geschrieben; es kann
  daher weder veralten noch sich an eigenen Fehlern hochschaukeln.
  Automatische Mitglieder zählen nicht, weil sie nicht bestätigt sind. Die
  Beschreibung des Nutzers bleibt unverändert und hat Vorrang; die App zeigt
  das Profil am Ordner an.
- **Zwei Stufen im Abgleich:** Ordner, die sicher passen, werden automatische
  Mitgliedschaften wie bisher. Ordner, die nur passen könnten, werden
  *Vorschläge* mit Begründung, höchstens fünf je Dokument. Für Vorschläge
  gelten dieselben Regeln wie für Zuordnungen: nur bekannte Ordner, je Zweig
  der unterste, keine abgelehnten und keine, in denen das Dokument schon
  liegt; ein Zweig mit sicherem Treffer erhält keinen Vorschlag.
- **Neuer Ordner als Vorschlag:** Passt kein Ordner sicher und ist der Inhalt
  nach Einschätzung des Modells ein neues Thema, schlägt es zusätzlich einen
  neuen Ordner vor: Name in der Sprache des Nutzers, optional unter einem
  bestehenden Ordner, mit Begründung. Offene Vorschläge für neue Ordner sieht
  das Modell beim nächsten Abgleich, damit gleiche Themen denselben Namen
  erhalten. Die Web-App fasst Dokumente mit demselben vorgeschlagenen Pfad
  zusammen; Annehmen legt den Ordner an und macht diese Dokumente zu
  manuellen Mitgliedern, danach füllt der Bibliotheksjob ihn wie jeden neuen
  Ordner. Verwerfen merkt sich den Pfad, damit er nicht erneut vorgeschlagen
  wird.
- **Offene Dokumente:** Offen ist, wohin noch niemand ein Dokument gestellt
  hat: ein Dokument in der Wurzel oder ein Dokumentbild in der Mediathek, das
  der Nutzer nicht als Foto bestätigt hat (Abschnitt 6.3). Nur offene
  Dokumente erhalten Vorschläge; automatisch zugeordnet wird nur innerhalb des
  Dokumentbereichs, aus der Mediathek wird ausschließlich vorgeschlagen. Die
  Web-App zeigt alle offenen Dokumente als „Nicht zugeordnet“ mit ihren
  Vorschlägen; einen Ordner „Unsortiert“ gibt es weiterhin nicht. Vorschläge gehören nicht zur lokalen
  Projektion; der Sync-Client sieht nur ihre Folgen, die Mitgliedschaften.
- **Vorschläge erledigen sich selbst:** Annehmen legt eine manuelle
  Mitgliedschaft an, Ablehnen eine abgelehnte. Sortiert der Nutzer die Datei
  lokal ein, entsteht ebenfalls eine manuelle Mitgliedschaft, und das Dokument
  ist nicht mehr offen. In jedem Fall verschwindet der Vorschlag, ohne gelöscht
  zu werden; der nächste Abgleich ersetzt die Vorschläge eines Dokuments
  vollständig.
- **Aktuell ist, was zum heutigen Ordnerstand passt:** Jeder Abgleich merkt
  sich, welchen Ordnerstand er gesehen hat, als zwei Fingerabdrücke: die
  *Definitionen* (Pfade und Beschreibungen) und das *Wissen* (Definitionen,
  Profile, Beispiele). Eine neue Version des Abgleichs-Prompts gleicht den
  Bestand nicht automatisch neu ab. Ein Dokument ist veraltet, wenn es
  noch nie oder mit anderem Inhalt abgeglichen wurde, wenn sich die
  Definitionen geändert haben, oder – nur wenn es offen ist – wenn sich das
  Wissen geändert hat. Abgelegte Dokumente gelten als entschieden, sonst würde jeder
  Lernschritt das ganze Archiv neu abgleichen. Fotos, die keine
  Dokumentbilder sind oder als Foto bestätigt wurden, werden nie abgeglichen. Eine Antwort des Modells wird
  nur übernommen, wenn sie zum Ordnerstand beim Speichern passt; sonst bleibt
  das Dokument veraltet und wird erneut abgeglichen. Es gibt keine
  Zeitstempel-Vergleiche und keine Jobs je Ordner.
- **Ein Job hält die Bibliothek aktuell:** Jede Änderung der Bibliothek stößt
  einen gebündelten Job an, der alle veralteten Dokumente abgleicht und danach
  die Ordnervorschläge erneuert. Er läuft nie doppelt; Änderungen während
  eines Laufs führen zu genau einem weiteren Lauf. Ist nichts veraltet, ruft
  er kein Modell auf. Weil die Beispiele die zuletzt abgelegten Dateien sind,
  ändert jede manuelle Ablage das Wissen und gleicht offene Dokumente neu ab.

### 6.6 Umsetzung

Bibliothek, Ordner, Mitgliedschaften und Änderungsfeed liegen in
`backend/paperlark/library/` und werden von API, Pipeline-Stufen und
Worker-Jobs gemeinsam genutzt:

- `knowledge.py`: Ordnerwissen (Pfade, Beschreibungen, Profile, Beispiele),
  Fingerabdrücke und die Auswahl veralteter Dokumente.
- `matching.py`: Prompt, Antwortschema, `choose` (Zweigregel, Vorschläge,
  neuer Ordner) und `apply` (einzige Stelle, die Abgleichsergebnisse
  speichert, und nur wenn Inhalt und Wissen noch stimmen).
- `suggestions.py`: Ersetzen, gefilterte Anzeige, neue Ordner annehmen oder
  verwerfen.
- `upkeep.py`: der gebündelte Job `library.match`.
- `documents.py`, `folders.py`, `changes.py`: Dokumente, Ordner, Feed.

Stufe 7 (`register_document`) legt das Dokument an, Stufe 8 (`match_folders`)
gleicht es mit derselben Logik ab wie der Job. Die frühere Ablage unter
„Partner/Jahr“ ist entfernt; damit abgelegte Entwicklungsdaten wurden nicht
migriert.

## 7. Suche und spätere Fragen

Indizierung und Suche haben getrennte Aufgaben:

- **Beim Import:** Original und möglichst vollständigen extrahierten Text mit
  Quellenbezug erhalten, allgemeine Metadaten speichern und Textabschnitte
  für Volltext- und Bedeutungssuche vorbereiten. Schlagwörter und
  Zusammenfassungen sind Ergänzungen, kein Ersatz für den Volltext.
- **Bei einer Anfrage:** Die Anfrage interpretieren, Kandidaten über Volltext
  und semantische Suche ermitteln, Ergebnisse zusammenführen und bei Bedarf
  durch ein Modell anhand der Fundstellen bewerten. Ein System-Prompt allein
  macht ungesehene Dokumente nicht auffindbar.
- **Darstellung:** Dokument und relevante Seite/Textstelle als Quelle
  verlinken; unsichere Zuordnungen und erkennbare Extraktionslücken anzeigen.
  Zusätzliche Filter können Datum, Art, Absender, Empfänger und Ordner nutzen.

Beispiel „alles Steuerrelevante“: Eine Handwerkerrechnung kann auch ohne das
Wort „Steuer“ relevant sein; die Beurteilung hängt teils vom persönlichen
Kontext ab. Deshalb breit nach Kandidaten suchen, Ergebnisse begründen und
Unsicherheit sichtbar machen. Weder OCR noch Ranking oder Modell garantieren
Vollständigkeit. Eine normale Top-k-Suche darf nicht als Nachweis ausgegeben
werden, wirklich *alle* Treffer gefunden zu haben; eine gründlichere Prüfung
kann umfangreicher und langsamer sein.

Vorgesehen sind PostgreSQL-Volltextsuche und pgvector sowie eine geeignete
Kombination der Treffer, etwa Reciprocal Rank Fusion. Details zu Modellen,
Indexierung, Schwellen und Qualität werden anhand von Tests entschieden.
Mehrsprachigkeit und exakte Suche nach Namen und Rechnungsnummern sind zu
berücksichtigen.

## 8. Modelle und Sicherheit

Langfristig können Text-, Vision- und Embedding-Modelle getrennt konfiguriert
werden. Heute ist ein Ollama-Endpunkt für das Vision-Modell konfiguriert.
Schnittstellen für andere Anbieter und gegebenenfalls OpenAI-kompatible
Endpunkte sind noch zu implementieren. Pro Ergebnis sollen Modell,
Prompt-/Extraktionsversion und Herkunft nachvollziehbar sein; bei einem
Embedding-Modellwechsel müssen betroffene Indizes neu aufgebaut werden können.

Dokumente und Modellantworten sind untrusted: strukturierte Ausgaben
validieren, Dokumentanweisungen nicht ausführen und Verarbeitung mit
Ressourcenlimits versehen. Keine Zugangsdaten, Modell-Prompts oder
Dokumentinhalte protokollieren. Cloud-Nutzung erfordert eine bewusste
Datenschutzentscheidung. Authentifizierung, Autorisierung, Backups,
Wiederherstellung und sicherer Fernzugriff sind vor produktiver Freigabe
umzusetzen; eine Ordnerstruktur ersetzt diese Maßnahmen nicht.

## 9. Spätere Ausbaustufen und offene Entscheidungen

Geplant sind zunächst Web-Upload und Serverfunktionen; die
plattformübergreifende App für Synchronisation und Suche folgt später. Weitere
mögliche Ausbaustufen sind zusätzliche Dokumentformate und Sichten nach
Merkmalen,
Foto-Ortssuche und Bild-Embeddings sowie Kalender- und Kontaktintegration.
Zeitpunkt und Umfang sind nicht festgelegt.

Vor den jeweiligen Implementierungen zu klären:

- Verfahren, Schwellen und Modell für den Ordnerabgleich sowie Vorschläge für
  erste Ordner bei leerem Archiv;
- Spätere Frist für den Papierkorb und Bereinigung nicht mehr benötigter
  Inhalte (vorerst unbegrenzt);
- Sidecar-/DB-Wiederherstellung und Behandlung mehrfacher Eingänge;
- OCR-Engine, unterstützte Formate und Qualitätsschwellen;
- Modellanbieter, Suchmodelle, Messverfahren und Grenzen gründlicher Suchen;
- Mehrbenutzer-, Datenschutz- und Berechtigungskonzept;
- Lizenz und Umfang optionaler Integrationen.
