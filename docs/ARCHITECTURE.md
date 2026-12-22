# Architektur: Paperlark

> Architekturentwurf für ein KI-gestütztes Dokumenten- und Fotoarchiv zu Hause.
> Der Abschnitt „Aktueller Stand“ beschreibt Implementiertes; alle weiteren
> Abschnitte beschreiben das Ziel oder ausdrücklich offene Entscheidungen.
> Die umsetzbaren Schritte stehen im [Implementierungsplan](IMPLEMENTATION.md).

## 1. Ziel und Grundsätze

Dokumente und Fotos gelangen per Web-Upload oder künftig über einen
Desktop-Client in die Hintergrundverarbeitung und werden mit möglichst wenig manueller Arbeit
abgelegt. Eine Oberfläche zeigt den Verarbeitungsstand, Einsortierungen,
nötige Freigaben und das Archiv. Ein eigener Desktop-Client soll später lokale
Dateien synchronisieren und eine Schnellsuche anbieten. Volltext- und
Bedeutungssuche sowie Fragen mit überprüfbaren Quellen sind vorgesehen.

- **Zuhause zuerst:** Docker Compose, PostgreSQL und optional lokale Modelle;
  keine verpflichtende externe Suche oder zusätzliche Queue.
- **Originalbytes erhalten:** Im Hash-Archiv gespeicherte Inhalte sind
  unveränderlich. Eingänge werden erst nach erfolgreicher, überprüfter
  Archivierung aus dem Upload-Bereich entfernt. Eine Nutzerbearbeitung ersetzt den
  aktuellen Inhalt; Versionshistorie ist nicht vorgesehen.
- **Generisch erfassen, später spezifisch suchen:** Die Indizierung soll keine
  vollständige Liste zukünftiger Fragen oder Kategorien voraussetzen.
- **Automatisieren, aber nichts Ungeprüftes erfinden:** Das Modell schlägt eine
  Ablage für neue Dateien vor. Die Grenze zwischen automatischer Anlage und
  erforderlicher Bestätigung neuer Ordner ist noch festzulegen; Fehler und
  Unsicherheit sind sichtbar.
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
- Die einfache Oberfläche zeigt Jobs und den Pipeline-Tester.
- Dokumentenverarbeitung einschließlich PDF und Dokument-OCR sowie Suche,
  Freigaben, automatische Dokumentordner, produktiver Web-Upload, Desktop-Client und
  Authentifizierung sind **noch nicht implementiert**. Das PostgreSQL-Image
  enthält pgvector; daraus folgt nicht, dass Vektorsuche bereits eingerichtet
  ist.
- Ein isolierter, standardmäßig deaktivierter Upload-Tester ist über API und
  Oberfläche verfügbar. Er speichert begrenzte Uploads dauerhaft unter
  `data/uploads/<upload-id>/` und prüft deren Empfangsreferenz mit der ersten
  Pipeline-Stufe. Stufe 2 erkennt und validiert Formate mit begrenzten
  Strukturprüfungen, persistiert das Ergebnis und verschiebt abgelehnte Uploads
  unmittelbar und idempotent nach `data/failed/uploads/<upload-id>/`.
  Stufe 3 speichert unveränderte Originalbytes in der gemeinsamen Hash-Ablage
  und verwendet geprüfte bytegleiche Originale erneut. Upload-Dateien bleiben
  bis zur späteren Integration erhalten.
  Stufe 4 liest technische Bild-, PDF- und Textmetadaten und erzeugt begrenzte
  JPEG- beziehungsweise Klartextvorschauen neben dem Archivoriginal, ohne OCR
  oder Modellaufrufe. Formatspezifische Funktionen aller implementierten Stufen
  liegen zusammen in `pipeline/formats/image.py`, `pdf.py` und `text.py`;
  Stufenkoordination und Speicherung bleiben gemeinsam.
  Ergebnisse liegen im Datenmodell aus Abschnitt 4.3: `uploads`,
  `step_runs` und `contents`, nicht in JSON-Sidecars. Stufe 5 speichert Text je
  Seite in `content_pages`: PDF-Textebene direkt, Bilder und PDF-Seiten ohne
  Textebene über einen Vision-Modellaufruf je Seite, Text und HTML dekodiert.
  Bytegleiche Uploads übernehmen vorhandenen Text. Derselbe Vision-Aufruf
  unterscheidet bei Bildern Dokument und Foto (`contents.kind`). Stufe 6 lässt
  mit einem Textmodell Partner, Dokumentart, Datum, Attribute und Tags sowie
  einen Dateinamen bestimmen; Stufe 7 legt neue Dateien einmalig unter
  „Partner/Jahr“ ab. Stufe 8 bettet Textabschnitte je Seite für die
  Bedeutungssuche ein; die Stufen laufen noch nicht im Worker.
  Die reine Simulation verarbeitet weiterhin keine Dateien.

Details zur lokalen Nutzung stehen in der [README](../README.md).

