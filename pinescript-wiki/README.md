# Pine Script Türkçe Wiki (Sıfırdan İleri Seviyeye)

Bu wiki, [TradingCode.net Pine Script Kursu](https://www.tradingcode.net/tradingview-pine-script-course/) müfredatı temel alınarak **Pine Script v6** (ve v5 uyumluluğu) standartlarına göre hazırlanmış kapsamlı bir Türkçe "Pine Script Nasıl Yazılır?" rehberidir.

> [!NOTE]
> TradingCode.net sitesi otomatik HTTP erişiminde `403` engeli döndürdüğü için bu wiki, kursun 25 bölümlük müfredat yapısını temel alan özgün, güncel (Pine Script v6 uyumlu) ve doğrudan çalıştırılabilir Türkçe anlatım + kod örnekleriyle oluşturulmuştur.

---

## Öğrenme Yol Haritası ve İçindekiler

| Bölüm | Konu | Seviye |
|---|---|---|
| [01 — Giriş ve Temel Yapı](01-giris-ve-temel-yapi.md) | Pine Script çalışma modeli, bar-by-bar mantığı, `indicator()` / `strategy()` / `library()`, sözdizimi | Başlangıç |
| [02 — Değişkenler, Tipler ve Operatörler](02-degiskenler-tipler-ve-operatorler.md) | Veri tipleri, `series`/`simple`/`const`, `=` vs `:=`, `var`/`varip`, geçmiş referansı `[]`, `na`/`nz()` | Başlangıç |
| [03 — Koşullar, Döngüler ve Fonksiyonlar](03-kosullar-donguler-ve-fonksiyonlar.md) | `if/else`, `?:`, `switch`, `for`/`while`, özel fonksiyonlar ve `library()` dışa aktarma | Temel |
| [04 — Kullanıcı Girdileri (Inputs)](04-kullanici-girdileri-inputs.md) | `input.int/float/bool/string/source/color/timeframe`, gruplama, `inline` ve `tooltip` | Temel |
| [05 — Görselleştirme ve Çizimler](05-gorsellestirme-ve-cizimler.md) | `plot`, `hline`, `fill`, `bgcolor`, `plotshape`, `line.new`, `label.new`, `box.new`, `table.new` dashboard | Orta |
| [06 — Teknik Analiz ve Çoklu Zaman Dilimi (MTF)](06-teknik-analiz-ve-coklu-zaman-dilimi.md) | `ta.*` indikatörleri, kesişimler, pivotlar ve `request.security()` ile **repainting olmadan** MTF | Orta |
| [07 — Strateji Yazımı ve Gerçekçi Backtest](07-strateji-yazimi-ve-backtest.md) | `strategy.entry/exit/close`, SL/TP/Trailing Stop, komisyon/slippage, risk yönetimi ve backtest tuzakları | Orta–İleri |
| [08 — İleri Seviye Yapılar ve Alarmlar](08-ileri-seviye-ve-alarmlar.md) | `array`, `matrix`, `map`, UDT (`type` & `method`), performans limitleri, `alert()` ve JSON webhook | İleri |
| [09 — Hata Ayıklama ve Hızlı Başvuru](09-hata-ayiklama-ve-hizli-basvuru.md) | Sık derleme hataları, `log.info()` ile debug, v5→v6 geçiş listesi ve Cheat Sheet | Referans |

---

## Hızlı Başlangıç: İlk Pine Script v6 İndikatörünüz

```pinescript
//@version=6
indicator("Hızlı Başlangıç — EMA Kesişimi", overlay = true)

fastLen = input.int(9, "Hızlı EMA", minval = 1)
slowLen = input.int(21, "Yavaş EMA", minval = 1)

fastEma = ta.ema(close, fastLen)
slowEma = ta.ema(close, slowLen)

plot(fastEma, "Hızlı EMA", color = color.teal, linewidth = 2)
plot(slowEma, "Yavaş EMA", color = color.orange, linewidth = 2)

bullCross = ta.crossover(fastEma, slowEma)
bearCross = ta.crossunder(fastEma, slowEma)

plotshape(bullCross, "Al Sinyali", shape.triangleup, location.belowbar, color.lime, size = size.small)
plotshape(bearCross, "Sat Sinyali", shape.triangledown, location.abovebar, color.red, size = size.small)
```

---

## İlgili Arşivler

Bu wiki ile birlikte aynı klasörde yer alan açık kaynak Pine Script arşivlerini gerçek dünya örnekleri olarak inceleyebilirsiniz:
- `../populartradingviewscripts/` — En popüler 2.000 TradingView açık kaynak betiği
- `../tradingview_strategies/` — 5.730 açık kaynak TradingView stratejisi
- `../luxalgo_vela/` — 854 adet LuxAlgo / Vela Pine Script v6 betiği
- `../categorized_pine_catalog.csv` — 156.556 indirilen betiğin tür/sürüm/alan bazlı indeksi
