# Paperlark

> Arbeitstitel. Status: lokaler Entwicklungsstack mit Upload und Hintergrundverarbeitung (Schritte 1–8); Suche und Authentifizierung sind noch geplant.

KI-gestütztes Dokumenten- und Fotoarchiv für zu Hause, Open Source.
Das folgende Zielbild enthält noch nicht implementierte Funktionen:

- Dateien per Web-Upload oder später über eine plattformübergreifende App einliefern, die einen lokalen Ordner synchronisiert und eine Schnellsuche per Tastenkürzel bietet
- Text und OCR, Beschreibung und Verschlagwortung mit einem **frei wählbaren Modell** (lokal oder Cloud, OpenAI-kompatibler Endpoint)
- **Alle Fotos** werden vom Vision-Modell beschrieben und sind danach per Text auffindbar
- **Selbstfüllende Ordner:** Der Nutzer legt Ordner an und benennt sie in seiner Sprache; Paperlark ordnet passende Dokumente automatisch zu, auch in mehrere Ordner, und lernt aus Korrekturen. Fotos liegen in einer Mediathek nach Datum mit Galerieansicht. Physisch werden alle Dateien gemeinsam nach Inhalts-Hash gespeichert
- Hybrid-Suche (Volltext und Bedeutung) in einer Weboberfläche
- Kalender und Kontakte folgen später

## Schnellstart (Entwicklung)

```bash
cp .env.example .env
# In .env POSTGRES_PASSWORD auf einen zufälligen Hex-Wert setzen,
# z. B. erzeugt mit: openssl rand -hex 32
docker compose up -d --build
# Oberfläche: http://localhost:8080
```

Docker und das Compose-Plugin müssen installiert und gestartet sein. Der
Healthcheck ist unter http://localhost:8080/api/health erreichbar. Zum Stoppen
`docker compose down` ausführen; Datenbank- und Modellvolume sowie `./data` bleiben erhalten.
Das Datenbankpasswort nach dem ersten Start nicht ohne Anpassung der bestehenden
Datenbank ändern.

Der aktuelle Stand hat noch keine Authentifizierung und ist nur für die lokale
Entwicklung gedacht. Der veröffentlichte Port ist nur über localhost
erreichbar. Den Stack nicht öffentlich erreichbar betreiben.

