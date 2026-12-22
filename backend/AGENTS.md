# Backend-Regeln

- API und Worker sind getrennte Prozesse im selben Python-Paket und Image.
- HTTP-Router und Job-Handler bleiben schlank; gemeinsame Fachlogik gehört weder
  in den Router noch in die Worker-Schleife.
- Konfiguration kommt aus Umgebungsvariablen und wird zentral validiert. Keine
  Zugangsdaten, Dokumentinhalte oder Modell-Prompts protokollieren.
- Datenbankänderungen erfolgen über versionierte Alembic-Migrationen. Die API
  führt sie beim Start vor der Annahme von Anfragen aus; der Worker wartet auf
  das aktuelle Schema. Migrationen bei gleichzeitig laufenden älteren Workern
  müssen rückwärtskompatibel sein.
- PostgreSQL ist die Job-Queue. Jobs atomar mit `FOR UPDATE SKIP LOCKED`
  reservieren; Reservierungen müssen ablaufen und erneuert werden können.
- Jobs können mehrfach ausgeführt werden. Handler und ihre externen
  Seiteneffekte müssen idempotent sein; abgelaufene Worker dürfen keine
  Ergebnisse oder Fehler mehr als aktuelle Arbeit abschließen.
- Originale und abgeleitete Dateien liegen gemeinsam unter
  `data/archive/<erste-zwei-Hashzeichen>/`. Die Datenbank ist maßgeblich; die
  neue Pipeline schreibt keine JSON-Sidecars.
- Was sich allein aus den Bytes ableitet (technische Daten, Text, Suchindex,
  Embeddings), hängt an `contents` und wird je Hash nur einmal erzeugt;
  Ordner, Dateiname und Nutzerentscheidungen gehören zu `documents`. Der
  Ordner wird bei der Ablage einmal gespeichert und nie aus Merkmalen neu
  abgeleitet; bekannte Dokumente verschiebt nur der Nutzer.
  Bytegleiche Uploads erhalten eigene `uploads`-Zeilen, ohne das Original
  erneut zu speichern.
- Extrahierten Text in `content_pages.text` speichern, nicht in JSONB. JSONB nur
  für formatabhängige Daten, Bezeichnungen und kleine Stufenzusammenfassungen;
  Merkmale gehören in `content_attributes` und `content_tags`, Partner und
  Dateiname an das Dokument.
- Formatspezifische Logik aller Stufen gehört nach `pipeline/formats/<format>.py`;
  Modellaufrufe laufen über `pipeline/vision.py`.
- Eingangsdateien erst nach erfolgreicher Verarbeitung und überprüfter
  Archivierung entfernen. Nach ausgeschöpften Versuchen fehlgeschlagene Dateien
  ohne Überschreiben nach `data/failed` verschieben; veränderte Dateien erhalten.
- Langlaufende Verarbeitung und externe Modellaufrufe gehören nicht in eine
  offene Datenbanktransaktion. Fehler und Wiederholungen müssen sichtbar und
  begrenzt sein.
- `/api/health` bleibt ein einfacher Liveness-Check; `/api/ready` prüft die
  Datenbankverbindung. Keine nicht authentifizierten produktiven Aktionen
  hinzufügen.
- Neue Funktionen mit gezielten Tests abdecken. Datenbanktests nur gegen eine
  isolierte Testdatenbank ausführen, niemals gegen vorhandene Nutzerdaten.
