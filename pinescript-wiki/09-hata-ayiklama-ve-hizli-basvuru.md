[← 08 — İleri Seviye Yapılar ve Alarmlar](08-ileri-seviye-ve-alarmlar.md) | [Ana Sayfa](README.md)

# 09 — Hata Ayıklama (Debugging), v5 → v6 Geçişi ve Hızlı Başvuru

## 1. Hata Ayıklama Teknikleri

### A) `log.*` (Pine Logs — En Modern Yöntem)
Pine Editor altındaki **Pine Logs** sekmesine doğrudan zaman damgalı kayıt yazabilirsiniz:

```pinescript
//@version=6
indicator("Pine Logs Debug", overlay = true)

rsi = ta.rsi(close, 14)
if ta.crossover(rsi, 70)
    log.info("RSI 70 üstüne çıktı | Bar: {0} | Fiyat: {1} | RSI: {2}", bar_index, close, str.tostring(rsi, "#.##"))
```
- `log.info(...)`, `log.warning(...)`, `log.error(...)`

### B) `plotchar()` ile Veri Penceresinde İnceleme
Grafiği kirletmeden yalnızca **Data Window (Veri Penceresi)** içinde bir değişkenin değerini izlemek için:
```pinescript
plotchar(ta.atr(14), "Debug ATR", "", location.top)
```

---

## 2. En Sık Derleme ve Çalışma Zamanı Hataları

| Hata Mesajı | Sebep | Çözüm |
|---|---|---|
| `Cannot call 'plot' from a local scope` | `plot()` fonksiyonunun `if` veya döngü içinde yazılması | `plot()`'u dışarı çıkarın: `plot(kosul ? deger : na)` |
| `Undeclared identifier` | Değişken tanımlanmadan kullanılmış veya yazım hatası | Değişken adını kontrol edin; yeniden atamada `:=` kullanın |
| `Cannot use '=' to reassign` | Mevcut değişkene `=` ile tekrar değer atanması | `:=` operatörünü kullanın |
| `The function should be called on each calculation` | `ta.ema`, `ta.rsi` vb. fonksiyonun `if` bloğu içinde çağrılması | Hesaplamayı `if` dışına (global kapsama) alın |
| `Loop is too long (> 500 ms)` | Çok büyük veya sonsuz `while`/`for` döngüsü | Döngü sınırını daraltın; gereksiz barlarda `barstate.islast` kullanın |
| `Max bars back` hatası | Dinamik geçmiş referansı (`close[n]`) belleği aşması | `indicator(..., max_bars_back = 500)` veya `max_bars_back(close, 500)` ekleyin |

---

## 3. Pine Script v5 → v6 Önemli Değişiklikler

1. **Sürüm satırı:** `//@version=6`
2. **Katı `bool` tipi:** v6'da `bool` değerler `na` olamaz (yalnızca `true`/`false`); `int`/`float` değerler otomatik `bool`'a dönüşmez (`if x != 0` şeklinde açık yazın).
3. **Kısa devre mantıksal değerlendirme (Short-circuiting):** `a and b` ifadesinde `a` `false` ise `b` artık çalıştırılmaz (performans ve güvenlik artışı!).
4. **Dinamik `request.security()`:** v6'da zaman dilimi ve sembol argümanları belirli koşullarda `series string` olarak dinamik verilebilir.
5. **Negatif dizi indeksleri:** `arr.get(-1)` son elemanı verir.
6. **Metin birleştirme ve biçimlendirme:** `str.format("{0} - {1}", a, b)` tercih edilir.

---

## 4. Tek Sayfalık Hızlı Başvuru (Cheat Sheet)

```pinescript
// === ŞABLON ===
//@version=6
indicator("Başlık", overlay = true) // veya strategy("Başlık", overlay = true)

// === GİRDİLER ===
len = input.int(14, "Uzunluk", minval = 1)
src = input.source(close, "Kaynak")

// === DEĞİŞKENLER ===
x = 10            // Her barda sıfırlanır
x := 20           // Güncelleme
var int c = 0     // İlk barda 0, sonraki barlarda değerini korur

// === TEKNİK ANALİZ ===
emaVal = ta.ema(src, len)
rsiVal = ta.rsi(src, 14)
atrVal = ta.atr(14)
upCross = ta.crossover(close, emaVal)
dnCross = ta.crossunder(close, emaVal)

// === ÇİZİM ===
plot(emaVal, "EMA", color.teal, 2)
plotshape(upCross, "AL", shape.triangleup, location.belowbar, color.lime)
bgcolor(rsiVal > 70 ? color.new(color.red, 90) : na)

// === STRATEJİ (strategy() içinde) ===
// strategy.entry("Long", strategy.long)
// strategy.exit("Exit", "Long", stop = close - atrVal * 1.5, limit = close + atrVal * 3.0)
// strategy.close("Long")

// === ALARM ===
if upCross and barstate.isconfirmed
    alert("AL Sinyali: " + syminfo.ticker, alert.freq_once_per_bar_close)
```

---

[← 08 — İleri Seviye Yapılar ve Alarmlar](08-ileri-seviye-ve-alarmlar.md) | [Ana Sayfa](README.md)
