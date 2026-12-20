# Architektur: Paperlark

> Arbeitstitel. KI-gestütztes Dokumenten- und Fotoarchiv für zu Hause, Open Source.
> Status: Entwurf v0.1. Dieses Dokument hält die bisherigen Entscheidungen fest und markiert offene Punkte.

## 1. Ziel

Dateien (Scans, PDFs, Office-Dokumente, Fotos) werden einfach in eine Inbox geworfen, zum Beispiel automatisch per FolderSync vom Smartphone. Das System liest sie, beschreibt und verschlagwortet sie mit einem frei wählbaren LLM, legt sie in einer automatisch erzeugten, vom Nutzer anpassbaren Ordnerstruktur ab und macht alles über eine Weboberfläche per Volltext- und Bedeutungssuche auffindbar.

**Nicht-Ziele der ersten Version:** Bearbeiten von Dokumenten im Browser, Gesichtserkennung, Mehrmandantenbetrieb für viele Haushalte, Kalender und Kontakte (Phase 3).

## 2. Grundprinzipien

1. **Zuhause zuerst.** Ein `docker compose up` genügt. Wenige Container, keine Redis-, Elasticsearch- oder Kubernetes-Pflicht.
2. **Eigenes Modell.** Jeder verbindet seinen eigenen OpenAI-kompatiblen Endpoint (lokal oder Cloud). Optional liefert ein Compose-Profil ein lokales Modell mit.
3. **Dateien sind unveränderlich, die Ordnerstruktur ist virtuell.** Originale liegen flach und nach Inhalts-Hash benannt. Pfade, Titel und Ordner stehen in der Datenbank und lassen sich beliebig umbauen.
4. **Das Archiv ist ohne uns rekonstruierbar.** Neben jeder Datei liegt eine Sidecar-JSON mit allen Metadaten. Ein Export-Befehl erzeugt eine echte, lesbare Ordnerstruktur.
5. **LLM-Ausgaben sind nicht vertrauenswürdig.** Alles, was aus Dokumentinhalt oder Modellantwort kommt, wird validiert, bereinigt und hat keine Rechte.
6. **Nichts geht verloren, nichts wird geraten.** Unsichere Zuordnungen landen in einer Prüf-Warteschlange. Löschen heißt Papierkorb.

## 3. Überblick

```
 Smartphone (FolderSync)  Scanner-App  Browser
          │ WebDAV          │ WebDAV      │ HTTPS
          ▼                 ▼             ▼
      ┌────────────────────────────────────────┐
      │ proxy (Caddy): TLS, Frontend-Dateien,  │
      │ /api → app, /dav → app                 │
      └───────────────────┬────────────────────┘
                          ▼
      ┌─────────────┐   ┌──────────────────────┐
      │ app         │──▶│ db                   │
      │ FastAPI,    │   │ Postgres + pgvector  │
      │ WebDAV      │   └──────────▲───────────┘
      └──────┬──────┘              │
             │ Dateien       ┌─────┴───────┐     ┌──────────────────────┐
             ▼               │ worker (×N) │────▶│ Modell-Endpoints     │
      /data/inbox            │ Pipeline    │     │ (Text, Vision,       │
      /data/store            └─────────────┘     │ Embedding)           │
                                                 └──────────────────────┘
 Optionale Profile:  local-ai (Ollama)   embed-sidecar (CLIP/SigLIP)
                     converter (LibreOffice, Phase 2)   radicale (Phase 3)
```

| Dienst | Aufgabe | Pflicht |
|---|---|---|
| `proxy` | TLS, statisches Frontend, Weiterleitung | ja (kann man ersetzen) |
| `app` | REST-API, WebDAV-Server, Authentifizierung | ja |
| `worker` | Verarbeitung der Aufträge, skalierbar | ja |
| `db` | Postgres mit `pgvector`, enthält auch die Job-Queue | ja |
| `ollama` | lokales Modell (Profil `local-ai`) | nein |

`app` und `worker` sind dasselbe Image mit unterschiedlichem Startbefehl. Lange Modellaufrufe blockieren so nie die Oberfläche.

## 4. Ablage und Datenmodell

### 4.1 Dateisystem

```
/data
├── inbox/                 Einwurf (WebDAV, schreibend, Unterordner: dokumente/, fotos/)
└── store/
    └── ab/cd/<sha256>.<ext>          Original, nie verändert
        ab/cd/<sha256>.json           Sidecar: Eigenschaften des Dokuments (Titel, Tags, Beschreibung, folder_id ...)
        ab/cd/<sha256>.thumb.webp     Abgeleitet, neu erzeugbar
        ab/cd/<sha256>.preview.*      Abgeleitet (z. B. JPEG aus HEIC)
```