### Entwicklung mit automatischer Aktualisierung

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build --watch
```

Das Terminal bleibt geöffnet; `Ctrl+C` beendet den Stack. Änderungen im Python-Paket
werden synchronisiert und starten API und Worker neu. Änderungen am Frontend
oder an dessen Caddy-Konfiguration bauen den Proxy neu. Bei Änderungen an
Migrationen den Befehl neu starten, damit die API sie beim Start ausführt.
Mit `--profile local-ai-cpu` vor `up` startet zusätzlich Ollama.
PostgreSQL ist im Entwicklungsmodus unter `127.0.0.1:5435` erreichbar
(änderbar über `POSTGRES_PORT` in `.env`); Zugangsdaten stehen in `.env`.

Die API führt Datenbankmigrationen beim Start aus; der Worker wartet auf das
aktuelle Schema. Migrationen müssen mit bereits laufenden älteren Workern
kompatibel sein.
`/api/health` prüft, ob die API läuft; `/api/ready` prüft zusätzlich die
Datenbankverbindung. Der Worker verarbeitet interne PostgreSQL-Jobs mindestens
einmal; Handler müssen daher bei erneuter Ausführung idempotent sein.

### Upload und Verarbeitung

Mit `docker-compose.dev.yml` ist die API in der Oberfläche aktiviert. Die
Oberfläche hat vier Bereiche: **Documents** (Ordnerbaum, Inbox, Wurzel,
Papierkorb, Dokumentdetails), **Media library** (Galerie nach Monaten),
**Uploads** (Hochladen und Stufenergebnisse) und **Settings**. Eine
hochgeladene Datei wird dauerhaft gespeichert und als Job eingereiht; der
Worker führt alle Stufen der Reihe nach aus. Zur Entwicklung lässt sich jede
Stufe über **Run** auch einzeln starten. `receive_source`
prüft den Empfang; `identify_and_validate` erkennt Formate anhand ihres Inhalts,
prüft grundlegende Struktur und Limits und speichert das Ergebnis.
`hash_and_store_original` archiviert anschließend die unveränderten Bytes.
`extract_technical_data` liest technische Metadaten und erzeugt Vorschauen für
Bilder, PDFs und Unicode-Text einschließlich Markdown, CSV und HTML.
`extract_content` extrahiert den Text je Seite, bei Bildern und gescannten
PDF-Seiten über das Vision-Modell. `extract_facts` bestimmt Partner, Dokumentart,
Datum, Attribute, Tags und einen Dateinamen. `register_document` legt das
Dokument in seiner Bibliothek an: im genannten Ordner, in der Wurzel oder in
der Inbox. `match_folders` ordnet es allen passenden Ordnern zu.
`create_embeddings` bettet den Text abschnittsweise für die Bedeutungssuche ein.

Uploads sind auf 50 MiB begrenzt (`PIPELINE_UPLOAD_MAX_BYTES`). Die API übernimmt
den Rohdatenstrom vollständig und dauerhaft nach
`data/uploads/<upload-id>/source`. Alle Ergebnisse stehen ausschließlich in
PostgreSQL: `uploads` hält Originalname, Größe, deklarierten MIME-Typ und
Zustand je Upload, `step_runs` Status, Fehler und eine kleine
JSONB-Zusammenfassung je Stufe. Hash, Format, Archivpfad, technische Metadaten
und Vorschaupfad gehören zu den Originalbytes und stehen einmalig in
`contents`; bytegleiche Uploads verweisen über `uploads.content_id` darauf.
Das vollständige Datenmodell beschreibt die
[Architektur](docs/ARCHITECTURE.md#43-datenmodell). Es werden keine
JSON-Sidecars für diese Pipeline geschrieben. Originalnamen werden niemals als Speicherpfad verwendet.
Abgebrochene oder zu große Transfers werden verworfen und erzeugen keinen DB-Eintrag.
Abgeschlossene Uploads bleiben nach Neustarts erhalten; es gibt noch keine
automatische Bereinigung. Das unten beschriebene Reset-Skript entfernt alle
Upload-Datensätze und die Dateien unter `data/uploads` und `data/failed`.
Das Schema besteht aus einer einzigen initialen Migration (`20261222_0001`).
Eine Datenbank mit der früheren Migrationshistorie startet damit nicht; sie muss
einmalig verworfen werden, etwa mit
`docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'`
und anschließendem Neustart von `app`.

Die API bestätigt den Empfang erst nach dauerhaftem Speichern der Bytes und
erfolgreichem DB-Commit, der zugleich den Verarbeitungsjob einreiht. Schlägt die Registrierung fehl, meldet sie einen Fehler
und protokolliert die Upload-ID; bereits vollständig gespeicherte Bytes bleiben
zur sicheren manuellen Wiederherstellung erhalten. Dateisystem und PostgreSQL
bilden keine gemeinsame Transaktion.

Die API ist ohne Authentifizierung standardmäßig deaktiviert
(`DEV_API_ENABLED=false`); die Entwicklungs-Konfiguration schaltet sie
ein. Nur lokal verwenden, bis Authentifizierung existiert.

