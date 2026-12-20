[← 05 — Görselleştirme ve Çizimler](05-gorsellestirme-ve-cizimler.md) | [Ana Sayfa](README.md) | [Sonraki: 07 — Strateji Yazımı ve Backtest →](07-strateji-yazimi-ve-backtest.md)

# 06 — Teknik Analiz (`ta.*`) ve Çoklu Zaman Dilimi (MTF)

## 1. En Çok Kullanılan `ta.*` Fonksiyonları

Pine Script v5/v6'da tüm teknik analiz fonksiyonları `ta.` ad alanı altındadır:

| Kategori | Fonksiyonlar |
|---|---|
| **Hareketli Ortalamalar** | `ta.sma(src, len)`, `ta.ema(src, len)`, `ta.wma(src, len)`, `ta.rma(src, len)`, `ta.hma(src, len)`, `ta.vwma(src, len)` |
| **Osilatörler** | `ta.rsi(src, len)`, `ta.macd(src, 12, 26, 9)`, `ta.stoch(close, high, low, 14)`, `ta.cci(src, 20)`, `ta.mfi(hlc3, 14)` |
| **Volatilite & Trend** | `ta.atr(14)`, `ta.bb(close, 20, 2.0)`, `ta.kc(close, 20, 1.5)`, `ta.supertrend(3.0, 10)`, `ta.dmi(14, 14)` |
| **Hacim** | `ta.vwap(hlc3)`, `ta.obv` |
| **Kesişim & Ekstremum** | `ta.crossover(a, b)`, `ta.crossunder(a, b)`, `ta.highest(high, len)`, `ta.lowest(low, len)` |
| **Pivot Noktaları** | `ta.pivothigh(high, left, right)`, `ta.pivotlow(low, left, right)` |

### Çoklu Çıktı Döndüren İndikatörler (Tuple)
```pinescript
//@version=6
indicator("Bollinger + SuperTrend + MACD Örneği", overlay = true)

[bbOrta, bbUst, bbAlt] = ta.bb(close, 20, 2.0)
[stDeger, stYon]       = ta.supertrend(3.0, 10)
[macdHat, sinyalHat, hist] = ta.macd(close, 12, 26, 9)

plot(bbUst, "BB Üst", color.new(color.blue, 40))
plot(bbAlt, "BB Alt", color.new(color.blue, 40))
plot(stDeger, "SuperTrend", color = stYon < 0 ? color.green : color.red, linewidth = 2)
```

---

## 2. Pivot Noktaları ve Gecikme Gerçeği

`ta.pivothigh(high, 5, 5)` fonksiyonu bir tepenin onaylanması için sağda **5 mum daha kapanmasını** bekler. Yani pivot sinyali gerçekte `bar_index - 5` mumuna aittir, ama ancak 5 mum sonra bilinir. Stratejilerde bu gecikmeyi hesaba katmadan geçmişe çizim yapmak yanıltıcı olabilir.

---

## 3. Çoklu Zaman Dilimi (MTF) ve `request.security()`

Grafik 15 dakikalıkken, 4 saatlik (`"240"`) veya günlük (`"D"`) EMA/RSI verisini çekmek için `request.security()` kullanılır.

### Repainting (Yeniden Boyama) ve Lookahead Tuzağı!

> [!CAUTION]
> **En büyük Pine Script hatası:** `request.security(syminfo.tickerid, "D", close, lookahead = barmerge.lookahead_on)` kullanmak, gün henüz bitmeden **günün gelecekteki kapanış fiyatını** sabah 10:00 mumuna sızdırır (lookahead bias)! Backtest sonuçları gerçek dışı biçimde %90+ kârlı görünür ama canlı piyasada çalışmaz.

### Güvenli (Non-Repainting) MTF Kalıbı

Üst zaman diliminden **yalnızca kapanmış mumun** verisini güvenli biçimde çekmek için:

```pinescript
//@version=6
indicator("Güvenli (Non-Repainting) MTF EMA", overlay = true)

ustTf  = input.timeframe("240", "Üst Zaman Dilimi")
emaLen = input.int(50, "EMA Uzunluğu", minval = 1)

// Güvenli non-repainting MTF fonksiyonu
guvenliMtf(string sembol, string tf, series float ifade) =>
    indeks = barstate.isrealtime ? 1 : 0
    goster = barstate.isrealtime ? 0 : 1
    request.security(sembol, tf, ifade[indeks], gaps = barmerge.gaps_off, lookahead = barmerge.lookahead_off)[goster]

// Alternatif en sade ve %100 kesin kapanmış üst bar kalıbı:
mtfEma = request.security(
     syminfo.tickerid,
     ustTf,
     ta.ema(close, emaLen)[1],
     gaps      = barmerge.gaps_off,
     lookahead = barmerge.lookahead_on
 )

plot(mtfEma, "Üst TF EMA (Kapanmış)", color = color.yellow, linewidth = 2)
```

> [!TIP]
> `ifade[1]` + `lookahead = barmerge.lookahead_on` kombinasyonu, tarihsel ve gerçek zamanlı tüm mumlarda **üst zaman diliminin kesinlikle kapanmış bir önceki barını** verir; asla repaint yapmaz ve backtest ile canlı piyasa birebir aynı sonucu üretir.

---

[← 05 — Görselleştirme ve Çizimler](05-gorsellestirme-ve-cizimler.md) | [Ana Sayfa](README.md) | [Sonraki: 07 — Strateji Yazımı ve Backtest →](07-strateji-yazimi-ve-backtest.md)
