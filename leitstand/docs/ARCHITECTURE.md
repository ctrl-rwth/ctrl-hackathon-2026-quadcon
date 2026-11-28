# Ladder Guardian – Leitstand: Architektur (Phase 1)

Stand 28.11.2026. Web-Leitstand für den Bauleiter: Karte, Live-Status, Leiter-Protokolle,
Rundgang-Steuerung, Telegram. Dieses Dokument ist der Plan; die Verträge stehen in
`../api/openapi.yaml` und `ROBOT_CONTRACT.md`.

## 1. Was im Repo schon da ist (und genutzt wird)

| Vorhanden | Wo | Nutzung im Leitstand |
|---|---|---|
| Entscheidungsregeln (eine Quelle), 23 Prüfpunkte + Z3/S1/S2, Verdict OK/PLEASE_CHECK/NOT_OK | `protocol/…/rules` (`Inspector`, `Decision`, `ItemEvaluator`, `LabelRules`, `PlacementRules`) | `StatusPolicy` ruft genau diese Klassen auf; keine zweite Regel-Implementierung |
| Eingabeformat pro Leiter (schema_version 1) | `protocol/README.md`, `InputReader` | `InspectionResult` wird in dieses Format übersetzt |
| PDF im Original-nesseler-Formular, CSV, `results.json` | `PdfFormWriter`, `CsvWriter`, `ResultsWriter` | PDF-Download, Export |
| Telegram (Text → PDF → Fotos, async, HTML) | `TelegramNotifier` | Benachrichtigung; kleine Erweiterung (stumm/laut, Link, SIMULATION) |
| Plaketten-Leser (OpenAI) + Leiter-Katalog | `label` command, `catalog` | unverändert; liefert `label`-Block |
| Patrouille, Tracker, Winkel, Palette, Simulation (Python) | `ssp/`, `sim/`, `tools/run_patrol.py` | liefert Inspektionen per `POST /api/inspections` (neu) statt nur Dateien |
| Sicherheitsschicht Bewegung (ROS 2) | `ros2_ws/src/motion_guard`, `docs/INTERFACES.md` | Notaus über `/safety/estop`, Status über `/safety/status`, Akku über `/lowstate` |

Build: Gradle 8.14 (kein Wrapper), Java-Bytecode-Ziel 17 (Jetson), JDK 25 auf Pauls Mac.
Kein Web-Framework im Repo. Node.js ist auf Pauls Mac **nicht** installiert, Docker schon.

## 2. Entscheidungen

| Thema | Entscheidung | Begründung |
|---|---|---|
| Backend | Spring Boot 3.3 (Java 17 Ziel), eigenes Gradle-Projekt `leitstand/backend`, bindet `protocol` per Composite Build ein | Repo hat kein Framework; Spring Boot ist der Standard für REST+SSE; `protocol` bleibt unverändert eigenständig |
| Status | `StatusPolicy` = dünne Hülle um `protocol`s `Inspector`; mitgelieferter `overallStatus` wird ignoriert | „Eine Regel-Quelle“ ist bereits Team-Entscheidung; Tests der Regeln existieren (226) |
| Echtzeit | Server-Sent Events `GET /api/events` mit `id` und `Last-Event-ID`, Ringpuffer 2000 Events; Snapshot `GET /api/state` | Einweg reicht (Steuerung per REST), Browser verbinden SSE selbst neu |
| Persistenz | SQLite (`data/leitstand.db`, JDBC) + Dateisystem `data/evidence/` | eine Datei, offline, kein Server |
| Roboter | `RobotGateway`-Interface; `MockRobotGateway` (Simulator) und `RosbridgeRobotGateway` (rosbridge-WebSocket, JDK `java.net.http.WebSocket`); Auswahl per `leitstand.robot.gateway` | ROS 2 Humble auf dem Jetson; rosbridge braucht nur ein Paket dort, Java braucht keine ROS-Bibliothek |
| Notaus | `POST /api/robot/emergency-stop` publiziert `/safety/estop = true` (latched, motion_guard); eigener Thread-Pool, kein Auth-Rate-Limit, Vorrang vor allem | Kanal existiert schon und ist getestet |
| Video Stufe 1 | MJPEG von `web_video_server` (ROS-Paket) auf dem Jetson; Backend gibt Sitzungen mit kurzlebigem Token aus und reicht den MJPEG-Strom über einen Proxy-Pfad durch | `web_video_server` hat keine Anmeldung; ein offener Videoport im Netz wäre gegen A4. MJPEG-Durchreichen ist reines Byte-Kopieren, bei 1–2 Betrachtern vernachlässigbar |
| Video Stufe 2 | WebRTC über MediaMTX (NVENC) – nur wenn Zeit | Latenzgewinn, aber Aufwand für Einrichtung auf dem Jetson |
| Frontend | React + TypeScript + Vite + Tailwind + Radix + Framer Motion + TanStack Query + Zustand; Schrift Inter über `@fontsource` (lokal) | wie gewünscht; offline lauffähig |
| Auslieferung | Frontend wird statisch gebaut und vom Spring-Boot-Jar ausgeliefert: **ein Prozess, ein Port** | einfachste Demo; Docker-Compose zusätzlich |
| Frontend-Build ohne Node | Node im Container (`docker run node:20 npm ci && npm run build`), Skript `leitstand/build-frontend.sh` | Node fehlt auf dem Mac |
| Anmeldung | PIN je Rolle aus Umgebungsvariablen (`LEITSTAND_VIEWER_PIN`, `LEITSTAND_MANAGER_PIN`), Session-Cookie (HttpOnly, SameSite=Strict) | lokales Netz, Demo-tauglich |
| Simulation | `MockRobotGateway` + Demo-Daten erzeugen `source: simulated`; Banner überall; Telegram nur mit `[SIMULATION]` | Vorgabe 4.6 |

