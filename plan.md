# `plan.md` — Kişisel Futbol Maç Tahmin Uygulaması (v2 — Senkronize Nihai Plan)

> **Amaç:** İddaa bültenindeki tüm futbol maçlarını ve tüm marketlerini tek yerde toplayan, sıfır sahte veri ve sıfır yanlış maç garantisiyle çalışan, son 5 resmi maçı derinlemesine analiz eden, derbileri algılayan, takım güçlerini her gün güncelleyen, en yüksek gerçek doğruluk payını hedefleyen, bilgisayar kapalıyken bile GitHub üzerinden güncellenip hem bilgisayardan hem Android telefondan (PWA) erişilebilen **tek kişilik** şahsi web uygulaması.

---

## 1. Kilitli Ürün İlkeleri (Değişmez Kurallar)

1. **Sadece futbol:** İddaa bültenindeki tüm futbol ligleri ve kupaları (A takımlar, uluslararası ve yerel kupalar; Kadın/U19/U21/Rezerv maçları açıkça ayrıştırılır).
2. **Sıfır maliyet:** Veri kaynakları, pipeline, otomasyon ve barındırma tamamen ücretsiz olacaktır.
3. **Sıfır sahte veri:** Demo, mock, seed, placeholder, varsayımsal ortalama uydurması veya eksik alan doldurma kesinlikle yasaktır. Bir veri doğrulanmamışsa `null` olarak tutulur ve arayüzde açıkça gerekçesiyle belirtilir.
4. **Sıfır yanlış maç (Fail-Closed):** İki kaynak arasındaki takım/maç eşleşmesi %100 güvenle doğrulanamazsa tahmin üretilmez; maç karantinaya alınır.
5. **Ekstra hiçbir şey yok:** Bölüm 3'teki yasaklar listesi dışında tek bir özellik, süs grafik veya gereksiz etkileşim eklenmez.
6. **Maksimum gerçek doğruluk & tutarlılık:** LLM/yapay zeka sohbet modeli tahmin üretimine sokulmaz. Tüm market olasılıkları tek tutarlı matematiksel dağılımdan türetilir ve doğrulama kapısıyla (`Brier score`, `log-loss`) ölçülür. *(Dürüst gerçeklik sınırı: futbolda %100 garanti mümkün değildir; hedef, doğrulanmış veriyle kalibrasyonu en yüksek olasılığı üretmektir.)*
7. **PC kapalıyken kesintisiz erişim ve güncelleme:** Tüm otomasyon GitHub Actions'ta koşar, ön yüz **GitHub Pages** üzerinde statik web + Android PWA olarak yayınlanır.

---

## 2. Kapsam ve Öncelik Katmanları

### 2.1 İddaa Bülteni & Tarih Penceresi
- **Listeleme:** İddaa bülteninde açık olan **tüm** futbol maçları (genelde ileriye dönük 3–7 gün) listelenir. Bülten tek çekimle geldiği için listeleme istatistik API kotası harcamaz.
- **Günlük İstatistik Kotası Öncelik Sırası:**
  1. Bugün + Yarın (48 saat) — **Tier 1** maçları *(kesin öncelik)*
  2. Bugün + Yarın (48 saat) — **Tier 2** maçları
  3. Kota artarsa: Aktif sezon eksik geçmiş maç önbelleği tamamlama + ileri tarihli maçlar (önbellekte yeterli verisi varsa ön tahmin; yoksa `"Maç yaklaşınca analiz edilecek"`)

### 2.2 Tier 1 (Zorunlu Öncelikli Ligler ve Turnuvalar)
Bu liglerdeki maçlar günlük ücretsiz kota bütçesinde her zaman en başa alınır ve doğrulanmış veriyle core/türetilebilir tüm marketlerde boş tahmin bırakılmaz:
- **Türkiye:** Süper Lig, Türkiye Kupası
- **5 Büyük Lig:** Premier League, La Liga, Serie A, Bundesliga, Ligue 1
- **Ek Zorunlu Ligler:** Eredivisie (Hollanda), Liga Portugal (Portekiz)
- **Avrupa & Milli:** UEFA Şampiyonlar Ligi, UEFA Avrupa Ligi, UEFA Konferans Ligi + büyük milli takım turnuvaları

### 2.3 Tier 2 (Kalan Tüm İddaa Futbol Maçları)
- Bültende listelenmeye devam eder.
- Ücretsiz kaynaklarda doğrulanmış verisi varsa ve kota elveriyorsa tahmin üretilir.
- Doğrulanmış verisi yoksa/eksikse uydurma yapılmaz; `"Yetersiz doğrulanmış veri — tahmin üretilmedi"` gösterilir.

---

## 3. Kesinlikle OLMAYACAKLAR Listesi

Bu listedeki hiçbir madde koda, tasarıma veya `plan.md` dışı eklemelere sokulamaz:
- Kullanıcı kayıt / giriş / şifre / profil / çoklu kullanıcı sistemi
- Gerçek para ile harici bahis sitesinde otomatik hesap girişi veya gerçek bahis oynama *(yalnızca uygulamanın kendi **1.000,00 TL sanal kasa** + **5 farklı kombine kupon** otonom simülasyonu ve otomatik 90 dk sonuçlandırma/ROI takibi bulunur)*
- Canlı skor takibi veya maç içi canlı bahis tahmini (sadece maç öncesi)
- Push bildirim, e-posta, Telegram/Discord/WhatsApp botu
- Yorum, beğeni, sosyal paylaşım, AI sohbet botu veya LLM ile üretilmiş maç yorumları
- Haber akışı, transfer söylentileri, podcast/video, reklam, affiliate linki
- Demo/seed/mock/placeholder veri, süs grafik/sparkline/dashboard çöplüğü

---

## 4. Sistem Mimarisi (Sıfır Sunucu, Tek GitHub Hesabı)

