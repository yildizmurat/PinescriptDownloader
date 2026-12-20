[← Ana Sayfa](README.md) | [Sonraki: 02 — Değişkenler, Tipler ve Operatörler →](02-degiskenler-tipler-ve-operatorler.md)

# 01 — Pine Script'e Giriş ve Temel Yapı

## 1. Pine Script Nedir?

**Pine Script**, TradingView (ve LuxAlgo Vela'nın PineTS motoru) üzerinde teknik analiz indikatörleri, otomatik backtest stratejileri ve yeniden kullanılabilir kod kütüphaneleri yazmak için geliştirilmiş alana özgü (DSL) bir programlama dilidir.

- **Bulut tabanlı çalışır:** Kodunuz TradingView sunucularında derlenir ve grafik verisi üzerinde yürütülür.
- **Zaman serisi odaklıdır:** Python veya JavaScript gibi genel amaçlı dillerden en büyük farkı, neredeyse her ifadenin **grafikteki her bir mum (bar) için soldan sağa doğru sırayla** çalışmasıdır.

---

## 2. Çalışma Modeli (Bar-by-Bar Execution)

Bir Pine Script kodu grafiğe eklendiğinde:

1. **Tarihsel barlar (Historical bars):** En eski mumdan (`bar_index == 0`) başlayarak mevcut son muma kadar her mum için kod baştan sona bir kez çalışır.
2. **Gerçek zamanlı bar (Realtime bar):** Grafikteki en son (henüz kapanmamış) mumda, her yeni fiyat güncellemesinde (tick) betik tekrar hesaplanır.
3. **Rollback mekanizması:** Gerçek zamanlı mumda `var` ile tanımlanmış değişkenler, mum kapanana kadar her tick'te bir önceki kapanmış barın değerine geri sarılır (rollback). İstisna: `varip` (intrabar persist).

> [!TIP]
> Sinyallerin mum kapanmadan yanıp sönmesini (repainting) önlemek için kritik işlemlerde `barstate.isconfirmed` kontrolünü kullanın.

---

## 3. Zorunlu Betik Yapısı

Her Pine Script dosyası iki temel satırla başlar:

1. **Sürüm bildirimi (Compiler Directive):** `//@version=6` (veya `//@version=5`)
2. **Betik türü bildirimi:** `indicator()`, `strategy()` veya `library()`

### Üç Betik Türü

```pinescript
// 1) İndikatör: Grafikte görsel çizim ve alarmlar üretir
//@version=6
indicator("Örnek İndikatör", shorttitle = "ÖrnInd", overlay = true)
plot(ta.sma(close, 20))
```

```pinescript
// 2) Strateji: Alım-satım emirleri simüle eder ve Strategy Tester raporu üretir
//@version=6
strategy("Örnek Strateji", overlay = true, initial_capital = 10000)
if ta.crossover(ta.ema(close, 9), ta.ema(close, 21))
    strategy.entry("Long", strategy.long)
```

```pinescript
// 3) Kütüphane: Başka betiklerin import ile kullanabileceği fonksiyonları dışa aktarır
//@version=6
library("MatematikAraclari")
export yuzdeDegisim(float eski, float yeni) =>
    eski != 0 ? ((yeni - eski) / eski) * 100.0 : na
```

### `overlay` Parametresi
- `overlay = true`: Çizimler doğrudan **fiyat mumlarının üzerine** yapılır (EMA, Bollinger, SuperTrend, SMC bölgeleri).
- `overlay = false` *(varsayılan)*: Grafik altında **ayrı bir panel** açılır (RSI, MACD, Hacim osilatörleri).

---

## 4. Temel Sözdizimi Kuralları

### Yorum Satırları
Pine Script'te yalnızca tek satırlık `//` yorumu vardır (`/* ... */` yoktur).
```pinescript
// Bu bir yorum satırıdır
sma20 = ta.sma(close, 20) // Satır sonu yorumu
```

### Girintileme (Indentation)
Kod blokları (`if`, `for`, `while`, fonksiyon gövdeleri) **4 boşluk** (veya 1 Tab) ile girintilenir.

### Çok Satırlı İfadeler (Line Continuation)
Uzun bir satırı alt satıra bölerken **4'ün katı olmayan** bir girinti (örneğin 1, 2 veya 3 boşluk) kullanmalısınız; aksi halde Pine Script bunu yeni bir kod bloğu sanıp derleme hatası verir:

```pinescript
// DOĞRU (parantez içi veya 4'ün katı olmayan devam girintisi)
toplam = close +
  open +
  high

// DOĞRU (fonksiyon argümanlarında okunaklı bölme)
plot(
     series    = ta.ema(close, 20),
     title     = "EMA 20",
     color     = color.blue,
     linewidth = 2
 )
```

---

## 5. Sık Yapılan Hatalar

| Hata | Neden | Çözüm |
|---|---|---|
| `Mismatched input` | Satır devamında 4 boşluk kullanılması | Parantez kullanın veya 1–2 boşlukla devam edin |
| `Study/indicator must have at least one output` | İndikatörde hiç `plot()`, `hline()`, `bgcolor()` vb. olmaması | En az bir görsel çıktı veya `alertcondition()` ekleyin |
| Eski v4 `study()` kullanımı | v5/v6'da `study()` yerine `indicator()` kullanılır | `study(...)` → `indicator(...)` olarak güncelleyin |

---

[← Ana Sayfa](README.md) | [Sonraki: 02 — Değişkenler, Tipler ve Operatörler →](02-degiskenler-tipler-ve-operatorler.md)
