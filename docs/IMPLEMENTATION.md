# Implementierungsplan

Dieser Plan ergänzt die [Architektur](ARCHITECTURE.md). Die Schritte sind
bewusst einzeln umsetzbar; ihre Nummerierung beschreibt die empfohlene
Reihenfolge. Pro Schritt sind Ergebnis und überprüfbare Abnahme angegeben.
Das Ziel sind ein Server mit gemeinsamer Hash-Ablage, selbstfüllenden Ordnern
des Nutzers und einer Mediathek nach Datum sowie eine Weboberfläche. Eine
plattformübergreifende App soll später einen lokalen Ordner synchronisieren
und eine Schnellsuche anbieten. WebDAV ist dafür nicht vorgesehen.

## Ausgangspunkt

Vorhanden sind Compose, API und Worker, automatische Migrationen,
PostgreSQL-Job-Queue, die Hash-Ablage, das vollständige Datenmodell und eine
einfache Oberfläche. Selbstfüllende Ordner, Mediathek und Suche fehlen. Die frühere
Inbox-Fotopipeline ist entfernt. Der Upload reiht einen Job ein, den der
Worker durch alle acht Stufen führt; Authentifizierung, Verschieben und
lokale Synchronisation sind noch nicht implementiert.
Selbstfüllende Ordner, Inbox, Mediathek nach Datum, Dokumentoperationen und
Änderungsfeed sind umgesetzt ([Architektur 6](ARCHITECTURE.md#6-selbstfüllende-ordner-und-mediathek)).

**Für alle Schritte:** die Funktion der Fotoverarbeitung erhalten; Migrationen
mit laufenden älteren Workern kompatibel halten;
Inhalte, Zugangsdaten und Prompts nicht protokollieren; Modell- und
Dateisystemfehler sichtbar machen. Datenbanktests ausschließlich gegen eine
isolierte Testdatenbank ausführen. Bis zur sicheren Integration neue
Dokumentverarbeitung bei Bedarf hinter einer standardmäßig deaktivierten
Funktionseinstellung entwickeln.

Die datumsbasierte Fotoablage wurde durch die Hash-Ablage ersetzt. Für
vorhandene lokale Entwicklungsdaten gibt es keine Migration oder
Rückwärtskompatibilität; bestehende Daten nicht ohne ausdrückliche Freigabe
löschen. Tests für die Zielstruktur verwenden isolierte Testdaten.

## Zielablauf und Abhängigkeiten

Die neue Pipeline erhält ausschließlich abgeschlossene API-Uploads aus dem Web
oder später der App. Die Ordnerstruktur gehört dem Nutzer: Ordner sind
Fragen, die Paperlark mit passenden Dokumenten füllt, auch mehrfach; Fotos
liegen in einer Mediathek nach Datum
([Architektur 6](ARCHITECTURE.md#6-selbstfüllende-ordner-und-mediathek)).
Eine Inhaltsänderung aktualisiert dasselbe Dokument, ohne zweite Datei und
ohne Versionshistorie, und lässt die Pipeline erneut laufen.

Für neue und geänderte Dateien gilt ein gemeinsamer, zustandsbehafteter
Pipeline-Rahmen. Formate können einzelne Stufen mit dokumentiertem Grund
überspringen; ein Fehler ist kein Skip. Abhängigkeiten statt einer starren
Reihenfolge erlauben unabhängige Schritte:

1. Einen abgeschlossenen Upload anhand seiner serverseitigen Empfangsreferenz
   annehmen: gespeicherte Datei und Größe prüfen sowie Neuanlage von einem
   bedingten Update unterscheiden. Keine Dateisystemüberwachung oder Wartezeit.
2. Deklarierten und erkannten MIME-Typ, Format und Dateigröße bestimmen;
   Inhalt, Lesbarkeit und Ressourcenlimits prüfen.
3. Originalbytes hashen, Duplikate erkennen und sicher in der Hash-Ablage
   speichern. Den logischen Eintrag und den konkreten Eingang getrennt halten.
4. Technische Struktur und Metadaten lesen; gegebenenfalls Vorschauen und
   andere benötigte Repräsentationen erzeugen.
5. Inhalt je Seite extrahieren: PDF-Textebene verwenden, Seiten ohne
   Textebene und Bilder mit einem Vision-Modellaufruf transkribieren (bei
   Bildern zusätzlich beschreiben), Text und HTML direkt dekodieren. Bilder in
   PDFs mit Textebene werden ignoriert. Herkunft und Modell festhalten.
6. Mit einem Modellaufruf Partner, Dokumentart, Datum, Attribute, Tags und
   einen Dateinamensvorschlag aus dem gekürzten Text bestimmen.
7. Das Dokument registrieren: im genannten Ordner, in der Wurzel, in der
   Inbox (mit Namensvorschlag) oder als Foto in der Mediathek nach Datum.
8. Dokumente mit allen Ordnern abgleichen und automatische Mitgliedschaften
   anlegen oder entfernen; manuelle und abgelehnte bleiben unberührt.
9. Embeddings erzeugen und indizieren.

Neue und umbenannte Ordner durchlaufen eine eigene **Ordnerpipeline**, die
alle Dokumente mit dem Ordner abgleicht. Beide Richtungen verwenden dasselbe
Verfahren.

Der Volltextindex ist keine eigene Stufe: Er entsteht als generierte Spalte
aus dem gespeicherten Seitentext. Das zugehörige Datenmodell beschreibt die
[Architektur](ARCHITECTURE.md#43-datenmodell).

Importstatus, Verarbeitungslauf und Stufenstatus sowie technische Jobs werden
getrennt geführt. Ein Job kann vor dem Ermitteln einer Datei-ID existieren;
Warten auf Nutzerentscheidungen belegt weder Lease noch Retry. Ergebnisse und Folgejobs werden
transaktional übernommen, während Dateisystem- und Modellarbeit außerhalb
langer Datenbanktransaktionen bleibt. Wiederholung, Lease-Verlust,
Inhaltsänderung und Absturz dürfen keine veralteten Ergebnisse oder
doppelten Einträge erzeugen.

**Reihenfolge:** Schritt 2 erweitert das bestehende Datenmodell, Schritt 2.1
schafft das Pipeline-Grundgerüst. Nach der bereits vorhandenen Hash-Ablage
(Schritt 3) folgen Quellen und Web-Upload (4 und 4.1). Extraktion und
Metadaten (5–6) sind umgesetzt. Selbstfüllende Ordner (7), Dokumentoperationen
und Mediathek (9) sowie die Oberfläche (10) sind Voraussetzungen der
integrierten Inbetriebnahme (11). Volltext (12) und Bedeutungssuche (13) gewinnen an
Gewicht, weil Suche statt einer vorgegebenen Struktur das Wiederfinden trägt.
Die App (16) ist keine Voraussetzung für die Nutzung von Server und Web.

## Quellen, Ereignisse und Server-API

Die neue Pipeline erhält serverseitig dauerhaft abgeschlossene API-Uploads.
Der Upload-Endpunkt muss unvollständige Übertragungen ausschließen und die
Bytes unveränderlich unter einer serverbestimmten Empfangsreferenz bereitstellen.
Erst danach darf Verarbeitung eingereiht werden; die Lücke zwischen Speicherung
und DB/Queue muss wiederaufnehmbar sein. Die frühere Inbox ist entfernt.
Empfang eines Uploads ist
noch kein erfolgreicher Pipelineabschluss.

| Ereignis/Operation | Bedeutung |
|---|---|
| Datei empfangen | Bytes sicher übernehmen; ein neues Dokument anlegen, manuelles Mitglied des Ordners, in dem es liegt, und verarbeiten. |
| Datei geändert | Neuer Inhalt desselben Dokuments; die Pipeline läuft erneut. Bei gleichzeitigen Änderungen gewinnt die zuletzt beim Server eingetroffene. |
| Datei umbenannt | Das Dokument heißt in allen Ordnern gleich. |
| Datei verschoben, kopiert oder in einem Ordner gelöscht | Mitgliedschaften ändern: Verschieben lehnt die Quelle ab und macht das Ziel manuell; eine Kopie mit gleichem Namen und Inhalt ist eine weitere Mitgliedschaft, sonst ein neues Dokument; Löschen lehnt die Mitgliedschaft ab. |
| Letzter Name gelöscht | Das Dokument weich löschen; ein Wiederauftauchen hebt die Löschung auf. |
| Ordner angelegt, umbenannt oder gelöscht | Ordnerpipeline starten beziehungsweise Ordner und Mitgliedschaften entfernen; Dokumente ohne weiteren Ordner kommen in den Papierkorb. |
| Automatische Mitgliedschaft geändert | Die App legt den Namen lokal an oder entfernt ihn, ohne das als Nutzeraktion zu werten. |
| Quelle nicht erreichbar / Scan unvollständig | Technischen Fehler sichtbar machen; aus unvollständigen Beobachtungen keine Löschungen ableiten. |

Den vollständigen Fallkatalog mit allen Aktionen beschreibt die
[Architektur](ARCHITECTURE.md#64-lokale-synchronisation).

Die **öffentliche Server-API** soll Upload, Lesen/Download, Ordner,
Mitgliedschaften, Umbenennen, Löschen und Wiederherstellen sowie Status für
Web und App bereitstellen. Endpunktnamen und genaue Antwortformate sind noch zu
entwerfen. Uploads werden vor einer Erfolgsmeldung dauerhaft übernommen;
Analyse und Einsortierung können anschließend asynchron laufen. Mutationen
benötigen stabile IDs und Eingabestands-/Revisionsprüfungen, damit ein alter
Client neuere Änderungen nicht überschreibt. Wiederholte Anfragen müssen
über einen Idempotenzvertrag sicher behandelbar sein.

Die API soll auch für einen späteren eigenen Client nutzbar sein. Für echten
Sync werden zusätzlich ein konsistenter Ausgangsbestand, ein fortsetzbarer
Änderungsabgleich inklusive Löschungen und Umzügen sowie Regeln für
gleichzeitige und Offline-Änderungen benötigt. Deren konkretes Protokoll wird
in Schritt 16 entworfen; die bloße Web-API ist noch kein fertiger
Sync-Vertrag. WebDAV ist nicht vorgesehen.

## 1. Wiederherstellung und Presets vorbereiten — teilweise erledigt

- Die gemeinsame Zielstruktur aus der Architektur zugrunde legen:
  `archive/<erste-zwei-Hashzeichen>/<vollständiger-Hash>.original.<endung>`.
  Fotos und Dokumente haben keine getrennten physischen Archivwurzeln;
  fachliche Ordner liegen zunächst auf dem Server.
- Festgelegt: Die Datenbank ist maßgeblich; die Sidecar bewahrt technische
  Daten und das ursprüngliche Analyseergebnis. Der Wiederherstellungsbefehl,
  die Synchronisierung späterer Änderungen und der Umgang mit Abweichungen
  bleiben zu implementieren.
- Vorgegebene Ordnerstrukturen und Freigaberegeln entfallen: Ordner legt der
  Nutzer an, Paperlark füllt sie (Schritt 7).

**Abnahme:** Entscheidungen und offene Grenzen sind in der Architektur
festgehalten. Kein `unsorted`-Ordner (nicht zuordenbare Dokumente liegen in
der Wurzel) und keine verpflichtende Personenliste werden eingeführt.

## 1.1 Ordner-Presets vorbereiten — verworfen

Presets mit Ordnerbäumen und später als Klartext-Richtlinien wurden umgesetzt
und wieder entfernt: Ein kleines Modell konnte daraus keine verlässliche
Struktur entwerfen. Ersetzt durch Merkmale und selbstfüllende Ordner des
Nutzers; siehe
Architektur, Abschnitt 6.

## 1.2 Dateiformate und Textextraktion festlegen — erledigt

Die folgende Reihenfolge ist die Zielplanung, keine Aussage über bereits
implementierte Extraktoren. Neue Dateitypen werden erst bei erfolgreicher
Integration und Tests freigegeben. Die vorhandene Fotoverarbeitung bleibt
erhalten.

| Priorität | Formate | Extraktion und Grenzen |
|---|---|---|
| 1 | PDF einschließlich PDF/A | Textlayer pro Seite mit Seitenbezug auslesen; bildbasierte oder unzureichend lesbare Seiten zusätzlich per OCR behandeln. Bei gemischten PDFs Verfahren und Qualität pro Seite festhalten. Tabellen, mehrspaltiges Layout und Lesereihenfolge können unvollständig sein. |
| 1 | Bereits unterstützte Bilder: JPEG/MPO, PNG, HEIC/HEIF, WebP, TIFF, GIF, BMP | Bisherige Fotopipeline und Vision-Analyse beibehalten; für Dokumentbilder und Scans OCR ergänzen. Bild-/Seitenbezug und behandelte Frames festhalten. Weitere Seiten oder Frames nicht stillschweigend als verarbeitet ausgeben. |
| 1 | TXT, Markdown, CSV, HTML | Text und erkennbare Struktur direkt extrahieren: bei CSV Zeilen und Spalten, bei HTML lesbaren Text und Struktur ohne Skripte oder externe Ressourcen. Kodierung und gegebenenfalls CSV-Dialekt nachvollziehbar bestimmen; bei Unsicherheit sichtbar kennzeichnen statt Text zu erfinden. |
| 2 | OOXML: DOCX, XLSX, PPTX; OpenDocument: ODT, ODS, ODP | Formatbewusste Extraktoren für Absätze/Tabellen, Tabellenblätter/Zellen beziehungsweise Folien verwenden; Bilder bei Bedarf separat per OCR behandeln. Blatt-/Folien- und soweit möglich Abschnittsbezug speichern. Formeln, Notizen, eingebettete Objekte und Layout können unvollständig sein und müssen als solche erkennbar bleiben. |
| 2 | XRechnung und ZUGFeRD/Factur-X | XRechnung-XML anhand von Struktur/Profil erkennen und UBL- oder CII-Felder strukturiert lesen. Bei ZUGFeRD PDF-Seiten und die eingebettete Rechnungs-XML getrennt auswerten und verknüpfen. XML gegen externe Entitäten absichern; Extraktion allein behauptet weder Normkonformität noch Übereinstimmung von PDF und XML. Versionierte Validierung und Abweichungen sichtbar machen. |
| 3 | Ältere Microsoft-Formate DOC, XLS, PPT; ältere OpenOffice-Formate; RTF | Formatbewusste Extraktion beziehungsweise isolierte Konvertierung prüfen und nach Testkorpus freigeben. Struktur-, Layout- und Zeichensatzverluste sichtbar halten; Makros niemals ausführen. |
| 3 | Apple Pages, Numbers und Keynote | Machbarkeit je Formatgeneration und Inhalt mit repräsentativen Dateien prüfen. Erst nach nachweisbarer Text- und Strukturgewinnung freigeben; eine extrahierte Vorschau allein ist kein vollständiger Text. Für neuere iWork-Generationen ist z. B. die Textgewinnung mit Apache Tika laut dessen Dokumentation eingeschränkt. |

E-Mails einschließlich ihrer Anhänge (z. B. EML, MSG, MBOX) sowie
allgemeine Archivdateien (z. B. ZIP, 7z, RAR, TAR und komprimierte
Tar-Varianten) werden vorerst **nicht verarbeitet**: Nach abgeschlossener
Eingangsprüfung unmittelbar als nicht unterstützt nach `failed`, ohne
Modellaufruf, Entpacken oder Retry-Ausschöpfung. Das Original bleibt
unverändert; Grund und Zustand werden sichtbar. Der sichere Transfer muss
idempotent und kollisionsfrei sein; bei Transferfehler oder veränderter Quelle
bleibt die Datei erhalten und der Fehler sichtbar. Für spätere Web-Uploads
gilt derselbe serverseitige Failed-Zustand und eine sichere Ablage im
`failed`-Bereich; die lokale Quelldatei wird nicht gelöscht.

Die Erkennung nutzt den Inhalt; der deklarierte MIME-Typ ist nur ein Hinweis.
ZIP-basierte Dokumentformate wie DOCX und ODT sind **keine allgemeinen
ZIP-Archive** für diese Regel. Bei ZIP-Signatur werden sie vorerst allein anhand
der Dateiendung unterschieden, ohne den Container zu öffnen. Dies ist keine
Inhaltsvalidierung; die gehört zu den späteren Office-Extraktoren.
Das Rechnungs-XML einer
ZUGFeRD-Datei ist Bestandteil des Rechnungsextraktors, kein allgemeiner
E-Mail-Anhang oder Archivimport; sonstige eingebettete Dateien werden zunächst
nicht als eigene Eingänge verarbeitet.

**Qualität und Ressourcen:** Pro Stufe und Teilbereich `vollständig`,
`teilweise`, `fehlgeschlagen` oder `nicht anwendbar` samt Grund, Verfahren,
Version und Quellenbezug speichern. „Vollständig“ bezieht sich nur auf den
erklärten Umfang; OCR- oder Modelltext ist nicht garantiert korrekt. Leere,
beschädigte, verschlüsselte und nicht unterstützte Eingaben sowie Limit- und
Timeout-Überschreitungen sichtbar behandeln, ohne Erfolg vorzutäuschen.
Für die Dokumentpipeline zunächst höchstens 50 MiB Eingabe, 200 PDF-Seiten,
32 Megapixel je gerendertem Bild und 300 Sekunden Gesamtzeit pro
Extraktionslauf vorsehen. Gepackte Dokumentcontainer zusätzlich auf 4.096
Einträge und 512 MiB insgesamt entpackte Daten begrenzen; vor und während
des Lesens prüfen. Bereits geltende Fotolimits bleiben unverändert. Limits
erfordern Tests und können vor Aktivierung anhand realistischer Testdaten
angepasst werden. Parser und Konverter isolieren, Netzwerk-/Dateizugriff
beschränken und Skripte, Makros und externe Referenzen nicht ausführen.

**Abnahme:** Formatumfang, Reihenfolge, Extraktionsstrategie und Grenzen sind
festgelegt. Tests der späteren Implementierung prüfen insbesondere PDF mit
Text/OCR, strukturierte Office-Dateien, unvollständige Extraktion, E-Mail und
Archiv direkt in `failed` sowie die Unterscheidung ZIP/DOCX/ODT. Bis zu deren
Umsetzung gilt das bisherige Verhalten; die Dokumentpipeline wird erst nach
sicherer Integration aktiviert.

Referenzen: [Apache Tika: Formate und iWork-Grenzen](https://tika.apache.org/docs/4.3.x/formats.html),
[KoSIT: XRechnung](https://xeinkauf.de/xrechnung/),
[FeRD: ZUGFeRD/Factur-X](https://www.ferd-net.de/fileadmin/user_upload/FeRD/f%C3%BCr_FeRD-Meldungen/20251204_ZUGFeRD_2.4_Factur-X_1.08_Meldung_DE.pdf).

## 2. Datei-, Inhalts- und Quellenmodell erweitern — Grundlage erledigt

Umgesetzt als einzige initiale Migration mit dem in der
[Architektur](ARCHITECTURE.md#43-datenmodell) beschriebenen Datenmodell:
`contents` trennt Originalbytes von `documents`, `uploads` und `step_runs`
bilden Eingänge und Pipelinefortschritt ab. Die alten Tabellen `files` und
`file_imports` der Fotopipeline entfallen; alte Fotodaten werden nicht
übernommen. Die folgenden Anforderungen bleiben für die Umsetzung der
späteren Stufen maßgeblich.

- Logischen Dateieintrag mit stabiler ID und aktuellem Inhalt von
  inhaltsadressiertem Objekt trennen: identische Bytes können von mehreren
  Einträgen geteilt werden; der Hash ist nicht die fachliche Identität.
- Pro Inhaltsobjekt Hash, Größe, erkannten MIME-Typ, erkanntes Format,
  Archiv-Endung und Speicherzustand halten; Erkennung und Herkunft
  versionierbar machen. Formatabhängige technische Metadaten gehören in JSONB
  oder geeignete Fachtabellen, nicht alle Suchfelder pauschal in JSONB.
- Den logischen Eintrag mit aktueller Inhaltsreferenz, fachlichem Ablageort,
  Erstellungs-/Änderungszeit und einem Verweis auf den aktuellen Lauf
  ausstatten. Ursprünglicher Name und deklarierter MIME-Typ gehören zum
  jeweiligen Eingang, nicht pauschal zu gemeinsam genutzten Bytes.
- Quelle und einzelne Beobachtung/Import mit Quell-ID, relativem Pfad,
  Originalname, gegebenenfalls deklariertem MIME-Typ, Fingerabdruck,
  Zeitpunkten, Status und Fehlercode abbilden. Quelleinträge können vor Hash-
  und Dateierkennung existieren. Stabile Quell-IDs nutzen, wo verfügbar.
- Den aktuellen logischen Eintrag bei Änderung am bekannten Pfad auf den
  neuen Inhalt umstellen; Mehrfacheingänge und identische Inhalte bleiben
  unterscheidbar. Keine Benutzer-Versionshistorie einführen. Alte, nicht mehr
  referenzierte Inhalte erst nach sicherer Übernahme und mit einer sicheren
  Bereinigungsstrategie entfernen; geteilte Inhalte nicht löschen.
- Mehrere Empfänger und Themen sowie fachlichen Ordner und optionale weitere
  Zuordnungen vorsehen. Speicherstatus, Quellstatus und Pipelinefortschritt
  nicht in einem widersprüchlichen Statusfeld zusammenfassen.
- Schema additiv und kompatibel mit älteren Workern migrieren; bestehende
  Fotoeinträge, IDs, Importe, Sidecars und Lesepfade ausdrücklich übernehmen.
  Keine bestehenden Daten ohne Freigabe löschen.

**Abnahme:** Zwei logische Dateien können Bytes teilen; eine Bearbeitung am
bekannten Pfad aktualisiert denselben Eintrag ohne zusätzliche sichtbare Datei.
Das Umschalten ist absturzsicher, und ein verbliebener Verweis schützt geteilte
Bytes vor Bereinigung. Foto-Regressions- und Migrationstests laufen isoliert.

## 2.1 Mehrstufiges Pipeline- und Jobmodell schaffen

Die acht Stufen sind Klassen in `backend/paperlark/pipeline/steps/` und in
`steps/__init__.py` registriert. Jede Stufe deklariert ihre direkten
Abhängigkeiten, einen Fehlercode und das Schema ihrer Zusammenfassung in
`step_runs`; sie lädt ihre Eingaben (`load`), arbeitet ohne Datenbank (`run`)
und speichert ihre Fachdaten in einer Transaktion (`save`). Der gemeinsame
Runner (`pipeline/runner.py`) prüft Abhängigkeiten transitiv, sperrt je Upload
und für inhaltsbezogene Stufen je Hash, verwendet Ergebnisse bytegleicher
Uploads bei gleichem Modell und Prompt wieder, rechnet bei erneutem Lauf
desselben Uploads neu, protokolliert Fehler (dauerhaft oder vorübergehend) und
leitet den Upload-Zustand ab. Eine Fencing-Prüfung in der speichernden
Transaktion verwirft Ergebnisse, deren Aufrufer seinen Anspruch verloren hat;
`JobQueue.holds_lease` liefert sie für künftige Pipeline-Jobs. Der Runner ist
noch nicht an den Worker angeschlossen; parallele Stufen und Wiederaufnahme
ganzer Läufe fehlen.

Die erste Stufe `receive_source` prüft die serverinterne Empfangsreferenz
(`Upload`): Upload-ID, Speicherpfad, Originalname, Größe, optional deklarierter
MIME-Typ und bei Updates Dokument-ID samt erwarteter Revision. Geprüft werden
die Referenz, eine lesbare reguläre Datei ohne finalen Symlink und deren Größe;
der Runner wiederholt diese Prüfung vor jeder Stufe. Sie wartet nicht auf
Dateistabilität. Der Upload-Endpunkt muss Abschluss und unveränderliche
Bereitstellung garantieren; dies lässt sich nicht aus einer Dateigröße
beweisen. Die erwartete Revision prüft Stufe 7 beim Ersetzen des Inhalts;
Authentifizierung fehlt noch.

`POST /api/uploads?filename=...` speichert begrenzte Rohdaten-Uploads unter
einer serverseitigen UUID und registriert die Empfangsreferenz zusammen mit
einem Job `pipeline.process_upload` (Job-ID = Upload-ID) in einer Transaktion.
Teiluploads werden nicht veröffentlicht. Der Worker führt `Runner.process` aus:
alle noch nicht erfolgreichen Stufen der Reihe nach, fortsetzbar nach Absturz
oder Retry, mit Lease-Fencing beim Speichern. Vorübergehende Fehler wiederholt
die Queue, dauerhafte schlagen den Job ohne Retry fehl; eine Ablehnung in
Stufe 2 ist ein Ergebnis, kein Jobfehler. Neue Uploads nennen ihre
Bibliothek (`library`); optional nennt `folder` den Ordner, in den der Nutzer
die Datei schon gelegt hat (etwa im Sync-Client). Ohne Ordner wird innerhalb
der Bibliothek automatisch einsortiert; nur eine sicher falsche Bibliothek
wird korrigiert (PDF, Text oder HTML unter Fotos; Bilder, die das Modell als
Foto mit wenig Text einstuft, unter Dokumente). Updates bekannter
Dokumente nennen `document_id` und `expected_revision`. `GET
/api/uploads/{upload_id}` zeigt den Stand, `POST
/api/uploads/{upload_id}/steps/{step}` startet zur Entwicklung eine Stufe
einzeln. Ohne Authentifizierung ist die API standardmäßig deaktiviert
(`DEV_API_ENABLED`). Bedienung und Grenzen stehen in der
[README](../README.md#upload-und-verarbeitung).

Stufe 2 (`steps/validate.py`) nutzt die Format-Registry `pipeline/formats/`: Erkennung anhand des Inhalts,
grundlegende PDF- und Bildprüfung, Unicode-Text/HTML sowie OOXML-/ODF-Erkennung
anhand der Dateiendung bei ZIP-Signatur, ohne Containerprüfung.
Office-Nutzdaten, Rechnungs-XML, Extraktion und
Produktionsisolierung folgen später. Die Empfangsmetadaten und Ergebnisse von
Stufen 1 bis 4 werden in `uploads`, `step_runs` und `contents` gespeichert.
JSON-Sidecars werden nicht geschrieben. Ergebnis und DB-Zustand werden
gemeinsam committed; Dateiprüfungen laufen außerhalb der DB-Transaktion. Abgelehnte Formate einschließlich E-Mails und allgemeiner
Archive werden ohne Queue-Retry nach `failed/uploads/<upload-id>/` verschoben;
Originalbytes und Empfangsreferenz bleiben erhalten. Wiederholungen prüfen
erneut mit gleichem Ergebnis, spätere Stufen sind gesperrt. Bei Transferfehlern bleibt
der Upload erhalten und eine erneute Ausführung kann die Verschiebung abschließen.
Eine erfolgreiche Formatprüfung ist noch kein erfolgreicher Pipelineabschluss.

Stufe 3 ist in `steps/archive.py` mit den Archivfunktionen aus `pipeline/archive.py` umgesetzt. Der SHA-256-Hash der
unveränderten Upload-Bytes bestimmt den Ablageort unter
`archive/<hash[:2]>/<hash>.original<extension>`. `core/storage.py` stellt die
atomare Ablage und eine Sperre je Hash bereit.
Bytegleiche Eingänge werden unabhängig von Namen oder Format-Hinweisen auf
dasselbe geprüfte Original verwiesen; bestehende Bytes werden nicht überschrieben.
Hash, Archivpfad und Größe stehen in `contents`, auf die der Upload verweist;
die Wiederverwendung steht im Stufenergebnis.
Dateiarbeit erfolgt außerhalb der DB-Transaktion. Fehler lassen die Upload-Datei
erhalten und sind wiederholbar; nach einem fehlgeschlagenen DB-Commit kann das
bereits gespeicherte Original erneut übernommen werden. Die Upload-Datei wird
noch nicht entfernt, und es wird noch kein logischer Dateieintrag angelegt.

Stufe 4 ist in `steps/technical.py` umgesetzt. Sie liest das unveränderte,
über Hash und Größe verifizierte Archivoriginal und persistiert technische Daten
und Vorschaupfad in `contents` (technische Daten als JSONB, Aufnahmezeit als
Spalte). Formatspezifische Funktionen für Stufen 2, 4 und 5 liegen zusammen in
`pipeline/formats/image.py`, `pdf.py` und `text.py` und sind als `Format` in
`pipeline/formats/__init__.py` registriert; ein neues Format braucht nur einen
Eintrag dort.

Bilder liefern Abmessungen, Farbmodus, Bildanzahl und vorhandene EXIF-Angaben;
die orientierte JPEG-Vorschau zeigt nur das erste Bild. PDFs liefern Seitenzahl,
Seitengrößen, Rotation und eingebettete Metadaten; PDFium rendert nur die erste
Seite. Beide Vorschauen sind auf 1600 × 1600 Pixel begrenzt. Unicode-Text
einschließlich Markdown, CSV, JSON und HTML liefert Kodierung, Zeichen- und
Zeilenzahl sowie Zeilenenden; eine Vorschau zeigt höchstens 4000 Zeichen als
sicheren UTF-8-Klartext, ohne HTML-Ausführung oder semantische Analyse.
Vorschauen werden atomar als `<hash>.technical-preview.jpg` beziehungsweise
`.txt` neben dem Original abgelegt. Es gibt keine neuen JSON-Sidecars, OCR, Modellaufrufe oder Office-
Containerprüfung. Fehler bleiben sichtbar und wiederholbar; nachfolgende Stufen
setzen die erfolgreiche technische Verarbeitung voraus.

- Import-/Quellstatus, Verarbeitungslauf je erkanntem Eingabestand,
  Stufenausführung und technischen Queue-Job getrennt modellieren. Die
  Oberfläche leitet Fortschritt aus dem Lauf ab; Jobs bleiben ausführbare
  Arbeitseinheiten, auch vor der Zuordnung zu einem logischen Eintrag.
- Für Stufen mindestens `pending`, `running`, `succeeded`, `skipped`,
  `retry_wait` und `failed` samt Skip-Grund, Fehlercode, Zeitpunkten, Eingabe-,
  Stufen- und gegebenenfalls Modell-/Konfigurationsversion festhalten.
  Warten auf Nutzerentscheidung ist ein eigener Zustand ohne aktive Lease.
- Lauf mit Eingabe-/Quellgeneration, Pipeline-Konfigurationsversion,
  Auslöser, Gesamtstatus und Start-/Endzeit festhalten. Technische Jobs
  behalten ihren eigenen Queue-Status, Versuche, Retry-Zeit, Lease-Token und
  Ablauf; Fehlercodes sind von potenziell sensiblen Details zu trennen.
- Jobs stabil und idempotent pro Eingabestand/Stufe einreihen; Ergebnis,
  Zustandsübergang und Folgejobs atomar in der DB übernehmen. Modellaufrufe und
  Dateisystemoperationen nicht in offenen langen Transaktionen ausführen.
- Leases und Fencing der bestehenden Queue fortführen; Eingabegeneration und
  Inhaltsidentität bei jedem Commit prüfen. Ein älterer Lauf darf nach einer
  späteren Bearbeitung weder Inhalt, Index noch Ablage überschreiben.
  Externe Aufrufe können erneut stattfinden; genau einmalige Ausführung wird
  nicht behauptet.
- Artefakte und ihre Herkunft getrennt von Job-Payloads speichern; technische
  Fehler, verbrauchte Versuche und explizit übersprungene Stufen sichtbar machen.

**Abnahme:** Doppeltes Einreihen, Lease-Verlust, Absturz zwischen Ergebnis und
Folgejob sowie überholte Läufe erzeugen keine doppelten oder veralteten
Ergebnisse. Ein ausgesetzter Schritt blockiert weder Worker noch andere Dateien.

## 3. Gemeinsame Hash-Ablage und Fotopipeline umstellen — erledigt

- Eine gemeinsame Ablagelogik für Originale einführen: SHA-256 der
  Originalbytes bestimmen, erstes Hash-Byte als zweistelligen Ordnernamen
  verwenden und das Original unter dem vollständigen Hash mit
  `.original.<endung>` speichern. Die Archiv-Endung wird anhand des erkannten
  Formats bestimmt und separat vom ursprünglichen Dateinamen gespeichert.
- Sidecar und gegebenenfalls Vorschau unter demselben Präfix mit
  `.metadata.json` beziehungsweise `.preview.jpg` ablegen. Technische
  Hash-Verzeichnisse dürfen ohne fachliche Ordnerfreigabe angelegt werden.
- Fotopipeline, Katalog, Vorschau-Endpunkt, Tests und direkte Dokumentation
  an die neue Struktur anbinden. Datum und Typ bleiben Metadaten, keine
  Bestandteile des physischen Pfades.
- Idempotenz, Integritätsprüfung, sichere Wiederaufnahme und
  kollisionsfreies Speichern umsetzen; Originalsicherung vor dem Entfernen
  aus der Inbox verifizieren.

**Abnahme:** Ein Foto wird in einem isolierten Datenverzeichnis unter
`archive/<hash[:2]>/` mit unveränderten Originalbytes gespeichert und in der
Oberfläche angezeigt. Datei-ID und Hash sind getrennt. Wiederholte Verarbeitung
überschreibt keine Dateien und erzeugt keine unnötigen Originalkopien.

## 4. Quellen und generische Dateierkennung

- Die Upload-API aus Schritt 4.1 an den gemeinsamen Pipeline-Rahmen anbinden.
  Teiluploads nie einreihen; Server-Watching ist nicht erforderlich.
- Dateityp anhand des Inhalts erkennen, deklarierten MIME-Typ und Endung nur
  als Hinweise behandeln und PDF/Bild/andere Formate genau einem geeigneten
  Adapter zuordnen. Nicht unterstützte, verschlüsselte oder beschädigte
  Dateien und Ressourcenlimits sichtbar behandeln.
- E-Mails und allgemeine Archivdateien gemäß Schritt 1.2 unmittelbar und
  sicher nach `failed` überführen, ohne Modellaufruf oder Retry-Ausschöpfung;
  ZIP-basierte Dokumente nicht als allgemeines Archiv fehlklassifizieren.
- Bei wiederholten Beobachtungen identische Inhalte wiederverwenden; bei
  Inhaltsänderung eines bekannten Eintrags denselben Eintrag neu verarbeiten.

**Abnahme:** Foto-Regressionsfälle bleiben erfolgreich; Test-PDFs landen bei
aktivierter Verarbeitung genau einmal beim Dokumentadapter. E-Mails und
Archive landen direkt und unverändert in `failed`; DOCX/ODT werden nicht als
ZIP-Archive fehlklassifiziert. Absturz, erneuter Scan und Änderung erzeugen
keine verlorenen oder doppelten Einträge. Tests prüfen doppelte Beobachtungen,
Wiederaufnahme und veraltete Eingabestände.

## 4.1 Server-API und Web-Upload vorbereiten

- API für Datei-Uploads und bedingte Aktualisierung eines bekannten Eintrags
  sowie Lesen, Download und Status schaffen. Uploads begrenzen und erst nach
  dauerhafter Annahme als angenommen melden; Analyse läuft im Hintergrund.
- Weboberfläche um Datei-Upload und sichtbaren Verarbeitungsfortschritt
  ergänzen. Fachliche Ordneransicht und Änderungen folgen in Schritten 7–10.
- Identität, Eingabestand, Idempotenz und Kollisionen für wiederholte oder
  parallele Anfragen festlegen und prüfen. Ein älterer Stand darf eine neuere
  Bearbeitung nicht ersetzen. API-Zugriff über localhost hinaus benötigt
  Authentifizierung, Rechte und sicheren Transport.

**Abnahme:** Ein Dokument wird über die Weboberfläche hochgeladen, dauerhaft
angenommen und genau einem Verarbeitungslauf zugeordnet. Ein bedingtes Update
aktualisiert denselben Eintrag; Wiederholungen und konkurrierende Updates
erzeugen weder doppelte Dateien noch stillschweigenden Datenverlust.

## 5. Textextraktion und OCR einführen — umgesetzt

- Umgesetzt in `steps/content.py` mit formatspezifischen Funktionen in
  `pipeline/formats/` und dem Vision-Aufruf aus `pipeline/vision.py`: PDF-Seiten mit
  Textebene liefern deren Text, Seiten ohne Textebene und Bilder je einen
  Vision-Aufruf (Text in Originalsprache plus kurze Beschreibung); Text und HTML
  werden dekodiert. Bilder in PDFs mit Textebene werden ignoriert. Ergebnis je
  Seite mit Herkunft und Modell in `content_pages`; bytegleiche Uploads
  übernehmen vorhandenen Text. Die alte Fotopipeline ist entfernt.
- Noch offen: Qualitätsbewertung teilweise lesbarer Seiten, Ausführung im
  Worker statt in der Anfrage, gezielte Neuverarbeitung nach Modellwechsel.
- Die Formate in der Reihenfolge von Schritt 1.2 unterstützen: zunächst PDF,
  Dokumentbilder und einfache Textformate; bei PDF vorhandenen Text pro Seite
  extrahieren, bei Scans und Dokumentbildern OCR ausführen.
- Volltext mit Seiten-/Abschnittsbezug, Extraktionsverfahren, Version und
  sichtbarem Qualitäts- oder Fehlerstatus persistieren.
- Ressourcenlimits für fremde Dateien, große PDFs und OCR festlegen. Leere,
  verschlüsselte, beschädigte und nur teilweise lesbare Dokumente explizit
  behandeln. Originale bleiben unverändert.
- Office und elektronische Rechnungen danach nach demselben Vertrag ergänzen;
  ältere und Apple-Formate erst nach der festgelegten Machbarkeitsprüfung.

**Abnahme:** Text-PDF, Scan und die ausgewählten einfachen Textformate sind mit
Quellenbezug verarbeitbar; fehlerhafte oder schlecht lesbare Testdokumente
erscheinen nicht als vollständig extrahiert. Verarbeitung lässt sich gefahrlos
wiederholen.

## 6. Allgemeine Metadaten extrahieren — entfällt, in Schritt 8 aufgegangen

Fachmetadaten werden nicht gesondert gespeichert. Schritt 6 der Pipeline
(`extract_facts`) bestimmt Partner, Dokumentart, Datum, Betrag, Attribute,
Tags und Dateinamen in einem Modellaufruf allein aus dem Text; siehe Schritt 8. Die folgenden Punkte gelten
nur noch, soweit sie diesen Aufruf betreffen.

- Ein versioniertes, validiertes Modellschema für allgemeine Eigenschaften
  einführen: zum Beispiel Typ, Titel, Datum, Absender und ein oder mehrere
  Empfänger. Zusammenfassung und Tags ergänzen, ersetzen aber nicht Volltext.
- Herkunft, Modell und Promptversion speichern; unbekannte oder unsichere
  Werte als solche darstellen. Inhalte aus Dokumenten niemals als
  Systemanweisungen ausführen.
- Optionale Personen-/Firmeneinträge und Namensvarianten berücksichtigen,
  ohne sie für die Verarbeitung vorauszusetzen.

**Abnahme:** Dieselbe Pipeline verarbeitet Dokumente für eine Person, mehrere
Personen und eine Firma; fehlende oder mehrdeutige Empfänger werden nicht
erfunden. Validierungs- und Modellfehler sind sichtbar und wiederholbar.

## 7. Selbstfüllende Ordner

Umgesetzt (`library/`, Stufen `register_document` und `match_folders`,
gebündelter Job `library.match`), einschließlich Ordnerprofilen, Vorschlägen,
neuen Ordnern und Dokumentbildern der Mediathek
([Architektur 6.2 und 6.5](ARCHITECTURE.md#65-lernen-vorschläge-und-neue-ordner)).
Embedding-Vorfilter für sehr große Archive fehlen noch.

- Datenmodell: Ordner (Name, optionale Beschreibung, Elternordner) und
  Mitgliedschaften je Dokument und Ordner mit Art (manuell, automatisch,
  abgelehnt), Begründung, Zeitpunkt und Abgleichsversion; der Dateiname gehört
  dem Dokument.
- Abgleich per Modellaufruf: Kurzfassung und Merkmale des Dokuments plus alle
  Ordnerpfade mit Beispiel-Dateinamen; das Modell wählt passende Ordner, der
  Code behält je Zweig den untersten und filtert abgelehnte. Embeddings nur
  als Vorfilter (Dokumente für die Ordnerpipeline, Ordner bei sehr vielen).
  An einem kleinen Testkorpus bewerten.
- Dokumentpipeline: Stufe 7 gleicht ein neues oder geändertes Dokument mit
  allen Ordnern ab, fügt automatische Mitgliedschaften hinzu und entfernt
  nicht mehr passende. Manuelle und abgelehnte bleiben unverändert.
- Ordnerpipeline als eigener Job für neue und umbenannte Ordner: alle
  Dokumente abgleichen, wiederaufnehmbar und mit sichtbarem Fortschritt.
- API für Ordner und Mitgliedschaften: anlegen, umbenennen, löschen;
  Dokument zu einem Ordner hinzufügen oder daraus entfernen (ablehnen).
- Inbox je Bereich: umbenennen (Vorschlag aus Stufe 6, für Fotos Datum und
  Beschreibung) und einsortieren; nicht zuordenbare Dokumente in die Wurzel.
  Dokumente in der Wurzel werden einsortiert, sobald ein Ordner passt.
- Den heutigen Ablageschritt und die Upload-Parameter `library` und `folder`
  durch die neue Logik ersetzen; Uploads nennen künftig den relativen Pfad
  des Nutzers.

**Abnahme:** Ein neuer Ordner `Auto` füllt sich mit passenden Testdokumenten;
ein entferntes Dokument kommt nicht zurück; eine Inhaltsänderung fügt
passende Mitgliedschaften hinzu und entfernt automatische, die nicht mehr
passen; manuelle Mitgliedschaften bleiben in jedem Fall erhalten.

## 8. Ablagevorschläge erzeugen — als Merkmale umgesetzt

Umgesetzt in `steps/facts.py` mit dem englischen Prompt
`pipeline/prompts/facts.md`: ein Textmodell-Aufruf mit Eigentümerbeschreibung,
Partnern, Attribut-Keys, Tags und gekürztem Text; Antwort nach JSON-Schema,
Prüfung, einmalige Wiederholung mit Begründung und Speicherung am Inhalt.
Merkmale dienen künftig Suche, Filtern und dem Ordnerabgleich (Schritt 7);
der Dateiname wird nur für Inbox-Dateien übernommen. Offen: Zusammenführen
doppelter Partner und Bearbeiten von Merkmalen in der Oberfläche.

Die ursprünglich geplanten Zielordnervorschläge entfallen; ihre Aufgabe
übernimmt der Ordnerabgleich in Schritt 7.

## 9. Dokumentoperationen und Mediathek

Umgesetzt bis auf die endgültige Bereinigung des Papierkorbs (er ist
unbegrenzt). Abweichungen: keine `Idempotency-Key`-Header, die Operationen
sind durch ihre Form idempotent; der Mediathek-Ordner `JJJJ/JJJJ-MM` wird aus
`taken_on` abgeleitet statt gespeichert, Verschieben korrigiert das Datum.

- Dokumente umbenennen (ein Name in allen Ordnern; belegte Namen erhalten
  „ (2)“), einem Ordner hinzufügen oder daraus entfernen. Mutationen mit
  stabilen IDs, Revisionsprüfung und Idempotenz absichern.
- Weiches Löschen: Löschzeitpunkt statt Entfernen, Papierkorb mit
  Wiederherstellen; ein wieder auftauchendes Dokument hebt die Löschung auf.
  Endgültige Bereinigung nach einer Aufbewahrungsdauer und nur, wenn der
  Inhalt nicht mehr referenziert wird.
- Inhaltsänderung: dasselbe Dokument erhält den neuen Inhalt, die Pipeline
  läuft erneut; die zuletzt eingetroffene Änderung gewinnt, frühere Inhalte
  werden nicht als Versionen angeboten.
- Mediathek: Fotos nach Aufnahmezeit, sonst Eingangsdatum, unter
  `JJJJ/JJJJ-MM/` führen; keine Ordnermitgliedschaften.
- DB und Hash-Dateisystem nicht als atomare Einheit behandeln: Archivierung,
  Zustandswechsel und Folgearbeiten wiederaufnehmbar und idempotent
  ausführen. Hash-Originale bei Umbenennungen oder Ordneränderungen nicht
  verschieben.

**Abnahme:** Tests decken Neustart an Operationsgrenzen, doppelte Ausführung,
Namenskollisionen, Löschen und Wiederherstellen ab. Kein Datenverlust außer
der dokumentierten „letzte Änderung gewinnt“-Regel.

## 10. Oberfläche

Umgesetzt (Documents, Media library, Uploads, Settings); Suche in der
Galerie und Markierung neuer Zuordnungen fehlen noch.

- Ordnerbaum mit Dokumenten, Begründung je automatischer Mitgliedschaft und
  Markierung neuer Zuordnungen; Hinzufügen und Entfernen direkt in der Ansicht.
- Inbox und Wurzel mit Verarbeitungsstand; Papierkorb mit Wiederherstellen.
- Mediathek als Galerie wie auf einem Telefon: Zeitleiste, Vorschaubilder,
  Vollbild, Suche.
- Fortschritt und Fehler der Verarbeitung und der Ordnerpipeline anzeigen;
  Einstellungen (Sprache, Eigentümerbeschreibung) zugänglich machen.

**Abnahme:** Ein neuer Nutzer legt einen Ordner an, sieht ihn sich füllen,
versteht die Begründungen und korrigiert eine Zuordnung dauerhaft. Fotos
erscheinen chronologisch in der Galerie. Fehler werden nicht als Erfolg
dargestellt.

## 11. Dokumentpipeline integriert freigeben

- Upload, Pipeline, Ordnerabgleich, Dokumentoperationen und Oberfläche mit
  echten Beispieldokumenten und -fotos lokal testen.
- Anleitung, unterstützte Formate, Grenzen, Zustand bei Fehlern und
  Wiederaufnahme dokumentieren.

**Abnahme:** Ein Testdokument landet in den passenden Ordnern, ein Foto in der
Mediathek; eine Bearbeitung aktualisiert dasselbe Dokument und seinen
Ordnerabgleich; manuelle Zuordnungen bleiben bei Neustart und erneuter
Verarbeitung erhalten.

## 12. Volltextsuche und Quellen

- Extrahierten Volltext einschließlich Seitenbezug mit PostgreSQL
  durchsuchbar machen; Sprache und exakte Begriffe wie Rechnungsnummern und
  Eigennamen berücksichtigen.
- API und Oberfläche für Suche, Filter und Treffer mit Dokument- und
  Seiten-/Textstellenbezug ergänzen.
- Extraktionslücken und unvollständig indizierte Dokumente sichtbar machen.
  Volltextindex aus gespeichertem Text reproduzierbar aufbauen. Bei
  Bearbeitung veraltete Treffer nicht als aktuellen Inhalt ausgeben; aktuelle
  Indizierung und gegebenenfalls Verzögerungen sichtbar machen.

**Abnahme:** Bekannte Begriffe und Nummern aus Testdokumenten werden gefunden,
Fundstellen verweisen auf die richtigen Seiten; fehlgeschlagene OCR wird nicht
als vollständig durchsuchbar dargestellt.

## 13. Bedeutungssuche und Hybrid-Ranking

Embeddings umgesetzt als Stufe 8 (`steps/embeddings.py`): Abschnitte je
Seite, `qwen3-embedding:0.6b`, pgvector mit HNSW-Index, Wiederverwendung für
bytegleiche Inhalte. Offen: Suche, Kombination
mit Volltext und Faktenfiltern, Bewertung an einem Testkorpus und Neuaufbau bei
Modellwechsel.

- Text in Abschnitte mit stabiler Dokument-/Seitenzuordnung teilen und
  Embeddings mit Modell-ID und Indexversion speichern.
- Embedding-Erzeugung als optionale eigenständige Pipeline-Stufe ausführen;
  Fehler und Wiederholungen beeinflussen Volltextindex und Ablage nicht.
- pgvector konfigurieren, gleiches Modell für kompatible Dokument- und
  Anfragevektoren sicherstellen und einen wiederholbaren Neuaufbau für
  Modellwechsel vorsehen. Bereits extrahierten Text wiederverwenden.
- Semantische Treffer mit Volltexttreffern kombinieren und anhand eines
  kleinen, dokumentierten deutschen/englischen Testkorpus bewerten.

**Abnahme:** Ein sinngemäßer Treffer ohne identisches Suchwort wird gefunden;
exakte Nummernsuche funktioniert weiterhin. Modellwechsel und Neuindizierung
lassen Originale und Text unangetastet.

## 14. Fragen über Dokumente

- Anfragen interpretieren und über die Hybrid-Suche passende Kandidaten
  ermitteln; ein Modell bewertet oder beantwortet die Frage anhand
  bereitgestellter Fundstellen, nicht allein über einen System-Prompt.
- Antworten und Einschätzungen mit Dokument- und Seitenquellen sowie
  Unsicherheiten versehen. Persönlichen Kontext nur bei Bedarf und bewusst
  einbeziehen; Ergebnisse sind keine verbindliche steuerliche Einschätzung.
- Für „alles“-Fragen eine breitere, gegebenenfalls langsamere Kandidatensuche
  und transparente Grenzen vorsehen. Eine begrenzte Trefferliste darf nicht
  als Vollständigkeitsgarantie dargestellt werden.

**Abnahme:** Eine steuerbezogene Testfrage findet auch eine relevante
Handwerkerrechnung ohne das Wort „Steuer“ und zeigt die Quelle. Fehlende
Information und unsichere Relevanz werden erkennbar, statt erfunden.

## 15. Betrieb, Sicherheit und spätere Erweiterungen

- Backup und getestete Wiederherstellung von Datenbank, Originalen, Sidecars,
  Ordnern, Mitgliedschaften und Konfiguration einschließlich DB-/Archiv-Abgleich umsetzen.
- Vor produktivem oder gemeinsamem Zugriff Authentifizierung, Rechte,
  Datenschutz und sicheren Transport entwickeln; Familienordner selbst sind
  keine Zugriffskontrolle.
- Bereitstellung und Versionierung lokaler oder externer Text-, Vision- und
  Embedding-Modelle verbessern; Cloud-Nutzung bewusst freigeben.
- Anschließend nach Priorität weitere Dokumentformate,
  Sichten nach Merkmalen, Fotosuche und andere
  Integrationen ausbauen.

**Abnahme:** Ein isolierter Restore stellt archivierte Originale und ihre
Zuordnungen nachvollziehbar wieder her. Sicherheits- und
Wiederherstellungsgrenzen sind dokumentiert, bevor der Stack über localhost
hinaus freigegeben wird.

## 16. App für Synchronisation und Suche — später

- Eine plattformübergreifende App (macOS, Windows, Linux) synchronisiert einen
  ausgewählten lokalen Ordner als Projektion des Archivs
  ([Architektur 6.4](ARCHITECTURE.md#64-lokale-synchronisation)): jede
  Mitgliedschaft ein Dateiname, mehrere Namen eines Dokuments als Hardlinks.
- Beim Einrichten prüfen, dass Hardlinks im Zielordner funktionieren und er
  nicht in einem Cloud-Sync-Ordner liegt; andernfalls ablehnen.
- Dokument-ID in den Dateimetadaten speichern; Neuanlage, Bearbeitung (auch
  durch Ersetzen der Datei), Umbenennen, Verschieben, Kopieren und Löschen
  gemäß Fallkatalog in Serveroperationen übersetzen; durch Ersetzen getrennte
  Hardlinks neu verknüpfen.
- Automatische Mitgliedschaften des Servers lokal als Namen anlegen oder
  entfernen, ohne sie als Nutzeraktion zu werten. Lokale Schreiboperationen
  absturzsicher und wiederaufnehmbar ausführen.
- Nie Löschungen aus fehlenden Dateien ableiten, wenn der Ordner nicht
  erreichbar war oder die App nicht lief; Löschungen vieler Dokumente vorher
  bestätigen lassen.
- Mediathek lokal nach Datum spiegeln, optional nur ausgewählte Zeiträume.
- Schnellsuche über ein konfigurierbares globales Tastenkürzel: Volltext,
  Bedeutungssuche und Merkmalsfilter; Treffer öffnen die lokale Datei.
- Authentifizierung und sicheren Transport vor der Nutzung gegen den Server
  vorsehen.

**Abnahme:** In isolierten Testverzeichnissen erzeugt jede Aktion des
Fallkatalogs das beschriebene Ergebnis auf Server und Datenträger, ohne
Datenverlust oder doppelte Verarbeitung; ein Dokument in mehreren Ordnern
belegt nur einmal Speicherplatz; die Schnellsuche öffnet Treffer lokal.