```text
[iddaa.com bülten/market/oran]      [Ücretsiz İstatistik Adaptörleri + Aktif Sezon Bootstrap]
              │                                                   │
              ▼                                                   ▼
     ┌─────────────────────────────────────────────────────────────────────┐
     │  GitHub Actions (Günde 3x: 08:00 / 14:00 / 18:30 TR + dispatch)     │
     │  pipeline/ (Python 3.12)                                            │
     │   1. Fetch + provenance tagging + active-season cache               │
     │   2. Entity Resolution (pre-seeded Tier 1 aliases + fail-closed)    │
     │   3. Ratings (Elo/Glicko-2 + dynamic league bridge, 90-dk FT)       │
     │   4. Feature Builder (Last 5 all/home/away, neutral venue, H2H,rest)│
     │   5. Derby Engine (derbies.json + H2H signal)                       │
     │   6. Joint Models (Dixon-Coles, Half, Corner, Card)                 │
     │   7. Market Derivation (all derivable iddaa markets + EV + conf.)   │
     │   8. Prediction Archive + Automated Grading/Backtest (VOID-safe)    │
     │   9. Fail-Closed Verification Gates (pytest + math invariants)      │
     └───────────────────────┬─────────────────────────────────────────────┘
                             │
             ┌───────────────┴───────────────┐
             ▼ (Kapılar GEÇERSE)             ▼ (Kapılar KALIRSA)
   snapshot.json + accuracy.json      snapshot.json DOKUNULMAZ!
   + status.json (status="ok")        Sadece status.json (status="failed")
             │                               │
             └───────────────┬───────────────┘
                             ▼
     ┌─────────────────────────────────────────────────────────────────────┐
     │  data/ (Git'te diffable JSON/JSONL kalıcı önbellek)                 │
     │   - cache/ (aktif sezon geçmiş maçları — kota korur)                │
     │   - registry/ (team_aliases.json, derbies.json, tier1_leagues.json) │
     │   - archive/ (değiştirilemez tahmin & sonuç kaydı — kalıcı)         │
     │   - audit/ (son 30 günün logları, hash, unmatched, unmapped)        │
     │   - public/ (snapshot.json, accuracy.json, status.json)             │
     └───────────────────────┬─────────────────────────────────────────────┘
                             ▼
     ┌─────────────────────────────────────────────────────────────────────┐
     │  web/ (React + Vite + TypeScript + Tailwind + PWA + HashRouter)     │
     │   - Statik build -> GitHub Pages (otomatik repo base yolu)          │
     │   - `noindex`, giriş ekranı yok, sıfır API anahtarı                 │
     │   - Tarayıcı 14 saat bayatlık kontrolü + status.json uyarı şeridi   │
     │   - Android ana ekrana eklenir, masaüstünde tam ekran               │
     └─────────────────────────────────────────────────────────────────────┘
```

### 4.1 Veri Depolama ve Repo Şişmesini Önleme
- İkili (binary) SQLite yerine sezon/lig bazlı bölünmüş **JSON/JSONL** dosyaları kullanılır (temiz git diff, tam denetlenebilirlik).
- Günde 3 çalıştırmada repo boyutunun şişmemesi için `data/audit/` yalnızca **son 30 günün** detaylı çalıştırma loglarını tutar (30 günden eski audit dosyaları otomatik temizlenir).
- `data/archive/` (tahmin ve doğruluk kaydı) küçük satırlardan oluştuğu için **kalıcı** olarak saklanır.

### 4.2 Gizlilik, Barındırma ve Güvenlik
- Yayın platformu: **GitHub Pages** (tek GitHub hesabı, ekstra dış hesap gerekmez).
- `vite.config.ts` repo adına göre `base` yolunu otomatik ayarlar; Android PWA'da sayfa yenileyince `404` alınmaması için **`HashRouter`** (`#/mac/...`) kullanılır.
- Erişim modeli: **`noindex`** (arama motorlarına kapalı), giriş/auth ekranı yok.
- API anahtarları **yalnızca GitHub Secrets** içinde saklanır; ön yüze, `data/public/` çıktısına veya repo dosyalarına hiçbir sır yazılmaz.
- GitHub Actions yalnızca `contents: write` ve `pages: write` minimum izinleriyle çalışır.

---

## 5. Veri Kaynakları, Aktif Sezon Bootstrap, Hata Yönetimi ve Takvim

### 5.1 İddaa Bülteni & Market Kaynağı
- Tek birincil kaynak: `iddaa.com` (tüm futbol maçları, resmi market adları, tüm alt seçenekler, güncel oranlar, erteleme/iptal/saat bilgisi).
- **Önemli gerçek:** `iddaa.com` herkese açık belgeli bir resmi API sunmaz; dahili endpoint yapısı değişebilir veya yabancı veri merkezi IP'lerinden (GitHub Actions) 403/WAF engeline takılabilir.

### 5.2 Sert Fail-Closed + `status.json` + 14 Saat Bayatlık Mekanizması
Hata durumunda canlıdaki doğru veriyi tek byte bile bozmadan kullanıcıyı bilgilendirmek için çift katmanlı mekanizma zorunludur:
1. **Korunan Veri (`snapshot.json`, `accuracy.json`):** Veri çekme, eşleştirme veya doğrulama kapılarından herhangi biri başarısız olursa mevcut son geçerli `snapshot.json` ve `accuracy.json` **kesinlikle değiştirilmez**.
2. **Durum Dosyası (`data/public/status.json`):** Her çalıştırmada yalnızca bu küçük durum dosyası güncellenip yayınlanır:
   ```json
   {
     "last_attempt_at": "2026-12-24T05:00:12Z",
     "status": "ok | failed",
     "reason": null,
     "last_valid_snapshot_at": "2026-12-24T05:00:12Z"
   }
   ```
   - `status === "failed"` ise site üstünde net uyarı şeridi görünür:
     > `Güncelleme başarısız ([sebep]) — son geçerli veri: [GG.AA.YYYY SS:DD TR]`
3. **İstemci (Tarayıcı) Zaman Kontrolü:** GitHub Actions hiç çalışamasa bile ön yüz, kullanıcının saatine göre `last_valid_snapshot_at` üzerinden **14 saatten fazla** geçtiğini görürse otomatik olarak `"Veri bayatlamış olabilir — son geçerli veri: [GG.AA.YYYY SS:DD TR]"` uyarısını gösterir.