Der Ordnerbaum liegt gesammelt in `store/folders.json` (ID, Elternordner, Name). Die Sidecars enthalten nur die `folder_id`, nicht den Pfad: Einen Ordner umbenennen oder verschieben ändert so eine einzige Datei, ein Dokument verschieben eine einzige Sidecar. Im Betrieb ist die Datenbank die Quelle der Wahrheit, ein Hintergrundjob schreibt die Sidecars und `folders.json` nach (Markierung „geändert“ in der DB, atomar per Temp-Datei und Umbenennen). `rebuild` baut die DB aus Sidecars und `folders.json` neu auf, `verify` meldet Abweichungen.

Der Hash dient zugleich der Duplikaterkennung. Abgeleitete Dateien sind Cache und dürfen jederzeit gelöscht werden.

### 4.2 Tabellen (Skizze)

| Tabelle | Inhalt |
|---|---|
| `users`, `app_passwords` | Nutzer; Geräte-Passwörter mit Pfadbeschränkung (z. B. nur `/inbox`, nur Schreiben) |
| `documents` | id, sha256, Originalname, MIME, Größe, Art (`document`/`photo`/`screenshot`), Titel, Datum, `folder_id`, Status, Konfidenz |
| `folders` | id, parent_id, name (Baum nur in der DB, auch leere Ordner) |
| `folder_history` | Änderungsprotokoll für Rückgängig |
| `entities` | kontrolliertes Vokabular: Kategorien, Absender (mit Aliasen) |
| `tags`, `document_tags` | freie Schlagwörter |
| `text_content` | extrahierter Volltext, `tsvector` mit deutscher und englischer Konfiguration |
| `chunks` | Textabschnitte mit Embedding (`vector`) und Modell-ID |
| `photo_meta` | EXIF-Felder, Ort, Kurz- und Langbeschreibung, sichtbarer Text |
| `model_runs` | welches Modell und welche Prompt-Version welches Ergebnis erzeugt hat |
| `rules` | Zuordnungsregeln (strukturiert, ohne LLM ausführbar) |
| `jobs` | Queue (`SELECT ... FOR UPDATE SKIP LOCKED`), Priorität, Versuche, Fehler |

## 5. Eingang

**Kern ist ein überwachter Ordner `/data/inbox`.** Alles, was dort vollständig ankommt, wird verarbeitet. Adapter füllen den Ordner:

- **WebDAV** (Phase 1): FolderSync, PhotoSync, rclone, Scanner-Apps. Eigener Dateisystem-Provider im `app`-Dienst.
- **HTTP-Upload-API** (Phase 1): für die Weboberfläche und Kurzbefehle.
- **SMB/FTP-Zusatzcontainer, E-Mail-Eingang** (später): als optionale Profile, schreiben nur in die Inbox.

Hinweise für FolderSync:

- Modus „nur hochladen“ (kein Zwei-Wege-Sync). Die Inbox ist ein Einwurf, nach der Verarbeitung wird die Datei dort entfernt.
- Zwei Ordnerpaare: `/inbox/dokumente` und `/inbox/fotos`. Der Ordner ist ein Hinweis für die Klassifizierung, nicht die einzige Quelle.
- **Unfertige Uploads:** Verarbeitung erst, wenn der WebDAV-Upload abgeschlossen ist (Hook am Ende des PUT, ersatzweise stabile Größe und Zeit).
- Wiederholte Uploads sind harmlos (Hash).
- Das Aufnahmedatum kommt aus EXIF, nicht aus dem Dateizeitstempel.
- Remote-Zugriff: HTTPS über Domain oder VPN (WireGuard, Tailscale). Das Projekt gibt Empfehlungen, bringt aber kein VPN mit.

## 6. Verarbeitung

### 6.1 Dokumente

1. Hash berechnen, Duplikate zusammenführen.
2. Typ erkennen (MIME, Inhalt), Art klassifizieren (Dokument, Foto, Screenshot).
3. Text gewinnen:
   - PDF mit Textlayer: Text direkt.
   - Gescannte PDFs und Bilder von Dokumenten: OCR (klassisch, z. B. Tesseract/docTR) mit Rückfall auf das Vision-Modell bei schlechter Qualität.
   - **Office (DOCX, XLSX, PPTX, ODT/ODS/ODP):** Textextraktion per Python-Bibliothek, nicht per LibreOffice. Layout und Diagramme gehen verloren, für die Suche reicht der Text.
   - Alte Formate (.doc, .xls, .ppt): in v1 nicht unterstützt (Phase 2 mit Konverter).
