# OpenSearchBatalion

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](LICENSE)
![MCP Server](https://img.shields.io/badge/MCP-Server-blue?style=for-the-badge)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white&style=for-the-badge)
![FastMCP](https://img.shields.io/badge/FastMCP-3.2+-green?style=for-the-badge)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Connect-blue?logo=linkedin&style=for-the-badge)](https://www.linkedin.com/in/damion-rashford)

![GitHub Stars](https://img.shields.io/github/stars/YOUR_GITHUB_USER/open-search-batalion?style=social)
![GitHub Forks](https://img.shields.io/github/forks/YOUR_GITHUB_USER/open-search-batalion?style=social)
![GitHub Issues](https://img.shields.io/github/issues/YOUR_GITHUB_USER/open-search-batalion?style=social)
![Last Commit](https://img.shields.io/github/last-commit/YOUR_GITHUB_USER/open-search-batalion?style=social)
![Visitor Count](https://visitor-badge.laobi.icu/badge?page_id=damionrashford.OpenSearchBatalion)

**Deterministic research MCP server — web + social + academic + news + code + docs, all in one place. No API keys, no in-server LLM, structured outputs for agent chaining.**

> 🆓 **100% Free & Open Source** — No API keys or subscriptions for core tools. The hosted server includes fair-use rate limiting.


> **Open Search Batalion** is a modified fork of [RivalSearchMCP](https://github.com/damionrashford/RivalSearchMCP) by Damion Rashford (MIT License, original copyright notice kept in `LICENSE`).

## Perubahan dari versi asli

- **Nama**: RivalSearchMCP -> Open Search Batalion (package `open_search_batalion`).
- **Endpoint MCP**: `http://localhost:8000/batalion/mcp` (ubah dengan env `OSB_MCP_PATH`).
- **Endpoint monitoring**: `/batalion/health`, `/batalion/metrics`, `/batalion/status`, `/batalion/info`, `/batalion/tools`, `/batalion/diagnose` (ubah prefix dengan env `OSB_ROUTE_PREFIX`).
- **Tanpa limit**: rate limiter 100 req/menit, token-bucket per-IP, dan counter GitHub 60/jam dihapus. (Limit server GitHub sendiri tetap ada; set `GITHUB_TOKEN` untuk menaikkannya.)
- **Lebih cepat**: halaman hasil diambil paralel (sebelumnya satu per satu), timeout 30s -> 12s (`OSB_FETCH_TIMEOUT`, `OSB_SERP_TIMEOUT`), retry 3x -> 1x, konkurensi `OSB_FETCH_CONCURRENCY` (default 24), `visited_urls` dibersihkan tiap pencarian dan dibatasi 2000 entri, payload logging dimatikan.



## ⚡ Audit Kecepatan (5 Revisi)

Target: 10 sampai 20 hasil dari satu pertanyaan selesai dalam 5-7 detik.

| Revisi | Perubahan | 10 hasil | 20 hasil |
|---|---|---|---|
| R0 | Kode sebelum audit | 22 d | 38 d |
| R1 | Perbaiki bug `css_first` (isi halaman tidak pernah terambil), Wikipedia 1 panggilan batch, parsing link lebih ringan | 19 d | 26 d |
| R2 | Peleburan hasil (RRF) lima mesin, hanya N teratas diambil isinya, satu URL satu kali fetch | 13 d | 14 d |
| R3 | Anggaran waktu keras, mesin lambat dilepas, hasil parsial | 5,6 d | 5,6 d |
| R4 | Fetcher httpx ber-pool, batas ukuran halaman, parsing sekali di thread worker | 5,6 d | 5,6 d |
| R5 | Over-fetch +50% dan berhenti begitu N halaman punya isi, isi disimpan langsung, cache halaman LRU, crawl dangkal hanya dari sisa waktu | **3,8 d** | **3,8 d** |

Dengan jaringan simulasi 2x dan 3x lebih lambat, waktu tetap maksimal 5,6 detik dan semua 10/20 hasil tetap punya isi.

**Crawler `map_website`:** kode lama macet (deadlock) karena induk memegang semaphore selagi menunggu anak. Contoh kedalaman 2 dan 30 halaman: macet 120 detik dengan 5 halaman. Sekarang BFS dengan antrean prioritas dan pool pekerja: 30 halaman dalam 5,4 detik dan 50 halaman dalam 9,7 detik.

**Catatan jujur:** angka di atas dari simulasi jaringan (`benchmarks/`), bukan internet sungguhan. Jalankan sendiri dengan `PYTHONPATH=. uv run python benchmarks/bench_search.py open_search_batalion 20 5`. Batas waktunya dijamin oleh anggaran waktu; kelengkapan isi tetap bergantung pada koneksi server.

## 🖼️ Tool Gambar

Ada dua tool baru. Nama keduanya mirip, tetapi fungsinya berbeda:

| Tool | Input | Fungsi |
|---|---|---|
| `search_image` | **teks** | Cari gambar sesuai deskripsi, mis. "Meta AI official logo PNG". |
| `image_search` | **gambar** | Cari gambar yang sama atau mirip dengan gambar yang diperlihatkan ke AI (reverse image search). |

### `search_image` (teks ke gambar)
- Sumber: Bing Images, DuckDuckGo Images, Openverse, dan Wikimedia Commons. Hasil digabung (RRF), dibuang duplikatnya, lalu diurutkan berdasarkan kecocokan judul/nama file/domain, ukuran, dan format yang diminta (mis. kata "png" di query).
- Tautan gambar diperiksa (byte pertama dibaca): link mati (404/410) dibuang, link yang menolak hotlink (403) tetap ditampilkan dengan tanda peringatan.
- Parameter: `query`, `num_results` (1-30), `image_type` (`any/photo/png/jpg/gif/svg/transparent/clipart/line_drawing`), `size` (`any/large/medium/small/wallpaper`), `min_width`, `min_height`, `safe_search`, `free_license_only` (hanya Openverse/Commons), `verify_links`.
- Output: URL gambar langsung, thumbnail, ukuran, format, halaman sumber, lisensi, dan status verifikasi.

### `image_search` (gambar ke gambar)
Beri **salah satu**: `image_url` (paling disarankan), `image_base64` (atau data URI, maks ~10 MB), atau `image_path` (file lokal server, nonaktif kecuali `OSB_ALLOW_LOCAL_IMAGES=1`, dan hanya di dalam `OSB_IMAGE_DIR`, default `/tmp`).

Sangat disarankan juga mengisi `description` (keterangan singkat isi gambar, mis. "logo Meta AI biru di latar putih"). AI yang bisa melihat gambar dapat menulisnya sendiri.

Cara kerja:
1. Kandidat dikumpulkan dari reverse engine (Bing Visual dan Yandex untuk URL, Bing upload untuk base64) **dan** pencarian teks dari `description` (atau dari nama file, atau OCR bila `use_ocr=true`).
2. Setiap kandidat diunduh (thumbnail) lalu dibandingkan **piksel demi piksel** dengan gambar acuan: dHash, pHash, tata letak warna, histogram, dan rasio aspek, tanpa model ML dan tanpa unduhan model.
3. Hasil diurutkan berdasarkan kemiripan (persen) dan yang di bawah `min_similarity` (default 0,45) dibuang. Label: ≥85% hampir identik, ≥65% sangat mirip, ≥45% mirip.

Hasil uji kalibrasi pada gambar sintetis: versi gambar yang sama (resize, JPEG kompresi, terang, crop, grayscale) bernilai 0,79 sampai 0,999; 40 gambar acak yang berbeda maksimal 0,315.

**Batasan jujur**
- Ini kemiripan visual (bentuk, tata letak, warna), bukan pemahaman makna. Sangat bagus untuk gambar yang sama/diubah ukuran/dikompres/di-crop, kurang cocok untuk "foto lain dari objek yang sama".
- Reverse engine (Bing Visual, Yandex) sering memberi captcha untuk IP server. Parsernya bersifat *best effort*. Kalau gagal, `description` tetap membuat pencarian jalan, dan statusnya ditampilkan di output.
- Model AI harus bisa mengirim `image_url` (atau `description`). Klien yang hanya meneruskan gambar sebagai lampiran tidak membuat server menerima file itu.
- Server hanya mengunduh host publik (alamat privat/internal seperti 127.0.0.1, 169.254.x, localhost diblokir untuk mencegah SSRF), ukuran dibatasi 8 MB, redirect dibatasi.

| Variabel | Default | Fungsi |
|---|---|---|
| `OSB_IMAGE_BUDGET` / `OSB_IMAGE_SRC_BUDGET` | `7` / `3.5` | Batas waktu pencarian gambar / menunggu sumber (detik) |
| `OSB_IMAGE_VERIFY_BUDGET` | `2.5` | Waktu cek tautan gambar |
| `OSB_REVERSE_CAND_BUDGET` / `OSB_REVERSE_SCORE_BUDGET` | `4` / `4` | Waktu cari kandidat / nilai kemiripan di `image_search` |
| `OSB_IMAGE_MAX_BYTES` | `8000000` | Ukuran maksimum gambar yang diunduh |
| `OSB_ALLOW_LOCAL_IMAGES` / `OSB_IMAGE_DIR` | (mati) / `/tmp` | Izin `image_path` dan folder yang boleh dibaca |

## 🔧 Mesin Pencari v2 (Google, Bing, DuckDuckGo, Yahoo, Wikipedia)

Diagnosis dari log server nyata (screenshot): Mojeek `HTTP 403`, Wikipedia `HTTP 429`, Bing `HTTP 200` tanpa hasil, DuckDuckGo dan Yahoo "terlalu lambat". Penyebab dan perbaikannya:

| Masalah | Penyebab | Perbaikan |
|---|---|---|
| DuckDuckGo/Yahoo "terlalu lambat" | Logika tunggu saya sendiri: berhenti begitu mesin **pertama selesai**, termasuk yang gagal cepat (Mojeek 403), lalu membatalkan mesin lain yang masih sehat | Sekarang menunggu hasil **berisi** pertama, lalu memberi mesin lain `OSB_SERP_GRACE` (1,5 d). Bila belum ada yang menjawab, sabar sampai `OSB_SERP_MAX_WAIT` (12 d). Ada tes regresinya |
| Bing "nggak nyambung" | Memaksa `mkt=en-US`, jadi pertanyaan berbahasa Indonesia dijawab hasil Inggris/AS. Tautan hasil juga masih berupa pengalihan `bing.com/ck/a` | Bahasa dan wilayah mengikuti pertanyaan (Indonesia terdeteksi otomatis: `id-ID`), tautan di-decode ke URL asli, **RSS** (`format=rss`, tautan langsung, kecil, cepat) sebagai jalur utama dengan HTML sebagai cadangan paralel, parser tidak bergantung satu layout |
| Bing "HTTP 200, 0 byte" | Alarm palsu: di Scrapling terpasang `page.text` selalu kosong untuk halaman penuh, isinya ada di `.body`/`.html_content`. Deskripsi hasil juga terpotong karena memakai `.text` | Diagnostik memakai `html_content`; teks memakai `get_all_text()` |
| Mojeek 403 | IP server diblokir Mojeek, tidak bisa diperbaiki | **Dihapus** |
| Wikipedia 429 | Wikimedia membalas User-Agent generik/browser dengan 429 | User-Agent deskriptif, wiki sesuai bahasa (`id.wikipedia.org` untuk bahasa Indonesia), 1 panggilan batch |
| DuckDuckGo lambat/diblokir | Satu endpoint GET yang paling sering di-throttle | `html` lewat **POST** dan **Lite** sebagai cadangan paralel (dimulai setelah 1 d atau saat html gagal), wilayah `kl` mengikuti bahasa |
| Yahoo kosong | Tautan hasil berupa `r.search.yahoo.com/...RU=`; layout berubah | URL asli di-decode, deteksi halaman consent, parser cadangan tanpa nama class |

### Google (baru)
Strategi berurutan, berhenti di yang pertama berhasil, dan selalu menulis **alasan** bila gagal:
1. **API resmi Custom Search**, bila `GOOGLE_API_KEY` dan `GOOGLE_CSE_ID` diisi (gratis 100 kueri/hari). Ini satu-satunya cara yang benar-benar andal memakai Google dari server.
2. **HTML tanpa JavaScript** (`udm=14`) dengan sidik TLS browser (Scrapling), cookie consent, `hl/gl/lr` sesuai bahasa, `tbs` untuk rentang waktu, dan halaman 2-3 diambil paralel (Google tidak lagi mengabaikan `num>10`).
3. **HTML dasar** (`gbv=1`).

Parsernya tidak bergantung nama class: hasil dikenali dari pola *judul (h3 / role=heading) yang membungkus tautan*, kartunya adalah leluhur tertinggi yang hanya berisi satu judul, dan cuplikan dipilih dari teks kartu yang bukan judul/breadcrumb/tombol. Tiga layout uji (klasik, `role=heading`, class tak dikenal) lolos.

**Jujur soal Google tanpa API:** Google sering menjawab IP server dengan captcha atau tembok JavaScript. Bila itu terjadi status mesin menampilkan `diblokir (captcha / unusual traffic)` atau `mesin meminta JavaScript`, dan sistem tidak menembak ulang halaman blokir. Untuk hasil andal, isi kunci API.

### Parameter baru `web_search`
- `region`: `auto` (default; pertanyaan berbahasa Indonesia otomatis ke `id`, selain itu `us`) atau `id, us, gb, au, sg, my, in, jp, kr, cn, ru, sa, th`.
- `time_range`: `any | day | week | month | year`, diterapkan ke Google, Bing, DuckDuckGo, dan Yahoo (Bing tidak punya filter tahun).

| Variabel | Default | Fungsi |
|---|---|---|
| `GOOGLE_API_KEY` / `GOOGLE_CSE_ID` | (kosong) | Mengaktifkan jalur API resmi Google |
| `OSB_SERP_GRACE` | `1.5` | Detik menunggu mesin lain setelah ada hasil pertama |
| `OSB_SERP_MAX_WAIT` | `12` | Kesabaran maksimum bila belum ada mesin yang berhasil |
| `OSB_SERP_TIMEOUT` | `8` | Timeout per permintaan ke mesin pencari |

`/batalion/diagnose?q=...&region=id&time_range=week` menguji tiap mesin dan menampilkan alasan gagalnya.

## 🛠️ Troubleshooting: `web_search` mengembalikan 0 hasil

Perbaikan di versi ini (penyebab nyata yang ditemukan di kode):
1. **Filter relevansi Bing terlalu ketat**: hanya kata ≥5 huruf yang dihitung, jadi "Meta AI official logo PNG download" hanya dicek terhadap "official" dan "download". Sekarang semua kata bermakna dihitung dan tidak membuang hasil berbahasa Latin hanya karena tanpa kecocokan.
2. **DuckDuckGo tidak meng-encode query** (`?q={query}`). Sekarang memakai parameter ter-encode, ditambah fallback ke DuckDuckGo Lite.
3. **Hasil kosong ikut di-cache 30 menit**, sehingga satu kegagalan sesaat membuat pertanyaan yang sama terus kosong. Sekarang hasil kosong tidak di-cache.
4. **Fetch lewat Scrapling saja**: bila `curl_cffi` tidak jalan di platform server, semua mesin gagal diam-diam. Sekarang otomatis fallback ke httpx.
5. Bila semua mesin kosong, dicoba ulang sekali dengan query yang disederhanakan (tanpa stop word).
6. Output tidak lagi menghitung entri `deduplicated` sebagai "engine", dan menampilkan **alasan kegagalan tiap mesin**.

Cara mendiagnosis di server kamu: buka `http://HOST:8000/batalion/diagnose?q=meta+ai+logo`. Endpoint ini menguji tiap mesin dan menampilkan status, waktu, jumlah hasil, dan alasan kegagalan (HTTP 403/429, captcha, DNS, timeout).

## 🚀 Panduan Hosting (Langkah demi Langkah)

> Server hanya membuka HTTP jika `ENVIRONMENT=production`. Tanpa itu, `python server.py` berjalan dalam mode stdio (untuk dipakai lokal oleh klien MCP) dan **tidak** membuka port.

### Variabel environment

| Variabel | Default | Fungsi |
|---|---|---|
| `ENVIRONMENT` | `development` | Isi `production` agar server membuka HTTP |
| `PORT` | `8000` | Port HTTP |
| `OSB_MCP_PATH` | `/batalion/mcp` | Path endpoint MCP |
| `OSB_ROUTE_PREFIX` | `/batalion` | Prefix endpoint monitoring (`/health`, `/metrics`, dst.) |
| `ALLOWED_ORIGINS` | (kosong) | Domain browser yang boleh akses, pisah koma. Contoh: `https://mcp.domainkamu.com` |
| `GITHUB_TOKEN` | (kosong) | Opsional, menaikkan batas GitHub API |
| `OSB_CONTACT_EMAIL` | (kosong) | Opsional, email kontak untuk API OpenAlex/Crossref/PubMed |
| `OSB_SEARCH_BUDGET` | `6.0` | Batas waktu keras satu `web_search` (detik). Hasil parsial dikembalikan saat habis |
| `OSB_SERP_BUDGET` | `2.5` | Berapa lama menunggu mesin pencari yang lambat |
| `OSB_PAGE_TIMEOUT` | `4` | Timeout per halaman saat mengambil isi |
| `OSB_SERP_TIMEOUT` | `5` | Timeout per mesin pencari |
| `OSB_FETCH_CONCURRENCY` | `24` | Jumlah fetch paralel |
| `OSB_MAX_PAGE_BYTES` | `600000` | Maksimum byte HTML yang dibaca per halaman |
| `OSB_PAGE_CACHE_MAX` / `OSB_PAGE_CACHE_TTL` | `600` / `900` | Cache halaman di memori (jumlah / detik) |
| `OSB_CRAWL_BUDGET` | `25` | Batas waktu keras crawler `map_website` (detik) |
| `OSB_CRAWL_CONCURRENCY` / `OSB_CRAWL_PER_HOST` | `16` / `6` | Pekerja crawler total / per host |
| `LOG_LEVEL` | `INFO` | Level log |

### A. Jalankan lokal (untuk uji coba)

1. Pasang uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. `git clone https://github.com/YOUR_GITHUB_USER/open-search-batalion.git && cd open-search-batalion`
3. `uv sync`
4. `ENVIRONMENT=production PORT=8000 uv run python server.py`
5. Cek di terminal lain: `curl http://localhost:8000/batalion/health` (harus menjawab `OK`)
6. Endpoint MCP: `http://localhost:8000/batalion/mcp`

### B. Hosting di VPS (Ubuntu) dengan HTTPS

1. Siapkan VPS dan arahkan domain/subdomain (mis. `mcp.domainkamu.com`) ke IP VPS lewat A record.
2. Pasang paket dasar: `sudo apt update && sudo apt install -y git curl`
3. Pasang uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`
4. Clone dan pasang dependensi:
   ```bash
   git clone https://github.com/YOUR_GITHUB_USER/open-search-batalion.git
   cd open-search-batalion && uv sync
   ```
5. Buat service systemd, `/etc/systemd/system/osb.service` (sesuaikan `User` dan path):
   ```ini
   [Unit]
   Description=Open Search Batalion MCP
   After=network.target

   [Service]
   User=ubuntu
   WorkingDirectory=/home/ubuntu/open-search-batalion
   Environment=ENVIRONMENT=production
   Environment=PORT=8000
   Environment=ALLOWED_ORIGINS=https://mcp.domainkamu.com
   ExecStart=/home/ubuntu/.local/bin/uv run python server.py
   Restart=always
   RestartSec=3

   [Install]
   WantedBy=multi-user.target
   ```
6. Aktifkan: `sudo systemctl daemon-reload && sudo systemctl enable --now osb`
7. Cek: `curl http://localhost:8000/batalion/health` dan `journalctl -u osb -f`
8. Pasang Caddy (HTTPS otomatis) lalu isi `/etc/caddy/Caddyfile`:
   ```
   mcp.domainkamu.com {
       reverse_proxy localhost:8000
   }
   ```
   Jalankan `sudo systemctl reload caddy`.
9. Buka firewall hanya untuk 80 dan 443 (`sudo ufw allow 80,443/tcp`). Jangan buka port 8000 ke publik.
10. Endpoint MCP publik: `https://mcp.domainkamu.com/batalion/mcp`

### C. Hosting dengan Docker

`Dockerfile` sudah disertakan. File ini belum diuji karena Docker tidak tersedia di lingkungan pengembangan.

```bash
docker build -t open-search-batalion .
docker run -d --name osb --restart always -p 8000:8000 \
  -e ALLOWED_ORIGINS=https://mcp.domainkamu.com \
  open-search-batalion
```

Lalu pasang HTTPS dengan reverse proxy seperti langkah 8 di atas.

### D. Menghubungkan klien

- Claude Code: `claude mcp add --transport http OpenSearchBatalion https://mcp.domainkamu.com/batalion/mcp`
- Cursor / VS Code (`mcp.json`):
  ```json
  { "mcpServers": { "OpenSearchBatalion": { "url": "https://mcp.domainkamu.com/batalion/mcp" } } }
  ```
- Claude Desktop: Settings, lalu Add Remote Server, isi URL di atas.

### E. Keamanan (penting)

Batas permintaan sudah dihapus dan server tidak punya login. Kalau dibuka ke publik, siapa pun yang tahu URL-nya bisa memakai servermu tanpa batas. Beri lapisan token di reverse proxy, contoh Caddy (belum diuji):

```
mcp.domainkamu.com {
    @noauth not header Authorization "Bearer GANTI_DENGAN_TOKEN_RAHASIA"
    respond @noauth 401
    reverse_proxy localhost:8000
}
```

Lalu tambahkan header `Authorization: Bearer ...` di konfigurasi klien yang mendukung header kustom.

### F. Update dan perawatan

- Update: `cd open-search-batalion && git pull && uv sync && sudo systemctl restart osb`
- Pantau: `/batalion/health`, `/batalion/status`, `/batalion/metrics`, `/batalion/metrics/prometheus`
- Log: `journalctl -u osb -f`
- Server di jaringan yang membatasi akses keluar (seperti sandbox) tidak bisa mencari: mesin pencari dan sumber lain harus bisa dijangkau dari server.

## What It Does

OpenSearchBatalion is a FastMCP 3.x server exposing **9 specialized tools** that search, fetch, score, and compare information across:

- **5 web search engines** (Google, Bing, DuckDuckGo, Yahoo, and Wikipedia) — concurrent, deduplicated, with TLS-fingerprint-safe fetches via Scrapling
- **9 social platforms** (Reddit, Hacker News, Stack Overflow, Dev.to, Medium, Product Hunt, Bluesky, Lobste.rs, Lemmy) — no authentication
- **5 news sources** (Google News, Bing News, The Guardian, GDELT, DuckDuckGo News) — with time-range filtering
- **5 academic databases** (OpenAlex, CrossRef, arXiv, PubMed, Europe PMC) + **4 dataset hubs** (Kaggle, HuggingFace, Dataverse, Zenodo)
- **GitHub repositories** with built-in rate limiting
- **Documents** (PDF, Word, text, images) with OCR for images
- **Website traversal** with research, docs, and mapping modes

**No LLM runs inside the server.** Every tool returns deterministic, auditable output — the caller's model does the synthesis. Tools that benefit from structured output (`content_operations score`, `find_conflicts`) return `ToolResult` with both a human-readable markdown rendering and a parseable `structuredContent` dict, so agents can chain tool outputs without regex-parsing prose.

## ✅ Why It's Useful

- **One connection, eleven tools** — no need to wire up separate MCP servers per source
- **Auto-quality scoring** — every result carries a tier/freshness/corroboration/citation score (0-100) and every multi-result response carries an aggregate confidence signal
- **Conflict detection** — `content_operations find_conflicts` surfaces numeric, date, and polarity disagreements across sources as a first-class signal instead of averaging them away
- **Entity profiles** — `research_topic(mode="entity")` fans out to 8 sources in parallel and returns a unified report with confidence
- **Production hygiene** — per-tool timeouts, rate limiting (100 req/min/session), response-size caps, error masking, middleware-level observability

## 💡 Example Query

Once connected, try asking your AI assistant:

> "Use OpenSearchBatalion to research FastAPI vs Django. Run `research_topic` on both, aggregate recent news, check Reddit and Hacker News discussions, search GitHub for activity, look for academic papers, score the top sources, and flag any conflicts between them."

## 📦 How to Get Started

OpenSearchBatalion runs as a **remote MCP server** hosted on FastMCP. Just follow the steps below to install, and go.

### Connect to Live Server

[![Install MCP Server](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/en-US/install-mcp?name=OpenSearchBatalion&config=eyJ1cmwiOiJodHRwczovL1JpdmFsU2VhcmNoTUNQLmZhc3RtY3AuYXBwL21jcCJ9)

Or add this configuration manually:

**For Cursor:**
```json
{
  "mcpServers": {
    "OpenSearchBatalion": {
      "url": "http://localhost:8000/batalion/mcp"
    }
  }
}
```

**For Claude Desktop:**
- Go to Settings → Add Remote Server
- Enter URL: `http://localhost:8000/batalion/mcp`

**For VS Code:**
- Add the above JSON to your `.vscode/mcp.json` file

**For Claude Code:**
- Use the built-in MCP management: `claude mcp add OpenSearchBatalion --url http://localhost:8000/batalion/mcp`

### Local Installation with FastMCP CLI

**Prerequisites:**
```bash
# Install UV (modern Python package manager)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Install FastMCP CLI (optional but recommended)
uv tool install fastmcp
```

**Method 1: One-Command Install (Easiest)**
```bash
# Clone repository
git clone https://github.com/YOUR_GITHUB_USER/open-search-batalion.git
cd OpenSearchBatalion

# Install directly to your MCP client:
fastmcp install claude-desktop server.py   # For Claude Desktop
fastmcp install cursor server.py           # For Cursor
fastmcp install claude-code server.py      # For Claude Code
```

**Method 2: Quick Run (No Installation)**
```bash
git clone https://github.com/YOUR_GITHUB_USER/open-search-batalion.git
cd OpenSearchBatalion

# Run directly with FastMCP CLI
fastmcp run server.py  # Auto-detects entrypoint, uses STDIO

# Or run in HTTP mode for testing
fastmcp run server.py --transport http --port 8000
```

**Method 3: Development with Inspector**
```bash
# Run with MCP Inspector for testing
fastmcp dev server.py
```

**Method 4: Manual UV Setup**
```bash
git clone https://github.com/YOUR_GITHUB_USER/open-search-batalion.git
cd OpenSearchBatalion
uv sync

# Add to Claude Desktop or Cursor config:
{
  "OpenSearchBatalion": {
    "command": "uv",
    "args": [
      "--directory",
      "/full/path/to/OpenSearchBatalion",
      "run",
      "python",
      "server.py"
    ]
  }
}
```

## 🛠 Available Tools (11 Total)

Every tool carries `ToolAnnotations` (`readOnlyHint`, `openWorldHint`, `destructiveHint`, `idempotentHint`) so MCP clients like Claude and ChatGPT can skip confirmation prompts where safe. Every tool has a `timeout=` ceiling so a hung source can't stall the client.

### Search & Discovery (5 tools)
- **`web_search`** — concurrent multi-engine search across Google, Bing, DuckDuckGo, Yahoo, and Wikipedia. Scrapling-backed TLS fingerprinting bypasses Cloudflare/Akamai fronting. Per-engine failures don't block the others.
- **`social_search`** — 9 platforms: Reddit, Hacker News, Stack Overflow, Dev.to, Medium, Product Hunt, Bluesky, Lobste.rs, Lemmy. No authentication.
- **`news_aggregation`** — 5 sources: Google News, Bing News, The Guardian, GDELT, DuckDuckGo News. Accepts `time_range` (day/week/month/anytime).
- **`github_search`** — repository search, optional README inclusion. GitHub's own server-side limit (60/hr unauthenticated) still applies; set `GITHUB_TOKEN` to raise it.
- **`map_website`** — traverse a site in `research`, `docs`, or `map` mode; returns per-page quality scores and an aggregate confidence signal.

### Image Search (2 tools)
- **`search_image`** — text to images: Bing, DuckDuckGo, Openverse, Wikimedia Commons; merged, ranked, links verified. See "Tool Gambar".
- **`image_search`** — image to similar images (reverse image search) with pixel-level similarity re-ranking. See "Tool Gambar".

### Content Analysis (3 tools)
- **`content_operations`** — one tool, six operations: `retrieve`, `stream`, `analyze`, `extract`, `score`, `find_conflicts`.
  - `score` rates URLs on tier / freshness / corroboration / citations (0-100) and returns both markdown + structured JSON.
  - `find_conflicts` compares 2-10 sources for numeric / date / polarity disagreements with confidence weights.
- **`research_topic`** — two modes: `topic` (search + fetch + relevance-ranked key findings) and `entity` (unified cross-source profile of a named entity, fanning out to web / news / GitHub / social / academic in parallel).
- **`document_analysis`** — extract text from PDF, Word, plain text, and images. Images use EasyOCR (lazy-loaded; no setup). 50 MB cap.

### Research Workflow (1 tool)
- **`scientific_research`** — academic paper and dataset search. 5 paper providers (OpenAlex, CrossRef, arXiv, PubMed, Europe PMC) and 4 dataset hubs (Kaggle, HuggingFace, Dataverse, Zenodo).

## Plugins

OpenSearchBatalion ships as an installable plugin for both **Claude Code** and **OpenAI Codex**. The plugin registers the hosted MCP server at `http://localhost:8000/batalion/mcp`, so users do not need to clone this repo or run a local server.

The GitHub repo is the plugin marketplace. Add the marketplace once, then install either or both plugins:

- `open-search-batalion` registers the hosted MCP server and exposes the 11 tools.
- `open-search-batalion-skills` installs the standalone agent skill, reference docs, and CLI helpers.

### Claude Code

From a terminal:

```bash
# 1. Add this repo as a marketplace
claude plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --scope user

# 2. Install the plugin
claude plugin install open-search-batalion@opensearchbatalion --scope user

# Optional: install the skill-only plugin
claude plugin install open-search-batalion-skills@opensearchbatalion --scope user
```

Inside Claude Code, the same flow is available with slash commands:

```text
/plugin marketplace add YOUR_GITHUB_USER/open-search-batalion
/plugin install open-search-batalion@opensearchbatalion
/plugin install open-search-batalion-skills@opensearchbatalion
```

For a team/project install, use `--scope project` instead of `--scope user`, or add the marketplace to `.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "opensearchbatalion": {
      "source": {
        "source": "github",
        "repo": "YOUR_GITHUB_USER/open-search-batalion"
      }
    }
  }
}
```
Then install one or both plugins with `/plugin install open-search-batalion@opensearchbatalion` and `/plugin install open-search-batalion-skills@opensearchbatalion`.

Once installed, Claude Code exposes the MCP tools as `mcp__OpenSearchBatalion__*`. Example prompts:

```text
Use OpenSearchBatalion to search recent news about open source AI agents.
Use OpenSearchBatalion to compare FastAPI and Django across web, GitHub, and academic sources.
Use OpenSearchBatalion to retrieve this URL, score the source, and identify conflicting claims.
```

### OpenAI Codex

```bash
# 1. Add this repo as a marketplace
codex plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --ref main

# 2. Install the plugin
codex plugin add open-search-batalion@open-search-batalion-marketplace

# Optional: install the skill-only plugin
codex plugin add open-search-batalion-skills@open-search-batalion-marketplace
```

Once installed, start or refresh a Codex session and ask Codex to use OpenSearchBatalion. Example prompts:

```text
Use OpenSearchBatalion to run web_search for current MCP server comparisons.
Use OpenSearchBatalion to research this company across news, GitHub, and social sources.
Use OpenSearchBatalion to find scientific papers about retrieval augmented generation.
```

If you already added the marketplace and want the latest plugin metadata:

```bash
codex plugin marketplace upgrade
```

### Plugin structure

```
plugins/open-search-batalion/
├── .claude-plugin/
│   └── plugin.json       # Claude Code manifest
├── .codex-plugin/
│   └── plugin.json       # Codex manifest
└── .mcp.json             # Registers http://localhost:8000/batalion/mcp

plugins/open-search-batalion-skills/
├── .claude-plugin/
│   └── plugin.json       # Claude Code skill plugin manifest
├── .codex-plugin/
│   └── plugin.json       # Codex skill plugin manifest
└── skills/
    └── open-search-batalion/ # Agent skill, resources, and CLI helper
```

Marketplace catalogs at:
- `.claude-plugin/marketplace.json` — Claude Code
- `.agents/plugins/marketplace.json` — Codex

Plugin package:
- `plugins/open-search-batalion/.claude-plugin/plugin.json` — Claude Code manifest
- `plugins/open-search-batalion/.codex-plugin/plugin.json` — Codex manifest
- `plugins/open-search-batalion/.mcp.json` — hosted MCP server registration
- `plugins/open-search-batalion-skills/skills/open-search-batalion/` — standalone agent skill package

---

## Agent Skills

OpenSearchBatalion ships with a **Claude Code Agent Skill** — a self-contained CLI that lets AI agents use all 9 tools without MCP configuration.

### Use as a Claude Code Skill

Copy the skill into your Claude Code skills directory:
```bash
# Project-level (available when working in this repo)
cp -r skills/open-search-batalion .claude/skills/

# Global (available in all projects)
cp -r skills/open-search-batalion ~/.claude/skills/
```

Claude will automatically discover the skill and use the CLI when you ask for web research, competitor analysis, or content discovery.

### Use the CLI directly

The CLI is self-contained with inline dependencies — just run with `uv`:
```bash
uv run skills/open-search-batalion/scripts/cli.py call-tool web_search --query "your query"
uv run skills/open-search-batalion/scripts/cli.py call-tool social_search --query "AI agents" --platforms reddit
uv run skills/open-search-batalion/scripts/cli.py call-tool news_aggregation --query "tech news" --time-range week
uv run skills/open-search-batalion/scripts/cli.py list-tools
```

### Skill structure
```
skills/open-search-batalion/
├── SKILL.md              # Agent instructions (auto-loaded by Claude Code)
├── scripts/
│   └── cli.py            # Standalone CLI with all 9 tools
└── resources/
    ├── search.md         # web_search, social_search, news_aggregation, github_search, map_website
    ├── content.md        # content_operations, document_analysis
    └── research.md       # research_topic, scientific_research
```

## ⚡ Key Features

- **Multi-Engine Search**: 5 search engines (Google, Bing, DuckDuckGo, Yahoo, and Wikipedia) with TLS-fingerprint-safe fetches via Scrapling
- **9-Platform Social Research**: Reddit, Hacker News, Stack Overflow, Dev.to, Medium, Product Hunt, Bluesky, Lobste.rs, Lemmy
- **5-Source News Aggregation**: Google News, Bing News, The Guardian, GDELT, DuckDuckGo News — with time-range filtering
- **5 Academic Databases + 4 Dataset Hubs**: OpenAlex, CrossRef, arXiv, PubMed, Europe PMC + Kaggle, HuggingFace, Dataverse, Zenodo
- **Deterministic Output**: no LLM runs inside the server; callers' models do the synthesis
- **Structured `ToolResult`**: `content_operations score` and `find_conflicts` return both markdown (for humans) and parseable JSON (for agent chaining)
- **Auto-Quality Scoring**: every multi-result tool attaches per-item quality (0-100) and an aggregate confidence signal
- **Conflict Detection**: finds numeric/date/polarity disagreements across sources with confidence weights
- **Document Analysis**: PDF / Word / text / images (images via EasyOCR, auto-downloaded)
- **Production Hygiene**: per-tool timeouts, sliding-window rate limiting, response-size caps, error masking, FastMCP 3.x middleware stack
- **Zero Authentication**: every tool works without API keys or setup.

## 💬 FAQ

<details>
<summary><strong>Is OpenSearchBatalion really free?</strong></summary>

Yes. OpenSearchBatalion is free and open source under the MIT License. The core tools do not require paid APIs or subscriptions. The hosted server applies fair-use rate limiting; you can self-host if you need different limits.
</details>

<details>
<summary><strong>Do I need API keys?</strong></summary>

No. OpenSearchBatalion works completely without any API keys, authentication, or configuration. Just add the URL and use all 9 tools immediately.
</details>

<details>
<summary><strong>What MCP clients are supported?</strong></summary>

OpenSearchBatalion works with any MCP-compatible client including Claude Desktop, Cursor, VS Code, and Claude Code.
</details>

<details>
<summary><strong>Can I self-host this?</strong></summary>

Yes. Clone the repo, run `uv sync --extra dev`, then `fastmcp run` (stdio) or `fastmcp run --transport http --host 0.0.0.0 --port 8000` (HTTP). Full instructions are in the Getting Started section above.
</details>

<details>
<summary><strong>Why is there no in-server LLM / research agent?</strong></summary>

Deliberately. The server returns deterministic, auditable output so the caller's model can reason over it — a consistent machine can't hallucinate the way a synthesizing one can. If you want an autonomous agent loop, run it in your client.
</details>

## 🤝 Contributing

Contributions are welcome! Whether it's fixing bugs, adding new research tools, or improving documentation, your help is appreciated.

1. **Fork the Project**
2. **Create your Feature Branch** (`git checkout -b feature/AmazingFeature`)
3. **Commit your Changes** (`git commit -m 'Add some AmazingFeature'`)
4. **Push to the Branch** (`git push origin feature/AmazingFeature`)
5. **Open a Pull Request**

## 💡 Issues, Feedback & Support

Found a bug, have a feature request, or want to share how you're using OpenSearchBatalion? We'd love to hear from you!

- **Report a bug** — Help us improve by reporting issues
- **Request a feature** — Suggest new capabilities you'd find useful
- **Share your use case** — Tell us how you're using OpenSearchBatalion

👉 **[Open an Issue](https://github.com/YOUR_GITHUB_USER/open-search-batalion/issues)**

## Attribution & License

This is an open source project under the **MIT License**. If you use OpenSearchBatalion, please credit it by linking back to [OpenSearchBatalion](https://github.com/YOUR_GITHUB_USER/open-search-batalion). See [LICENSE](LICENSE) file for details.

## ⭐ Like this project? Give it a star!

If you find OpenSearchBatalion useful, please consider giving it a star. It helps others discover the project and motivates continued development!

[![Star this repo](https://img.shields.io/github/stars/YOUR_GITHUB_USER/open-search-batalion?style=social)](https://github.com/YOUR_GITHUB_USER/open-search-batalion)
