## Modul 2: Docker Deep Dive

**Estimasi:** 4-6 hari (1-2 jam per hari). **Prasyarat:** Modul 0 (Docker di WSL2) dan Modul 1 (`devops-api` versi minimal di `app/backend/`).

**Hasil akhir:** API dan PostgreSQL berjalan lewat Compose, API berjalan sebagai uid 10001, data bertahan setelah container dihapus, dan setiap image punya tag yang bisa dilacak ke commit.

### Kenapa modul ini

Deploy manual ke VPS bergantung pada kondisi server: versi library, file konfigurasi, dan urutan perintah yang kamu ingat. Image membungkus binary beserta dependensinya, sehingga artefak yang kamu uji di laptop sama dengan yang berjalan di server. CI/CD di Modul 6 dan Kubernetes di Modul 7 sampai 11 memakai image dari modul ini, jadi kesalahan di Dockerfile akan terbawa sampai ke production.

### Konsep inti

#### Engine, image, container, registry

| Istilah | Arti |
|---|---|
| Docker Engine | Daemon `dockerd` (di atas `containerd`) yang menerima perintah CLI |
| Image | Filesystem read-only berlapis ditambah metadata (user, entrypoint) |
| Container | Proses di kernel host, diisolasi namespace dan dibatasi cgroups |
| Registry | Server penyimpan image, misalnya Docker Hub dan GHCR |

CLI `docker` berbicara dengan daemon lewat socket `/var/run/docker.sock`. Siapa pun yang bisa menulis ke socket itu bisa menjalankan container yang me-mount seluruh disk host, jadi anggap anggota grup `docker` setara root.

#### Layer dan cache

Setiap instruksi `FROM`, `COPY`, dan `RUN` menghasilkan layer. Saat build ulang, Docker memakai cache jika instruksinya sama, layer induknya sama, dan (untuk `COPY`) isi file yang disalin sama. Begitu satu layer berubah, semua layer setelahnya dibangun ulang. Karena itu urutkan instruksi dari yang jarang berubah ke yang sering berubah.

```text
FROM golang            jarang berubah    cache terpakai
COPY go.mod go.sum     kadang berubah    cache terpakai
RUN go mod download    ikut go.sum       cache terpakai
COPY . .               sering berubah    dibangun ulang
RUN go build           ikut source       dibangun ulang
```

#### Network dan DNS antar-container

Compose membuat network bertipe bridge untuk project kamu. Di network buatan sendiri, Docker menyediakan DNS internal di `127.0.0.11` sehingga container bisa saling memanggil dengan nama service (`db`). Network `bridge` bawaan tidak punya fitur ini. Port hanya bisa diakses dari host kalau kamu mem-publish-nya, sedangkan antar-container di network yang sama semua port terbuka tanpa publish.

```text
 host (WSL2)
   127.0.0.1:8080
        |  publish
 +------v------------- network: devops-api_backend -------------+
 |   [api :8080]  ----- db:5432 ----->  [db :5432]             |
 |                                          |                  |
 +------------------------------------------|------------------+
                                       volume pgdata
```

#### Bind mount vs named volume

| Aspek | Bind mount | Named volume |
|---|---|---|
| Lokasi data | Path host yang kamu pilih | Dikelola Docker |
| Cocok untuk | Config, source saat development | Data database |
| Risiko | Bentrok uid dan permission | Ikut terhapus oleh `down -v` |

#### Tag dan digest

Tag seperti `latest` atau `1.0` hanya penunjuk yang bisa dipindahkan ke image lain. Digest (`@sha256:...`) merujuk isi tertentu dan tidak bisa berubah. Di modul ini kamu memakai tag `sha-` diikuti 7 karakter commit. Tag itu immutable karena kesepakatan: jangan pernah menimpanya.

### Tutorial langkah demi langkah

#### Langkah 1: Cek Docker dan lindungi file `.env`

Dockerfile di modul ini memakai fitur BuildKit, jadi plugin `buildx` harus ada. Kalau salah satu perintah gagal, kembali ke Modul 0 Langkah 4.

```bash
docker version
docker buildx version
docker compose version
docker run --rm hello-world
```

`.gitignore` dari Modul 0 sudah mengabaikan `.env`. Pastikan sebelum file itu dibuat.

```bash
cd ~/devops-learning
git check-ignore -v .env
```

Perintah itu harus mencetak aturan yang cocok. Kalau tidak mencetak apa pun, tambahkan baris `.env` ke `.gitignore`.

#### Langkah 2: Lengkapi aplikasi dengan database

