# PinescriptDownloader

TradingView, GitHub, GitLab, GitHub Gist, Stack Overflow, Hugging Face, Dev.to, Kaggle ve PineCoders kaynaklarından Pine Script (`.pine` / `.pinescript`) linklerini toplayan, indiren ve kategorize eden araç seti ve indirilen açık kaynak arşiv.

## İçerik Özeti

- **Toplam kataloglanan benzersiz adres:** `219.480`
  - TradingView: `122.474` (`71.751` açık kaynak + `50.723` kapalı kaynak link listesi)
  - GitHub + GitLab: `79.638` (`79.504` GitHub + `134` GitLab)
  - Ek kaynaklar: `17.368` (`9.400` GitHub Gist, `7.718` Stack Overflow, `159` Dev.to, `59` Hugging Face, `31` PineCoders, `1` Kaggle)
- **İndirilen açık kaynak dosya (`downloaded/`):** `156.556` (`1.767,35 MB`)
  - `downloaded/github/`: `75.842` dosya
  - `downloaded/tradingview/`: `71.180` dosya
  - `downloaded/gists/`: `9.398` dosya
  - `downloaded/gitlab/`: `134` dosya
  - `downloaded/huggingface/`: `2` dosya
- **En popüler 2.000 TradingView betiği:** `populartradingviewscripts/` (`populartradingviewscripts.txt`, `populartradingviewscripts.csv`)
- **Ek `not-added` depolarından indirilenler:** `not-added/` (`398` dosya)
- **Kategorizasyon indeksleri:** `categorized_pine_catalog.csv` ve `categorized_summary.json`

## Araçlar (Python)

- `collect_tradingview_scripts.py`: TradingView açık/kapalı kaynak betik katalog toplayıcısı.
- `collect_git_pine_files.py`: GitHub ve GitLab `.pine` / `.pinescript` dosya toplayıcısı.
- `collect_other_pine_sources.py`: GitHub Gist, Stack Overflow, Hugging Face, Dev.to, Kaggle ve PineCoders toplayıcısı.
- `download_pine_files.py`: Devam edilebilir (SQLite destekli) toplu indirici (`--sources`, `--retry-404`, `--tv-limit`, `--tv-pace`).
- `download_not_added.py`: `not-added.md` listesindeki eksik depoların indiricisi.
- `categorize_pine_files.py`: İndirilen dosyaları tür (`indicators`, `strategies`, `libraries`, `non_pine`), Pine sürümü (`v1`–`v6`) ve trading alanına göre sınıflandırır ve `categorized/` klasör ağacını (hard link ile) oluşturur.

## Yerel Kategorize Klasör Ağacını Yeniden Oluşturma

`categorized/` klasörü `downloaded/` dosyalarının hard-link kopyası olduğu için repoda yalnızca indeksi (`categorized_pine_catalog.csv`, `categorized_summary.json`) tutulur. Yerel olarak klasör ağacını oluşturmak için:

```bash
python categorize_pine_files.py
```
