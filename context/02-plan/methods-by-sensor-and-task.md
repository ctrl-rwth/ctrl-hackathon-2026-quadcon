# Site Safety Patrol — sensör ve görev bazında yöntemler

Son güncelleme: 26 Kasım 2026

Etiketler:
- **[Biliyorsun]** — derslerinde ya da projelerinde doğrudan yaptığın şey
- **[Uyarlama]** — temeli var, robot köpeğe uyarlanacak
- **[Yeni]** — sıfırdan öğrenilecek

"Hackathon seçimi" = 40 saatte en az riskle çalışan yöntem. "Araştırma seviyesi" = literatürde en iyi sonuç veren ama hackathon'da yazılmayacak yöntem; bilmek, jüriye cevap verebilmek için.

---

## 1. Sensörler ve her birinden ne çıkar

B2 katalog konfigürasyonu: 3D LiDAR ×1, depth camera ×2, optical camera ×2 (konfigürasyona göre değişiyor). MYBOTSHOP'un B2 paketinde LiDAR olarak dual Livox Mid-360, depth camera olarak RealSense D435i/D405 driver'ları var. Etkinlikteki robotun hangileri taktığı Cuma netleşecek.

| Sensör | Ham çıktı | Yöntem | Ne üretir | Etiket |
|---|---|---|---|---|
| IMU (gövde) | açısal hız, ivme, quaternion | Complementary / Mahony filtre ya da EKF (robot içinde hazır) | Gövde yönelimi (roll, pitch, yaw); **yerçekimi vektörü = düşey referans** | [Biliyorsun] (Kalman) |
| Eklem encoder'ları (12) | açı, hız, tork | Forward kinematics | Ayakların gövdeye göre konumu | [Biliyorsun] (Robotics dersi) |
| Ayak kuvvet sensörü (4) | `foot_force[4]` | Eşik ya da olasılıksal contact detection | Hangi ayak yerde | [Yeni] |
| IMU + kinematik + contact | — | **Leg-inertial odometry**: yerdeki ayak sabit kabul edilir, gövde hızı ondan çıkarılır, IMU ile EKF'de birleştirilir | Kısa vadede iyi, uzun vadede kayan pose (`SportModeState.position`) | [Uyarlama] — robot bunu kendi yapıyor, sen sadece kullanıyorsun |
| 3D LiDAR | nokta bulutu, ~10 Hz | Deskew → **LiDAR-inertial odometry (FAST-LIO2)** → harita; 2D'ye izdüşüm (`pointcloud_to_laserscan`) → Nav2 costmap | Kaymayan pose + 3D harita + engel bilgisi | [Yeni] |
| Depth camera | derinlik görüntüsü | Back-projection (piksel + derinlik → 3D nokta), ROI kırpma, RANSAC / PCA ile doğru ya da düzlem fit | Ladder'ın 3D konumu ve doğrultusu | [Uyarlama] (kamera modeli CALPAD'den) |
| RGB kamera (ön/arka) | renkli görüntü | **Object detection** (YOLOE / fine-tuned YOLO), VLM ile nitel kontrol, etiket için OCR | Ladder kutusu/maskesi, kusur kararı, kanıt fotoğrafı | [Uyarlama] (PyTorch CALPAD'den) |

### Neden leg odometry kayar? (fiziksel sezgi)
Leg odometry "yerdeki ayak kaymıyor" varsayımına dayanıyor. Ayak kaydığında, robot yumuşak zemine bastığında ya da contact yanlış algılandığında bu varsayım bozulur ve her adımın küçük hatası birikir. Yaw ve mutlak konum gözlemlenemez: robotun içinden bakınca "kuzeyin nerede olduğunu" söyleyen hiçbir ölçüm yok. Bu yüzden literatürdeki bütün sistemler leg-inertial tahminin üstüne dışarıya bakan (exteroceptive) bir sensör ekliyor: LiDAR, kamera ya da GPS.

---

## 2. Görev sırasına göre pipeline

Sıra, verinin akış sırası: her adımın çıktısı bir sonrakinin girdisi.

### T0 — Bring-up ve güvenlik
| | |
|---|---|
| Girdi | robot, laptop, ağ |
| Hackathon seçimi | Unitree SDK2 ya da (gelirse) MYBOTSHOP stack; teleop (gamepad / klavye); **her zaman bir durdurma tuşu** (`StopMove()` / `Damp()`) |
| Çıktı | Robota hız komutu verebilmek, state okuyabilmek |
| Etiket | [Uyarlama] (ROS 2 node'ları biliyorsun; DDS domain/interface ayarı yeni) |

### T1 — Lokalizasyon ve harita (robot nerede?)
| Seçenek | Ne zaman | Etiket |
|---|---|---|
| **A. Robotun kendi odometry'si** (`SportModeState.position`) | En basit; kısa patrol, birkaç on metre | [Biliyorsun] (kullanmak) |
| **B. A + fiducial (AprilTag/ArUco) düzeltmesi** | LiDAR yoksa ya da zaman azsa. Bilinen yerlere tag koy, robot tag'i gördükçe kaymayı sıfırla | [Biliyorsun] — Catch the Drone'da ArUco + Kalman yaptın |
| **C. FAST-LIO2** (LiDAR + IMU) | LiDAR varsa en iyi seçim. Feature çıkarmayan direct yöntem, Livox Mid-360 ile yaygın kullanılıyor | [Yeni] |
| **D. slam_toolbox** (2D lazer taraması) | MYBOTSHOP stack gelirse hazır | [Yeni] |
| Araştırma seviyesi | Pronto (EKF: IMU + leg + stereo + LiDAR), MUSE, InEKF / Invariant Smoother, LVI-Q (LiDAR-visual-inertial-kinematic, tightly coupled) | bilmek yeter |

Hackathon seçimi: **robot neyle gelirse onu kullan (A veya D), üstüne B'yi güvenlik ağı olarak ekle.** C'yi sıfırdan kurmak, LiDAR driver'ı + extrinsic kalibrasyon + tuning demek; 40 saatte riskli.

Çıktı: `map → base_link` TF'i.

### T2 — Navigasyon / patrol (bir yerden bir yere git)
| Seçenek | Ne zaman | Etiket |
|---|---|---|
| **A. Teleop** | L0 seviyesi; jüriye "insan sürüyor, gerisi otonom" demek de kabul edilebilir olabilir (Cuma sor) | — |
| **B. Kendi go-to-goal controller'ın**: waypoint listesi, pose hatasından P kontrol → `Move(vx, vy, vyaw)` | Açık alan, az engel. Yarım günde yazılır | [Biliyorsun] (kontrol) |
| **C. Nav2**: global planner (NavFn / Smac) + local controller (Regulated Pure Pursuit ya da MPPI) + costmap | Engel çok, harita var. MYBOTSHOP stack ile hazır gelebilir | [Yeni] |
| Araştırma seviyesi | Elevation mapping + traversability, RL tabanlı lokal planlama | bilmek yeter |

Waypoint'ler nereden gelir? Basit hal: haritada elle seçilmiş noktalar. Gelişmiş hal: BIM / kat planından ladder olması beklenen alanlar (merdiven boşlukları, iskele) — jüride iyi puan getirir.

Çıktı: robot hedef noktada, kameraya bakılacak alan görüş açısında.

### T3 — Ladder detection (görüntüde ladder nerede?)
| Seçenek | Artı / eksi | Etiket |
|---|---|---|
| **A. YOLOE** (text prompt: "ladder") | Eğitim gerekmez, gerçek zamanlı, 10–50M parametre. Lisans AGPL-3.0 | [Yeni] |
| **B. Fine-tuned YOLO (YOLO11 / YOLO26)** + Roboflow ladder dataset'leri (ör. ~3k görüntü) | Domain'e göre daha isabetli; eğitim 1–2 saat (senin GPU'nda) | [Uyarlama] |
| **C. Grounding DINO** | En güçlü zero-shot ama 172–341M parametre, yavaş. Canlı değil, **otomatik etiketleme** için kullan | [Yeni] |
| **D. VLM'e fotoğraf gönder** | Sadece doğrulama / nitel karar için; detection için yavaş ve pahalı | [Yeni] |

Hackathon seçimi: **A ile başla**, yanlış pozitif çoksa robotla toplanan görüntüleri C ile otomatik etiketleyip B'yi eğit.

Ek adım — temporal filtre: tek karede görülen ladder'a güvenme, son N karenin M'sinde görüldüyse kabul et. Yanlış pozitifleri ciddi azaltır.

Çıktı: bounding box (ya da maske) + güven skoru.

### T4 — Ladder'ı haritada konumlandır
Akış:
1. Kutu/maske içindeki depth piksellerini al, **median** derinlik (outlier'a dayanıklı).
2. Back-projection: $X = (u - c_x)\,Z/f_x$, $Y = (v - c_y)\,Z/f_y$, $Z$ = derinlik. ($f_x, f_y, c_x, c_y$: kamera intrinsics)
3. TF zinciri: `camera_optical → base_link → odom → map`.

Depth yoksa: ladder'ın tabanının yere değdiği pikselden, kamera yüksekliği + düz zemin varsayımıyla mesafe (ground-plane intersection). Daha kaba ama çalışır.

Etiket: [Uyarlama] — kamera modeli ve TF'i biliyorsun.

Çıktı: ladder adayının `map` frame'deki $(x, y, z)$ konumu.

### T5 — Data association / dedup (bu ladder yeni mi, eskisi mi?)
| | |
|---|---|
| Hackathon seçimi | Nearest-neighbor + mesafe eşiği (gating): yeni ölçüm mevcut bir ladder'a < 1 m yakınsa onunla eşleştir, değilse yeni ladder aç. Eşleşen ladder'ın konumunu ölçümlerin ortalamasıyla güncelle |
| Bir adım iyisi | Her ladder için küçük bir Kalman filtresi; gating için Euclidean yerine Mahalanobis mesafesi |
| Etiket | [Biliyorsun] — Kalman'daki measurement gating ile aynı fikir |

Çıktı: tekil ladder listesi (id, konum, kaç kez görüldü).

### T6 — Yaklaş ve iyi bir bakış açısı al
| | |
|---|---|
| Neden | Açıyı ölçmek için ladder'ı **yandan** görmek gerekir; önden bakınca eğim neredeyse görünmez. Etiketi okumak için de yakından bakmak gerekir |
| Yöntem | Ladder konumundan, duvara paralel doğrultuda ~1.5–2 m uzakta bir "inspection pose" hesapla → T2'deki navigasyonla git |
| Etiket | [Uyarlama] (geometri) |

### T7 — Değerlendirme (kurala uyuyor mu?)
| Kontrol | Yöntem | Etiket |
|---|---|---|
| **Yaslanma açısı** (Sprossenanlegeleiter 65–75°) | Maske içindeki 3D noktalar → RANSAC ile outlier temizliği → **PCA**: en büyük özvektör = ladder doğrultusu → düşeyle açı. Düşey referans IMU'nun yerçekimi vektöründen (robot eğik dursa bile doğru düşey) | [Yeni] (PCA/RANSAC), [Biliyorsun] (IMU) |
| **Çıkış noktasının üstünde 1 m taşma** | Ladder'ın en üst noktası ile çıkış katının kotu (harita / kat bilgisi) arasındaki fark | [Yeni] |
| **Sabitleme, hasar, kontrol etiketi** | VLM'e fotoğraf + sabit soru listesi, **JSON şemasıyla** cevap iste (pass/fail/belirsiz + gerekçe) | [Yeni] |
| **Belirsizlik** | Ölçüm güveni düşükse "insan kontrolü gerekli" olarak işaretle — yanlış "güvenli" demekten iyidir | — |

Çıktı: kural bazında karar + ölçülen değer + kanıt fotoğrafı.

### T8 — Canlı veri / rapor
| Katman | Hackathon seçimi | Etiket |
|---|---|---|
| Kayıt şeması | JSON: `ladder_id, konum, zaman, kontroller[{kural, değer, karar}], foto, güven` | [Biliyorsun] |
| Taşıma | **rosbridge (WebSocket)** ya da **Foxglove**; ROS dışı sistemlere MQTT | [Yeni] |
| Görünüm | Basit web dashboard: harita üstünde yeşil/kırmızı işaret, tıklayınca fotoğraf + kurallar. En hızlısı Foxglove panelleri | [Yeni] |
| Arşiv | Patrol sonunda PDF/CSV rapor | [Biliyorsun] |

### T9 — Mission yönetimi (hepsini bağlayan)
| | |
|---|---|
| Hackathon seçimi | Basit FSM: `PATROL → DETECT → APPROACH → INSPECT → REPORT → PATROL`; her durumda timeout ve "başarısız → sonraki waypoint" geçişi |
| Alternatif | Behavior tree (`py_trees`, Nav2'nin BT'si) |
| Etiket | [Biliyorsun] — Catch the Drone'daki FSM |

---

## 3. Bilgilerinin üstüne eklenecekler (öncelik sırasıyla)

1. **Unitree SDK2 / DDS tesisatı** — her şeyin önkoşulu. Cuma gecesi ilk iş.
2. **Back-projection + TF zinciri ile 3D konum** — T4, T6, T7'nin temeli.
3. **RANSAC + PCA ile doğrultu ölçümü** — ladder açısı; jüriye "ölçtük" dedirten kısım.
4. **YOLOE / open-vocabulary detection** — eğitimsiz başlangıç.
5. **rosbridge / Foxglove ile canlı yayın** — görev cümlesindeki "live data".
6. **VLM'den yapılandırılmış çıktı** — nitel kontroller için.
7. (Robotla gelirse) **Nav2 ve slam_toolbox kullanımı** — yazmak değil, konfigüre etmek.
8. (Sadece bilgi) Leg-inertial odometry ve LIO'nun mantığı — jüri sorusuna cevap için.

---

## 4. Kaynaklar

- Pronto (IMU + leg odometry EKF, stereo + LiDAR düzeltme): https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7805780/
- MUSE (quadruped multi-sensor estimator): https://arxiv.org/pdf/2503.12101
- InEKF / Invariant Smoother ile LiDAR + GPS füzyonu: https://arxiv.org/abs/2504.20615v1
- LVI-Q (LiDAR-visual-inertial-kinematic odometry): https://arxiv.org/html/2510.15220
- FAST-LIO2: https://arxiv.org/pdf/2107.06829
- Quadruped + FAST-LIO2 + Nav2 (maden ortamı): https://arxiv.org/html/2603.04470
- YOLOE: https://arxiv.org/html/2503.07465v2
- Grounding DINO vs YOLOE karşılaştırma: https://playground.roboflow.com/models/compare/grounding-dino-vs-yoloe
- Ladder detection dataset (3115 görüntü): https://universe.roboflow.com/asd-0clcl/ladder_detection
- Quadruped + BIM ile otomatik inspection (Aalto, 2026): https://aaltodoc.aalto.fi/items/3c34d2d2-ecb1-4100-b343-41de7560957e
- Quadruped robots in construction — review (2026): https://www.mdpi.com/2075-5309/16/5/962
- MYBOTSHOP B2 dokümantasyonu: https://www.docs.mybotshop.de/b2.html
