[← 04 — Kullanıcı Girdileri (Inputs)](04-kullanici-girdileri-inputs.md) | [Ana Sayfa](README.md) | [Sonraki: 06 — Teknik Analiz ve Çoklu Zaman Dilimi →](06-teknik-analiz-ve-coklu-zaman-dilimi.md)

# 05 — Görselleştirme, Çizimler ve Bilgi Panosu

## 1. Temel Çizim Fonksiyonları

### `plot()`, `hline()` ve `fill()`
```pinescript
//@version=6
indicator("RSI + Renkli Dolgu", overlay = false)

rsi = ta.rsi(close, 14)
pRsi = plot(rsi, "RSI", color = color.purple, linewidth = 2)

ust = hline(70, "Aşırı Alım", color = color.red, linestyle = hline.style_dashed)
alt = hline(30, "Aşırı Satım", color = color.green, linestyle = hline.style_dashed)

// İki yatay çizgi veya iki plot arasını doldurma
fill(ust, alt, color = color.new(color.purple, 90), title = "Nötr Bölge")
```

### Dinamik Renkler ve `color.new()`
`color.new(renk, seffaflik)` fonksiyonunda şeffaflık `0` (tam opak) ile `100` (tamamen görünmez) arasındadır:
```pinescript
ema20 = ta.ema(close, 20)
dinamikRenk = close > ema20 ? color.lime : color.red
plot(ema20, "EMA 20", color = dinamikRenk, linewidth = 2)
```

### Arka Plan (`bgcolor`) ve Mum Boyama (`barcolor`)
```pinescript
bgcolor(rsi > 70 ? color.new(color.red, 88) : rsi < 30 ? color.new(color.green, 88) : na)
barcolor(close > open ? color.teal : color.maroon)
```

---

## 2. Şekiller ve İşaretler (`plotshape`, `plotchar`)

Al/Sat sinyallerini mumların altına veya üstüne koymak için kullanılır:

```pinescript
alSinyali  = ta.crossover(ta.ema(close, 9), ta.ema(close, 21))
satSinyali = ta.crossunder(ta.ema(close, 9), ta.ema(close, 21))

plotshape(
     series    = alSinyali,
     title     = "AL",
     style     = shape.labelup,
     location  = location.belowbar,
     color     = color.green,
     textcolor = color.white,
     text      = "AL",
     size      = size.small
 )

plotshape(
     series    = satSinyali,
     title     = "SAT",
     style     = shape.labeldown,
     location  = location.abovebar,
     color     = color.red,
     textcolor = color.white,
     text      = "SAT",
     size      = size.small
 )
```

> [!NOTE]
> `plot()`, `plotshape()`, `bgcolor()` gibi fonksiyonlar **`if` veya döngü içinde çağrılamaz**. Koşullu çizim için `series` parametresine üçlü operatör (`kosul ? deger : na`) geçirin.

---

## 3. Çizim Nesneleri (`line.new`, `label.new`, `box.new`)

`plot()` aksine, çizim nesneleri **`if` blokları içinde** dinamik olarak oluşturulabilir, taşınabilir ve silinebilir:

```pinescript
//@version=6
indicator("Son 20 Bar Kutu ve Destek/Direnç", overlay = true, max_boxes_count = 50, max_lines_count = 50)

enYuksek = ta.highest(high, 20)
enDusuk  = ta.lowest(low, 20)

var box kanalKutusu = na
if barstate.islast
    box.delete(kanalKutusu)
    kanalKutusu := box.new(
         left         = bar_index - 20,
         top          = enYuksek,
         right        = bar_index,
         bottom       = enDusuk,
         border_color = color.blue,
         bgcolor      = color.new(color.blue, 88)
     )
```

---

## 4. Bilgi Panosu / Dashboard (`table.new`)

Grafiğin köşesinde canlı özet tablosu göstermek için **`table.new()`** yalnızca `var` ile bir kez oluşturulur ve **`barstate.islast`** içinde güncellenir (böylece tarihsel barlarda gereksiz CPU harcamaz):

```pinescript
//@version=6
indicator("Mini Dashboard", overlay = true)

rsi = ta.rsi(close, 14)
ema50 = ta.ema(close, 50)
trendMetin = close > ema50 ? "YÜKSELİŞ" : "DÜŞÜŞ"
trendRenk  = close > ema50 ? color.green : color.red

var table pano = table.new(position.top_right, 2, 3, bgcolor = color.new(color.black, 20), border_width = 1)

if barstate.islast
    table.cell(pano, 0, 0, "Metrik", text_color = color.white, bgcolor = color.navy)
    table.cell(pano, 1, 0, "Değer",  text_color = color.white, bgcolor = color.navy)

    table.cell(pano, 0, 1, "Trend (EMA50)", text_color = color.white)
    table.cell(pano, 1, 1, trendMetin, text_color = color.white, bgcolor = trendRenk)

    table.cell(pano, 0, 2, "RSI (14)", text_color = color.white)
    table.cell(pano, 1, 2, str.tostring(rsi, "#.##"), text_color = color.yellow)
```

---

[← 04 — Kullanıcı Girdileri (Inputs)](04-kullanici-girdileri-inputs.md) | [Ana Sayfa](README.md) | [Sonraki: 06 — Teknik Analiz ve Çoklu Zaman Dilimi →](06-teknik-analiz-ve-coklu-zaman-dilimi.md)
