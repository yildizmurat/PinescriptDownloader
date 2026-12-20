[← 02 — Değişkenler, Tipler ve Operatörler](02-degiskenler-tipler-ve-operatorler.md) | [Ana Sayfa](README.md) | [Sonraki: 04 — Kullanıcı Girdileri (Inputs) →](04-kullanici-girdileri-inputs.md)

# 03 — Koşullar, Döngüler ve Fonksiyonlar

## 1. Koşullu İfadeler

### `if / else if / else`
Pine Script'te `if` yapısı hem kontrol akışı hem de **değer döndüren bir ifade** olarak kullanılabilir:

```pinescript
//@version=6
indicator("Koşul Örneği", overlay = true)

rsi = ta.rsi(close, 14)

// Değer döndüren if kullanımı
renk = if rsi > 70
    color.red
else if rsi < 30
    color.lime
else
    color.gray

barcolor(renk)
```

### Üçlü Operatör (`? :`)
Kısa tek satırlık koşullar için idealdir:
```pinescript
mumRengi = close >= open ? color.green : color.red
```

### `switch` Yapısı
Birden fazla seçeneği (örneğin kullanıcının seçtiği hareketli ortalama türünü) temiz biçimde yönetmek için kullanılır:

```pinescript
maTipi = input.string("EMA", "MA Türü", options = ["SMA", "EMA", "WMA", "RMA"])
uzunluk = input.int(20, "Uzunluk", minval = 1)

maDegeri = switch maTipi
    "SMA" => ta.sma(close, uzunluk)
    "EMA" => ta.ema(close, uzunluk)
    "WMA" => ta.wma(close, uzunluk)
    => ta.rma(close, uzunluk) // Varsayılan (default) dal

plot(maDegeri, "Seçili MA", color = color.blue, linewidth = 2)
```

---

## 2. Döngüler (`for` ve `while`)

Pine Script zaten her mumda otomatik çalıştığı için çoğu hesaplamada döngüye gerek yoktur. Döngüleri yalnızca **tek bir mum içinde** geçmiş N barı veya bir diziyi (`array`) taramanız gerektiğinde kullanın.

### `for` Döngüsü
```pinescript
// Son 10 mumda kapanışın açılıştan büyük olduğu mum sayısı
yesilSayac = 0
for i = 0 to 9
    if close[i] > open[i]
        yesilSayac += 1
```

Adım sayısı belirterek (`by`) veya tersten döngü:
```pinescript
for i = 10 to 0 by -2
    // 10, 8, 6, 4, 2, 0
    na
```

### `for ... in` (Diziler İçin)
```pinescript
var float[] fiyatlar = array.from(10.0, 20.0, 30.0)
toplam = 0.0
for [indeks, deger] in fiyatlar
    toplam += deger
```

### `while` Döngüsü
```pinescript
// Mevcut kapanıştan daha yüksek en yakın geçmiş mumu bul (en fazla 50 bar geri)
i = 1
while i <= 50 and high[i] <= close
    i += 1
```

> [!WARNING]
> **Önemli Kural:** `ta.sma()`, `ta.ema()`, `ta.rsi()` gibi geçmişe bağlı yerleşik fonksiyonları **`if` veya döngü içinde çağırmayın!** Bu fonksiyonların her barda tutarlı çalışabilmesi için global kapsamda hesaplanıp, sonuçlarının `if` içinde kullanılması gerekir.

---

## 3. Kullanıcı Tanımlı Fonksiyonlar (`=>`)

Tekrarlanan hesaplamaları tek bir fonksiyonda toplayabilirsiniz. Fonksiyonun son satırı dönüş değeridir:

```pinescript
// Tek satırlı fonksiyon
yuzdeFark(float a, float b) =>
    b != 0 ? ((a - b) / b) * 100.0 : na

// Çok satırlı fonksiyon
atrKanal(int uzunluk, float carpan) =>
    orta = ta.ema(close, uzunluk)
    sapma = ta.atr(uzunluk) * carpan
    ust = orta + sapma
    alt = orta - sapma
    [ust, orta, alt] // Çoklu dönüş değeri (tuple)

// Kullanımı
[ustBant, ortaHat, altBant] = atrKanal(20, 2.0)
plot(ustBant, "Üst Bant", color.red)
plot(ortaHat, "Orta", color.gray)
plot(altBant, "Alt Bant", color.green)
```

---

## 4. Kütüphaneler (`library` ve `import`)

Birden fazla indikatörde veya stratejide kullanacağınız fonksiyonları bir `library()` betiğinde yayınlayabilirsiniz:

```pinescript
//@version=6
library("RiskYonetimi", overlay = true)

// @function Pozisyon büyüklüğünü hesaplar
export pozisyonAdedi(float sermaye, float riskYuzde, float giris, float stop) =>
    riskTutari = sermaye * (riskYuzde / 100.0)
    birimRisk = math.abs(giris - stop)
    birimRisk > 0 ? riskTutari / birimRisk : 0.0
```

Başka bir betikte kullanımı:
```pinescript
import kullaniciAdi/RiskYonetimi/1 as ry
adet = ry.pozisyonAdedi(10000, 1.0, close, close - ta.atr(14))
```

---

[← 02 — Değişkenler, Tipler ve Operatörler](02-degiskenler-tipler-ve-operatorler.md) | [Ana Sayfa](README.md) | [Sonraki: 04 — Kullanıcı Girdileri (Inputs) →](04-kullanici-girdileri-inputs.md)
