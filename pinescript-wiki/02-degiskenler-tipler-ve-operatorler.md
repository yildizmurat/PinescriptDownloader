[← 01 — Giriş ve Temel Yapı](01-giris-ve-temel-yapi.md) | [Ana Sayfa](README.md) | [Sonraki: 03 — Koşullar, Döngüler ve Fonksiyonlar →](03-kosullar-donguler-ve-fonksiyonlar.md)

# 02 — Değişkenler, Veri Tipleri ve Operatörler

## 1. Temel Veri Tipleri

Pine Script güçlü tipli (strongly typed) bir dildir; ancak çoğu durumda tipi otomatik çıkarır (type inference).

| Tip | Açıklama | Örnek |
|---|---|---|
| `int` | Tam sayı | `uzunluk = 14` |
| `float` | Ondalıklı sayı | `carpan = 2.5` |
| `bool` | Mantıksal (`true` / `false`) | `goster = true` |
| `string` | Metin | `etiket = "AL"` |
| `color` | Renk | `renk = color.new(color.green, 20)` |

Açık tip bildirimi (özellikle `na` başlatmalarında önerilir):
```pinescript
float sonDip = na
int sayac = 0
string durum = "Nötr"
```

---

## 2. Tip Niteleyicileri (Type Qualifiers)

Pine Script'te bir değerin ne zaman bilindiğini gösteren 4 niteleyici vardır (en dar → en geniş):

1. **`const`**: Derleme zamanında sabit (`14`, `"AL"`).
2. **`input`**: Kullanıcının ayarlar penceresinden girdiği sabit değer (`input.int(...)`).
3. **`simple`**: 0. barda hesaplanır ve grafik boyunca değişmez (`ta.sma` uzunluğu gibi).
4. **`series`**: Her mumda değişebilen zaman serisi (`close`, `volume`, `ta.rsi(close, 14)`).

> [!IMPORTANT]
> Bazı fonksiyonlar yalnızca `simple int` kabul eder (ör. `ta.ema(close, length)`). Buraya her barda değişen bir `series int` verirseniz derleme hatası alırsınız.

---

## 3. Atama (`=`) ve Yeniden Atama (`:=`)

- **`=` (İlk tanımlama):** Yeni bir değişken oluşturur.
- **`:=` (Yeniden atama):** Daha önce tanımlanmış bir değişkenin değerini günceller.

```pinescript
//@version=6
indicator("Atama Örneği", overlay = true)

trend = 0           // İlk tanımlama (=)
if close > open
    trend := 1      // Güncelleme (:=)
else
    trend := -1     // Güncelleme (:=)
```

---

## 4. `var` ve `varip` Anahtar Kelimeleri

Normal bir değişken **her yeni mumda sıfırdan** oluşturulur. Önceki mumdaki değerini korumak için **`var`** kullanılır:

```pinescript
//@version=6
indicator("var Kullanımı")

// Her barda 0'a sıfırlanmaz; yalnızca ilk barda (bar_index == 0) 0 olur
var int yesilMumSayisi = 0
if close > open
    yesilMumSayisi += 1

plot(yesilMumSayisi, "Toplam Yeşil Mum")
```

- **`var`**: Yalnızca ilk barda başlatılır, sonraki barlarda önceki kapanmış barın değerini korur.
- **`varip`** (*var intrabar persist*): Gerçek zamanlı mum içindeki her fiyat tikinde (tick) rollback yapmadan değerini korur (canlı tick sayacı vb. için).

---

## 5. Yerleşik Fiyat ve Bar Değişkenleri

| Değişken | Anlamı |
|---|---|
| `open`, `high`, `low`, `close` | Mumun açılış, en yüksek, en düşük, kapanış fiyatları |
| `volume` | Mum hacmi |
| `hl2`, `hlc3`, `ohlc4` | `(H+L)/2`, `(H+L+C)/3`, `(O+H+L+C)/4` |
| `bar_index` | Sıfırdan başlayan mum indeksi |
| `time` | Mumun açılış zaman damgası (UTC milisaniye) |
| `timenow` | Güncel sunucu zamanı (ms) |
| `barstate.isconfirmed` | Mumun kapandığı an `true` olur |
| `barstate.islast` | Grafikteki en son mumda `true` olur |

---

## 6. Geçmiş Referans Operatörü `[]`

Köşeli parantez `[]`, bir serinin kaç bar önceki değerini istediğinizi belirtir:

- `close[0]` veya `close` → Mevcut mumun kapanışı
- `close[1]` → 1 bar önceki kapanış
- `high[5]` → 5 bar önceki en yüksek fiyat
- `ta.rsi(close, 14)[1]` → Bir önceki mumdaki RSI değeri

```pinescript
// Son 3 mum üst üste yükseldi mi?
ucYesil = close > close[1] and close[1] > close[2] and close[2] > close[3]
```

---

## 7. `na` (Eksik Değer) Yönetimi ve `nz()`

Grafiğin ilk barlarında geçmiş veri yetersiz olduğu için (örneğin 5. barda 20 periyotluk SMA) değer **`na`** (not a number) olur. Herhangi bir matematik işleminde `na` varsa sonuç da `na` çıkar!

- `na(x)`: `x` değeri `na` ise `true` döner.
- `nz(x, yedek)`: `x` değeri `na` ise `yedek` (varsayılan `0`) değerini döner.
- `fixnan(x)`: `na` değerlerini kendisinden önceki son geçerli değerle doldurur.

```pinescript
// Hatalı: İlk barda close[1] na olduğu için fark na olur
fark = close - close[1]

// Güvenli: na ise 0 olarak ele alınır
guvenliFark = nz(close - close[1], 0.0)
```

---

## 8. Operatörler

- **Aritmetik:** `+`, `-`, `*`, `/`, `%` (mod)
- **Bileşik atama:** `+=`, `-=`, `*=`, `/=`, `%=`
- **Karşılaştırma:** `==`, `!=`, `>`, `>=`, `<`, `<=`
- **Mantıksal:** `and`, `or`, `not`

```pinescript
// Pine Script v6'da bool değerler otomatik sayıya dönüşmez; açık karşılaştırma yapın
yukselis = close > open and volume > ta.sma(volume, 20)
```

---

[← 01 — Giriş ve Temel Yapı](01-giris-ve-temel-yapi.md) | [Ana Sayfa](README.md) | [Sonraki: 03 — Koşullar, Döngüler ve Fonksiyonlar →](03-kosullar-donguler-ve-fonksiyonlar.md)