## 3. Dienste und Datenfluss

```text
Web-Upload / später Desktop-Client über API
             |
             v
      Worker + Job-Queue <---- PostgreSQL
        |       |                  ^
        |       +---- Modell(e)    |
        v                          |
      Archiv                  API / Frontend
```

Die API stellt Status, Archiv, Suche und später Freigaben bereit. Der Worker
übernimmt langlaufende Verarbeitung, Extraktion, Indexierung und Ablage. Teure
Modellaufrufe laufen außerhalb offener Datenbanktransaktionen.

| Dienst | Aufgabe |
|---|---|
| `proxy` | lokale Oberfläche und Weiterleitung an die API |
| `app` | FastAPI, Migrationen und fachliche Schnittstellen |
| `worker` | Quelladapter, Pipeline und Hintergrundjobs |
| `db` | PostgreSQL, Job-Queue und künftige Fachdaten und Suchindizes |
| `ollama-cpu` | optionales lokales Modell |

Heute verarbeitet keine Komponente Dateien vollständig; der neue Web-Upload
ist ein isolierter Entwicklungstester für die Pipeline. Ein
eigener Desktop-Client soll später lokale Dateien über die API synchronisieren.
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

### 4.2 Fachliche Ordner und lokale Sichten

Der fachliche Ordnerbaum liegt in der Datenbank. Das Hash-Archiv bildet diese
Struktur nicht ab. Ein Dokument hat einen Hauptablageort und kann über
Metadaten oder spätere zusätzliche Sichten gefunden werden. Bereits
einsortierte Dateien verschiebt Paperlark nicht eigenständig erneut;
Nutzer-Verschiebungen aktualisieren die Zuordnung. Ein späterer Desktop-Client
soll den fachlichen Baum in einem ausgewählten lokalen Bereich synchronisieren.
Merkmale, abgeleitete Ansichten und Freigaben sind in Abschnitt 6 beschrieben.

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
(`20261222_0011_embeddings.py`). Tabellen für spätere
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
- **Merkmale und Ort sind getrennt.** Merkmale des Modells hängen am Inhalt
  und dürfen sich durch neue Extraktion ändern. Der Ort eines Dokuments wird
  einmal festgelegt und gespeichert; nur Nutzer verschieben oder benennen um.
- **Text gehört nicht in JSONB.** Seitentext steht in `content_pages.text`;
  eine generierte `tsvector`-Spalte mit GIN-Index ersetzt eine eigene
  Indexierungsstufe. JSONB bleibt formatabhängigen technischen Daten,
  Attribut-Bezeichnungen und Stufenzusammenfassungen vorbehalten.
- Empfänger, Absender, Tags und Dokumenttyp werden nicht gesondert
  gespeichert: Sie dienen nur der Ablageentscheidung und bleiben im Volltext
  auffindbar.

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
| `documents` | Art, fester Ordner (relativ zur Wurzel der Art) und Dateiname, eindeutig je Ordner; aktueller Inhalt, Revision | 7 |
| `content_attributes` | Attribute je Inhalt einschließlich Dokumentart, Datum, Betrag und Währung, zusätzlich als Datum oder Zahl; Herkunft Modell oder Nutzer | 6 |
| `content_tags` | Tags je Inhalt | 6 |
| `content_chunks` | Textabschnitte je Seite mit Embedding (`vector(1024)`, HNSW-Index für Kosinus) und Modell | 8 |

Bewusst noch nicht modelliert: Ablageregeln, Quellordner-Zuordnungen des
Desktop-Clients, Löschen/Papierkorb und die Übernahme alter Fotodaten. Sie
lassen sich additiv ergänzen. Die Datenbank ist maßgeblich; Sidecars werden
für die neue Pipeline nicht geschrieben, ein Wiederherstellungsvertrag ist
noch festzulegen.

## 5. Eingang und Verarbeitung

Die neue Pipeline nimmt ausschließlich dauerhaft abgeschlossene API-Uploads
entgegen, zunächst aus dem Web und später vom eigenen Desktop-Client.
Der Upload-Endpunkt garantiert die vollständige, unveränderliche Bereitstellung;
die Pipeline benötigt weder Server-Watching noch Stabilitätswartezeit. Bei der
späteren lokalen Synchronisation dürfen Offline-Quellen und unvollständige
Scans keine Löschungen auslösen.

### 5.1 Generische Zielpipeline