- `POST /api/uploads?filename=...&library=documents|photos`: rohe Dateibytes
  empfangen und den Job einreihen; Antwort enthält Upload-ID, Zustand und alle
  Stufen. Neue Dateien nennen immer ihre Bibliothek.
  - `folder=Pfad` (nur Dokumente): Die Datei liegt in diesem Ordner, fehlende
    Ordner werden angelegt; sie behält ihren Namen.
  - Ohne Ordner liegt ein Dokument in der Wurzel und behält seinen Namen; Fotos
    liegen nach Aufnahmedatum in der Mediathek.
  - `inbox=true`: Paperlark benennt die Datei (Vorschlag aus Stufe 6, Fotos
    als `JJJJ-MM-TT Beschreibung`) und sortiert sie ein; Dokumente ohne
    passenden Ordner landen in der Wurzel. Beide Inboxen ordnen nach Inhalt:
    PDF, Text, HTML und Bilder, die das Modell als Dokument einstuft (auch
    Screenshots von Dokumenten), werden Dokumente; Bilder, die es als Foto mit
    höchstens 200 Zeichen Text einstuft, kommen in die Mediathek; sonst bleibt
    die gewählte Bibliothek.
  - `modified_at` (ISO 8601, lokale Uhrzeit des Clients; ein Offset wird
    ignoriert): Änderungsdatum der Datei; datiert Fotos ohne Aufnahmedatum in
    den Bildmetadaten.
  - Updates nennen statt der Bibliothek `document_id&expected_revision` und
    ersetzen den Inhalt eines bekannten Dokuments, wenn dessen Revision noch
    stimmt; Name und Ordner bleiben, der Ordnerabgleich läuft erneut.
- `GET /api/uploads/{upload_id}`: Zustand und Ergebnis jeder Stufe;
  `GET /api/uploads/{upload_id}/preview` die Vorschau aus Stufe 4.
- `POST /api/uploads/{upload_id}/steps/{step}`: eine Stufe einzeln ausführen
  (Entwicklung).
- `GET`/`POST /api/folders`, `PATCH`/`DELETE /api/folders/{id}`,
  `GET /api/folders/{id}/documents`: Ordner anlegen, umbenennen, beschreiben,
  verschieben, löschen. Jede Änderung gleicht alle Dokumente neu ab. Die
  Liste enthält je Ordner das gelernte Profil (`profile`).
  Löschen verschiebt Dokumente, die in keinem anderen Ordner liegen, in den
  Papierkorb; ab elf betroffenen Dokumenten nur mit `confirm=true`.
- `GET /api/documents?open=true|inbox=true|trash=true`: `open` sind die nicht
  zugeordneten Dokumente (Wurzel und Dokumentbilder der Mediathek) mit ihren
  Vorschlägen (`suggestions`).
- `POST /api/documents/{id}/keep`: Bibliothek bestätigen, etwa ein
  Belegfoto bleibt in der Mediathek und wird nicht mehr vorgeschlagen.
- `GET /api/suggestions/new-folders`, `POST …/new-folders/accept`,
  `POST …/new-folders/dismiss` (Body `{"path": …}`): vorgeschlagene neue
  Ordner mit ihren Dokumenten; Annehmen legt den Ordner an und legt die
  Dokumente hinein, Verwerfen schlägt den Pfad nie wieder vor.
  `GET`/`PATCH`/`DELETE /api/documents/{id}`, `POST …/restore`,
  `PUT`/`DELETE /api/documents/{id}/folders/{folder_id}`, `…/download`,
  `…/preview`: Dokumente ansehen, umbenennen (in allen Ordnern), Fotos per
  `PATCH {"path": "JJJJ/JJJJ-MM"}` in einen anderen Monat verschieben (korrigiert
  das Aufnahmedatum), einem Ordner
  hinzufügen (ein Bild der Mediathek wechselt dabei zu den Dokumenten und
  erhält den Namensvorschlag) oder daraus entfernen bzw. einen Vorschlag
  ablehnen (dort nie wieder automatisch; der letzte Ordner verschiebt in den
  Papierkorb, mit `keep=true` in die Wurzel), löschen und wiederherstellen.
- `GET /api/media?after=…`, `GET /api/media/months`: Fotos neueste zuerst,
  seitenweise, und die Monate der Zeitleiste.
- `GET /api/snapshot`, `GET /api/changes?since=…`: konsistenter Ausgangsbestand
  und lückenloser Änderungsfeed für einen späteren Sync-Client; Fotos tragen
  ihren abgeleiteten Mediathek-Ordner als `path`.
