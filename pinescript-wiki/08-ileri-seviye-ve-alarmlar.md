[← 07 — Strateji Yazımı ve Backtest](07-strateji-yazimi-ve-backtest.md) | [Ana Sayfa](README.md) | [Sonraki: 09 — Hata Ayıklama ve Hızlı Başvuru →](09-hata-ayiklama-ve-hizli-basvuru.md)

# 08 — İleri Seviye Yapılar (Arrays, UDT, Maps) ve Alarmlar

## 1. Diziler (`array.*`)

Geçmişte belirli koşulları sağlayan dinamik sayıda değeri (örneğin son 10 pivot tepesini veya aktif Order Block kutularını) saklamak için **`array`** kullanılır:

```pinescript
//@version=6
indicator("Son 5 Pivot Tepesi Ortalaması", overlay = true)

ph = ta.pivothigh(high, 5, 5)

var array<float> tepeler = array.new<float>()

if not na(ph)
    tepeler.push(ph)
    if tepeler.size() > 5
        tepeler.shift() // En eski elemanı sil

ortalamaTepe = tepeler.size() > 0 ? tepeler.avg() : na
plot(ortalamaTepe, "Son 5 Pivot Ort.", color = color.fuchsia, linewidth = 2)
```

---

## 2. Kullanıcı Tanımlı Tipler (`type` / UDT) ve Metotlar (`method`)

Karmaşık yapıları (örneğin bir Fair Value Gap veya Order Block nesnesini) temiz biçimde modellemek için **`type`** ve **`method`** kullanılır:

```pinescript
//@version=6
indicator("UDT ve Method Örneği", overlay = true)

type Bolge
    float ust
    float alt
    int   baslangicBar
    bool  aktif

method ortaNokta(Bolge this) =>
    (this.ust + this.alt) / 2.0

method ihlalEdildiMi(Bolge this, float fiyat) =>
    fiyat < this.alt

var array<Bolge> bolgeler = array.new<Bolge>()

// Yeni bölge ekleme örneği
if ta.crossover(ta.ema(close, 9), ta.ema(close, 21))
    bolgeler.push(Bolge.new(high, low, bar_index, true))
```

---

## 3. Haritalar (`map.*`) ve Matrisler (`matrix.*`)

- **`map.new<string, float>()`**: Anahtar–değer sözlük yapısı (ör. sembol adına göre RSI saklama).
- **`matrix.new<float>(satir, sutun)`**: İki boyutlu sayısal hesaplamalar, korelasyon veya istatistiksel tablolar için.

```pinescript
var map<string, float> skorlar = map.new<string, float>()
if barstate.islast
    skorlar.put("RSI", ta.rsi(close, 14))
    skorlar.put("ATR", ta.atr(14))
```

---

## 4. Alarmlar (`alertcondition` vs `alert`) ve Webhook Otomasyonu

TradingView'da iki farklı alarm mekanizması vardır:

| Özellik | `alertcondition()` | `alert()` |
|---|---|---|
| Nerede kullanılır? | Yalnızca `indicator()` | Hem `indicator()` hem `strategy()` |
| Dinamik fiyat/mesaj | Sınırlı (`{{close}}` yer tutucuları) | Tam dinamik (`str.tostring(...)` ile JSON üretilebilir) |
| Koşul içi çağrı | Hayır (global kapsam) | Evet (`if` içinde çağrılabilir) |

### JSON Webhook Alarmı (Bot Entegrasyonu İçin)

```pinescript
//@version=6
indicator("Webhook JSON Alarmı", overlay = true)

al  = ta.crossover(ta.ema(close, 9), ta.ema(close, 21)) and barstate.isconfirmed
sat = ta.crossunder(ta.ema(close, 9), ta.ema(close, 21)) and barstate.isconfirmed

if al
    jsonMesaj = '{"action":"BUY","symbol":"' + syminfo.ticker + '","price":' + str.tostring(close) + '}'
    alert(jsonMesaj, alert.freq_once_per_bar_close)

if sat
    jsonMesaj = '{"action":"SELL","symbol":"' + syminfo.ticker + '","price":' + str.tostring(close) + '}'
    alert(jsonMesaj, alert.freq_once_per_bar_close)
```

> [!TIP]
> TradingView'da alarm oluştururken **"Any alert() function call"** seçeneğini işaretleyin ve webhook URL'nizi girin. `barstate.isconfirmed` + `alert.freq_once_per_bar_close` kombinasyonu mum kapanmadan sahte sinyal gitmesini engeller.

---

[← 07 — Strateji Yazımı ve Backtest](07-strateji-yazimi-ve-backtest.md) | [Ana Sayfa](README.md) | [Sonraki: 09 — Hata Ayıklama ve Hızlı Başvuru →](09-hata-ayiklama-ve-hizli-basvuru.md)
