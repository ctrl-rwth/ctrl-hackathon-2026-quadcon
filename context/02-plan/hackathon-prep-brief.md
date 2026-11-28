# CTRL Construction Robotics Hackathon 2026 — Site Safety Patrol hazırlık brief'i

Son güncelleme: 26 Kasım 2026

Bu dokümandaki her bilgi üç etiketten birini taşır:

- **[Doğrulandı]** — kaynağından okundu (etkinlik sayfası, kit reposu, Unitree repoları, BG BAU).
- **[Hipotez]** — makul ama teyit edilmedi; Cuma günü sorulacak.
- **[Öneri]** — benim yorumum / tasarım tercihim, gerçek değil.

---

## 1. Tek bakışta

- **Görev:** robot dog şantiyeyi dolaşacak, her ladder'ı kontrol edecek, sonucu canlı veri olarak teslim edecek. Partner: nesseler gruppe. [Doğrulandı]
- **Robot:** Unitree B2 (kit reposu bu modeli simüle ediyor). [Doğrulandı]
- **Kritik bulgu 1:** kit simülasyonunda B2 yürüyemiyor. Unitree'nin walking controller'ı (`SportClient` arkasındaki sport service) sadece gerçek robotta var. [Doğrulandı]
- **Kritik bulgu 2:** kit'teki MuJoCo B2 modelinde kamera ve LiDAR yok; sadece IMU, eklem sensörleri ve gövde pozisyonu var. Yani perception ve navigation kit simünde test edilemez. [Doğrulandı — `b2.xml` içinden]
- **Sonuç:** [Öneri] bu challenge locomotion yarışması değil. Yürüme problemi gerçek robotta hazır çözülmüş geliyor. Kazandıran kısım mission katmanı: ladder'ı bul → konumla → kurala göre değerlendir → canlı veri olarak yayınla.
- **Jüri kriterleri:** sayfada yok; 13 Kasım online kickoff'ta anlatıldı. Elimizde değil. [Doğrulandı: yok]

---

## 2. Etkinlik [Doğrulandı]

| | |
|---|---|
| Tarih | 27–29 Kasım 2026 |
| Yer | CTRL Lab, Süsterfeldstraße 200, 52072 Aachen |
| Takım | 3–5 kişi; her challenge'da 3 takım |
| Dil | İngilizce |
| Ödül | Toplam 10.000 €'ya kadar, en iyi takımlar arasında paylaşılır |
| Teslim | Pazar 12:00 — code, slides, demo videos |
| Pitch | Pazar 13:00'ten itibaren — yaklaşık 5 dk pitch + 3 dk Q&A |
| Getir | Kendi laptop'un; lab'de yatacaksan uyku tulumu |

**Program** (sayfa saatlerin değişebileceğini söylüyor):

- **Cuma 27 Kasım:** 17:00 welcome + safety briefing · 17:15 keynotes · 18:00 challenge presentations · 19:00 dinner + partner fair · 20:00 hacking başlar
- **Cumartesi 28 Kasım:** 09:00 kahvaltı · 09:45 stand-up · 10:00 hacking + mentoring · 12:30 öğle · 13:30 challenge check-ins · 14:00 hacking · 15:30 fireside chat · 16:00 hacking · 19:00 dinner + party
- **Pazar 29 Kasım:** 09:00 kahvaltı · 09:45 stand-up (pitch sırası, teslim kuralları) · 10:00 final hacking · 12:00 hand-in · 13:00 pitches · 15:30 jüri · 16:00 ödüller · 17:00 bitiş

Net çalışma süresi: Cuma 20:00 → Pazar 12:00, yani yaklaşık 40 saat (uyku dahil).