Versi dari Modul 1 belum menyentuh PostgreSQL. Tulis sisanya sesuai kontrak di bab Project utama: DevOps Lab. Yang menentukan keberhasilan modul ini:

- Buat pool dengan `pgxpool.New` dari `DATABASE_URL`.
- Jalankan `CREATE TABLE IF NOT EXISTS` di goroutine dengan retry berjeda, sementara server HTTP sudah mendengar.
- `/ready` melakukan `Ping` dengan timeout sekitar 2 detik, lalu membalas 200 atau 503.
- `/notes` memakai query berparameter, dan `POST` menolak `text` kosong dengan 400.

```bash
cd ~/devops-learning/app/backend
go get github.com/jackc/pgx/v5
go mod tidy
go build ./...
```

`go.sum` harus ada setelah langkah ini, karena Dockerfile menyalinnya. Endpoint database baru bisa diuji setelah Compose berjalan di Langkah 7.

#### Langkah 3: Dockerfile multi-stage

Stage pertama berisi toolchain Go untuk kompilasi. Stage kedua hanya menerima binary hasilnya, sehingga compiler dan source code tidak ikut ke image final.

```dockerfile file=app/backend/Dockerfile
# syntax=docker/dockerfile:1

FROM --platform=$BUILDPLATFORM golang:1.27-alpine AS builder
WORKDIR /src

# Dependensi disalin lebih dulu supaya layer download tetap dari cache
# selama go.mod dan go.sum tidak berubah.
COPY go.mod go.sum ./
RUN go mod download

COPY . .

ARG VERSION=dev
ARG COMMIT=none
ARG TARGETOS
ARG TARGETARCH
RUN --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath \
    -ldflags="-s -w -X main.version=${VERSION} -X main.commit=${COMMIT}" \
    -o /out/server ./cmd/server

FROM alpine:3.25
RUN addgroup -S -g 10001 app \
 && adduser -S -D -H -u 10001 -G app app
WORKDIR /app
COPY --from=builder /out/server /app/server
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["/app/server"]
```

Alasan tiap pilihan:

- `CGO_ENABLED=0` menghasilkan binary statis yang tidak bergantung pada libc di image runtime.
- `-X main.version` dan `-X main.commit` mengisi variabel string `version` dan `commit` di package `main` untuk endpoint `/version`. Kalau variabelnya tidak ada, linker diam saja dan nilai tidak terisi.
- `--mount=type=cache` menyimpan cache compiler di builder tanpa memasukkannya ke layer image.
- `BUILDPLATFORM` dan `TARGETARCH` membuat compiler berjalan native saat kamu membangun image untuk arsitektur lain.
- `USER 10001:10001` memakai angka. Kubernetes dengan `runAsNonRoot` hanya bisa memverifikasi user numerik.
- Binary tetap milik root, sehingga proses aplikasi tidak bisa menimpa dirinya sendiri.
- `ENTRYPOINT` bentuk array menjadikan binary kamu PID 1, sehingga `SIGTERM` sampai ke aplikasi dan shutdown rapi bisa berjalan.

Jangan pernah mengirim secret lewat `ARG` atau `ENV` saat build, karena nilainya bisa dibaca dari metadata image. Untuk kebutuhan seperti token modul privat, pakai `RUN --mount=type=secret`.

#### Langkah 4: `.dockerignore`

Build context adalah folder `app/backend` yang dikirim ke builder. File yang di-ignore tidak bisa masuk image lewat `COPY . .` dan tidak membatalkan cache. Pola di `.dockerignore` berlaku relatif terhadap root context, jadi pakai awalan `**/` untuk mencocokkan semua subfolder.

```text file=app/backend/.dockerignore
# VCS dan editor
.git
.gitignore
.vscode
.idea

# Secret dan konfigurasi lokal
**/.env
**/.env.*
**/*.pem
**/*.key

# Hasil build dan test
bin
dist
**/*.test
**/*.out
coverage.*

# Tidak dibutuhkan di dalam image
Dockerfile
.dockerignore
*.md
```

#### Langkah 5: Build dan amati cache

```bash
cd ~/devops-learning
docker build -t devops-api:dev app/backend
```

Ubah satu baris di file `.go` (misalnya teks log), lalu build ulang dengan output lengkap.

```bash
docker build --progress=plain -t devops-api:dev app/backend
```

Berhasil kalau langkah `go mod download` bertanda `CACHED` sedangkan `go build` dijalankan lagi.

#### Langkah 6: Periksa user dan ukuran image

```bash
docker image inspect -f '{{.Config.User}}' devops-api:dev
docker history devops-api:dev
docker build --target builder -t devops-api:builder app/backend
docker image ls devops-api
docker image rm devops-api:builder
```

