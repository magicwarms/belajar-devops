# Cara memakai dokumen ini

Dokumen ini berisi 15 modul (Modul 0 sampai 14) dan satu final project. Setiap modul menjelaskan alasan, konsep, langkah praktik, uji gagal, troubleshooting, checklist, dan referensi. Kerjakan berurutan, karena modul berikutnya memakai hasil modul sebelumnya.

Disusun untuk backend engineer yang sudah mengenal deployment ke VPS, Nginx/Apache, CI/CD, dan DNS Cloudflare, tetapi ingin membangun fondasi DevOps secara sistematis. Tujuan akhirnya: kamu mampu merancang, mengotomatisasi, mengamankan, memonitor, dan mengoperasikan aplikasi serta infrastructure memakai ekosistem open-source.

> [!NOTE]
> **Estimasi:** 3-4 bulan dengan 1-2 jam per hari, sekitar 5 hari per minggu. Versi tool di dokumen ini dicek pada Desember 2026.

### Checklist interaktif

Setiap kotak centang adalah field formulir PDF (AcroForm). Centang saat belajar, lalu simpan file PDF. Adobe Acrobat Reader dan sebagian besar PDF reader desktop menyimpan isian formulir. Sebagian previewer di browser menampilkan formulir tetapi tidak menyimpannya, jadi setelah mencentang beberapa kotak pertama, tutup file lalu buka lagi untuk memastikan centangnya masih ada.

### Cara membaca blok kode

Label di atas blok kode menunjukkan nama file. Kalau ada label, buat file dengan nama itu di repo `devops-learning` lalu isi persis seperti di dokumen. Kalau tidak ada label, blok itu perintah terminal atau potongan penjelasan.

Teks `GITHUB_USER`, `GANTI_PASSWORD`, dan nama domain contoh wajib kamu ganti dengan nilai milikmu.

> [!TIP]
> Ketik ulang file YAML dan HCL yang pendek daripada menyalinnya. Salin-tempel dari PDF bisa mengubah indentasi, dan YAML ditolak kalau indentasinya salah.

### Yang berubah di edisi ini

| Bagian | Perbaikan |
|---|---|
| Checklist | Kotak centang sekarang berada di samping tiap item, bukan menumpuk di pojok halaman. |
| Diagram | Panah dan garis struktur folder sekarang tercetak. |
| Tutorial | Setiap modul punya langkah praktik berurutan, uji gagal, dan troubleshooting. |
| Modul baru | Modul 0 untuk menyiapkan WSL2, Docker, Git, dan GitHub. |
| OpenTofu | Contoh lama salah sintaks (pemisah titik koma) dan memakai provider versi lama. |
| Kubernetes | ingress-nginx sudah pensiun, jadi lab memakai Traefik dan mengenalkan Gateway API. |
| Tool | Helm 4, Grafana Alloy (pengganti Promtail), PostgreSQL 18, Go 1.27. |
| Keamanan CI | GitHub Actions di-pin ke commit SHA setelah insiden Trivy pada Maret 2026. |
| Link | Link `commandlinefu` yang mati dibuang, repo SOPS memakai alamat baru. |

# 1. Peta besar learning path

Urutan ini dimulai dari fondasi Linux dan container, lalu Infrastructure as Code, configuration management, CI/CD, Kubernetes, dan operasi production. Pasang satu tool pada saat kamu membutuhkannya.

| Level | Fokus | Estimasi | Output |
|---|---|---|---|
| 1: Beginner | Linux, networking, Docker, Compose | 2-3 minggu | Aplikasi containerized di VPS |
| 2: Intermediate | OpenTofu, Ansible, CI/CD | 3-4 minggu | Provisioning dan deployment otomatis |
| 3: Advanced | Kubernetes, Helm, K3s | 4-6 minggu | Workload terorkestrasi |
| 4: Production | Observability, GitOps, security, backup | 4-6 minggu | Platform mirip production |

### Daftar modul

| Level | Modul |
|---|---|
| Persiapan | 0: Menyiapkan lab |
| Beginner | 1: Linux & Networking. 2: Docker Deep Dive. 3: Docker Production Deployment |
| Intermediate | 4: OpenTofu. 5: Ansible. 6: CI/CD |
| Advanced | 7: Arsitektur Kubernetes. 8: kind. 9: Deploy API. 10: Helm. 11: K3s |
| Production | 12: Observability. 13: GitOps. 14: Security |
| Penutup | Final project, uji skenario kegagalan, timeline |

### Urutan skill

- **Linux & Networking:** proses, systemd, permissions, TCP/IP, DNS, firewall, SSH, storage.
- **Docker:** image, container, Dockerfile, multi-stage build, network, volume, Compose, security.
- **IaC:** OpenTofu/Terraform, provider, resource, variable, module, state, plan/apply, import.
- **Configuration management:** inventory, playbook, role, handler, idempotency.
- **CI/CD:** test, lint, build, scan, registry, deploy, health check, rollback.
- **Kubernetes:** cluster, node, Pod, Deployment, Service, storage, ingress, probe, RBAC.
- **Platform operations:** Helm, K3s, Argo CD, Prometheus, Grafana, Loki, backup, disaster recovery.