4. LLM-Extraktion mit festem JSON-Schema: Titel, Dokumenttyp, Absender, Datum, Betrag/Fristen, Zusammenfassung, Tags.
5. Chunking, Embeddings, Speichern in `text_content` und `chunks`.
6. Einordnung in die Ordnerstruktur (Abschnitt 8).
7. Sidecar-JSON schreiben, Inbox-Datei entfernen.

### 6.2 Fotos

1. HEIC und ähnliche Formate nach JPEG wandeln (`libheif`), auf etwa 1024 px verkleinern.
2. EXIF lesen: Zeit, Kamera, GPS. GPS wird offline zu einem Ortsnamen aufgelöst.
3. **Jedes Foto geht durch das Vision-Modell**, mit EXIF-Kontext (Datum, Ort) im Prompt. Ausgabe als JSON: Kurzbeschreibung, ausführliche Beschreibung, Tags, sichtbarer Text, Personenanzahl. Sprache nach Nutzereinstellung.
4. Perceptual Hash gegen Beinahe-Duplikate.
5. Optional: Bild-Embedding (CLIP/SigLIP, ONNX) für die direkte Bildsuche.
6. Ordner aus Zeit- und Ortsclustern, ohne LLM (Beispiel `Fotos/2026/2026-07 Lissabon`).

Ergebnisse speichern Modell und Prompt-Version und lassen sich gezielt neu erzeugen. Ohne konfiguriertes Vision-Modell bleibt das Foto „ausstehend“ und ist über EXIF auffindbar.

**Aufwand:** Ein lokales Vision-Modell braucht je nach Hardware mehrere Sekunden pro Bild. Große Importe laufen daher im Hintergrund mit Priorität für neue Uploads, einstellbarem Tempo und Fortschrittsanzeige. Gezielte „Privat“-Ordner können vom Modell ausgenommen werden (wichtig bei Cloud-Endpoints).

## 7. Modelle

Vier getrennte **Slots**, jeder mit eigenem Endpoint, Schlüssel und Modellnamen (OpenAI-kompatible API):

| Slot | Aufgabe |
|---|---|
| Text | Extraktion, Zuordnung, Fragen beantworten |
| Vision | Fotobeschreibung, schwieriges OCR |
| Embedding | Textsuche |
| Bild-Embedding (optional) | direkte Bildsuche |

Die Embedding-Modell-ID wird pro Vektor gespeichert. Ein Modellwechsel startet gezielt eine Neuindizierung. Das Profil `local-ai` liefert Ollama mit GPU-Durchreichung (Nvidia über das NVIDIA Container Toolkit; AMD und Apple Silicon siehe Doku). Auf Apple Silicon läuft Ollama direkt auf dem Host und der Stack verweist per `host.docker.internal` darauf. Ohne GPU sind Vision-Modelle sehr langsam, dann empfiehlt sich ein Endpoint auf einem anderen Rechner im Netz.

## 8. Ordnerstruktur (virtuell)

- Ordner sind ein Baum in der DB. Umbenennen, Verschieben und komplette Neuordnung ändern nur Datenbankzeilen und sind über `folder_history` umkehrbar.
- **Kontrolliertes Vokabular:** Kategorien und Absender stehen in `entities`. Die LLM wählt vorhandene Einträge oder schlägt neue vor, die normalisiert und per Ähnlichkeit mit bestehenden abgeglichen werden („Deutsche Telekom AG“ → „Telekom“). Startliste: Finanzen, Versicherung, Gesundheit, Wohnen, Steuern, Fahrzeug, Arbeit, Persönlich, Sonstiges.
- **Zuordnung** über eine Pfadvorlage, zum Beispiel `{kategorie}/{jahr}/{absender}`. Für das jeweils neue Dokument werden die ähnlichsten bereits abgelegten Dokumente samt Ordner als Beispiele in den Prompt gegeben, damit die Ablage konsistent bleibt.
- **Einflussstufen:** (0) Standardvorlage, (1) Voreinstellung wählen, (2) Vorlage bearbeiten, (3) Regeln in Alltagssprache, von der LLM in eine feste Regel übersetzt und vor dem Speichern bestätigt, (4) Korrekturen als Lernsignal („Soll daraus eine Regel werden?“).
- **Prüf-Warteschlange** bei geringer Sicherheit. Zu Beginn mit hoher Schwelle, solange der Bestand klein ist.
- **Neuordnung** nur als Vorschlag mit Vorher/Nachher-Ansicht.
- **Bereinigung** aller aus Inhalten stammenden Namen: erlaubte Zeichen, keine `..`, Längenlimit, Kollisionen per Zähler. Der Originalname bleibt in den Metadaten.

