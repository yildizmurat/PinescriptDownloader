[← 06 — Teknik Analiz ve Çoklu Zaman Dilimi](06-teknik-analiz-ve-coklu-zaman-dilimi.md) | [Ana Sayfa](README.md) | [Sonraki: 08 — İleri Seviye Yapılar ve Alarmlar →](08-ileri-seviye-ve-alarmlar.md)

# 07 — Strateji Yazımı ve Gerçekçi Backtest

## 1. `strategy()` Bildirimi ve Gerçekçi Ayarlar

Bir stratejiyi gerçek piyasa koşullarına yakın test etmek için mutlaka **komisyon**, **slippage (kayma)** ve **sermaye/pozisyon boyutu** tanımlayın:

```pinescript
//@version=6
strategy(
     title                 = "EMA + RSI + ATR Stop Stratejisi",
     overlay               = true,
     initial_capital       = 10000,
     default_qty_type      = strategy.percent_of_equity,
     default_qty_value     = 10,          // Her işlemde sermayenin %10'u
     commission_type       = strategy.commission.percent,
     commission_value      = 0.1,         // İşlem başı %0.1 komisyon
     slippage              = 2,           // 2 tick kayma
     pyramiding            = 0,           // Aynı yönde ek pozisyon kapalı
     process_orders_on_close = false      // Varsayılan: sonraki mumun açılışında doldur
 )
```

---

## 2. Emir Fonksiyonları (`entry`, `exit`, `close`)

- **`strategy.entry(id, direction)`**: Long (`strategy.long`) veya Short (`strategy.short`) pozisyon açar. Zıt yönde açık pozisyon varsa otomatik tersine çevirir (reverse).
- **`strategy.exit(id, from_entry, stop, limit, trail_points, trail_offset)`**: Açık pozisyona Stop Loss, Take Profit veya İz Süren Stop (Trailing Stop) bağlar.
- **`strategy.close(id)`**: Koşula bağlı olarak belirli bir pozisyonu kapatır (`strategy.close_all()` tüm pozisyonları kapatır).

---

## 3. Tam Çalışan Örnek: ATR Tabanlı SL/TP Stratejisi

```pinescript
//@version=6
strategy(
     "EMA Kesişim + ATR SL/TP",
     overlay = true,
     initial_capital = 10000,
     default_qty_type = strategy.percent_of_equity,
     default_qty_value = 15,
     commission_type = strategy.commission.percent,
     commission_value = 0.08
 )

// Girdiler
fastLen  = input.int(9, "Hızlı EMA", minval = 1)
slowLen  = input.int(21, "Yavaş EMA", minval = 1)
trendLen = input.int(200, "Ana Trend EMA", minval = 1)
atrLen   = input.int(14, "ATR Periyodu", minval = 1)
slMult   = input.float(1.5, "Stop Loss (ATR Çarpanı)", step = 0.1)
tpMult   = input.float(3.0, "Take Profit (ATR Çarpanı)", step = 0.1)

// Hesaplamalar (her zaman global kapsamda!)
fastEma  = ta.ema(close, fastLen)
slowEma  = ta.ema(close, slowLen)
trendEma = ta.ema(close, trendLen)
atr      = ta.atr(atrLen)

longKosul  = ta.crossover(fastEma, slowEma) and close > trendEma
shortKosul = ta.crossunder(fastEma, slowEma) and close < trendEma

// Pozisyon giriş ve sabit ATR SL/TP kaydı
var float longSL = na
var float longTP = na

if longKosul and strategy.position_size == 0
    longSL := close - atr * slMult
    longTP := close + atr * tpMult
    strategy.entry("Long", strategy.long)

if strategy.position_size > 0
    strategy.exit("Long Çıkış", from_entry = "Long", stop = longSL, limit = longTP)

// Kısa pozisyon çıkışı / ters sinyal
if shortKosul and strategy.position_size > 0
    strategy.close("Long", comment = "Ters Kesişim")

// Görselleştirme
plot(fastEma, "Hızlı EMA", color.teal)
plot(slowEma, "Yavaş EMA", color.orange)
plot(trendEma, "EMA 200", color.gray, 2)
plot(strategy.position_size > 0 ? longSL : na, "SL", color.red, style = plot.style_linebr)
plot(strategy.position_size > 0 ? longTP : na, "TP", color.lime, style = plot.style_linebr)
```

---

## 4. Risk Yönetimi (`strategy.risk.*`)

Stratejiye otomatik devre kesiciler ekleyebilirsiniz:
```pinescript
// Günlük maksimum %3 kayıpta o gün yeni işlem açmayı durdur
strategy.risk.max_intraday_loss(3, strategy.percent_of_equity)

// Toplam drawdown %15'i geçerse stratejiyi durdur
strategy.risk.max_drawdown(15, strategy.percent_of_equity)

// Günlük en fazla 5 işlem
strategy.risk.max_intraday_filled_orders(5)
```

---

## 5. Backtest Tuzakları Kontrol Listesi

| Tuzak | Neden Yanıltır? | Çözüm |
|---|---|---|
| **Heikin Ashi / Renko grafiğinde backtest** | Sentetik fiyatlarla gerçek dışı dolumlar üretir | Backtesti her zaman **standart mum grafiğinde** yapın (`fill_orders_on_standard_ohlc = true`) |
| **Komisyon ve slippage = 0** | Yüksek frekanslı stratejiler kârlı görünür ama gerçekte zarar eder | Gerçek borsa komisyonunu ve en az 1–2 tick slippage girin |
| **Lookahead bias** | Gelecekteki üst zaman dilimi kapanışını kullanmak | `ifade[1]` + `lookahead_on` veya `lookahead_off` kullanın |
| **Overfitting (Aşırı uyum)** | Parametreleri tek bir sembole göre ezberletmek | Farklı sembollerde ve out-of-sample (farklı yıllar) tarih aralığında test edin |
| **Aynı mumda SL ve TP çakışması** | Standart backtest mum içi sırayı tahmin eder | TradingView Premium'da **Bar Magnifier** (`use_bar_magnifier = true`) kullanın |

---

[← 06 — Teknik Analiz ve Çoklu Zaman Dilimi](06-teknik-analiz-ve-coklu-zaman-dilimi.md) | [Ana Sayfa](README.md) | [Sonraki: 08 — İleri Seviye Yapılar ve Alarmlar →](08-ileri-seviye-ve-alarmlar.md)