- `GET`/`PUT /api/settings`: Sprache von Dateinamen, Tags und Begründungen
  und Beschreibung des Eigentümers.

Ändernde Anfragen benötigen den Header `X-Paperlark-Request: 1` (Schutz vor
Cross-Site-Anfragen an localhost); beim Upload kann
`Content-Type` den deklarierten MIME-Typ mitgeben. Die Erkennung nutzt den Inhalt;
ZIP-basierte Office-Dokumente werden anhand ihrer Dateiendung unterschieden.
Der deklarierte MIME-Typ ist dafür nicht maßgeblich.

Stufe 2 prüft PDF-Struktur (höchstens 200 Seiten, ohne Passworteingabe lesbar), die
unterstützten Bildformate (25 MiB, 32 Megapixel, primäres Bild) und UTF-8/UTF-16-Text
einschließlich HTML. TXT, Markdown und CSV bleiben bei nicht eindeutiger
Inhaltserkennung schlicht `text/plain`. Bei ZIP-Signatur werden DOCX, XLSX, PPTX,
ODT, ODS und ODP ausschließlich anhand der Dateiendung erkannt. Der Container
wird nicht geöffnet, geprüft oder entpackt; die Anzeige macht diese Einschränkung
ausdrücklich sichtbar. Inhaltsprüfung und Extraktion folgen erst mit den jeweiligen
Office-Extraktoren. Allgemeine Archive werden direkt abgewiesen.
Ein `/Encrypt`-Eintrag allein führt bei PDFs nicht zur Ablehnung: Entscheidend
ist, ob der Parser die Seiten ohne übergebenes Passwort lesen kann. Das
optionale Crypto-Backend von pypdf ist dafür mitinstalliert.

E-Mails, allgemeine Archive, leere, beschädigte, nicht unterstützte oder zu große
Eingaben erhalten sofort `failed` mit Fehlercode und Grund. Das gesamte
Upload-Verzeichnis wird unverändert und unter seiner UUID nach
`data/failed/uploads/<upload-id>/` verschoben. Wiederholte Aufrufe liefern dasselbe
Prüfergebnis; spätere Stufen sind bei Fehlern gesperrt. Schlägt die
Verschiebung fehl, bleibt das Original erhalten und der Transfer kann erneut
versucht werden. Es erfolgen weder Modellaufrufe noch automatische Retries.
Parser laufen derzeit im lokalen Testprozess, noch nicht in einer isolierten
Produktionsumgebung mit harten CPU-/Speicher-/Zeitlimits.

Stufe 3 berechnet SHA-256 und speichert das Original unter
`data/archive/<hash[:2]>/<hash>.original<extension>`. Bytegleiche Eingänge behalten eigene
Upload-Datensätze, teilen aber ein Original im Archiv, auch bei unterschiedlichen
Dateinamen oder Office-Format-Hinweisen. Ein vorhandenes Original wird vor
Wiederverwendung auf identische Bytes geprüft und niemals überschrieben.
Neue Dateien werden atomar veröffentlicht; parallele Eingänge desselben Inhalts
werden über eine gemeinsame Hash-Sperre koordiniert.

Hash, relativer Archivpfad und Größe stehen in `contents`, die Wiederverwendung
im Stufenergebnis.
Dateiarbeit läuft außerhalb der DB-Transaktion. Bei DB-Fehlern nach dem Speichern
kann ein erneuter Aufruf das bereits vorhandene Original übernehmen. Speicherfehler
bleiben sichtbar und wiederholbar; nachfolgende Stufen bleiben bis zum Erfolg gesperrt.
Die Upload-Datei bleibt vorerst zusätzlich erhalten: Ihre spätere Bereinigung
und logische Ablage sind noch nicht implementiert. Die Archivierung der Bytes
allein bedeutet noch keinen erfolgreichen Gesamtabschluss oder Fotoauftrag.