Perintah pertama harus mencetak `10001:10001`. `docker image ls` memperlihatkan selisih ukuran antara stage builder dan image final, dan `docker history` menunjukkan layer mana yang paling besar. Kalau image final membengkak, biasanya ada `COPY . .` di stage runtime atau paket tambahan lewat `apk add`.

| Base runtime | Kelebihan | Konsekuensi |
|---|---|---|
| `alpine` | Kecil, ada shell dan `wget` | Ada paket yang perlu di-patch |
| distroless static | Tanpa shell, permukaan kecil | Debug dan healthcheck lebih sulit |
| `scratch` | Hanya binary | CA certificate harus disalin sendiri |

Modul ini memakai `alpine` karena healthcheck butuh `wget` dan kamu masih perlu masuk ke container saat belajar.

#### Langkah 7: `compose.yaml` dan `.env`

Compose mendeskripsikan kedua service, network, dan volume dalam satu file. Key `version:` sudah tidak dipakai. File ini juga dipakai di server: variabel `IMAGE` dan `IMAGE_TAG` menentukan image mana yang dijalankan.

```yaml file=compose.yaml
name: devops-api

x-logging: &logging
  driver: json-file
  options:
    max-size: "10m"
    max-file: "3"

services:
  api:
    image: ${IMAGE:-devops-api}:${IMAGE_TAG:-dev}
    build:
      context: ./app/backend
      args:
        VERSION: ${VERSION:-dev}
        COMMIT: ${COMMIT:-none}
    restart: unless-stopped
    depends_on:
      db:
        condition: service_healthy
        restart: true
    environment:
      APP_PORT: "8080"
      LOG_LEVEL: ${LOG_LEVEL:-info}
      DATABASE_URL: postgres://app:${POSTGRES_PASSWORD}@db:5432/appdb?sslmode=disable
    ports:
      - "127.0.0.1:8080:8080"
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/ready"]
      interval: 10s
      timeout: 3s
      retries: 3
      start_period: 15s
      start_interval: 2s
    read_only: true
    tmpfs:
      - /tmp
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true
    deploy:
      resources:
        limits:
          cpus: "0.50"
          memory: 128M
          pids: 100
    logging: *logging
    networks:
      - backend

  db:
    image: postgres:18-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: app
      POSTGRES_DB: appdb
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Isi POSTGRES_PASSWORD di file .env}
    volumes:
      # PostgreSQL 18: mount di /var/lib/postgresql, bukan subfolder data.
      - pgdata:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U app -d appdb"]
      interval: 5s
      timeout: 3s
      retries: 10
      start_period: 30s
    shm_size: 128mb
    deploy:
      resources:
        limits:
          cpus: "1.0"
          memory: 512M
    logging: *logging
    networks:
      - backend

networks:
  backend:

volumes:
  pgdata:
```

| Bagian | Fungsi |
|---|---|
| `depends_on` + `service_healthy` | API baru start setelah database siap menerima koneksi |
| `healthcheck` | Menentukan status healthy dan dipakai `up --wait` |
| `restart: unless-stopped` | Container hidup lagi setelah crash atau reboot |
| `deploy.resources.limits` | Batas CPU, memori, dan jumlah proses |
| `logging` | Rotasi log, maksimal 3 file berukuran 10 MB per container |
| `read_only`, `cap_drop` | Mengurangi hal yang bisa dilakukan penyerang |

Healthcheck API memakai `/ready`, bukan `/health`, supaya `up --wait` gagal kalau database tidak terjangkau. Ini aman di Compose karena status unhealthy tidak membuat Docker me-restart container. Di Kubernetes keduanya harus dipisah (lihat Modul 9). Healthcheck database memakai `-h 127.0.0.1` karena selama inisialisasi pertama image Postgres menjalankan server sementara yang hanya mendengarkan lewat Unix socket.

```text file=.env.example
# Salin menjadi .env lalu isi. File .env tidak boleh masuk Git.
# Buat password acak: openssl rand -hex 24
# Pakai huruf dan angka saja, karena password disisipkan ke DATABASE_URL.
POSTGRES_PASSWORD=GANTI_PASSWORD
IMAGE_TAG=dev
LOG_LEVEL=info
# Isi di server untuk memakai image dari registry:
# IMAGE=ghcr.io/GITHUB_USER/devops-api
```

Buat `.env`, isi password acak, lalu jalankan.

```bash
cd ~/devops-learning
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env
chmod 600 .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/ready
git status --short
```

