# Ladder Guardian im Leitstand

## Lokale Vorführung

Docker Desktop starten und im Repository ausführen:

```bash
./leitstand/start-demo.sh
```

Die Website läuft auf **http://127.0.0.1:8090**. Die Demo startet mit sechs über den normalen Prüfpfad erzeugten Prüfergebnissen. SQLite, Fotos und PDFs liegen im Compose-Volume `demo-data`. Beim ersten Build lädt Docker die Basis-Images und die Build-Abhängigkeiten.

| Rolle | Demo-PIN |
| --- | --- |
| Betrachter | `123456` |
| Manager | `654321` |

Die Compose-Datei bindet den Port an Loopback und startet den Simulator. Mit `LEITSTAND_DEMO_PORT` lässt sich der Host-Port ändern. `LEITSTAND_VIEWER_PIN` und `LEITSTAND_MANAGER_PIN` überschreiben die Demo-PINs. Auf macOS muss für den ersten Build gegebenenfalls das Verzeichnis `/Applications/Docker.app/Contents/Resources/bin` im `PATH` stehen, damit Docker seinen Credential-Helper findet.

### MuJoCo in 3D

Oben in der Kartenansicht lässt sich zwischen **Halle und Nebenräume** (8 Leitern, wie in `tools/sim_teleop.py`) und **Halle mit Leiterschäden** (Preset `s1`, 12 Leitern) wechseln. Direkte Links können die Karte über `?karte=s1` auswählen. Geometrie, Spreizgurte und Prüfaufkleber stammen aus den kompilierten MuJoCo-Modellen. Beim Klick auf einen Marker öffnet sich die Leiter mit ihrem bisherigen Prüfstatus.

Zum Lenken in einem zweiten Terminal vom Repository-Stamm starten:

```bash
./leitstand/start-mujoco.sh
```

Der Dienst verwendet standardmäßig die Python-Umgebung `.venv`. Für ein frisches Setup zuerst `python3 -m venv .venv`, `.venv/bin/pip install -r requirements-sim.txt` und `bash tools/fetch_b2_model.sh` ausführen. Bei abweichenden Frontend-Ports den lokalen Origin mit `--origin http://127.0.0.1:PORT` übergeben.

1. Oben **B2 steuern** anklicken. W/S bewegt den B2 vor oder zurück, A/D dreht, Q/E bewegt ihn seitwärts. Die Bildschirmtasten lassen sich auch gedrückt halten. **Steuerung beenden** oder Escape beendet die Steuerung. Beim Kartenwechsel gibt der Browser die Steuerung der bisherigen Szene frei.
2. **B2 folgen** hält den Roboter im Blick. Ziehen dreht die Kamera, Scrollen zoomt. **Gehen** schaltet auf die begehbare Kameraperspektive um. Der Regler **Wände** steuert die Deckkraft.
3. **Simulierten Rundgang starten** zeigt auf beiden Karten eine Aufzeichnung, auch im öffentlichen Build. Bei jedem Halt erscheinen der Prüfstatus, das MuJoCo-Kamerabild und das PDF der Leiter. **Ergebnisse anzeigen** springt zum Abschluss mit CSV, JSON und einem ZIP der PDFs. In `s1` erreicht die Aufzeichnung 8 der 12 Leitern. Die lokale B2-Steuerung läuft über den MuJoCo-Dienst auf Port 8091.

### 2D-Leitstand und Prüfprotokolle

Die Ansichten **Übersicht**, **Leiterregister**, **Rundgänge** und **Protokolle** verwenden das Spring-Backend mit seinen eigenen Demo-Prüfdatensätzen. Als Manager anmelden, einen Leiterpunkt für Fotos, PDF und Audit öffnen oder unter **Protokolle** CSV, JSON und ZIP herunterladen. Unter **Rundgänge** lässt sich eine Runde des Spring-Simulators mit Preflight, Pause und Fortsetzen vorführen.

`Ctrl+C` stoppt die Demo. `docker compose -f leitstand/docker-compose.yml down` entfernt den Container und behält die Demo-Daten. Für einen leeren Simulationslauf kann das Backend mit `LEITSTAND_SEED_DEMO=false` und einem neuen Datenverzeichnis gestartet werden.

## Frontend-Entwicklung ohne Docker

Node.js ab 22.12, Java ab 17 und Gradle 8.14 werden benötigt. In zwei Terminals vom Repository-Stamm aus starten:

```bash
LEITSTAND_BIND_ADDRESS=127.0.0.1 LEITSTAND_DEMO_MODE=true LEITSTAND_SEED_DEMO=true \
LEITSTAND_LOCATION=Demo-Baustelle LEITSTAND_VIEWER_PIN=123456 LEITSTAND_MANAGER_PIN=654321 \
LEITSTAND_DATA_DIR="$PWD/leitstand/backend/data" gradle -p leitstand/backend bootRun
```

```bash
cd leitstand/frontend
npm ci
npm run dev
```

Vite zeigt die Website auf **http://127.0.0.1:5173** und leitet `/api/*` über denselben Browser-Origin an Spring weiter. Bei einem anderen Backend-Port `LEITSTAND_DEV_BACKEND` auf die passende URL setzen. `npm run build` gefolgt von `gradle -p ../backend bootJar` im Frontend-Verzeichnis packt die Website in das Spring-JAR.

## Vercel

Im Vercel-Projekt **Root Directory** auf `leitstand/frontend` und die Node.js-Version auf 22 oder neuer setzen. Die eingecheckte `vercel.json` baut den schreibgeschützten Modus und unterstützt direkte Links zu den SPA-Ansichten.

Ohne `VITE_API_BASE_URL` zeigt Vercel die mitgelieferten Simulationsdaten samt PDFs und Exporten. Diese Ansicht funktioniert für die Vorführung auch ohne erreichbares Backend.

Für aktuelle Simulatordaten auf Vercel eine **eigene** Spring-Instanz mit eigenem Datenverzeichnis starten:

```bash
LEITSTAND_BIND_ADDRESS=127.0.0.1 LEITSTAND_PORT=8092 \
LEITSTAND_PUBLIC_DEMO=true LEITSTAND_DEMO_MODE=true LEITSTAND_SEED_DEMO=true \
LEITSTAND_PUBLIC_ORIGIN=https://DEIN-PROJEKT.vercel.app LEITSTAND_TELEGRAM=false \
LEITSTAND_LOCATION=Demo-Baustelle LEITSTAND_DATA_DIR="$PWD/leitstand/backend/data/public-demo" \
gradle -p leitstand/backend bootRun
```

Den Port **8092** dieser Instanz über einen HTTPS-Tunnel erreichbar machen. In Vercel `VITE_API_BASE_URL` auf den HTTPS-Origin des Tunnels setzen, ohne `/api` und ohne Zugangsdaten. Danach neu bauen. `LEITSTAND_PUBLIC_ORIGIN` muss exakt dem Origin der aufgerufenen Vercel-Domain entsprechen. Der öffentliche Backend-Modus gewährt Lesezugriff auf ausgewählte Simulationsendpunkte und verweigert Schreibzugriffe serverseitig. Login, PINs und Robotersteuerung bleiben beim lokalen Leitstand. Bei einem Ausfall des Tunnels wechselt das Frontend automatisch zur markierten Offline-Demo.

Die Ansichten verwenden die in diesem Branch implementierten REST- und SSE-Endpunkte. Video und weitere nur im OpenAPI-Entwurf beschriebene Funktionen stehen in dieser Demo nicht zur Verfügung.

## 3D-Dateien neu erzeugen

```bash
gradle -p protocol jar
.venv/bin/python tools/mujoco_web.py export
```

Der Export kompiliert beide Szenen mit `SimRobot` und erzeugt die Kartenliste `maps.json` sowie Geometrien, Texturen, Startposen, Rundgänge und Prüfexporte in `leitstand/frontend/public/mujoco/`. Die Kameraaufnahmen kommen aus MuJoCo. Die Prüfregeln von Java verarbeiten die bekannten Eigenschaften des Simulationsszenarios. Der öffentliche Build spielt die gespeicherten Ergebnisse ab und braucht dafür weder Zugangsdaten noch einen lokalen Dienst. Der lokale Dienst verwendet dieselbe `SimRobot.drive()`-Methode wie Oguz’ Tastatur-Tool.

Das B2-Modell basiert auf den [offiziellen Unitree-MuJoCo-Assets](https://github.com/unitreerobotics/unitree_mujoco/tree/1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d/unitree_robots/b2). Das verkleinerte GLB und die BSD-3-Clause-Lizenz liegen in `frontend/public/models/`. Mit `tools/fetch_b2_model.sh` und `tools/export_b2_web.py` lässt sich das GLB neu erzeugen. Der GLB-Export benötigt MuJoCo, NumPy und Fast Simplification.
