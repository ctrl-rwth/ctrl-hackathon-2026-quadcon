# Leitstand ↔ Roboter: Vertrag für das Roboter-/Mapping-Team

Der Leitstand spricht über **rosbridge** (WebSocket, JSON) mit ROS 2 Humble auf dem Jetson. Er
braucht keine ROS-Installation. Bestehende Topics aus `docs/INTERFACES.md` werden weiterverwendet;
neu sind nur die mit ★ markierten. Änderungen an Topic-Namen bitte per PR in beiden Dateien.

## 1. Auf dem Jetson einzurichten

```bash
sudo apt install ros-humble-rosbridge-suite ros-humble-web-video-server
ros2 launch rosbridge_server rosbridge_websocket_launch.xml port:=9090
ros2 run web_video_server web_video_server --ros-args -p port:=8080 -p server_threads:=2
```

Leitstand-Konfiguration (`.env`): `ROBOT_ROSBRIDGE_URL=ws://<jetson>:9090`,
`ROBOT_VIDEO_BASE=http://<jetson>:8080`. Der Videoport wird **nur vom Leitstand-Backend** abgerufen
(Proxy mit Sitzungs-Token), Browser greifen nicht direkt darauf zu.

## 2. Konventionen

- Frame `map`, Einheit Meter, Winkel in Radiant. x nach vorn/rechts wie im Karten-PNG gemäß
  `map.yaml`: `origin` = Pose der **linken unteren** Bildecke (ROS-map_server-Konvention), Bildzeile 0
  ist oben. Pixel (u, v) → Meter: `x = origin_x + (u + 0.5)·res`, `y = origin_y + (H − v − 0.5)·res`
  (bei `origin_yaw = 0`; sonst Drehung um den Ursprung). `yaw` = 0 entlang +x, gegen den Uhrzeigersinn positiv.
- Zeitstempel: ROS-Zeit des Messzeitpunkts (Bildaufnahme, Scan), nicht der Sendezeit.

## 3. Topics und Services

| Topic / Service | Typ | Richtung | Bedeutung |
|---|---|---|---|
| ★ `/robot_pose` | `geometry_msgs/PoseStamped` (frame `map`) | Roboter → Leitstand | Pose ≥ 5 Hz |
| ★ `/localization/quality` | `std_msgs/Float32` 0..1 | Roboter → Leitstand | Güte der Lokalisierung (Preflight braucht ≥ 0.6) |
| ★ `/patrol/plan` | `nav_msgs/Path` (frame `map`) | Roboter → Leitstand | geplante Wegpunkte; erster Pose = aktuelles Ziel |
| ★ `/patrol/state` | `std_msgs/String` (JSON, s. u.) | Roboter → Leitstand | Zustand der Mission auf dem Roboter |
| ★ `/patrol/command` | `std_msgs/String` (JSON, s. u.) | Leitstand → Roboter | start, pause, resume, abort, goto_ladder |
| `/safety/estop` | `std_msgs/Bool` | Leitstand → motion_guard | `true` = sofort stoppen (latched bis `/safety/reset`) |
| `/safety/status` | `std_msgs/String` (JSON) | motion_guard → Leitstand | `level` OK/SLOW/STOP/IDLE, `reasons` |
| `/lowstate` | `unitree_go/LowState` | B2 → Leitstand | Akku (`bms_state.soc`), Temperaturen |
| ★ `/perception/detections` | `std_msgs/String` (JSON, Schema `PerceptionDetections` in openapi.yaml) | Detektion → Leitstand | Boxen für das Live-Overlay, max. 15 Hz |
| ★ `/navigation/no_go_zones` | `std_msgs/String` (JSON, Schema `ZoneList`) | Leitstand → Navigation (latched) | Sperrzonen als Polygone im Frame `map` |
| Kamera-Topic für Video | `/camera_depth/head/color/image_raw` (aus `config/bag.yaml`) | über `web_video_server` | MJPEG `…/stream?topic=…&type=mjpeg&quality=60&width=1280&height=720` |

### `/patrol/command` (Leitstand → Roboter)

```json
{"command": "start", "patrol_id": "P-2026-11-28-01", "scope": {"kind": "all"}}
{"command": "start", "patrol_id": "P-…", "scope": {"kind": "zone", "zone_id": "halle-nord"}}
{"command": "goto_ladder", "patrol_id": "P-…", "ladder_id": "LE734255", "pose": {"x": 3.2, "y": 4.1, "yaw": 1.57}}
{"command": "pause"}   {"command": "resume"}   {"command": "abort"}
```

### `/patrol/state` (Roboter → Leitstand, bei jeder Änderung und 1 Hz)

```json
{"patrol_id": "P-…", "phase": "SEARCH|APPROACH|INSPECT|RETURN|IDLE",
 "paused": false, "ladders_found": 3, "ladders_inspected": 2,
 "current_ladder_id": "UNIDENTIFIED-2", "eta_s": 240, "error": null}
```

Der Leitstand führt seinen eigenen Zustandsautomaten (IDLE → PREFLIGHT → STARTING → RUNNING ⇄
PAUSED → RETURNING → COMPLETED, ABORTED, EMERGENCY_STOPPED, ERROR) und leitet ihn aus diesen
Meldungen und eigenen Befehlen ab. Bleibt `/patrol/state` 5 s aus, gilt die Verbindung als verloren.

## 4. Inspektionen

Inspektionsergebnisse kommen **nicht** über ROS, sondern per HTTP an den Leitstand:
`POST /api/inspections` (Schema `InspectionResult`) und Fotos per `POST /api/evidence`.
Die Python-Patrouille (`ssp/java_protocol.py`) wird dafür um einen Sender ergänzt.