Der vollständige Stufenablauf und seine Abhängigkeiten stehen im
[Implementierungsplan](IMPLEMENTATION.md#zielablauf-und-abhängigkeiten).
Kurzfassung: abgeschlossenen Upload annehmen, MIME-Typ und Format erkennen, Inhalt
prüfen, hashen und im Archiv sichern; anschließend technische Daten,
Vorschauen und Text abhängig vom Format extrahieren. Für neue Dateien liest
ein Modellaufruf Partner, Merkmale und einen Dateinamen aus dem Text; danach
wird die Datei ohne Freigabe einmalig im Serverbaum einsortiert. Der
Volltextindex entsteht automatisch aus dem gespeicherten Text;
optionale Embeddings laufen als eigene Stufe. Nicht anwendbare Stufen werden
mit Grund übersprungen.

Import, Eingabestand, Stufenausführung und technischer Job besitzen getrennte
Zustände. Wiederholungen und verlorene Leases dürfen keine überholten
Ergebnisse übernehmen. Bei einer Bearbeitung am bekannten Pfad bleibt derselbe
logische Eintrag bestehen; Analyse und Index werden aktualisiert, ohne die
Datei erneut zu verschieben. Identische Eingänge können Inhalte teilen.
Eine verbesserte OCR oder ein Modellwechsel kann eine erneute Extraktion
beziehungsweise Indexierung erfordern; vorhandener Text soll dafür nach
Möglichkeit wiederverwendet werden.

Die Formatprioritäten, Extraktionsverfahren und Limits sind in
[Schritt 1.2](IMPLEMENTATION.md#12-dateiformate-und-textextraktion-festlegen--erledigt)
festgehalten. E-Mails mit Anhängen und allgemeine Archivdateien sollen nach
sicherer Erkennung unmittelbar unverändert nach `failed` gelangen, ohne
Modellaufruf oder ausgeschöpfte Retries. ZIP-basierte Dokumentformate und
eingebettetes ZUGFeRD-Rechnungs-XML sind davon zu unterscheiden. Der
Upload-Tester setzt dies in Stufe 2 bereits um.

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

## 6. Automatische Ordner und Freigaben

### 6.1 Merkmale statt entworfener Ordner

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

Stufe 7 legt eine neue Datei einmalig ab: „Partner/Jahr“ für Dokumente,
„Jahr“ ohne Partner, „Mediathek/Jahr“ für Fotos. Der Ort wird gespeichert,
damit spätere Änderungen an Merkmalen keine Datei verschieben; das gilt
besonders für den Desktop-Client, der diesen Baum synchronisiert. Eine
Freigabe ist nicht nötig, weil kein Modell Ordner entwirft. Weitere Ansichten
nach Tag, Dokumentart oder Attribut sind möglich, ohne Dateien umzuziehen.

`settings.language` bestimmt die Sprache der Dateinamen und Tags,
`settings.profile` beschreibt frei, wem das Archiv gehört. Beides ist
optional. Eigennamen von Partnern werden nicht übersetzt; Attribut-Keys haben
Bezeichnungen je Sprache, Dokumentarten übersetzt das Frontend.

### 6.2 Einsortieren

Jede neue Datei wird einmalig einsortiert, auch wenn der Desktop-Client sie in
einem eigenen Ordner hochlädt; der Quellordner ist nur Kontext. Belegte Namen
erhalten „ (2)“, „ (3)“ … vor der Endung. Bekannte Dateien behalten Ordner und
Namen; eine Bearbeitung ersetzt nur den Inhalt desselben Dokuments. Modellfehler
dürfen nicht als Erfolg ausgegeben werden. Es gibt keinen `unsorted`-Ordner.

Die Einsortierung wird angezeigt und kann korrigiert werden. Bereits einsortierte Dateien werden
später nicht eigenständig verschoben; Korrekturen und Nutzer-Verschiebungen
bleiben erhalten. Ein späterer Desktop-Client soll die Einsortierung lokal
nachvollziehen. Korrekturen können eine ausdrücklich zu bestätigende Regel
vorschlagen, werden aber nicht unbemerkt zu einer Regel.

Der Ablauf benötigt einen dauerhaften Operationsplan und sichere Wiederaufnahme:
DB und Dateisystem sind nicht gemeinsam transaktional. Traversal, Symlinks,
Kollisionen, konkurrierende Vorgänge und zwischenzeitlich geänderte Dateien
dürfen nicht zum Überschreiben oder Verlust von Daten führen. Nötige
Freigaben oder Konflikte dürfen keine Worker-Lease belegen. Bei der späteren
Synchronisation dürfen eigene Operationen keine Ereignisschleife auslösen.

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

Geplant sind zunächst Web-Upload und Serverfunktionen; ein eigener
Desktop-Client für Synchronisation und Suche folgt später. Weitere mögliche
Ausbaustufen sind zusätzliche Dokumentformate und virtuelle Sichten,
Foto-Ortssuche und Bild-Embeddings sowie Kalender- und Kontaktintegration.
Zeitpunkt und Umfang sind nicht festgelegt.

Vor den jeweiligen Implementierungen zu klären:

- Sidecar-/DB-Wiederherstellung und Behandlung mehrfacher Eingänge;
- OCR-Engine, unterstützte Formate und Qualitätsschwellen;
- Modellanbieter, Suchmodelle, Messverfahren und Grenzen gründlicher Suchen;
- Mehrbenutzer-, Datenschutz- und Berechtigungskonzept;
- Lizenz und Umfang optionaler Integrationen.