### Prinsip belajar

- [ ] Pahami masalah yang diselesaikan sebuah tool sebelum menghafal command.
- [ ] Selesaikan checklist setiap modul sebelum pindah ke modul berikutnya.
- [ ] Simpan semua eksperimen, diagram, dan catatan di GitHub.
- [ ] Jangan memasukkan secret, token, private key, atau state sensitif ke repository.
- [ ] Mulai dari lab lokal. Pakai VPS saat modulnya memang membutuhkan.

# 2. Tool stack: open-source dan opsi gratis

| Area | Tool | Versi | Catatan |
|---|---|---|---|
| Infrastructure as Code | OpenTofu | 1.13 | Alternatif open-source untuk Terraform. |
| Configuration | Ansible | core 2.22 | Otomatisasi konfigurasi server. |
| Container | Docker Engine, Compose | 29, v5 | Build dan jalankan container. |
| Local Kubernetes | kind | 0.33 | Node Kubernetes sebagai container. |
| Lightweight Kubernetes | K3s | 1.37 | Untuk VPS atau homelab. Satu node bukan HA. |
| Packaging | Helm | 4.3 | Template dan lifecycle aplikasi. |
| CI/CD | GitHub Actions | - | Kuota gratis terbatas, cek halaman billing. |
| Registry | GHCR | - | Simpan container image. Cek batas akun. |
| Ingress | Traefik | 3.8 (kind), 3.7 (K3s) | K3s sudah membawanya, di kind dipasang lewat Helm. |
| GitOps | Argo CD | 3.6 | Menyamakan cluster dengan isi Git. |
| Metrics | Prometheus, Grafana | chart 94 | Monitoring dan dashboard. |
| Logging | Loki, Alloy | 3.7, 1.22 | Alloy mengirim log ke Loki. |
| Security | Trivy, SOPS, Cosign | 0.77, 3.13, 3.1 | Scan, enkripsi secret, signing. |
| Backup | pg_dump, pgBackRest, Velero | - | Database dan resource Kubernetes. |

> [!NOTE]
> **Lisensi:** Terraform memakai Business Source License (BSL), yang bukan lisensi open-source menurut OSI. OpenTofu adalah fork open-source. Konsep HCL dan IaC berlaku untuk keduanya. Dokumen ini memakai OpenTofu.

### Dokumentasi utama