Stufe 4 liest das archivierte Original und prüft dessen Hash und Größe erneut.
Für Bilder erfasst sie Abmessungen, Farbmodus, Bildanzahl sowie vorhandene
EXIF-Ausrichtung und Aufnahmedatum. Die JPEG-Vorschau zeigt das erste Bild,
EXIF-korrigiert und höchstens 1600 × 1600 Pixel groß. Für PDFs werden Seitenzahl,
Seitengrößen in Punkten, Rotation und eingebettete Dokumentmetadaten gelesen;
die JPEG-Vorschau zeigt ausschließlich die erste Seite. PDFium übernimmt die
Rasterung, ohne OCR oder Textanalyse.

Für UTF-8- und BOM-markierten UTF-16-Text werden Kodierung, Zeichen-/Zeilenzahl,
Zeilenenden und die Dateiendung als unverbindlicher Hinweis gespeichert.
Markdown, CSV, JSON und HTML bleiben in diesem Schritt Text, ohne
formatspezifische Inhaltsanalyse. Die Vorschau enthält höchstens 4000 Zeichen
als UTF-8-Klartext; HTML oder Skripte werden nicht ausgeführt.
Vorschauen liegen unter `archive/<hash[:2]>/<hash>.technical-preview.jpg`
beziehungsweise `.txt` und werden atomar und ohne Überschreiben abgelegt.
Originale bleiben unverändert. Fehler werden persistiert und können erneut
versucht werden; Office-Extraktion bleibt ausdrücklich noch nicht implementiert.

Stufe 5 speichert den Inhalt je Seite in `content_pages`, zusammen mit der
Herkunft und gegebenenfalls dem Modell:

- **PDF:** Seiten mit Textebene liefern deren Text (`text_layer`); Bilder in
  solchen Seiten werden ignoriert. Seiten ohne Text werden mit höchstens
  2048 Pixeln Kantenlänge gerendert und einzeln an das Vision-Modell geschickt
  (`vision`).
- **Bilder:** ein Modellaufruf für das erste Bild, EXIF-korrigiert und
  höchstens 2048 Pixel groß; er liefert den sichtbaren Text in Originalsprache
  und eine kurze Beschreibung.
- **Text, Markdown, CSV:** der dekodierte Text ohne Modellaufruf (`plain`).
- **HTML:** der sichtbare Text ohne Skripte und Styles (`html`); nichts wird
  ausgeführt oder nachgeladen.

Text gehört zu den Originalbytes: Ein bytegleicher Upload übernimmt die
vorhandenen Seiten ohne erneuten Modellaufruf, sofern sie vom aktuellen
Vision-Modell stammen; ein erneuter Lauf desselben Uploads extrahiert neu. Der Text steht nicht im
Stufenergebnis. Modellaufrufe laufen im Worker und können auf der CPU mehrere
Minuten pro Seite dauern. Fehler werden mit Grund gespeichert; vorübergehende
(etwa ein nicht erreichbares Modell) wiederholt der Job, dauerhafte nicht. Office-Formate werden noch abgewiesen.
Der Vision-Aufruf entscheidet zugleich, ob ein Bild ein Dokument (Brief, Beleg,
Formular oder Screenshot davon) oder ein Foto ist; PDFs und Texte sind immer
Dokumente. Das Ergebnis steht in `contents.kind`.

Stufe 6 entwirft keine Ordnerstruktur, sondern bestimmt Merkmale. Unter
**Settings** in der Oberfläche stehen die Sprache der Dateinamen und **About us**, ein
Freitext darüber, wem das Archiv gehört; beides ist optional. Das Textmodell
(`TEXT_MODEL`) erhält in einem Aufruf den Prompt
`backend/paperlark/pipeline/prompts/facts.md` mit dieser Beschreibung, den
bekannten Partnern, allen Attribut-Keys mit Beschreibung, den häufigsten Tags
und höchstens 12 000 Zeichen Text. Es antwortet nach festem JSON-Schema:

- **Partner:** die andere Partei, bestehend per ID oder als neuer Name. Ein
  neuer Name, der einem bekannten Partner oder Alias entspricht, wird
  wiederverwendet.