## 3. Annahmen (bitte korrigieren, wenn falsch)

1. Das Backend läuft auf einem **Laptop im Roboter-WLAN** (nicht auf dem Jetson), Browser des Chefs im selben Netz.
2. Auf dem Jetson darf das Roboter-Team `rosbridge_server` und `web_video_server` (ROS 2 Humble) starten.
3. Für Start/Pause/Abbruch einer Runde gibt es noch **keinen** Dienst auf dem Roboter. Der Vertrag in `ROBOT_CONTRACT.md` schlägt `/patrol/command` und `/patrol/state` vor; bis die Navigation ihn umsetzt, steuert nur der Mock.
4. Die Pose kommt als `geometry_msgs/PoseStamped` im Frame `map` (Topic-Name vom Mapping-Team, Vorschlag `/robot_pose`).
5. Prüfpunkte im Leitstand = die **23 echten Prüfpunkte** des nesseler-Formulars (wie im Protokoll), gruppiert in die 7 Kategorien des Formulars. Keine eigenen Kategorien.
6. Regeln: Es gelten die im Team abgestimmten Java-Regeln (leeres Raster = NOT_OK, Winkel Stufen 60–70°, Sprossen 65–75°). Der Auftrag nennt „Raster leer → PLEASE_CHECK“ und „65–75°“; das widerspricht – siehe Rückfrage.

## 4. Dateibaum (neu, nichts Bestehendes wird verschoben)

```
leitstand/
  api/
    openapi.yaml                 OpenAPI 3.1: REST, Schemas, Events (Phase 1)
    examples/*.json              Beispiel-Payloads je Vertrag (Phase 1)
  docs/
    ARCHITECTURE.md              dieses Dokument
    ROBOT_CONTRACT.md            ROS-Topics/Services für das Roboter-Team, Video-Einrichtung
    DEMO.md                      5-Minuten-Ablauf + Fallbacks (Phase 8)
  backend/                       Spring Boot (Phase 2+)
    build.gradle, settings.gradle   includeBuild('../../protocol')
    src/main/java/quadcon/leitstand/
      LeitstandApplication.java
      api/        StateController, LadderController, InspectionController, EvidenceController,
                  PatrolController, RobotController, ExportController, CameraController, AuditController
      domain/     Ladder, Inspection, InspectionResult (Vertrag), Patrol, PatrolState, AuditEntry, Evidence
      policy/     StatusPolicy (→ protocol Inspector), InspectionMapper (Vertrag → protocol-JSON)
      patrol/     PatrolStateMachine, PreflightCheck
      robot/      RobotGateway, MockRobotGateway, RosbridgeRobotGateway, RobotStatus, Pose
      events/     EventBus, SseController (Ringpuffer, Last-Event-ID)
      map/        MapService (map.png + map.yaml), MapTransform (Meter ↔ Pixel)
      store/      SqliteStore, EvidenceStore (Pfad-sicher, Größen-/Typprüfung)
      notify/     TelegramService (→ protocol TelegramNotifier)
      security/   PinAuth, Roles, RateLimit
      video/      CameraService, StreamProxy, SessionTokens
    src/main/resources/application.yml
    src/test/java/…              StatusPolicy-Angriffstests, MapTransform, Zustandsautomat, API mit Mock
  frontend/                      React + Vite (Phase 3+)
    src/{app,components,features/{dashboard,map,ladder,patrol,protocols,live},i18n/{de,en}.json,api,store}
  build-frontend.sh              Frontend im Node-Container bauen
  docker-compose.yml, .env.example, start-demo.sh   (Phase 8)
```