Berhasil kalau kedua service berstatus healthy, kedua `curl` membalas 200, dan `.env` tidak muncul di `git status`. Nilai di environment tetap bisa dibaca siapa pun yang punya akses Docker lewat `docker inspect`, jadi `.env` melindungi dari Git, bukan dari admin host.

#### Langkah 8: Buktikan network dan DNS

```bash
docker network ls
docker network inspect devops-api_backend
docker compose exec api cat /etc/resolv.conf
docker compose exec api getent hosts db
docker compose exec api id
```

`resolv.conf` menunjuk ke `127.0.0.11`, `getent` mengembalikan IP container database, dan `id` mencetak uid 10001. Bandingkan dengan network `bridge` bawaan yang tidak menyediakan DNS.

```bash
docker run -d --name uji-lama alpine:3.25 sleep 300
docker run --rm alpine:3.25 ping -c 1 uji-lama   # gagal: bad address
docker network create uji-net
docker run -d --name uji-baru --network uji-net alpine:3.25 sleep 300
docker run --rm --network uji-net alpine:3.25 ping -c 1 uji-baru   # berhasil
docker rm -f uji-lama uji-baru
docker network rm uji-net
```

#### Langkah 9: Bandingkan bind mount dan named volume

```bash
cd ~/devops-learning
mkdir -p docker/uji-mount
echo "dari host" > docker/uji-mount/pesan.txt
docker run --rm -v "$PWD/docker/uji-mount:/data:ro" alpine:3.25 cat /data/pesan.txt

docker volume create uji-vol
docker run --rm -v uji-vol:/data alpine:3.25 sh -c 'echo volume > /data/pesan.txt'
docker run --rm -v uji-vol:/data alpine:3.25 cat /data/pesan.txt
docker volume inspect uji-vol

docker volume rm uji-vol
rm -r docker/uji-mount
```

Bind mount membaca file yang bisa kamu edit langsung di host. Volume bertahan walau container pembuatnya sudah hilang, dan lokasinya di host diatur Docker. Simpan repo di filesystem WSL (bukan `/mnt/c`) supaya bind mount cepat dan permission Linux berlaku.

#### Langkah 10: Uji persistensi data

```bash
curl -s -X POST http://127.0.0.1:8080/notes \
  -H 'Content-Type: application/json' -d '{"text":"harus bertahan"}'
curl -s http://127.0.0.1:8080/notes
docker compose down
docker volume ls --filter name=devops-api_pgdata
docker compose up -d --wait
curl -s http://127.0.0.1:8080/notes
docker compose exec db psql -U app -d appdb -c 'select * from notes'
```

`down` menghapus container dan network. Catatan yang sama harus muncul lagi karena data tersimpan di volume `devops-api_pgdata`.

> [!WARNING]
> `docker compose down -v` ikut menghapus volume, termasuk seluruh isi database. Jangan jalankan di server tanpa backup yang sudah diuji restore (lihat Modul 3).

#### Langkah 11: Uji restart policy

Tunggu minimal 10 detik setelah container start, karena Docker baru menerapkan restart policy pada container yang sudah berjalan selama itu. Lalu matikan prosesnya dari dalam.

```bash
docker compose exec api kill 1
sleep 5
docker compose ps
docker inspect -f '{{.RestartCount}}' "$(docker compose ps -q api)"
```

`RestartCount` harus bertambah. Sekarang hentikan lewat Docker dan lihat bedanya.

```bash
docker compose stop api
sleep 5
docker compose ps -a    # tetap Exited
docker compose start api
```

`unless-stopped` menghidupkan ulang proses yang keluar sendiri, apa pun exit code-nya. Penghentian manual lewat `docker stop` atau `docker kill` dihormati, sehingga container tetap mati bahkan setelah daemon restart. Pakai `always` hanya kalau container harus hidup lagi setelah reboot walau pernah dihentikan manual.

#### Langkah 12: Log dan resource limit

```bash
docker compose logs --tail=20 api
docker stats --no-stream
docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.PidsLimit}}' \
  "$(docker compose ps -q api)"
docker inspect -f '{{.HostConfig.LogConfig}}' "$(docker compose ps -q api)"
```

Memori tercetak dalam byte. Kalau proses melewati batas memori, kernel mematikannya (OOM kill) dan restart policy menghidupkannya lagi. Naikkan batas hanya setelah melihat pemakaian nyata di `docker stats`.

#### Langkah 13: Tag immutable

Butuh minimal satu commit di repo. Variabel shell mengalahkan nilai di `.env`.

```bash
cd ~/devops-learning
export VERSION=0.1.0
export COMMIT=$(git rev-parse --short=7 HEAD)
export IMAGE_TAG=sha-$COMMIT
docker compose build api
docker compose up -d --wait
curl -s http://127.0.0.1:8080/version
docker image ls devops-api
unset VERSION COMMIT IMAGE_TAG
```