- **Dokumentart und Datum:** Pflichtfelder im Antwortschema (die Dokumentart
  aus einer festen Liste), gespeichert als Attribute `document_type` und
  `document_date`. Das Datum bestimmt das Jahr im Ablageordner.
- **Weitere Attribute:** Key-Value-Paare. Keys kommen aus der gemeinsamen
  Registry `attribute_keys`: 20 allgemeine Grund-Keys nach Rolle, etwa
  `document_number`, `reference`, `account_number`, `subject`, `event`,
  `person`, `location`, `valid_until` oder `cancellation_deadline`, die vom
  Urlaubsfoto bis zum Vertrag passen; neue Keys braucht das Modell nur mit Beschreibung, Typ und
  Bezeichnung je Sprache. Datums- und Zahlenwerte werden zusätzlich typisiert
  gespeichert.
- **Tags:** bis zu fünf Themen, bestehende werden wiederverwendet.
- **Dateiname:** „Datum Partner Dokumentart Detail“ mit unterscheidendem
  Detail und der Endung des Originals.

Paperlark prüft die Antwort und fragt bei Ablehnung einmal mit Begründung neu
an. Attribute und Tags gehören zu den Originalbytes (`content_attributes`,
`content_tags`); Korrekturen durch Nutzer (`source = 'user'`) bleiben bei einer
neuen Extraktion erhalten. Auch der Partner gehört zu den Bytes
(`contents.partner_id`), ebenso der vorgeschlagene Dateiname
(`contents.proposed_filename`). Ein bytegleicher Upload übernimmt Partner,
Attribute, Tags und Dateinamen ohne Modellaufruf, wenn Modell und
Prompt-Version übereinstimmen (`contents.facts_model`,
`contents.facts_prompt_version`); ein erneuter Lauf desselben Uploads fragt das
Modell erneut. Fotos
erhalten ebenfalls Tags und Attribute aus ihrer Beschreibung; ihr
Namensvorschlag ist Aufnahmedatum plus kurze Beschreibung.

### Ordner und Ablage (Stufen 7 und 8)

Die Ordner gehören dem Nutzer; Paperlark benennt keine. `register_document`
legt jedes Upload einmal als Dokument an (wiederholte Ausführung findet
dasselbe Dokument wieder). Namen sind je Ordner, in der Wurzel und je
Fotomonat eindeutig; ein belegter Name erhält „ (2)“, „ (3)“ … vor der Endung.

`match_folders` gibt dem Textmodell alle Ordnerpfade mit Beschreibung,
gelerntem Profil (häufige Partner, Dokumentarten und Tags der von Hand
abgelegten Dokumente) und den zuletzt abgelegten Dateinamen sowie eine
Kurzfassung des Dokuments. Das Modell nennt Ordner, die sicher passen, und
solche, die passen könnten, jeweils mit Begründung in der eingestellten
Sprache; passt nichts sicher und ist das Thema neu, schlägt es einen neuen
Ordner vor. Paperlark behält je Zweig den untersten (`Auto/Versicherung`
statt `Auto`), lässt unbekannte Pfade weg und ändert nur automatische
Zuordnungen: sichere kommen hinzu, nicht mehr gewählte fallen weg. Mögliche
Ordner und neue Ordner werden Vorschläge für nicht zugeordnete Dokumente.
Manuelle Zuordnungen und abgelehnte Ordner bleiben unberührt. Bilder der
Mediathek, die das Modell als Dokument sieht, erhalten nur Vorschläge.

Jede Bibliotheksänderung stößt den gebündelten Job `library.match` an. Er
gleicht alle Dokumente ab, deren gespeicherter Fingerabdruck nicht mehr zum
Ordnerstand passt: alle nach geänderten Ordnerdefinitionen, nicht zugeordnete
auch nach Lernschritten. Antworten zu veraltetem Ordnerstand oder Inhalt
verwirft Paperlark. Der Job ist fortsetzbar und läuft nie doppelt.

### Embeddings (Stufe 9)

