# OpenCode Provider Installer

UI web lokal untuk memasang provider OpenAI-compatible ke config OpenCode.
Python murni, tanpa dependency eksternal (stdlib saja).

## Fitur

- Input **host API**, **API key**, dan **model** (satu atau banyak, pisah koma/spasi/baris baru).
- Tombol **Paste** di tiap kolom. Kalau yang di-paste adalah isi file konfigurasi
  (`api_key=...`, `api_host=...`, `model=...`), semua kolom yang cocok diisi sekaligus.
- **Cek otomatis**: begitu input diisi, host dan semua model dicek sendiri
  (debounce ~1 detik) dengan **progress bar**. Tombol **Cek Ulang** untuk memicu manual.
  - Host: memanggil `GET {host}/models` dan menampilkan daftar model server.
  - Model: satu per satu mengirim request chat sungguhan, lalu menandai
    TERSEDIA / TIDAK TERSEDIA / KEY SALAH / BUKAN MODEL CHAT / RATE LIMIT / TIMEOUT.
- **Provider ID dan nama provider auto-isi** dari host (bisa diedit manual; kosongkan
  kolomnya untuk kembali ke mode otomatis).
- **Path config auto-search**: lokasi config OpenCode yang ditemukan muncul sebagai
  saran (datalist), tombol **Cari** untuk mencari ulang.
- **Pembersihan input** otomatis:
  - host: tambah skema bila hilang, buang `/chat/completions` atau `/models` yang
    kepanjangan, tambah `/v1` bila path kosong, buang trailing slash;
  - key: buang prefix `Bearer `, `Authorization:`, kutip, dan `api_key=`;
  - model: pecah koma/baris baru, buang duplikat dan yang kosong.
- **Install**: menulis provider ke `opencode.json` (backup otomatis `.bak-<waktu>`,
  provider yang sudah ada di `disabled_providers` diaktifkan kembali).

## Jalankan

```bash
python installer.py
```

Opsi:

```bash
python installer.py --config "C:\Users\...\opencode.json" --port 8765 --no-browser
```

Butuh Python 3.9+. Browser terbuka otomatis ke `http://127.0.0.1:8765/`.

## Catatan

- Server hanya mendengarkan di `127.0.0.1`; API key tidak dikirim ke mana pun
  selain host yang kamu isi.
- Target install harus JSON valid. Untuk `opencode.jsonc` yang berisi komentar,
  gunakan `opencode.json`.
- Config OpenCode di-reload otomatis; tidak perlu restart setelah install.