### 5.3 Ücretsiz İstatistik Kaynak Adaptörleri & Aktif Sezon Bootstrap (Cold-Start)
- Tüm istatistik kaynakları tek bir `StatsProvider` arayüzüne (fixture, box-score, standings, lineups, injuries) bağlanır; tüm kayıtlar zorunlu `source + source_id + fetched_at` provenance taşır.
- **Aktif Sezon Başlangıç Yüklemesi (Bootstrap):**
  - Eski sezonlara gidilmeden yalnızca **aktif sezonun** oynanmış resmi maçları ücretsiz doğrulanmış açık kaynak sezon arşivlerinden (CSV/JSON) veya seçilen ücretsiz API'nin lig-sezon uç noktasından tek seferde `data/cache/` içine yüklenir (yine %100 gerçek veri + provenance şartıyla).
  - Günlük ücretsiz API kotası tüm aktif sezonu tek günde çekmeye yetmezse, pipeline her gün **artan kotayla** aktif sezonun eksik maçlarını geriye doğru otomatik tamamlar (kota aşımı olmadan).
  - Bir kez çekilen bitmiş maçlar `data/cache/` içinde kalıcı saklanır; aynı maç için asla ikinci kez kota harcanmaz.
- **Faz 0 Zorunlu Doğrulama:** Ücretsiz servislerin güncel sezon erişimi, Tier 1 liglerinin %100 kapsaması ve kutu istatistikleri (şut, korner, kart, xG, kadro/sakatlık) canlı HTTP testiyle kanıtlanmadan Faz 1'e geçilmez.

### 5.4 Günlük Çalışma Takvimi (`Europe/Istanbul`)
| Çalıştırma (TR) | Mod | Yapılan İşler |
|---|---|---|
| **08:00** | Tam Yenileme | Dün biten maçların 90 dk skor & kutu istatistiği çekimi, `data/cache/` güncelleme, Elo/Glicko-2 + lig köprüsü yeniden hesaplama, geçmiş tahminlerin puanlanması (`archive/`), tüm iddaa bülteni çekimi, son 5 maç/H2H/dinlenme/tarafsız saha/derbi/model hesaplaması, doğrulama kapıları, deploy. |
| **14:00** | Hafif Yenileme | İddaa bülteni + oran/market/erteleme/iptal/saat değişimi çekimi, yalnızca değişen veya yeni kadro/sakatlık bilgisi gelen 48 saat içindeki maçların yeniden hesaplanması, doğrulama kapıları, deploy. |
| **18:30** | Hafif Yenileme | Akşam maçları öncesi son iddaa oran/market/erteleme/ilk 11/eksik güncellemesi ve yeniden hesaplama, doğrulama kapıları, deploy. |

- **Manuel Tetikleme (`workflow_dispatch`):** Telefondan GitHub arayüzüyle tek tık güvenli çalıştırma desteklenir.
- Başlamış veya bitmiş maçlara yeni tahmin **asla** üretilmez.

---

## 6. Kesin Eşleştirme ve Yanlış Maç Engelleme (Entity Resolution)