- [OpenTofu Documentation](https://opentofu.org/docs/)
- [Docker Documentation](https://docs.docker.com/)
- [Ansible Documentation](https://docs.ansible.com/)
- [Kubernetes Tutorials](https://kubernetes.io/docs/tutorials/)
- [K3s Documentation](https://docs.k3s.io/)
- [Helm Documentation](https://helm.sh/docs/)
- [Argo CD Documentation](https://argo-cd.readthedocs.io/)

# 3. Project utama: DevOps Lab

Kamu memakai satu aplikasi dari awal sampai akhir, sehingga setiap modul menambah kemampuan pada hal yang sudah berjalan. Nama aplikasinya `devops-api`: REST API kecil dalam Go dengan database PostgreSQL.

Kode Go tidak disediakan di dokumen ini. Kamu menulisnya sendiri berdasarkan spesifikasi di bawah, lalu seluruh Dockerfile, pipeline, dan manifest di modul lain akan cocok dengan aplikasimu.

### Komponen

- **Backend:** Go REST API dengan endpoint `/health`, `/ready`, `/version`, `/notes`, dan `/metrics` (Modul 12).
- **Database:** PostgreSQL 18. Redis opsional untuk caching.
- **Frontend:** Vue atau React opsional, bukan prasyarat.
- **Container:** Docker image multi-stage yang berjalan sebagai non-root.
- **Repository:** source code, Dockerfile, Compose, IaC, Ansible, workflow CI/CD, manifest Helm/Kubernetes, dokumentasi.

### Kontrak API

| Endpoint | Respons | Menyentuh database |
|---|---|---|
| `GET /health` | 200, `{"status":"ok"}` | Tidak |
| `GET /ready` | 200 `{"status":"ready"}`, atau 503 | Ya, ping |
| `GET /version` | 200, `{"version":"...","commit":"..."}` | Tidak |
| `GET /notes` | 200, daftar catatan | Ya |
| `POST /notes` | 201, menerima `{"text":"..."}` | Ya |
| `GET /metrics` | Format Prometheus | Tidak |

`/health` dan `/ready` sengaja dipisah. `/health` menjawab "apakah proses ini hidup". Kalau gagal, orkestrator me-restart container. `/ready` menjawab "apakah instance ini bisa melayani request". Kalau gagal, orkestrator berhenti mengirim traffic tanpa me-restart. Bila `/health` ikut mengecek database, satu gangguan database akan me-restart semua instance aplikasi sekaligus, padahal restart tidak memperbaiki database.

### Struktur folder aplikasi

```text
app/backend/
├── go.mod                    module github.com/GITHUB_USER/devops-learning/app/backend
├── go.sum
├── cmd/server/               titik masuk: baca config, sambung DB, jalankan server
└── internal/
    ├── api/                  routing dan handler HTTP
    └── store/                akses PostgreSQL
```

Mulai dengan `go mod init`, lalu tambahkan driver database dengan `go get github.com/jackc/pgx/v5`. Router bawaan `net/http` sudah mendukung pola method dan path, jadi kamu tidak perlu framework.

### Konfigurasi lewat environment variable

| Variabel | Default | Fungsi |
|---|---|---|
| `APP_PORT` | `8080` | Port HTTP. |
| `DATABASE_URL` | tidak ada | Connection string PostgreSQL. |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warn`, atau `error`. |

Image yang sama harus bisa jalan di laptop, VPS, dan Kubernetes. Yang berbeda hanya environment variable. Jangan menulis alamat database atau password di dalam kode.

Modul 1 memakai versi pertama aplikasi tanpa database. Karena itu, bila `DATABASE_URL` kosong, aplikasi tetap start, `/health` dan `/version` berjalan, `/ready` dan `/notes` membalas 503.

### Urutan saat aplikasi start

1. Baca konfigurasi dan siapkan logger JSON ke stdout (paket `log/slog`).
2. Buat connection pool database. Pool `pgx` baru benar-benar menyambung saat dipakai, jadi langkah ini tidak menunggu database.
3. Jalankan HTTP server pada `:APP_PORT`, bukan `127.0.0.1:APP_PORT`. Server yang hanya mendengar di loopback tidak bisa diakses dari luar container.
4. Di goroutine terpisah, jalankan `CREATE TABLE IF NOT EXISTS` untuk tabel `notes` (`id bigserial primary key`, `text text not null`, `created_at timestamptz default now()`). Kalau gagal, coba ulang dengan jeda yang makin panjang, karena database sering belum siap saat aplikasi start.
5. Tunggu sinyal `SIGTERM` atau `SIGINT` (paket `os/signal`), lalu panggil `Shutdown` pada `http.Server` dengan batas waktu sekitar 10 detik supaya request yang sedang jalan selesai.

Urutan ini penting: server harus sudah mendengar sebelum database siap. Kalau aplikasi menunggu database dulu, `/health` tidak menjawab dan orkestrator me-restart container berulang kali.

### Perilaku yang perlu kamu perhatikan

- Variabel `version` dan `commit` di package `main` diberi nilai awal `dev` dan `none`. Dockerfile dan CI menimpanya dengan `-ldflags "-X main.version=... -X main.commit=..."`.
- Batasi ukuran body `POST /notes` (misalnya 1 MB) dengan `http.MaxBytesReader`, dan balas 400 untuk JSON rusak atau `text` kosong.
- Pakai query berparameter (`$1`), jangan menggabungkan string SQL.
- Beri timeout pada query dan ping lewat `context`. Ping tanpa timeout membuat `/ready` menggantung.
- Isi `ReadHeaderTimeout` pada `http.Server`.
- Jangan menulis `DATABASE_URL` ke log, karena berisi password.

### Test yang perlu kamu tulis

Tulis minimal tiga test dengan paket `net/http/httptest`: `/health` membalas 200, `/version` membalas JSON yang benar, dan `POST /notes` dengan body kosong membalas 400. Handler sebaiknya menerima database lewat interface supaya test tidak butuh PostgreSQL sungguhan. Pipeline CI di Modul 6 menjalankan test ini dengan `go test ./...`.

### Cara memeriksa aplikasimu

Setelah aplikasi dan PostgreSQL berjalan (Modul 2), semua perintah ini harus sesuai tabel kontrak.

```bash
curl -i http://localhost:8080/health
curl -i http://localhost:8080/ready
curl -i http://localhost:8080/version
curl -i -X POST http://localhost:8080/notes -d '{"text":"catatan pertama"}'
curl -s http://localhost:8080/notes
```

### Evolusi arsitektur

```text
Beginner       Internet → Cloudflare DNS → VPS → Nginx → Docker Compose (api + db)

Intermediate   OpenTofu (resource) → Ansible (setup server) → CI (build, push, deploy)

Advanced       kind lokal → Deployment, Service, Ingress, PVC → Helm

Mirip prod     Cloudflare → VPS/K3s → Traefik → replica API
               Argo CD, Prometheus, Grafana, Loki, backup
```

> [!WARNING]
> **Database production:** jangan memindahkan PostgreSQL ke Kubernetes hanya demi mengikuti tren. Database membutuhkan storage andal, backup dan restore yang teruji, replication, monitoring, dan failover. Untuk awal production, pertimbangkan database di host atau layanan terpisah. StatefulSet dan PVC di lab tidak menjamin high availability.