`create_embeddings` braucht nur den Text aus Stufe 5, nicht Fakten oder Ablage.
Der Text jeder Seite (bei Bildern samt Beschreibung) wird in Abschnitte von
höchstens 1500 Zeichen mit 200 Zeichen Überlappung geteilt, bevorzugt an
Absatz-, Zeilen- oder Satzenden. Ein Abschnitt reicht nie über eine
Seitengrenze. `EMBEDDING_MODEL` (Standard `qwen3-embedding:0.6b`, 1024
Dimensionen) bettet sie ein; Ergebnis ist `content_chunks` mit HNSW-Index für
Kosinus-Ähnlichkeit. Fakten wie Partner oder Dokumentart werden bewusst nicht
eingebettet; sie werden später direkt gefiltert. Bytegleiche Uploads übernehmen
Abschnitte desselben Modells; ohne Text wird die Stufe übersprungen
(`skipped`). Ein anderes Modell mit anderer Dimension braucht
eine neue Migration.

Jede Stufe ist eine Klasse unter `backend/paperlark/pipeline/steps/`; der Runner
`pipeline/runner.py` führt sie aus. Formatspezifische Erkennung, technische
Verarbeitung und Textextraktion liegen gemeinsam unter
`backend/paperlark/pipeline/formats/` in `image.py`, `pdf.py` und `text.py`.

### Lokale Entwicklungsdaten zurücksetzen

```bash
python3 scripts/reset_dev.py
```

**Achtung:** Nach Eingabe von `RESET` löscht das Skript alle Datensätze in
öffentlichen Datenbanktabellen außer der Alembic-Version, den mitgelieferten
Attribut-Keys und Extension-Tabellen sowie alle Inhalte von `data/archive`,
`data/failed` und `data/uploads` – einschließlich der Originaldateien.
Tabellenschema, `.env`,
andere Inhalte in `data` und das Modellvolume bleiben erhalten. Die
Compose-Datenbank muss laufen. Ein anderes konfiguriertes `DATA_PATH` oder
symbolische Links für die drei Datenordner werden abgelehnt.

API und Worker dürfen laufen; das Skript stoppt oder startet keine Container.
Ein laufender Worker kann während oder nach dem Reset wieder Daten schreiben.
Datenbank und Dateisystem werden nicht atomar gemeinsam zurückgesetzt; bei
Fehlern oder laufender Verarbeitung den Reset nach Ende der Verarbeitung bei
Bedarf erneut ausführen.

### Lokales Modell

Auf macOS lässt sich Ollama im CPU-Container starten:

```bash
docker compose --profile local-ai-cpu up -d
docker compose logs -f ollama-pull
docker compose exec ollama-cpu ollama run qwen3.5:9b
```

Der Dienst `ollama-pull` lädt standardmäßig das in Compose festgelegte Modell `qwen3.5:9b`
automatisch herunter. Der Download läuft beim Start im Hintergrund; seine Logs
zeigen Fortschritt und Fehler. Das Modell bleibt im Docker-Volume `models`
gespeichert. Auf dem Mac nutzt der Container die CPU, nicht die Apple-GPU;
insbesondere Bildverarbeitung kann daher langsam sein. Schritt 5 verwendet
Ollama über `http://ollama-cpu:11434`; `MODEL_URL` (früher `VISION_URL`, weiterhin
akzeptiert) ändert den Endpoint aller Modellaufrufe,
`VISION_MODEL` das Modell für Schritt 5, `TEXT_MODEL` das für Schritt 6 und
`EMBEDDING_MODEL` das für Schritt 8, jeweils für API und Worker. `ollama-pull`
lädt alle drei.

## Aufbau

```
backend/    FastAPI-App (API, WebDAV) und Worker (Pipeline), Python
frontend/   Svelte 5, Vite, TypeScript
deploy/     Proxy-Konfiguration
docs/       Architektur und Entscheidungen
```

Architektur und aktueller Stand stehen in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
die Umsetzungsschritte in [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md).

## Lizenz

Noch offen (AGPL-3.0 oder Apache-2.0, siehe Architektur, offene Punkte).
