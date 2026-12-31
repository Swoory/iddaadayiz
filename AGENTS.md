# AGENTS.md — `iddaadayiz` Kalıcı Kurallar

Bu dosya `plan.md`'deki değişmez ürün, veri, matematik ve tasarım kurallarını özetler.

## 1. Değişmez İlkeler
- **Sadece futbol:** İddaa bültenindeki futbol maçları (A takım, Kadın, U19/U20/U21/U23, Rezerv/B/II birbirinden kesin olarak ayrıştırılır).
- **Sıfır maliyet:** Tüm veri kaynakları, pipeline, GitHub Actions ve GitHub Pages tamamen ücretsizdir; ön yüze veya repoya hiçbir sır/API anahtarı yazılmaz.
- **Sıfır sahte veri:** Demo, mock, seed, placeholder veya uydurma ortalama kesinlikle yasaktır. Doğrulanmayan her alan `null` tutulur ve arayüzde gerekçesiyle belirtilir.
- **Sıfır yanlış maç (Fail-Closed):** İki kaynak arasındaki takım/maç eşleşmesi %100 güvenle doğrulanamazsa tahmin üretilmez; maç `UNMATCHED` karantinasına alınır (`data/audit/unmatched.json`).
- **90 dakika (FT) kuralı:** Elo, Dixon-Coles, Son 5 maç ve Doğruluk Kaydı puanlaması yalnızca 90 dk + normal süre uzatması skoruyla çalışır. Uzatma/penaltı ayrı tutulur; hükmen (`3-0`) ve yarıda kalan maçlar dışlanır; ertelenen/iptal maçlar arşivde `VOID` olarak işaretlenir.
- **Tarafsız saha (`is_neutral_venue`):** Ev sahibi avantajı `0` yapılır ve ev/dep ayrımı yerine genel son 5 resmi maç kullanılır.
- **Örneklem eşiği:** Aktif sezonda `< 3` resmi maçta tahmin üretilmez; `3–4` maçta `Kısmi örneklem (X/5 maç)` etiketi verilir ve güven tavanı `Orta` (`<= 69`) ile sınırlanır.
- **Marj tahmini engellemez:** İddaa marjı veya oran sapması nedeniyle hiçbir türetilebilir market tahmini gizlenmez/engellenmez. Ana seçim her zaman `max p_model`'dir.

## 2. Kesinlikle Yasaklı Özellikler (Bölüm 3)
- Kullanıcı kayıt / giriş / şifre / profil / çoklu kullanıcı
- Gerçek para ile harici bahis hesabına giriş / gerçek bahis oynama *(uygulamanın kendi **5.000,00 TL başlangıç sanal kasası + min. 100,00 TL kupon tutarı + 5 farklı mantıklı kombine kupon + otomatik 90 dk sonuçlandırma/ROI** sistemi aktiftir)*
- Canlı skor takibi veya maç içi canlı bahis tahmini (sadece maç öncesi)
- E-posta bülteni veya Discord/WhatsApp botu *(uygulamanın kendi **GitHub Secrets & Cloudflare Worker tabanlı herkese açık Telegram kanalı (`@iddaadayiz_tr`) + interaktif kupon/bülten botu** aktiftir; ön yüze veya repoya hiçbir token/sır yazılmaz)*
- Yorum, beğeni, sosyal paylaşım, AI sohbet botu veya LLM maç yorumu
- Haber akışı, transfer söylentisi, podcast/video, reklam, affiliate linki
- Süs grafik, sparkline veya gereksiz dashboard öğesi

## 3. Fail-Closed Yayın Koruması
- 5 doğrulama kapısından (şema+provenance, sayı/olasılık tutarlılığı `±0.001`, zaman/kategori/90dk/örneklem testleri, atomik koruma, 30 günlük audit temizliği) biri kalırsa mevcut `data/public/snapshot.json` ve `data/public/accuracy.json` **dokunulmaz**; yalnızca `data/public/status.json` (`status="failed"`, `reason`, eski `last_valid_snapshot_at`) güncellenir.
- Ön yüz `status === "failed"` veya `last_valid_snapshot_at > 14 saat` durumunda net uyarı şeridi gösterir.

## 4. Arayüz & Tasarım Yönü
- Toplam 3 sade ekran (`#/`, `#/mac/:id`, `#/dogruluk`), `HashRouter`, `noindex`, GitHub Pages base yolu `/iddaadayiz/`.
- Gece okunan ciddi, sessiz koyu terminal estetiği; `1px` ayraç çizgileri, sıfır kart gölgesi, sıfır gradyan, mor/neon/glow yok, tüm rakamlarda `tabular-nums`, mobilde `>= 44px` dokunma alanı.