**Supporters arasında dikkat çekenler:** MYBOTSHOP (Unitree B2 için ROS 2 stack satan firma), OpenAI, SMAROBIX (kit'i hazırlayan), ifm (endüstriyel sensör), ABB Robotics, Festo, Booster Robotics, igus RBTX.

---

## 3. Simulation kit [Doğrulandı — repo klonlanıp okundu]

Repo: `smarobix/ctrl-hackathon-2026-kit` (son commit 18 Kasım 2026). Üç klasör var; bizi ilgilendiren `unitree-mujoco/`.

**Ne yapıyor:** Unitree'nin kendi MuJoCo simülatörünü (`unitree_mujoco`) Docker içinde çalıştırıyor ve robotun low-level arayüzünü Unitree DDS üzerinden yayınlıyor — gerçek robotun yaptığı gibi. Yanında ROS 2 Humble + Unitree mesaj paketleri olan ikinci bir container (`ros`) var.

**Çalıştırma (README'den):**

```bash
git clone https://github.com/smarobix/ctrl-hackathon-2026-kit
cd ctrl-hackathon-2026-kit/unitree-mujoco
docker compose up --build -d      # ilk build yaklaşık 10 dakika, image ~3 GB
# tarayıcı: http://localhost:6081/vnc.html  → Connect
docker compose exec ros bash
ros2 topic list                   # /lowstate, /lowcmd, /sportmodestate, ...
python3 /root/examples/watch_lowstate.py b2
docker compose down
```

B2 birkaç saniye sonra ayağa kalkar (Unitree'nin stand örneği otomatik çalışıyor).

**Topic'ler:**

| Topic | B2 tipi | İçerik |
|---|---|---|
| `/lowstate` | `unitree_go/LowState` | eklemler + IMU, 200 Hz |
| `/lowcmd` | `unitree_go/LowCmd` | eklem komutları (CRC ile) |
| `/sportmodestate` | `unitree_go/SportModeState` | gövde pozisyonu ve hızı |

B2'nin 12 motoru `motor_state` / `motor_cmd` dizilerinin ilk 12 elemanı. Sıra: front right, front left, rear right, rear left; her bacakta hip, thigh, calf.

**Ağ izolasyonu:** sim DDS domain 1'de ve loopback (`lo`) arayüzünde. Gerçek Unitree robotları domain 0'da ve robotun kendi ağında. Host'tan sim'e bağlanmak için:

```bash
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp ROS_DOMAIN_ID=1
export CYCLONEDDS_URI=file://$PWD/cyclonedds-lo.xml
```

Gerçek robota geçerken bu iki ayar kaldırılıyor.

**Sim'de olmayanlar:**

- Walking controller yok (`SportClient`, `/api/sport/request` sadece gerçek robotta).
- Kamera, depth, LiDAR yok (`b2.xml` ve `scene.xml` içinde tek bir `<camera>` etiketi yok). Modeldeki sensörler: 12 eklemin pozisyon/hız/torku, IMU (quaternion, gyro, accelerometer), gövde frame pozisyonu ve lineer hızı.
- Sahne: düz zemin + birkaç kutu/basamak. Şantiye ya da ladder yok.

**Senin makinen için notlar:**

- Kit host tarafında ROS 2 Humble varsayıyor. Senin ThinkPad'in Ubuntu 24.04 + Jazzy. [Öneri] ROS işini `ros` container'ının içinde yap; kendi paket klasörünü `compose.yaml`'a ek bir volume olarak bağla. Jazzy ↔ Humble arası DDS haberleşmesi basit mesajlarda çoğu zaman çalışır ama garanti değildir; denemeden güvenme.
- Kit'te `robot_env.py` adında bir workaround var: Cyclone DDS 0.10.2, yeni glibc ile (Ubuntu 24.04'te görülmüş) SDK'nın `<Tracing>` bloğu yüzünden abort ediyor. `unitree_sdk2_python`'ı host'a doğrudan kurarsan aynı hatayı görebilirsin; çözüm o dosyadaki gibi `<Tracing>` bloğunu config string'inden silmek.
- `compose.yaml` container'lara host network, host PID namespace ve `BPF, PERFMON, SYS_ADMIN, SYS_PTRACE, NET_ADMIN` capability'leri veriyor. Dosyadaki yorum bunun SMAROBIX'in gözlem aracı (Insights probe) için olduğunu söylüyor. İstemezsen `cap_add` ve `pid: host` satırlarını silebilirsin; sim'in bunlara ihtiyacı olmaması gerekir ama bunu test etmedim.
- Issues sekmesini okuyamadım (erişim engellendi); orada organizatör duyurusu olabilir, bir göz at.

---

## 4. Gerçek B2'nin arayüzü [Doğrulandı — Unitree repolarından]

Robotun iki kontrol katmanı var. Bu ayrımı anlamak tüm mimarinin temeli.

**Low-level (`/lowcmd`):** her motor için `q` (hedef açı), `dq` (hedef hız), `tau` (feedforward tork), `kp`, `kd` gönderirsin. Dengeyi, adım atmayı, zemin temasını sen çözmek zorundasın. Kit sim'i sadece bu katmanı veriyor.

**High-level (sport service):** gövdeye hız komutu verirsin, bacakları Unitree'nin controller'ı yönetir. `unitree_sdk2py.b2.sport.sport_client.SportClient` içindeki metotlar:

- `Move(vx, vy, vyaw)` — ileri hız, yan hız, dönme hızı
- `StandUp()`, `StandDown()`, `BalanceStand()`, `RecoveryStand()`
- `StopMove()`, `Damp()`
- `MoveToPos(x, y, yaw)`, `TrajectoryFollow(path)` (30 noktalık path)
- `SwitchGait`, `BodyHeight`, `SpeedLevel`, `ClassicWalk`, `FreeWalk`, `FastWalk`, `VisionWalk`

ROS 2 tarafında aynı şey `/api/sport/request` topic'ine `unitree_api/msg/Request` mesajı yayınlanarak yapılıyor (`api_id` + JSON parametre; `Move` için `{"x": vx, "y": vy, "z": vyaw}`); `unitree_ros2/example` içinde `b2_sport_client.cpp` örneği var.

**Kamera:** `FrontVideoClient` ve `BackVideoClient`, `GetImageSample()` ile sıkıştırılmış görüntü byte'ları döndürüyor; Unitree'nin örneği bunu `cv2.imdecode` ile açıyor.

**Durum:** `SportModeState` mesajında `position[3]`, `velocity[3]`, `yaw_speed`, `imu_state`, `foot_force[4]`, `range_obstacle[4]` var. Bu, robotun kendi odometry tahmini.

**B2 donanımı (Unitree'ye göre):** 3D LiDAR ×1 + depth camera ×2 + optical camera ×2, ama konfigürasyona göre değişiyor. Ağırlık pille birlikte 60 kg. Etkinlikteki robotun hangi konfigürasyon olduğu bilinmiyor.

**MYBOTSHOP stack'i [Hipotez]:** MYBOTSHOP etkinliğin supporter'ı ve B2 için "QRE B2" adında bir ROS 2 Humble stack'i satıyor: `twist_mux` ile `cmd_vel`, `B2Modes.srv` ile stand/gait, `slam_toolbox` + Nav2, port 9000'de web dashboard, `ROS_DOMAIN_ID=10`. Etkinlikteki köpek bu stack ile geliyorsa SLAM, Nav2 ve `cmd_vel` hazır demektir ve iş çok kolaylaşır. Gelmiyorsa ham Unitree SDK ile çalışılır. Bunu Cuma günü ilk soru olarak sor.

---

## 5. "Ladder check" ne demek? [Doğrulandı: sayfa tanımlamıyor]

Etkinlik sayfası neyin kontrol edileceğini söylemiyor. Almanya'da şantiye ladder'ları için BG BAU'nun B 131 bilgi föyü (Anlegeleitern) ölçülebilir kurallar veriyor. Robotun kontrol edebileceği adaylar:

| Kural (BG BAU B 131) | Değer | Robot nasıl ölçer? |
|---|---|---|
| Anlegewinkel (yaslanma açısı) | Sprossen ladder: 65–75°; Stufen ladder: 60–70° | Depth/LiDAR ile ladder'ın 3D doğrultusu → zeminle açı |
| Überstand (çıkış noktasının üstünde kalan boy) | En az 1,00 m (ya da başka tutunma imkânı) | 3D'de ladder üst ucu ile çıkış kotu farkı |
| Kaymaya/devrilmeye karşı sabitleme | Üstten bağlama, ayak sabitleme, ayak genişletme vb. | Görsel (VLM ya da sınıflandırıcı) |
| Hasar | Kırık/eğik basamak ya da yan kiriş olan ladder kullanılmaz | Görsel, yakın çekim |
| Erişim yolu olarak yükseklik farkı | En fazla 5,00 m | 3D ölçüm |
| Periyodik kontrol belgesi | Leiterkontrollbuch, Prüfliste ya da Prüfplakette | Etiket yakın çekim + OCR/VLM |
| Trafik alanındaki ladder | Bariyerle emniyete alınmalı | Görsel |

[Öneri] Ölçülebilir olanları (açı, Überstand) geometriyle, nitel olanları (sabitleme, hasar, etiket) görsel modelle çöz. Jüriye "ölçülebilen şeyi ölçtük, AI'ı sadece gereken yerde kullandık" demek güçlü bir argüman.

---

## 6. Cuma 18:00 challenge presentation'da sorulacaklar

1. "Check" tam olarak hangi kusurları kapsıyor? nesseler'in kendi checklist'i var mı?
2. "Live data" hangi sisteme, hangi formatta gidecek? (dashboard, BIM, kendi yazılımları?)
3. B2'de hangi sensörler takılı? LiDAR var mı, depth camera var mı?
4. Robot hangi yazılımla geliyor: MYBOTSHOP ROS 2 stack mi, ham Unitree SDK mi? Hazır harita / SLAM / Nav2 var mı?
5. 3 takım için kaç robot var? Robot zamanı nasıl paylaşılacak?
6. Demo ortamı nasıl? Kaç ladder, hangi tipler (Anlegeleiter, Stehleiter)? Kasıtlı hatalı kurulmuş olanlar var mı?
7. Otonom navigasyon şart mı, teleop kabul mü?
8. Robota kendi sensörümüzü / bilgisayarımızı takabilir miyiz? Onboard PC'ye erişim var mı?
9. OpenAI API kredisi veriliyor mu? Dış API kullanımı serbest mi?
10. Jüri kriterleri ve ağırlıkları (kickoff'ta söylenenler elimizde yoksa).

---

## 7. Stratejik çıkarımlar [Öneri]

1. **Locomotion yazma.** Gerçek robotta `Move(vx, vy, vyaw)` hazır. MuJoCo'da B2'yi yürütmek için gait controller yazmak 40 saatlik bir hackathon'da boşa giden emek olur.
2. **Robot zamanı darboğaz olacak.** Challenge başına 3 takım var ve kit'in kendi amacı "gerçek robottaki zamanından önce kod denemek". Mimarinin robotsuz test edilebilir olması gerekiyor.
3. **İlk robot seansında veri topla.** Kamera görüntüsü + pose kaydet (rosbag ya da düz dosya). Perception'ı sonra bu kayıtlar üzerinde laptop'ta geliştir.
4. **Önce uçtan uca ince bir dilim.** Cumartesi öğlene kadar kötü ama çalışan bir bütün; sonra her bloğu iyileştir.
5. **Ürün "canlı veri".** nesseler bir inşaat firması; onların gözünde değer robotun yürümesi değil, şantiye şefinin ekranına düşen kayıt.
6. **Güvenlik.** B2 60 kg. Unitree'nin kendi örneği bile robotun etrafının boş olmasını şart koşuyor. Site safety challenge'ında güvensiz bir demo en kötü izlenim olur; biri her zaman durdurma komutunda olsun.

---

## 8. Önerilen mimari [Öneri]

Beş blok, her biri ayrı test edilebilir:

1. **Base interface** — tek bir `(vx, vy, vyaw)` arayüzü. Arkasında gerçek robotta `SportClient.Move` (ya da MYBOTSHOP `cmd_vel`), robotsuz çalışırken hızları integre eden basit bir kinematik "sahte köpek". Mission kodu hangisiyle konuştuğunu bilmez.
2. **Ladder detection** — kamera görüntüsünde ladder'ı bul. Standart COCO-eğitimli detector'larda "ladder" sınıfı yok; text prompt alan open-vocabulary bir detector (ör. Ultralytics YOLOE) ya da ladder dataset'iyle fine-tune gerekir.
3. **Localization + dedup** — piksel + depth → kamera frame'inde 3D nokta → TF zinciriyle map frame. Aynı ladder'ı iki kez saymamak için mesafe eşiğiyle eşleştirme.
4. **Assessment** — Bölüm 5'teki kurallar. Çıktı: kural bazında pass/fail + ölçülen değer + kanıt fotoğrafı.
5. **Live report** — ladder başına yapılandırılmış kayıt (id, konum, zaman, kontroller, kanıt) → canlı dashboard (harita üzerinde yeşil/kırmızı işaret).

Hepsini bağlayan: **mission FSM** — PATROL → DETECT → APPROACH → INSPECT → REPORT → sıradaki.

**MVP basamakları:**

| Seviye | İçerik | Hedef zaman |
|---|---|---|
| L0 | Teleop + kamera → ladder detection → foto/zaman/konum kaydı → canlı liste | Cumartesi öğle |
| L1 | Açı ölçümü + kural referanslı verdict | Cumartesi akşam |
| L2 | Otonom waypoint patrol + dedup | Cumartesi gece |
| L3 | Nitel kontroller (sabitleme, hasar, etiket) + rapor export | Pazar sabah, sadece zaman kalırsa |

L0 tek başına görev cümlesini karşılar. Üst seviyeler jüri puanı içindir.

**Referans mimari:** `Adyansh04/go2-ros2-inspection` — Go2 ile aynı fikrin açık bir örneği (YOLOE detection, depth→map konumlama, dedup, zone bazlı rapor; ROS 2 Jazzy + Gazebo Harmonic + CHAMP + RTAB-Map + Nav2). README lisans belirtmiyor; mimariyi incelemek için kullan, kodu kopyalama.

---

## 9. Bilgi haritan

**Güçlü olduğun, doğrudan kullanılacak şeyler:**

- ROS 2 node, TF2, custom message, service yazımı (bunker-odometry projesi, C++).
- Kalman filter ve state estimation (CALPAD, drone hackathon).
- ArUco + Kalman + FSM ile mission mantığı (Catch the Drone hackathon) — buradaki mission FSM ile aynı desen.
- Kamera perception ve PyTorch (CALPAD lane detection).
- MuJoCo'ya aşinalık (Collaborative Intelligent Humanoid Robots dersi).
- Docker içinde ROS 2 çalıştırma deneyimi.
- Pitch deneyimi (Career Competition'da AMR incident response konsepti, ikincilik).
- Donanım: RTX A5500'lü ThinkPad — detector'ı lokalde rahat çalıştırır.

**Kayıtlarımda görünmeyen, muhtemelen yeni olan konular** (yanlışsam düzelt):

- Unitree SDK2 ve DDS katmanı: domain, network interface, CycloneDDS config.
- Legged robotun iki kontrol katmanı (low-level vs sport mode) ve neden ayrı oldukları.
- SLAM ve Nav2 (CALPAD'de LiDAR SLAM ve localization Rachel'ın kısmıydı).
- Open-vocabulary detection ve VLM'den yapılandırılmış çıktı almak.
- Depth'ten 3D geometri: back-projection, doğru/düzlem fit, açı ölçümü.
- İnşaat tarafı: ladder kuralları, şantiye raporlama.
- Canlı veri yayını: rosbridge / WebSocket / MQTT, dashboard.

---

## 10. 26 Kasım hazırlık listesi (yola çıkmadan)

1. Kit'i klonla, `unitree-mujoco` image'ını evdeki internetle build et, noVNC'de B2'yi gör, `watch_lowstate.py b2` çalıştır. (~20 dk)
2. Detector'ı ve ağırlıklarını şimdiden indir. YOLOE text encoder'ı ilk kullanımda indiriyor; etkinlik Wi-Fi'ına bırakma. Laptop'ta bir ladder fotoğrafında "ladder" prompt'uyla dene.
3. Telefonla 10–20 kısa ladder videosu/fotoğrafı çek (farklı açı, bağlı/bağsız). Perception için elindeki tek test verisi bu olacak.
4. Bölüm 5'teki tabloyu oku; Bölüm 6'daki soruları telefona kaydet.
5. Boş bir repo iskeleti aç: `base_interface`, `ladder_detector`, `ladder_localizer`, `ladder_assessor`, `mission_fsm`, `reporter`.
6. Kickoff'tan elinde ne varsa (slides, jüri kriterleri, takım listesi) bu Project'e yükle.

---

## 11. Öğrenme sırası [Öneri]

Her biri kısa bir oturum; sıra, birinin çıktısı diğerinin girdisi olacak şekilde:

1. Robotun iki katmanı: `LowCmd` (q, dq, kp, kd, tau) ile sport mode neden ayrı?
2. DDS / ROS 2 tesisatı: domain, interface, sim ↔ gerçek robot geçişi.
3. Kamera geometrisi: piksel + depth → 3D nokta; TF zinciri camera → base → map.
4. Ladder açısı: nokta bulutundan doğrultu, IMU'nun yerçekimi vektörünü düşey referans olarak kullanmak.
5. Open-vocabulary detection: text prompt neden çalışıyor?
6. Data association / dedup: Kalman'daki measurement gating ile aynı fikir.
7. Mission FSM: durumlar, geçişler, hata durumları.
8. Pitch: problem → maliyet → demo → şantiye iş akışına entegrasyon.

Hackathon sonrası, locomotion'a ilgin için: arama sırasında `ArturPrentki/mpc` (ROS 2 Jazzy, Go2, convex MPC + whole-body control, MuJoCo) çıktı. İncelemedim; sadece işaret ediyorum.

---

## 12. Riskler

| Risk | Karşılık |
|---|---|
| Kit sim'de yürüme ve kamera yok | Robotsuz test için sahte base + kayıtlı görüntüler |
| Jazzy (host) ↔ Humble (kit, robot) | ROS işini Humble container'ında yap |
| Etkinlik Wi-Fi'ı | Model ve image'ları önceden indir |
| Robotta depth/LiDAR olmayabilir | Yedek plan: yalnız RGB + görsel model; açı için yandan 2D tahmin (perspektif hatası var) |
| Robot zamanı az | İlk seansta veri kaydı; geliştirme offline |
| "Check" tanımı belirsiz | Cuma 18:00'de netleştir; mimari kural tablosunu değiştirilebilir tutsun |

---

## 13. Kaynaklar

- Etkinlik sayfası: https://ctrl-rwth.de/events/ctrl-hackathon-2026
- Simulation kit: https://github.com/smarobix/ctrl-hackathon-2026-kit
- Unitree MuJoCo: https://github.com/unitreerobotics/unitree_mujoco
- Unitree SDK2 Python: https://github.com/unitreerobotics/unitree_sdk2_python
- Unitree ROS 2: https://github.com/unitreerobotics/unitree_ros2
- Unitree B2 ürün sayfası: https://www.unitree.com/b2
- MYBOTSHOP B2 dokümantasyonu: https://www.docs.mybotshop.de/b2.html
- BG BAU B 131 (Anlegeleitern): https://www.bgbau.de/fileadmin/Medien-Objekte/Medien/Bausteine/b_131/b_131.pdf
- Referans inspection stack: https://github.com/Adyansh04/go2-ros2-inspection
- Ultralytics YOLOE: https://docs.ultralytics.com/models/yoloe
- MuJoCo (Project açıklamasındaki link): https://github.com/google-deepmind/mujoco