Bestehender Code wird nur minimal geändert; jede Änderung wird genannt. Absehbar:
`TelegramNotifier` (stumm/laut je Ergebnis, Link zum Leitstand, `[SIMULATION]`-Kennzeichen) und
`ssp/java_protocol.py` (optional `POST /api/inspections`).

## 5. Phasen und Zeit (ehrliche Schätzung)

Abgabe ist morgen 12:00. Der Auftrag (Phasen 1–8 + Ergänzung A) ist mehrere Personenwochen groß.
Vorschlag: zuerst ein **lauffähiger Kern für die Jury**, danach in Priorität.

| Phase | Inhalt | Danach im Browser |
|---|---|---|
| 1 | Analyse, Rückfragen, dieser Plan, OpenAPI, Schemas, Roboter-Vertrag | (nur Dokumente) |
| 2 | Backend: Datenmodell, StatusPolicy + Angriffstests, Mock-Gateway, SSE, `/api/state`, `/api/health` | JSON unter `/api/state`, Event-Strom unter `/api/events` |
| 3 | Frontend: Dashboard, KPI-Kacheln, Minimap (Zoom/Pan, Marker mit Form+Farbe, Roboter, Spur), Ereignisfeed, SIMULATION-Banner, DE/EN, Dark/Light | Leitstand mit simuliertem Roboter |
| 4 | Leiter-Detail (Checkliste, Plakette, Messwerte, Belege), PDF/CSV/JSON-Export, Telegram | Klick auf Marker → Detail, PDF-Download, Telegram |
| 5 | Rundgang-Dialog + Preflight, Zustandsautomat, Notaus, PIN-Rollen, Audit, Quittieren | Runde starten/pausieren/abbrechen im Mock |
| 6 | Live-Kamera Stufe 1 (MJPEG, Token, Fallback Standbild), Overlay-Events, Schnappschuss | Live-Ansicht (im Mock: markiertes Testvideo) |
| 7 | Auswahl aus A2 (Vorschlag: Vitalwerte, Maßnahmen-Board, Mission Replay) | – |
| 8 | Rosbridge-Gateway gegen echten Roboter, Diagnose, README, Docker, Demo-Skript | – |

Realistisch bis morgen 12:00: Phasen 2–5 vollständig, 6 als MJPEG-Stufe 1, aus 7 wenig.
Stretch (Joystick, 3D, Sprachmodell-Zusammenfassung) nicht.

## 6. Sicherheitsgrundsätze (aus Auftrag + Projekt)

- Status kommt nur aus `StatusPolicy` (Java-Regeln). Kein Weg im UI oder in der API, einen Status
  zu überschreiben; Quittierungen sind eigene Audit-Einträge.
- Notaus: eigener Endpunkt, eigener Thread-Pool, in jeder Ansicht sichtbar, ein Klick. Die
  Web-Steuerung ersetzt keinen physischen Notaus; ein Mensch mit Fernbedienung beaufsichtigt jeden Lauf.
- Simulierte Daten sind in Datenmodell (`source`), UI (Banner) und Telegram (`[SIMULATION]`) markiert.
- Secrets nur aus Umgebungsvariablen; Video nur über Sitzungs-Token; Uploads mit Typ-/Größenprüfung.
