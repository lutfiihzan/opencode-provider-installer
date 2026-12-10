# OpenCode Provider Installer

UI web lokal untuk memasang provider OpenAI-compatible ke config OpenCode.
Python murni; satu-satunya dependency eksternal bersifat opsional
(`pystray` + `Pillow` untuk mode system tray).

Tersedia sebagai **Windows EXE** (tanpa perlu Python) di halaman
[Releases](https://github.com/lutfiihzan/opencode-provider-installer/releases).

## Fitur

- Input **host API**, **API key**, dan **model** (satu atau banyak, pisah koma/spasi/baris baru).
- Tombol **Paste** di tiap kolom. Kalau yang di-paste adalah isi file konfigurasi
  (`api_key=...`, `api_host=...`, `model=...`), semua kolom yang cocok diisi sekaligus.
- **Cek otomatis**: begitu input diisi, host dan semua model dicek sendiri
  (debounce ~1 detik) dengan **progress bar**. Tombol **Cek Ulang** untuk memicu manual.
  - Host: memanggil `GET {host}/models` dan menampilkan daftar model server.
  - Model: satu per satu mengirim request chat sungguhan, lalu menandai
    TERSEDIA / TIDAK TERSEDIA / KEY SALAH / BUKAN MODEL CHAT / RATE LIMIT / TIMEOUT.
  - Model yang tidak ada di daftar `/models` server diberi badge **TIDAK DI DAFTAR SERVER**.
  - Tombol **Isi semua ke input model** mengisi seluruh daftar model dari server sekaligus.
- **Provider ID dan nama provider auto-isi** dari host (bisa diedit manual; kosongkan
  kolomnya untuk kembali ke mode otomatis).
- **Path config auto-search**: lokasi config OpenCode yang ditemukan muncul sebagai
  saran (datalist), tombol **Cari** untuk mencari ulang.
- **Pembersihan input** otomatis:
  - host: tambah skema bila hilang, buang `/chat/completions` atau `/models` yang
    kepanjangan, tambah `/v1` bila path kosong, buang trailing slash;
  - key: buang prefix `Bearer `, `Authorization:`, kutip, dan `api_key=`;
  - model: pecah koma/spasi/baris baru, buang duplikat dan yang kosong.
- **Install**: menulis provider ke `opencode.json` (jika config belum ada, dibuat
  otomatis; backup otomatis `.bak-<waktu>`,
  provider yang sudah ada di `disabled_providers` diaktifkan kembali), lalu menampilkan
  provider dan daftar model yang siap dipilih.
  Respons dibedakan: **baru dipasang**, **diperbarui** (model/endpoint/nama beda), atau
  **sudah terpasang** (konfigurasi sama, tidak ada perubahan dan tidak ada backup baru).
- **Satu instance saja**: kalau sudah ada instance berjalan, instance baru langsung
  membuka UI yang ada dan keluar (dijaga lewat lock file).
- **System tray** (Windows): menu **Buka UI** / **Keluar**. Di EXE aktif otomatis.
- **Jendela aplikasi** (`--app`): UI dibuka tanpa address bar, terasa seperti aplikasi desktop.

## Jalankan dari source

```bash
python installer.py
```

Opsi:

```bash
python installer.py --config "C:\Users\...\opencode.json" --port 8765 --no-browser
python installer.py --app     # jendela aplikasi (tanpa address bar)
python installer.py --native  # jendela desktop native via pywebview (pip install pywebview)
python installer.py --tray    # jalankan di system tray (butuh: pip install pystray pillow)
```

Butuh Python 3.9+. Browser terbuka otomatis ke `http://127.0.0.1:8765/`.

## Build EXE (Windows)

```powershell
python -m pip install pyinstaller
python -m pip install pystray pillow   # opsional, agar system tray ikut terbundel
python -m PyInstaller --onefile --name opencode-provider-installer --add-data "index.html;." installer.py
```

Hasilnya di `dist\opencode-provider-installer.exe`. Jalankan dua kali klik atau:

```powershell
.\dist\opencode-provider-installer.exe
```

## Catatan

- Server hanya mendengarkan di `127.0.0.1`; API key tidak dikirim ke mana pun
  selain host yang kamu isi.
- Target install harus JSON valid. Untuk `opencode.jsonc` yang berisi komentar,
  gunakan `opencode.json`.
- Config OpenCode di-reload otomatis; tidak perlu restart setelah install.