## 9. WebDAV-Archiv

Der `app`-Dienst liefert den Ordnerbaum aus der DB als WebDAV-Dateisystem (eigener Provider, z. B. über WsgiDAV).

- **Hauptstruktur (beschreibbar):** Verschieben, Umbenennen und Ordner anlegen im Datei-Manager ändern nur die DB. Löschen bedeutet Papierkorb.
- **Zusätzliche Sichten (nur lesbar):** nach Jahr, nach Absender, nach Ort, aus Vorlagen berechnet. Dasselbe Dokument erscheint mehrfach, ohne Kopien.
- ETag aus dem Hash, Größe aus der DB, damit auch große Verzeichnisse schnell bleiben.
- Permalinks laufen über die Dokument-ID, nicht über den Pfad.

## 10. Suche

Hybrid: Volltext (Postgres `tsvector`) und Vektorsuche (`pgvector`), zusammengeführt per Reciprocal Rank Fusion. Reine Embedding-Suche findet Rechnungsnummern und Eigennamen schlecht. Filter nach Zeit, Typ, Absender, Ordner, Tags. Für Fotos zusätzlich Ort und optional Bild-Embedding. Später: Fragen beantworten mit Quellenangaben.

## 11. Sicherheit

- **Prompt Injection:** Dokumente und Bilder können Anweisungen enthalten. Die Extraktion läuft ohne Werkzeuge und mit striktem Ausgabeschema, die Ausgabe wird validiert.
- **Pfad- und Dateinamen** aus Inhalten werden bereinigt (Abschnitt 8).
- **Zugangsdaten:** Nutzer-Login (später OIDC), pro Gerät ein App-Passwort mit minimalen Rechten. HTTPS Pflicht.
- **Datenschutz bei Cloud-Modellen:** deutlicher Hinweis bei der Einrichtung, Ausnahmen für „Privat“-Ordner.
- **Parser für fremde Dateien** laufen im Worker mit Zeit- und Speicherlimits (Zip-Bomben, riesige Bilder).
- **Backup:** nächtlicher `pg_dump` ins Datenvolume. Dazu die Sidecar-JSONs als zweite Absicherung.

## 12. Frontend

Svelte 5, Vite, TypeScript. Reine Single-Page-App ohne serverseitiges Rendern, als statischer Build vom Proxy ausgeliefert. Bausteine nach Bedarf: PDF.js für die PDF-Vorschau, eine virtualisierte Liste (z. B. TanStack Virtual) für das Fotoraster, `svelte-dnd-action` für Drag-and-Drop im Ordnerbaum, Bits UI/shadcn-svelte für Grundkomponenten. Sollte später Routing oder Server-Logik nötig werden, lässt sich das Projekt auf SvelteKit (statischer Adapter) heben.

Ansichten: Suche, Dokumentenliste, Fotoraster (virtualisiert), Ordnerbaum mit Drag-and-Drop, Vorschau (PDF, Bild, Video, Textansicht für Office), Prüf-Warteschlange, Einstellungen (Modell-Slots, Regeln, Geräte-Passwörter), Verarbeitungsstatus.

## 13. Roadmap

| Phase | Inhalt |
|---|---|
| **0** | Repo, Compose-Stack, Postgres-Schema, Auth, Healthchecks |
| **1** | WebDAV-Inbox, Dokument-Pipeline (Text, OCR, Office), Hybrid-Suche, Basis-Oberfläche |
| **2** | Foto-Pipeline mit Vision-Modell, virtuelle Ordner und Regeln, WebDAV-Archiv, Prüf-Warteschlange, Profil `local-ai` |
| **3** | Konverter-Profil (Vorschau und Altformate), Bild-Embeddings, Fragen mit Quellen, Kalender und Kontakte (Radicale, Verknüpfung mit Dokumenten), SMB/E-Mail-Adapter |

## 14. Offene Punkte

- Projektname und Lizenz (AGPL schützt vor Cloud-Forks, MIT/Apache erleichtert Verbreitung)
- Auswahl der OCR-Engine und der Standard-Modelle pro Hardware-Klasse (Doku-Tabelle, wird gepflegt statt fest eingebaut)
- Pfadvorlagen-Sprache und Regelformat
- Mehrbenutzer: gemeinsame Ordner und Rechte (das Datenmodell sieht `user_id` von Anfang an vor)
- Genaues Verhalten bei Konflikten, wenn der Nutzer per WebDAV ein Dokument verschiebt, während eine Neuordnung läuft