`/version` harus menampilkan versi dan commit yang sama dengan tag. Setelah `unset`, perintah `up` berikutnya kembali memakai `IMAGE_TAG` dari `.env`. Commit semua perubahan sebelum membangun image bertag `sha-`, kalau tidak, tag itu menunjuk ke commit yang isinya berbeda dari image.

### Uji gagal

Matikan database dan bandingkan liveness dengan readiness.

```bash
docker compose stop db
curl -i http://127.0.0.1:8080/health   # tetap 200
curl -i http://127.0.0.1:8080/ready    # 503
sleep 40
docker compose ps                       # api berstatus unhealthy
docker compose start db
sleep 20
docker compose ps                       # api kembali healthy
```

Container API tidak di-restart walau unhealthy. Healthcheck Docker hanya memberi status, jadi aplikasi harus bisa menyambung ulang ke database sendiri.

Lalu ganti password setelah volume terisi.

```bash
cd ~/devops-learning
BARU=$(openssl rand -hex 24)
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$BARU/" .env
docker compose up -d
docker compose logs --tail=20 api
```

Log API menunjukkan `password authentication failed`. `POSTGRES_PASSWORD` hanya dipakai saat volume masih kosong, sehingga database masih menyimpan password lama. Perbaiki di database, bukan dengan menghapus volume.

```bash
docker compose exec db psql -U app -d appdb -c "ALTER USER app PASSWORD '$BARU'"
docker compose restart api
docker compose up -d --wait
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `"/go.sum": not found` | `go.sum` belum ada | `go mod tidy` di `app/backend`, commit |
| `exec /app/server: no such file` | Binary masih butuh libc | Pastikan `CGO_ENABLED=0` |
| `port is already allocated` | Port 8080 dipakai proses lain | `ss -ltnp \| grep 8080`, hentikan |
| `password authentication failed` | Volume dibuat dengan password lama | `ALTER USER` seperti di atas |
| Data hilang setelah recreate | Volume di `/var/lib/postgresql/data` | Mount di `/var/lib/postgresql` |
| `permission denied` pada docker.sock | User belum di grup `docker` | `sudo usermod -aG docker $USER`, login ulang |
| API unhealthy, log normal | `/ready` gagal atau port salah | `docker inspect` bagian `.State.Health` |
| `read-only file system` | Aplikasi menulis di luar `/tmp` | Tulis ke `/tmp` atau tambah volume |

### Checklist

- [ ] Pahami Docker Engine, image vs container, registry, layer dan cache.
- [ ] Pelajari Dockerfile, build context, `.dockerignore`, multi-stage build.
- [ ] Pelajari bridge network, DNS antar-container, bind mount, named volume.
- [ ] Pelajari Compose, healthcheck, restart policy, resource limits, logs.
- [ ] Terapkan non-root runtime, minimal base image, tag image immutable.
- [ ] Build image Go API dengan multi-stage Dockerfile.
- [ ] Pastikan container berjalan sebagai non-root.
- [ ] Jalankan PostgreSQL dengan named volume.
- [ ] Hubungkan API dan PostgreSQL melalui Docker network.
- [ ] Tambahkan healthcheck untuk database dan aplikasi.
- [ ] Uji restart policy setelah container dihentikan.
- [ ] Hapus dan buat ulang container; pastikan data volume tetap ada.
- [ ] Periksa ukuran image dan kurangi dependency yang tidak diperlukan.
- [ ] Jangan commit file `.env` berisi credential.
- [ ] Jelaskan perbedaan `/health` dan `/ready` saat database mati.
- [ ] Bangun image bertag `sha-` dan cocokkan dengan `/version`.

### Referensi

- [Docker Docs: multi-stage build](https://docs.docker.com/build/building/multi-stage/)
- [Docker Docs: build cache](https://docs.docker.com/build/cache/)
- [Docker Docs: Compose file reference](https://docs.docker.com/reference/compose-file/)
- [Docker Docs: restart policy](https://docs.docker.com/engine/containers/start-containers-automatically/)
- [Docker Docs: volumes](https://docs.docker.com/engine/storage/volumes/)
- [Docker Docs: networking](https://docs.docker.com/engine/network/)
- [PostgreSQL official image](https://hub.docker.com/_/postgres)
- [Docker Getting Started](https://github.com/docker/getting-started)
- [Awesome Compose](https://github.com/docker/awesome-compose)
- [Docker Docs di GitHub](https://github.com/docker/docs)