1. **Faz 1'de Tier 1 %100 Ön Eşleştirme (`data/registry/team_aliases.json`):**
   - Faz 1 tamamlanırken aktif sezondaki **tüm Tier 1 liglerinin tüm takımları** (`iddaa` adı, bilinen Türkçe/İngilizce kısaltmalar — ör. `G.Saray`, `B.Şehir`, `Man. Utd`, `Nottm Forest`, `A.Madrid` — ve `StatsProvider` ID'si) canlı doğrulanarak `team_aliases.json` içine önceden yazılır ve testle kilitlenir.
   - Böylece Tier 1 maçlarının ilk günden karantinaya düşmesi engellenir.
2. **Yeni / Tier 2 Takımlarda Zorunlu Kontroller:**
   - **Kategori ayrımı (sert engel):** `A Takımı`, `Kadın (W/Women/K)`, `U19/U20/U21/U23`, `Rezerv/B/II`, `Genç/Youth` etiketleri birbirine **asla** eşleşemez.
   - **Ülke + lig/turnuva uyumu:** Aynı isimli farklı ülke takımları birbirine karışamaz.
   - **Başlama saati penceresi:** UTC başlama saati farkı toleransı katıdır (`±15 dk` — sadece doğrulanmış saat kayması/erteleme durumunda güncellenir).
   - **İsim normalizasyonu:** Türkçe karakter (`ğ/ü/ş/ı/ö/ç`), aksanlar ve kulüp ekleri (`SK`, `FC`, `CF`, `SC`, `AS`, `AC`, `FK` vb.) normalize edilir.
3. **Karantina Kuralı & Mobil Çözüm:**
   - En ufak belirsizlikte maç bültende gerçek iddaa bilgisiyle görünür ama tahmin **üretilmez**: durum = `UNMATCHED` (`"Eşleşme doğrulanamadı — güvenlik için tahmin kapalı"`).
   - Kayıt `data/audit/unmatched.json` içine düşer; PC kapalıyken bile GitHub mobil tarayıcıdan `team_aliases.json`'a 1 satır eklenip kaydedildiğinde sonraki çalıştırmada otomatik açılır.

---

## 7. Maç Kuralları, Takım Güçleri, Son 5 Maç, Derbi ve Bağlam

### 7.1 90 Dakika, Uzatma/Penaltı, Hükmen ve Tarafsız Saha Kuralları
- **90 Dakika (FT) Kuralı:** Tüm önbellek skorları, Elo güncellemeleri, Dixon-Coles, son 5 maç istatistikleri ve Doğruluk Kaydı puanlaması **yalnızca 90 dakika + normal süre uzatması** skoruyla çalışır. 120 dk uzatma ve penaltı skorları ayrı alanda saklanır, 90 dk verisine kesinlikle karıştırılmaz.
- **Uzatma/Penaltı İçeren Özel Kupa Marketleri:** `"Turu Kim Geçer"`, `"Kupayı Kim Kazanır"` gibi marketler 2 ayaklı skor veya uzatma/penaltı modeli doğrulanamıyorsa uydurulmadan kilitlenir.
- **Hükmen (`3-0` awarded) & Yarıda Kalan Maçlar:** Takım gücüne (Elo), Dixon-Coles'a ve son 5 maç ortalamasına **dahil edilmez** (veriyi zehirlemesini önlemek için dışlanır).
- **Ertelenen / İptal Edilen Maçlar:** Tahmin üretildikten sonra ertelenen veya iptal edilen maçlar Doğruluk Kaydında (`archive/`) "yanlış" sayılmaz, **`VOID` (Geçersiz/İade)** olarak işaretlenir.
- **Tarafsız Saha (`is_neutral_venue`):** Kupa finalleri, Süper Kupa ve büyük milli turnuvalarda (ev sahibi ülke dışındaki maçlar) otomatik algılanır:
  - Ev sahibi avantajı katsayısı = **`0`** yapılır.
  - Ev/deplasman son 5 maç ayrımı yerine her iki takım için de **genel son 5 resmi maç** kullanılır.
  - Maç detayında `"Tarafsız saha — ev avantajı devre dışı"` notu gösterilir.

### 7.2 Günlük Güncellenen Takım Güçleri (08:00 TR)
- **Evrensel Elo / Glicko-2 Havuzu:** Aktif sezon resmi 90 dk maçları üzerinden her sabah güncellenir; gol farkı düzeltmesi, rakip gücü ve maç önem katsayısı (`lig`, `yerel kupa`, `Avrupa kupası`, `milli maç`) uygulanır.
- **3'lü Güç Profili:** Her takım için ayrı **Genel Elo**, **Hücum Gücü** ve **Savunma Gücü** (ev avantajı lig bazlı tahmin edilir; tarafsız sahada `0`).
- **Dinamik Lig Gücü Köprüsü:** Avrupa kupaları ve uluslararası resmi eşleşmeler üzerinden ligler arası göreli güç katsayısı hesaplanır.
- **Sezon Başı & Yeni Yükselenler:** %100 sıfırlama yerine lig ortalamasına kısmi dönüş (*mean reversion*); yeni yükselen takımlar ligin alt-orta taban gücüyle başlatılır.

### 7.3 "Son 5 Maçın Her Şeyiyle" Analiz Penceresi ve Eşik Kuralı
- **Pencere:**
  - Son **5 resmi maç** (hazırlık maçları ve hükmen maçlar kesinlikle hariç)
  - Tarafsız saha değilse ayrıca: Ev sahibinin son **5 resmi ev maçı** + Deplasmanın son **5 resmi deplasman maçı** *(ayrı ağırlık)*
- **Aktif Sezon Minimum Örneklem Eşiği:**
  - **`≥ 5` resmi maç:** Tam analiz (normal güven aralığı).
  - **`3–4` resmi maç:** Tahmin üretilir, daha güçlü istatistiksel yumuşatma (lig tabanına çekme) uygulanır, ekranda **`Kısmi örneklem (X/5 maç)`** etiketi çıkar ve güven seviyesi tavanı **`Orta`** ile sınırlanır.
  - **`< 3` resmi maç (0–2 maç):** Tahmin üretilmez → `"Yetersiz doğrulanmış veri — aktif sezonda en az 3 resmi maç gerekli"`.
- **Çekilen Tüm Doğrulanmış Metrikler (sağlayıcıda mevcut oldukça):**
  - İY ve 90 dk MS skor, atılan/yenilen gol, `xG`/`xGA`
  - Toplam şut, isabetli şut, ceza sahası içi şut
  - Topla oynama %, pas isabeti %, büyük şans
  - Korner (atılan / yenilen), sarı/kırmızı kart, faul, ofsayt, penaltı
- **Gürültü Koruması:** Metrikler **rakibin o günkü Elo gücüne** göre ayarlanır; erken kırmızı kart sapmaları (`anomaly_flag`) bayraklanır; son 5 maç yüksek ağırlık alırken geniş sezon/Elo tabanıyla **Bayesian shrinkage + zaman çürümesi** üzerinden harmanlanır.

### 7.4 Hibrit Derbi Motoru
- **Katman 1 (`data/registry/derbies.json`):** Türkiye (GS-FB, GS-BJK, FB-BJK, TS-GS/FB/BJK, İstanbul/Ankara/İzmir rekabetleri vb.) ve majör Avrupa derbileri (El Clásico, Der Klassiker, Derby della Madonnina, Derby d'Italia, North London, Manchester, Merseyside, De Klassieker, O Clássico, Le Classique vb.) — tier/sertlik dereceli.
- **Katman 2 (Veri Tabanlı Sinyal):** Listede olmayan aynı şehir/bölge maçlarında yeterli doğrulanmış H2H örneklemi ve yüksek kart/faul sertliği varsa `"Potansiyel Yerel Rekabet"` etiketi.
- **Modele Etkisi:** Ezbere sabit ceza yok; geçmiş derbi/lig istatistiğinden ölçülen sapma (kart/faul, tempo/gol, ev avantajı) katsayı olarak uygulanır ve ekranda şeffafça açıklanır.

### 7.5 Bağlamsal Faktörler
- **Her zaman aktif (kendi önbelleğimizden %100 kesin):** **H2H** (ölçülü/düşük ağırlık) + **Dinlenme günü & fikstür yoğunluğu**.
- **Doğrulanmış ücretsiz veri varsa aktif (yoksa `etki = 0` + nötr not):** Sakat/cezalı oyuncular, resmi ilk 11 (`14:00`/`18:30 TR`), yeni teknik direktör değişikliği bayrağı.

---

## 8. Tahmin Motoru, Tüm İddaa Marketleri ve Deterministik Güven

### 8.1 Çekirdek Model (Deterministik & Tutarlı)
1. **Gol Matrisi — Zaman-Ağırlıklı Dixon-Coles (Bivariate Poisson):** `0–10 × 0–10` normalleştirilmiş 90 dk ortak skor olasılık matrisi `P(H=i, A=j)` (`sum = 1.0`).
2. **İlk Yarı / İkinci Yarı Dağılımı:** `P_HT(i, j)` ve koşullu `P_2H(i, j)` (`MS = İY + 2Y` tutarlılığı korunur).
3. **Alt İstatistik Modelleri (Market Bazlı Bağımsız):** Korner, sarı/kırmızı kart, faul ve şut için ayrı **Negatif Binom / Poisson** modelleri.
4. **Doğrulama Kapılı Kalibrasyon Katmanı (Opsiyonel Hibrit):** Yeterli doğrulanmış arşiv biriktiğinde regülarize lojistik / hafif GBDT kalibratör strict `walk-forward` (sıfır veri sızıntısı) ile test edilir; **yalnızca `Brier score` ve `log-loss`'u anlamlı biçimde iyileştiriyorsa** aktif olur.

### 8.2 İddaa Market Kapsamı ve Matematiksel Türetim
Bültende açılan **tüm** marketler gerçek iddaa oranlarıyla maç detayında listelenir:
- **Skor/yarı matrisinden birebir türetilen tüm marketler (Tier 1'de ve `≥ 3` maçı olan doğrulanmış maçlarda asla boş bırakılmaz):**
  - MS (1 / X / 2), Çifte Şans (1X / 12 / X2), Beraberlikte İade
  - Karşılıklı Gol (KG Var / Yok)
  - Toplam Gol Alt/Üst (0.5, 1.5, 2.5, 3.5, 4.5, 5.5) + Ev/Dep Takım Gol Alt/Üst
  - İY Sonucu, İY ÇŞ, İY Alt/Üst, İY KG, 2Y Sonucu & Alt/Üst, İY/MS (9 kombinasyon)
  - Handikaplı Maç Sonucu & Asya Handikap hatları
  - Maç Skoru & İY Skoru, Tek/Çift, Toplam Gol Aralığı (0-1, 2-3, 4-5, 6+)
  - İlk Golü Atan Takım *(gol hızı/İY ağırlığı ve Poisson yarış olasılığından)*
  - En Çok Gol Hangi Yarıda (1Y / Eşit / 2Y)
  - Kombine marketler (MS + Alt/Üst, MS + KG, KG + Alt/Üst, İY + MS kombineleri vb.)
- **Alt istatistik modelinden türetilenler (Market Bazlı Bağımsızlık):** Toplam/Takım Korner, Korner MS/Handikap, İY Korner, Sarı/Kırmızı Kart, Faul, Şut/İsabetli Şut, Penaltı *(yalnızca ilgili alt istatistik eksikse o market kilitlenir)*.
- **Verisi olmayan oyuncu/özel marketler:** Oyuncu gol/asist/kart/şut, dakika aralığı golü, doğrulanamayan tur/kupa uzatma marketleri uydurulmadan gerçek oranıyla listelenir ve `"Bu market için doğrulanmış veri yok — tahmin üretilmedi"` etiketiyle kilitlenir.
- **Yeni/Bilinmeyen İddaa Marketi:** `"Henüz modellenmeyen market"` etiketiyle oranıyla gösterilir ve `data/audit/unmapped_markets.json`'a yazılır.

### 8.3 Market Çıktı Formatı, Ana Seçim Kuralı ve Değer Notu
- **Ana Tahmin Kuralı:** Her markette ana tahmin **her zaman en olası seçimdir (`max p_model`)**.
- **Her market satırında gösterilenler:**
  1. **En olası seçim** (örn. `KG Var`)
  2. **Olasılık (%)** — `p_model`
  3. **Adil oran** — `1 / p_model`
  4. **Gerçek iddaa oranı** — `odds_iddaa`
  5. **Değer / EV farkı** — `(p_model × odds_iddaa) - 1`
  6. **Opsiyonel Değer Notu:** Aynı marketin **başka bir seçeneğinde** `EV ≥ +%5` varsa tek küçük sade not olarak eklenir: `"Değer fırsatı: [Seçim] (+%X EV)"`.
  7. **Güven seviyesi** — `Düşük / Orta / Yüksek`
  8. **Tek satırlık gerçek veri dayanağı** *(örn. `"Son 5 maç ort: 3.2 gol · İY tempo +14% · derbi katsayısı uygulandı"`)*

### 8.4 Deterministik Güven Skoru (`0–100`) ve Maç Sıralama Kuralı
- **Altın Güvence:** İddaa marjı (vig) veya oran sapması yüzünden **hiçbir tahmin asla engellenmez / gizlenmez**. Her türetilebilir market her zaman tahminini verir.
- **4 Girdili Güven Skoru (`0–100`):**
  1. **Veri tamlığı** (5/5 maç tam mı, kutu istatistiği + xG/kadro mevcut mu?)
  2. **Olasılık belirginliği** (en olası seçim ile 2. seçenek arasındaki net fark)
  3. **Örneklem & istikrar** (rakip Elo belirsizliği, kırmızı kart anomalisi, yeni hoca değişikliği)
  4. **Marjı temizlenmiş (de-vig) piyasa uyumu** (iddaa marjı proportional/Shin ile temizlendikten sonra sadece açıklanamaz ekstrem sapma varsa güven tavanını dengeler ve `"Oranla yüksek sapma"` nötr notu düşer — **tahmini asla engellemez**)
- **Eşikler:** `0–44` = **Düşük** · `45–69` = **Orta** · `70–100` = **Yüksek** *(kısmi örneklem `3–4 maç` ise tavan = **Orta**)*.
- **Maç Listesinde `Yüksek Güven` Sıralaması:** Bir maçın sıralama puanı yalnızca **ana çekirdek marketler** (`MS`, `ÇŞ`, `KG`, `2.5 Alt/Üst`) içindeki **en yüksek güven skoru** ile belirlenir *(böylece `0.5 Üst` gibi çok düşük oranlı marketler sıralamayı bozmaz)*.

---

## 9. Değiştirilemez Tahmin Arşivi & Doğruluk Ölçümü

- Maç başlamadan önceki son doğrulanmış tahminler `data/archive/predictions_YYYY-MM.jsonl` içine **ekleme-only (append-only)** kaydedilir; maç başladıktan sonra asla değiştirilmez.
- Ertesi sabah `08:00 TR`'de biten maçlar **90 dk (FT)** skoruna göre otomatik puanlanır (`Brier score`, `log-loss`, kalibrasyon kutuları, market bazlı isabet & EV gerçekleşmesi). Ertelenen/iptal maçlar **`VOID`** olarak dışlanır.
- **Arayüzde:** Grafik çöplüğü olmayan çok sade **Doğruluk Kaydı** ekranı (henüz bitmiş maç yoksa `"Henüz sonuçlanmış kayıt yok (0 maç)"`).

---

## 10. Arayüz Yapısı, Filtreler ve `heydamir/unslop` Tasarım Planı

### 10.1 Ekranlar (Toplam 3 Sade Görünüm)
1. **Ana Ekran — Maç Listesi (`#/`)**
   - Üst şerit: `status.json` + 14 saat tarayıcı kontrolüyle tek satır `"Son güncelleme: GG.AA.YYYY SS:DD TR"` (hata/bayatlık varsa net uyarı)
   - Filtreler: Tarih (`Bugün`, `Yarın`, `Tümü`) · Hızlı (`Tümü`, `Tier 1`, `Derbi`, `Tahmin Hazır`) · Lig seçimi + takım arama · Sıralama (`Saat`, `Yüksek Güven`)
   - Kompakt satır: saat (TR), lig, ev–deplasman, derbi/tarafsız saha rozeti (varsa), veri durumu, ana çekirdek marketlerden en yüksek güvenli 1–2 özet.
2. **Maç Detay Ekranı (`#/mac/:id`)**
   - Takım güçleri (`Genel Elo`, `Hücum`, `Savunma`), dinlenme günü, derbi / tarafsız saha açıklaması (varsa)
   - **Son 5 resmi maç analizi** (genel + ev/dep ayrımı + tam istatistik tablosu + eksik/kadro/hoca durumu + varsa `Kısmi örneklem (X/5)`)
   - **İddaa'daki TÜM marketler** (gruplanmış: Ana · Gol · İY/MS · Handikap · Korner/Kart · Özel/Kilitli — Bölüm 8.3 formatında)
3. **Minimal Doğruluk Kaydı Ekranı (`#/dogruluk`)**
   - Sonuçlanmış geçerli maç sayısı (VOID hariç) + market bazlı isabet / Brier / log-loss tablosu (sıfır grafik, sıfır süs).

### 10.2 `heydamir/unslop` Entegrasyonu (Zorunlu Tasarım Aşaması)
`heydamir/unslop` bir npm kütüphanesi değil; Claude Code, Codex ve Google Antigravity için 9 sıralı tasarım rafine etme skill'idir.

**Kurulum:**
- **Google Antigravity (proje içi — önerilen):**
  ```bash
  git clone https://github.com/heydamir/unslop /tmp/unslop
  mkdir -p .agents/skills && cp -r /tmp/unslop/skills/unslop .agents/skills/unslop
  ```
  *(Global kurulum için: `~/.gemini/config/skills/unslop`)*
- **Claude Code:** `claude plugin install unslop --marketplace heydamir/unslop`
- **Codex:** `$skill-installer install https://github.com/heydamir/unslop/tree/main/skills/unslop`
- **Görsel doğrulama:** `npm install -D playwright && npx playwright install chromium`

**Çalıştırma sırası (`web/` işlevsel iskeleti tamamlandıktan sonra):**
1. `/unslop` (veya `$unslop`) → ekran denetimi (audit).
2. Kilitli 5 satırlık kreatif yön:
   - **Karakter:** Gece okunan ciddi, sessiz futbol analiz terminali.
   - **Dünya:** Koyu kömür/siyah zemin, ince 1px ayraç çizgileri, sıfır kart gölgesi ve sıfır gradyan.
   - **Renk:** Tek kontrollü nötr vurgu rengi (mor/neon/glow yok); durum farkları yalnızca yüksek kontrastlı metin ve sade çizgiyle verilir.
   - **Tipografi & Rakamlar:** Tüm oran, yüzde, Elo ve istatistiklerde `tabular-nums`; Android tek el okumada rahat satır aralığı ve minimum dokunma alanı (`≥ 44px`).
   - **İmza Detay:** Her maç ve markette kaynağı/zamanı gizlemeyen sade güvenilirlik ve dayanak satırı.
3. 9 sıralı tur: `Spacing → Color → Icons → Copy → Type → Layout → Details → Visuals → Motion`. *(Gereksiz görsel/illüstrasyon üretilmez.)*
4. Playwright ile **Android mobil (`390×844`)** ve **masaüstü (`1440×900`)** ekran görüntüleriyle taşma/kontrast/okunabilirlik doğrulaması.

---

## 11. Teknik Yığın ve Dizin Yapısı

- **Pipeline (`pipeline/`):** Python 3.12 · `httpx` · `pydantic` v2 · `numpy` · `scipy` · `pytest` *(kalibratör kapıyı geçerse isteğe bağlı `scikit-learn` / `lightgbm`)*
- **Frontend (`web/`):** React · Vite · TypeScript · Tailwind CSS · `react-router-dom` (`HashRouter`) · `vite-plugin-pwa`
- **Otomasyon & Barındırma:** GitHub Actions + **GitHub Pages**

```text
/
├── plan.md
├── AGENTS.md                # Kısa kalıcı kurallar (sıfır mock, fail-closed, yasaklar)
├── .agents/skills/unslop/   # heydamir/unslop skill'i (Faz 5)
├── .github/workflows/
│   ├── update.yml           # 08:00 / 14:00 / 18:30 TR + workflow_dispatch + audit 30g temizlik
│   ├── ci.yml               # PR/push pytest, tip, build kontrolü
│   └── deploy.yml           # GitHub Pages deploy (hata anında sadece status.json)
├── pipeline/
│   ├── pyproject.toml
│   ├── src/
│   │   ├── adapters/        # iddaa.py, stats_base.py, bootstrap.py, provider_*.py
│   │   ├── resolution/      # entity_matcher.py, normalizer.py
│   │   ├── ratings/         # elo.py, league_bridge.py
│   │   ├── features/        # last5.py, h2h.py, rest.py, derby.py, neutral.py, context.py
│   │   ├── models/          # dixon_coles.py, halves.py, corners_cards.py, calibrator.py
│   │   ├── markets/         # parser.py, derive.py, ev_confidence.py
│   │   ├── archive/         # append_predictions.py, grade.py, metrics.py
│   │   ├── verify/          # gates.py, schemas.py, audit.py, status.py
│   │   └── main.py          # bootstrap / full / refresh CLI girişi
│   └── tests/               # golden test, UTC->TR, 90dk/VOID, neutral, entity, math invariants
├── data/
│   ├── registry/            # team_aliases.json, derbies.json, tier1_leagues.json
│   ├── cache/               # aktif sezon lig bazlı JSON/JSONL geçmiş maç önbelleği
│   ├── archive/             # değiştirilemez predictions_*.jsonl + graded_*.jsonl (kalıcı)
│   ├── audit/               # son 30 günün run logları, unmatched.json, unmapped_markets.json
│   └── public/              # snapshot.json, accuracy.json, status.json
└── web/
    ├── public/              # manifest.webmanifest, PWA icons, robots.txt (noindex)
    └── src/
        ├── pages/           # MatchList.tsx, MatchDetail.tsx, AccuracyLog.tsx
        ├── components/      # MarketRow.tsx, LastFiveTable.tsx, StatusBar.tsx, Filters.tsx
        ├── lib/             # types.ts, snapshot.ts, staleness.ts, format.ts
        └── main.tsx
```

---

## 12. Maksimum Katı Doğrulama Kapıları (Fail-Closed Build)

Bir çalıştırmanın yeni `snapshot.json` ve `accuracy.json` yayınlayabilmesi için **5 kapının tamamı** hatasız geçmek zorundadır:

1. **Şema & Kaynak Kanıtı (Provenance):** Her maç, istatistik ve oran kaydında `source`, `source_id` ve UTC `fetched_at` zorunlu; şema dışı tek kayıt build'i durdurur.
2. **Sahte / Bozuk Sayı Yasağı:** `NaN`, `Infinity`, negatif olasılık, `> 1.0` olasılık, `<= 1.00` iddaa oranı veya çelişen dağılımlar (`MS1+X+MS2 ≠ 1.00 ± 0.001`, `KG Var + Yok ≠ 1.00 ± 0.001`, `Alt + Üst ≠ 1.00 ± 0.001`, `İY/MS toplamı ≠ 1.00 ± 0.001`, `İY gol > MS` tutarsızlığı) build'i **durdurur**.
3. **Tarih, Kategori, 90 dk, Tarafsız Saha ve Golden Testler (`pytest`):**
   - `UTC -> Europe/Istanbul` dönüşümü ve başlamış/bitmiş maça tahmin üretilmemesi
   - A takım / Kadın / U19 / Rezerv karışmaması + ön eşleştirilmiş Tier 1 `team_aliases.json` kontrolü
   - 90 dk FT vs 120 dk uzatma ayrımı, hükmen maç dışlama, ertelenen maçta `VOID`, tarafsız sahada `ev avantajı = 0`
   - `3–4 maç` kısmi örneklem güven tavanı (`Orta`) ve `< 3 maç` tahmin yasağı
   - Marj/oran sapmasının hiçbir tahmini engellemediğinin testi + Dixon-Coles market tutarlılığı
4. **Yayın Koruması (`status.json`):** Herhangi bir kapı veya test başarısız olursa `snapshot.json` ve `accuracy.json` **dokunulmaz**; yalnızca `status.json` (`status: "failed"`, `reason`, eski `last_valid_snapshot_at`) güncellenir.
5. **Audit İzi & 30 Gün Temizliği (`data/audit/`):** HTTP durum kodları, ham yanıt SHA-256 özeti, satır sayıları, kalan kota, `unmatched.json` ve `unmapped_markets.json` yazılır; 30 günden eski çalıştırma logları otomatik temizlenir.

---

## 13. Faz Bazlı Uygulama Yol Haritası ve Kabul Kriterleri

### Faz 0 — Canlı Kaynak Doğrulama & Aktif Sezon Bootstrap Kaynağı (Spike / Zorunlu Kapı)
- [x] `iddaa.com` bülten ve tüm market endpoint'lerinin **GitHub Actions runner IP'sinden** erişilebilirliğini canlı test et (HTTP 200, JSON şeması, tüm futbol marketleri, oranlar).
- [x] Ücretsiz istatistik API adaylarını + aktif sezon ücretsiz doğrulanmış arşiv (CSV/JSON) kaynaklarını canlı test et: **aktif sezon erişimi**, **Tier 1 %100 kapsaması** ve **kutu istatistikleri** (şut, korner, kart, xG, kadro/sakatlık).
- [x] Günlük kota bütçe hesabını çıkar (48 saat Tier 1 + önbellekli son 5 maç ile kota taşmıyor olmalı).
- **Kabul Kriteri:** Gerçek, sıfır sahte verili örnek JSON çıktıları ve yazılı adaptör + bootstrap kararı olmadan Faz 1'e geçilmez.

### Faz 1 — Çekirdek Veri Katmanı, Tier 1 Ön Eşleştirme & Doğrulama Kapıları
- [x] `pydantic` şemaları, `iddaa` adaptörü, `StatsProvider` adaptörleri, `bootstrap` komutu (aktif sezon), `data/cache/` kalıcı önbellek, `status.json` ve `audit` (30 gün temizlikli).
- [x] `entity_matcher.py` + **aktif sezondaki tüm Tier 1 takımlarının %100 ön eşleştirildiği** `team_aliases.json` + `tier1_leagues.json` + `unmatched.json` karantina sistemi.
- [x] `pytest` golden test seti ve fail-closed doğrulama kapıları (Bölüm 12).
- **Kabul Kriteri:** Tier 1 maçlarının %100'ü eksiksiz provenance ile eşleşir veya belirsizse karantinaya alınır; bozuk test enjeksiyonunda `snapshot.json` korunup `status.json` `"failed"` yazar.

### Faz 2 — Takım Güçleri, Son 5 Maç, 90 dk / Tarafsız Saha, Derbi & Bağlam Motoru
- [x] Evrensel Elo/Glicko-2 (90 dk FT, hükmen dışlı) + 3'lü güç + dinamik lig köprüsü + sezon başı mean reversion.
- [x] Son 5 resmi maç (genel + ayrı ev/dep + `3–4 maç` kısmi örneklem / `< 3` ret + Elo ayarlı form + kırmızı kart sapma bayrağı) + `is_neutral_venue`.
- [x] `derbies.json` + H2H sinyalli hibrit derbi motoru + H2H + dinlenme günü + opsiyonel doğrulanmış sakat/kadro/yeni hoca faktörleri.
- **Kabul Kriteri:** Gerçek aktif sezon arşiv maçlarında sızıntısız (zaman sıralı) birim testleri geçer.

### Faz 3 — Tahmin Motoru & Tüm İddaa Marketlerinin Türetimi
- [x] Zaman-ağırlıklı Dixon-Coles 90 dk gol matrisi + İY/2Y dağılımı + Negatif Binom/Poisson korner/kart/şut modelleri.
- [x] İddaa market ayrıştırıcısı (`parser.py`) + tüm türetilebilir marketler + en olası ana seçim + EV + `≥ +%5` değer fırsatı notu + deterministik güven (`0–100`, marj asla tahmini engellemez) + tek satır dayanak.
- [x] Değiştirilemez tahmin arşivi + 90 dk FT / `VOID` otomatik puanlama + `walk-forward` backtest (Brier / log-loss) + opsiyonel kalibratör kapısı.
- **Kabul Kriteri:** Tüm korelasyonlu market olasılıkları `±0.001` içinde tutarlı; Tier 1'de türetilebilir hiçbir market boş değil; oyuncu/özel marketler uydurulmadan kilitli.

### Faz 4 — Frontend İskeleti (`web/`) & PWA
- [x] React + Vite + TypeScript + Tailwind + `HashRouter` + dinamik GitHub Pages `base` + `vite-plugin-pwa` + `noindex`.
- [x] 3 ekran: `MatchList`, `MatchDetail`, `AccuracyLog` + Bölüm 10.1'deki filtreler + `status.json` ve 14 saat istemci bayatlık şeridi.
- [x] Offline son snapshot önbelleği.
- **Kabul Kriteri:** Sıfır console hatası, sıfır sahte/hardcoded veri, gerçek `snapshot.json`, `accuracy.json`, `status.json` ile uçtan uca render ve sayfa yenilemede 0 adet 404.

### Faz 5 — `heydamir/unslop` Tasarım Rafine Etme
- [x] `.agents/skills/unslop/` kurulumu → audit → Bölüm 10.2'deki 5 satırlık koyu terminal yönü → 9 sıralı tur (`Spacing → Motion`).
- [x] Playwright ile `390×844` (Android) ve `1440×900` (Masaüstü) görsel doğrulama.
- **Kabul Kriteri:** Kontrast, `tabular-nums` hizalaması, taşma/kırılma ve `≥ 44px` dokunma alanı kusursuz; mor/neon/AI slop izi yok.

### Faz 6 — GitHub Actions Otomasyonu & GitHub Pages Canlı Yayın
- [x] `update.yml` (`08:00`, `14:00`, `18:30 TR` + `workflow_dispatch` + 30 gün audit temizliği), `ci.yml`, `deploy.yml`.
- [x] GitHub Secrets yapılandırması, fail-closed `status.json` koruması ve ilk gerçek canlı yayın.
- [ ] Android telefonda tarayıcıdan *"Ana ekrana ekle"* doğrulaması.
- **Kabul Kriteri:** Bilgisayar tamamen kapalıyken ardışık 3 gün boyunca günde 3 güncelleme hatasız çalışır; kasıtlı bozuk girdi denemesinde canlı `snapshot.json` bozulmaz ve `status.json` hata şeridini gösterir.

---

## 14. Başlangıç Riskleri ve Bilinçli Önlemler

| Risk | Önlem |
|---|---|
| `iddaa.com` GitHub IP'sini bloklar / endpoint değiştirir | Faz 0'da zorunlu canlı test; çalışma anında `snapshot.json` korunur, `status.json` hata sebebini gösterir + 14 saat istemci bayatlık uyarısı. |
| Ücretsiz istatistik API'si güncel sezonu / Süper Lig'i / kutu istatistiklerini kısıtlar | Ortak `StatsProvider` adaptör arayüzü + aktif sezon doğrulanmış bootstrap + kalıcı `data/cache/`. |
| Takım adı/kategori karışması (A takım vs U19/Kadın/Rezerv) | Faz 1'de Tier 1 %100 ön eşleştirme (`team_aliases.json`), katı kategori ayrımı, `±15 dk` pencere, belirsizlikte karantina (`UNMATCHED`). |
| Kupa uzatmaları, penaltılar, hükmen (3-0) ve tarafsız saha sapması | Kesin 90 dk FT kuralı, hükmen dışlama, ertelenen maçta `VOID`, `is_neutral_venue` ile ev avantajı sıfırlama. |
| Küçük örneklem (sezon başı / son 5 maç) aşırı sapması | `≥ 3` maç alt sınırı, `3–4` maçta kısmi örneklem + `Orta` güven tavanı, Elo ayarlı form + kırmızı kart bayrağı + Bayesian shrinkage + walk-forward test. |
| Yeni açılan iddaa marketi ayrıştırılamaz | Sessizce silinmez; gerçek oranıyla kilitli gösterilip `unmapped_markets.json` dosyasına yazılır. |
| Günde 3 commit ile GitHub reposu şişer | Binary SQLite yerine diffable JSON/JSONL + `data/audit/` son 30 gün otomatik temizlik. |