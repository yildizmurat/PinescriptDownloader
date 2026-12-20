[← 03 — Koşullar, Döngüler ve Fonksiyonlar](03-kosullar-donguler-ve-fonksiyonlar.md) | [Ana Sayfa](README.md) | [Sonraki: 05 — Görselleştirme ve Çizimler →](05-gorsellestirme-ve-cizimler.md)

# 04 — Kullanıcı Girdileri (Inputs)

Kullanıcı girdileri (`input.*`), betik kodunu değiştirmeden TradingView'daki **Ayarlar (Dişli)** menüsünden parametreleri özelleştirmenizi sağlar.

## 1. Temel Input Fonksiyonları

| Fonksiyon | Kullanım Alanı | Örnek |
|---|---|---|
| `input.int()` | Tam sayı | `input.int(14, "RSI Periyodu", minval = 2, maxval = 100)` |
| `input.float()` | Ondalıklı sayı | `input.float(2.0, "ATR Çarpanı", step = 0.1)` |
| `input.bool()` | Aç/Kapa kutucuğu | `input.bool(true, "Sinyalleri Göster")` |
| `input.string()` | Metin veya açılır liste | `input.string("EMA", "Tür", options = ["EMA", "SMA"])` |
| `input.source()` | Fiyat kaynağı (`close`, `hlc3` vb.) | `input.source(close, "Kaynak")` |
| `input.color()` | Renk seçici | `input.color(color.teal, "Çizgi Rengi")` |
| `input.timeframe()` | Zaman dilimi seçici | `input.timeframe("60", "Üst Zaman Dilimi")` |
| `input.session()` | Seans saat aralığı | `input.session("0930-1600", "NY Seansı")` |
| `input.time()` | Tarih/saat seçici | `input.time(timestamp("2025-01-01"), "Başlangıç")` |

---

## 2. Profesyonel Ayar Paneli Tasarımı (`group`, `inline`, `tooltip`)

Çok sayıda parametresi olan profesyonel indikatörlerde ayarları gruplamak kullanıcı deneyimini büyük ölçüde artırır:

```pinescript
//@version=6
indicator("Profesyonel Ayar Paneli Örneği", overlay = true)

// Grup başlıkları sabit olarak tanımlanır
const string GRP_TREND = "1. Trend Ayarları"
const string GRP_GORSEL = "2. Görsel Ayarlar"
const string GRP_SEANS = "3. Zaman Filtresi"

// Aynı satırda birden fazla girdi (inline) + açıklama (tooltip)
hizliGoster = input.bool(true, "", inline = "ema1", group = GRP_TREND)
hizliLen    = input.int(9, "Hızlı EMA", minval = 1, inline = "ema1", group = GRP_TREND,
                 tooltip = "Kısa vadeli trend takibi için üstel hareketli ortalama.")
hizliRenk   = input.color(color.teal, "", inline = "ema1", group = GRP_TREND)

yavasGoster = input.bool(true, "", inline = "ema2", group = GRP_TREND)
yavasLen    = input.int(21, "Yavaş EMA", minval = 1, inline = "ema2", group = GRP_TREND)
yavasRenk   = input.color(color.orange, "", inline = "ema2", group = GRP_TREND)

// Kaynak ve Zaman Dilimi
kaynak = input.source(close, "Fiyat Kaynağı", group = GRP_TREND)
seansAktif = input.bool(false, "Seans Filtresi", inline = "s1", group = GRP_SEANS)
seansSaat  = input.session("1000-1800", "", inline = "s1", group = GRP_SEANS)

// Çizimler
plot(hizliGoster ? ta.ema(kaynak, hizliLen) : na, "Hızlı EMA", hizliRenk, 2)
plot(yavasGoster ? ta.ema(kaynak, yavasLen) : na, "Yavaş EMA", yavasRenk, 2)
```

---

## 3. İyi Uygulamalar

- **Sınır değerleri (`minval`, `maxval`, `step`) koyun:** Negatif uzunluk veya `0` bölen hatalarını baştan engellersiniz.
- **`display = display.none`:** Strateji veya indikatör başlık satırında gereksiz parametre kalabalığını önlemek için `input.bool(..., display = display.none)` kullanabilirsiniz.
- **`options = [...]`:** Serbest metin yerine açılır menü (`options`) vererek yazım hatalarını sıfırlayın.

---

[← 03 — Koşullar, Döngüler ve Fonksiyonlar](03-kosullar-donguler-ve-fonksiyonlar.md) | [Ana Sayfa](README.md) | [Sonraki: 05 — Görselleştirme ve Çizimler →](05-gorsellestirme-ve-cizimler.md)
