## Modul 3: Docker Production Deployment

**Estimasi:** 8-12 jam. **Prasyarat:** Modul 0-2 (stack Compose sudah jalan di laptop). Opsional: VPS Ubuntu 26.04 dan domain di Cloudflare.

**Hasil akhir:** image bertag SHA berjalan di server di belakang Nginx dengan HTTPS, versi rusak otomatis digantikan versi sebelumnya, database di-backup terjadwal, dan backup itu terbukti bisa dipulihkan.

### Kenapa modul ini

`docker compose up` di laptop belum menjawab pertanyaan operasional. Siapa yang bisa mengakses port-nya, apa yang terjadi saat versi baru rusak, dan bagaimana data kembali setelah disk hilang? Modul ini menjawabnya pada satu server, sebelum kamu menambah CI/CD dan Kubernetes.

### Konsep inti

```text
Internet
   | HTTPS
Cloudflare (opsional)
   | HTTPS, mode Full (strict)
+--v------------------------------------------------------- server --+
| firewall: hanya 22, 80, 443                                       |
| Nginx (di host) :80 / :443                                        |
|    | http://127.0.0.1:8080                                        |
|    v                                                              |
| [ api ] ------ network Compose ------> [ db ] --> volume pgdata   |
+-------------------------------------------------------------------+
```

Nginx berjalan di host dan memegang sertifikat. API hanya dipublish ke `127.0.0.1`, dan database tidak dipublish sama sekali.

| Bagian | Jalur lokal (WSL) | Jalur VPS |
|---|---|---|
| Server | `deploy@localhost` | `deploy@IP_VPS` |
| Nama host | `devops-api.localtest.me` | Domain milikmu |
| TLS | Self-signed | Let's Encrypt atau Cloudflare Origin CA |
| Firewall | Sudah dilatih di Modul 1 | Wajib |

Belum ada CI atau registry di tahap ini, jadi image harus kamu kirim sendiri.

| Cara kirim | Kelebihan | Kekurangan |
|---|---|---|
| `docker save` lewat SSH (dipakai di sini) | Tanpa registry, artefaknya sama persis | Mengirim seluruh image |
| Build di server | Perintahnya sederhana | Server butuh source, RAM, dan hasilnya bisa beda |
| Registry (Modul 6) | Hanya layer baru yang dikirim | Butuh credential dan pipeline |

Tag memakai hash commit (`sha-1a2b3c4`). Tag seperti `latest` bisa menunjuk isi yang berbeda dari waktu ke waktu, sehingga rollback tidak punya sasaran yang pasti.

### Tutorial langkah demi langkah

#### Langkah 1: Siapkan server dan alias SSH

**Jalur lokal.** User `deploy`, alias `lab`, dan Nginx sudah ada dari Modul 1. Beri `deploy` akses Docker, lalu bebaskan port 8080.

```bash
sudo usermod -aG docker deploy
ssh lab 'docker version'
sudo systemctl disable --now devops-api
cd ~/devops-learning && docker compose down
export SERVER=lab
```

**Jalur VPS.** Login sebagai `root` dengan key dari provider, lalu buat `ops` untuk administrasi (punya sudo) dan `deploy` untuk aplikasi (tanpa sudo penuh). Kalau provider sudah memberi user dengan sudo, pakai itu sebagai pengganti `ops`.

```bash
# di VPS, sebagai root
adduser ops
usermod -aG sudo ops
install -d -m 700 -o ops -g ops /home/ops/.ssh
install -m 600 -o ops -g ops /root/.ssh/authorized_keys /home/ops/.ssh/
adduser deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
echo 'ISI_PUBLIC_KEY_DEPLOY' > /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
```

`ISI_PUBLIC_KEY_DEPLOY` adalah isi `~/.ssh/id_ed25519_deploy.pub` dari laptop. Modul 5 nanti memberi `deploy` sudo untuk otomasi, dan konsekuensinya dibahas di sana. Di VPS, sebagai `ops`, pasang Docker Engine dengan perintah di Modul 0 Langkah 4 (bagian alternatif), lalu:

```bash
sudo apt install -y nginx rsync curl ufw
sudo usermod -aG docker deploy
```

Di laptop, tambahkan alias ke `~/.ssh/config`, lalu set variabelnya.

```conf
Host vps
    HostName IP_VPS
    User deploy
    IdentityFile ~/.ssh/id_ed25519_deploy
    IdentitiesOnly yes
```

```bash
ssh vps 'docker version'
export SERVER=vps
```

`export SERVER=...` hanya berlaku di terminal itu. Ulangi di terminal baru.

#### Langkah 2: Siapkan direktori deploy

Di server, sebagai user ber-sudo (di jalur lokal: user WSL-mu):

```bash
sudo install -d -o deploy -g deploy -m 0750 /opt/devops-api
```

Server memakai `compose.yaml` Modul 2 apa adanya. Restart policy, healthcheck, resource limit, dan rotasi log sudah ada di file itu, jadi tidak perlu file override.

Kirim file dari laptop. Jalankan lagi perintah `rsync` ini setiap kali kamu mengubah `compose.yaml` atau script. Kalau `compose.yaml` milikmu me-mount file lain, misalnya dari `docker/`, sertakan juga.

```bash
cd ~/devops-learning
mkdir -p scripts
rsync -av compose.yaml scripts "$SERVER":/opt/devops-api/
```

Buat `.env` langsung di server, sekali saja, dengan password yang berbeda dari laptop.

> [!WARNING]
> PostgreSQL menyimpan password saat volume pertama kali dibuat. Menimpa `.env` dengan password baru setelah itu membuat API gagal login ke database.

```bash
ssh "$SERVER"
cd /opt/devops-api
umask 077
{
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
  echo "IMAGE_TAG="
  echo "LOG_LEVEL=info"
} > .env
exit
```

**Jalur lokal saja:** `compose.yaml` memakai `name: devops-api`, sehingga server latihan akan berbagi container dan volume dengan stack dev di laptop yang sama. Beri nama project lain.

```bash
ssh lab 'echo COMPOSE_PROJECT_NAME=devops-server >> /opt/devops-api/.env'
```

#### Langkah 3: Tulis script deploy

Script ini berjalan di server. Ia menolak tag yang tidak ada, menunggu `/ready`, mencocokkan `/version` dengan tag, dan baru mencatat tag ke `.env` setelah semua lolos. Selama deploy belum lolos, `.env` masih menyimpan versi lama.

```bash file=scripts/deploy.sh
#!/usr/bin/env bash
# Pakai: scripts/deploy.sh <image-tag>
# Deploy, validasi, dan kembali ke tag sebelumnya kalau gagal.
set -euo pipefail

cd "$(dirname "$0")/.."

TAG="${1:?pakai: scripts/deploy.sh <image-tag>}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080}"

die() { echo "error: $*" >&2; exit 1; }
log() { echo "$(date -u +%FT%TZ) $*" | tee -a deploy.log; }

[[ "$TAG" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] || die "tag tidak valid: $TAG"
[[ "$TAG" != latest ]] || die "jangan deploy tag latest"
[[ -f .env ]] || die ".env tidak ada di $PWD"

# Hanya satu deploy pada satu waktu.
exec 9>.deploy.lock
flock -n 9 || die "deploy lain sedang berjalan"

PREV="$(sed -n 's/^IMAGE_TAG=//p' .env)"
IMAGE="$(sed -n 's/^IMAGE=//p' .env)"
REF="${IMAGE:-devops-api}:$TAG"

# Pastikan image ada sebelum mengubah apa pun.
docker image inspect "$REF" >/dev/null 2>&1 || docker pull "$REF" ||
  die "image $REF tidak tersedia"

up() {
  IMAGE_TAG="$1" docker compose up -d --no-build --wait --wait-timeout 90
}

ready() {
  local i
  for ((i = 1; i <= 30; i++)); do
    curl -fsS --max-time 3 "$HEALTH_URL/ready" >/dev/null 2>&1 && return 0
    sleep 2
  done
  return 1
}

right_version() {
  [[ "$TAG" == sha-* ]] || return 0
  local body
  body="$(curl -fsS --max-time 3 "$HEALTH_URL/version")" || return 1
  [[ "$body" == *"\"commit\":\"${TAG#sha-}"* ]]
}

log "MULAI $TAG (sebelumnya: ${PREV:-tidak ada})"

if up "$TAG" && ready && right_version; then
  if grep -q '^IMAGE_TAG=' .env; then
    sed -i "s/^IMAGE_TAG=.*/IMAGE_TAG=$TAG/" .env
  else
    echo "IMAGE_TAG=$TAG" >>.env
  fi
  log "OK $TAG"
  exit 0
fi

log "GAGAL $TAG"
docker compose logs --tail 30 api >&2 || true
[[ -n "$PREV" && "$PREV" != "$TAG" ]] || die "tidak ada versi sebelumnya untuk rollback"

if up "$PREV" && ready; then
  log "ROLLBACK $PREV berhasil"
else
  log "ROLLBACK $PREV gagal, periksa server sekarang"
fi
exit 1
```

Variabel `IMAGE_TAG` dari shell mengalahkan nilai di `.env`, sehingga script bisa mencoba tag baru tanpa menulisnya dulu. `--no-build` mencegah server membangun image sendiri.

```bash
cd ~/devops-learning
chmod +x scripts/*.sh
git add scripts
git commit -m "feat: script deploy"
rsync -av compose.yaml scripts "$SERVER":/opt/devops-api/
```

#### Langkah 4: Build, kirim, dan deploy

Pastikan working tree bersih, supaya tag benar-benar mewakili isi image.

```bash
cd ~/devops-learning
git status --short                       # harus kosong
TAG="sha-$(git rev-parse --short=7 HEAD)"
docker build -t "devops-api:$TAG" \
  --build-arg VERSION="$TAG" \
  --build-arg COMMIT="$(git rev-parse --short=7 HEAD)" \
  app/backend
docker save "devops-api:$TAG" | gzip | ssh "$SERVER" 'docker load'
ssh "$SERVER" "/opt/devops-api/scripts/deploy.sh $TAG"
```

Jalankan `ssh "$SERVER" uname -m` sebelum deploy pertama. Kalau hasilnya `aarch64` sedangkan laptopmu `x86_64`, tambahkan `--platform linux/arm64` pada `docker build`. Dockerfile Modul 2 sudah siap untuk cross-compile.

Di antara output Compose, deploy yang berhasil menulis baris seperti ini (contoh):

```text
2026-12-10T08:15:02Z MULAI sha-1a2b3c4 (sebelumnya: tidak ada)
2026-12-10T08:15:31Z OK sha-1a2b3c4
```

#### Langkah 5: Nginx sebagai reverse proxy

Di server, buat konfigurasi HTTP dulu. Di VPS, ganti `server_name` dengan domainmu, misalnya `api.example.com`.

```nginx file=/etc/nginx/sites-available/devops-api
upstream devops_api {
    server 127.0.0.1:8080;
    keepalive 16;
}

server {
    listen 80;
    listen [::]:80;
    server_name devops-api.localtest.me;

    client_max_body_size 1m;

    # Metrics (Modul 12) tidak boleh terbuka ke publik.
    location = /metrics {
        return 404;
    }

    location / {
        proxy_pass http://devops_api;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 3s;
        proxy_read_timeout 30s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/devops-api /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
curl -i http://devops-api.localtest.me/version
```

Header `X-Forwarded-*` memberi tahu aplikasi IP dan skema asli, karena dari sudut pandang aplikasi semua request datang dari Nginx. `localtest.me` adalah domain publik yang menunjuk ke `127.0.0.1`. Kalau resolver-mu menolaknya, tambahkan `--resolve devops-api.localtest.me:80:127.0.0.1` pada `curl`.

#### Langkah 6: Aktifkan HTTPS

Pilih satu sesuai jalurmu.

**6a. VPS dengan domain: Let's Encrypt.** Arahkan record `A` ke IP VPS dan set **DNS only** (awan abu-abu) selama penerbitan pertama. Pastikan port 80 terbuka.

```bash
sudo apt remove -y certbot
sudo snap install --classic certbot
sudo ln -s /snap/bin/certbot /usr/local/bin/certbot
sudo certbot --nginx -d api.example.com --redirect
sudo certbot renew --dry-run
systemctl list-timers snap.certbot.renew.timer
```

Certbot menambahkan blok 443 ke file Nginx-mu dan memperbarui sertifikat secara terjadwal. Let's Encrypt tidak lagi mengirim email peringatan kedaluwarsa, dan masa berlaku sertifikatnya dijadwalkan turun ke 64 hari (Februari 2027) lalu 45 hari (Februari 2028). Renewal harus otomatis dan dipantau (alert di Modul 12).

**6b. VPS di belakang Cloudflare: Origin CA.** Di dashboard Cloudflare, buka SSL/TLS > Origin Server > Create Certificate. Simpan sertifikat sebagai `/etc/nginx/ssl/devops-api.crt` dan private key sebagai `/etc/nginx/ssl/devops-api.key` (buat folder dengan `sudo mkdir -p /etc/nginx/ssl`, lalu `chmod 600` pada key). Sertifikat ini hanya dipercaya oleh Cloudflare, jadi record harus tetap proxied.

**6c. Lokal: self-signed.**

```bash
sudo mkdir -p /etc/nginx/ssl
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout /etc/nginx/ssl/devops-api.key \
  -out /etc/nginx/ssl/devops-api.crt \
  -subj "/CN=devops-api.localtest.me" \
  -addext "subjectAltName=DNS:devops-api.localtest.me"
sudo chmod 600 /etc/nginx/ssl/devops-api.key
```

Browser akan memberi peringatan karena tidak ada CA yang menjaminnya. [mkcert](https://github.com/FiloSottile/mkcert) bisa membuat sertifikat dari CA lokal. Untuk browser Windows, CA tersebut harus dipasang di Windows, bukan di WSL.

Untuk **6b dan 6c**, pakai konfigurasi TLS berikut sebagai pengganti file HTTP. Sesuaikan `server_name`.

```nginx file=/etc/nginx/sites-available/devops-api-tls
upstream devops_api {
    server 127.0.0.1:8080;
    keepalive 16;
}

server {
    listen 80;
    listen [::]:80;
    server_name devops-api.localtest.me;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name devops-api.localtest.me;

    ssl_certificate /etc/nginx/ssl/devops-api.crt;
    ssl_certificate_key /etc/nginx/ssl/devops-api.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 1m;

    location = /metrics {
        return 404;
    }

    location / {
        proxy_pass http://devops_api;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 3s;
        proxy_read_timeout 30s;
    }
}
```

```bash
sudo rm /etc/nginx/sites-enabled/devops-api
sudo ln -s /etc/nginx/sites-available/devops-api-tls /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
# khusus lokal:
curl --cacert /etc/nginx/ssl/devops-api.crt https://devops-api.localtest.me/ready
```

**Cloudflare Full (strict).** Setelah origin punya sertifikat (6a atau 6b), aktifkan proxy (awan oranye) dan pilih SSL/TLS > Overview > Full (strict). Mode Flexible mengirim HTTP polos ke server dan, bersama redirect ke HTTPS, menimbulkan redirect loop.

Di belakang proxy, log Nginx hanya melihat IP Cloudflare. Pulihkan IP pengunjung dengan daftar rentang resmi, dan perbarui secara berkala.

```bash
{
  for ip in $(curl -fsS https://www.cloudflare.com/ips-v4; echo
              curl -fsS https://www.cloudflare.com/ips-v6); do
    echo "set_real_ip_from $ip;"
  done
  echo "real_ip_header CF-Connecting-IP;"
} | sudo tee /etc/nginx/conf.d/cloudflare-realip.conf
sudo nginx -t && sudo systemctl reload nginx
```

#### Langkah 7: Firewall dan SSH hardening

Di VPS (sebagai `ops`):

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
sudo ufw status verbose
```

> [!WARNING]
> Port yang dipublish Docker **melewati UFW**. Docker menulis rule NAT yang memproses paket sebelum rule UFW. `ports: "8080:8080"` terbuka ke internet walaupun UFW menolak 8080. Tulis selalu `127.0.0.1:8080:8080`, dan jangan publish port database.

Kalau suatu container memang harus publik tetapi dibatasi sumbernya, rule-nya ditulis di chain `DOCKER-USER`, bukan di UFW. Buktikan dari laptop bahwa dua port ini tidak bisa diakses:

```bash
nc -vz -w 3 IP_VPS 8080
nc -vz -w 3 IP_VPS 5432
```

Terapkan SSH hardening dari Modul 1 Langkah 10, dengan sesi lama tetap terbuka. Uji login `ops` dan `deploy` dari terminal baru. Aktifkan juga firewall milik provider kalau tersedia, sebagai lapisan di luar server.

#### Langkah 8: Rotasi log

Log container sudah dibatasi oleh `compose.yaml` Modul 2: tiga file 10 MB per container. Pastikan pengaturan itu berlaku di server, sebagai `deploy`:

```bash
cd /opt/devops-api
docker inspect -f '{{json .HostConfig.LogConfig}}' "$(docker compose ps -q api)"
cat /etc/logrotate.d/nginx
journalctl --disk-usage
docker system df
```

Log Nginx dirotasi oleh logrotate bawaan paket. Container di luar Compose ini belum dibatasi. Untuk default seluruh container di VPS, isi `/etc/docker/daemon.json` dengan `log-driver` bernilai `local`. Pengaturan itu hanya berlaku untuk container yang dibuat setelah Docker di-restart.

> [!WARNING]
> `docker image prune -a` menghapus semua image yang tidak sedang dipakai, termasuk target rollback. Hapus tag lama satu per satu dan sisakan beberapa versi terakhir.

#### Langkah 9: Backup PostgreSQL terjadwal

`pg_dump` menghasilkan snapshot yang konsisten tanpa mematikan database. Format `custom` terkompresi dan dipulihkan dengan `pg_restore`.

```bash file=scripts/backup.sh
#!/usr/bin/env bash
# Backup logis appdb (format custom pg_dump) ke backups/.
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."

BACKUP_DIR="${BACKUP_DIR:-$PWD/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"
mkdir -p "$BACKUP_DIR"

out="$BACKUP_DIR/appdb-$(date -u +%Y%m%dT%H%M%SZ).dump"
tmp="$out.partial"
trap 'rm -f "$tmp"' EXIT

docker compose exec -T db pg_dump -U app -d appdb --format=custom >"$tmp"
# Pastikan file berisi arsip yang bisa dibaca.
docker compose exec -T db pg_restore --list <"$tmp" >/dev/null
mv "$tmp" "$out"

find "$BACKUP_DIR" -maxdepth 1 -name 'appdb-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "backup selesai: $out"
```

Script menulis ke file sementara lebih dulu, sehingga backup yang gagal di tengah jalan tidak tampak seperti backup sah. Kirim ke server dari laptop:

```bash
cd ~/devops-learning
chmod +x scripts/backup.sh
git add scripts/backup.sh
git commit -m "feat: backup database"
rsync -av compose.yaml scripts "$SERVER":/opt/devops-api/
```

Jadwalkan dengan systemd timer. Buat dua file berikut di server sebagai user ber-sudo.

```ini file=/etc/systemd/system/devops-api-backup.service
[Unit]
Description=Backup database devops-api
After=docker.service

[Service]
Type=oneshot
User=deploy
WorkingDirectory=/opt/devops-api
ExecStart=/opt/devops-api/scripts/backup.sh
```

```ini file=/etc/systemd/system/devops-api-backup.timer
[Unit]
Description=Jadwal backup harian devops-api

[Timer]
OnCalendar=*-*-* 02:30:00
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
```

Aktifkan timer-nya, lalu jalankan service sekali untuk memastikan backup benar-benar jadi.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now devops-api-backup.timer
sudo systemctl start devops-api-backup.service      # uji sekarang
journalctl -u devops-api-backup -n 10 --no-pager
systemctl list-timers devops-api-backup.timer
```

`Persistent=true` menjalankan jadwal yang terlewat saat mesin mati, berguna di WSL. Backup di disk yang sama ikut hilang bersama server, jadi salin ke luar secara berkala:

```bash
rsync -av "$SERVER":/opt/devops-api/backups/ ~/backup-devops-api/
```

Dump berisi seluruh data. Enkripsi sebelum menyimpannya di layanan pihak ketiga (lihat Modul 14).

#### Langkah 10: Uji restore ke database kosong

Backup yang belum pernah dipulihkan belum bisa dipercaya. Tanpa `--apply`, script ini memulihkan ke container PostgreSQL sementara yang kosong, tanpa jaringan, lalu menghapusnya. Database yang sedang melayani tidak disentuh.

```bash file=scripts/restore.sh
#!/usr/bin/env bash
# Uji restore   : scripts/restore.sh <file.dump>
# Timpa database: CONFIRM=yes scripts/restore.sh --apply <file.dump>
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
mode='test'
if [[ "${1:-}" == --apply ]]; then
  mode=apply
  shift
fi
dump="${1:?pakai: scripts/restore.sh [--apply] <file.dump>}"
[[ -s "$dump" ]] || { echo "file tidak ada atau kosong: $dump" >&2; exit 1; }
dump="$(realpath "$dump")"
cd "$root"

if [[ "$mode" == test ]]; then
  name="restore-test-$$"
  trap 'docker rm -f -v "$name" >/dev/null 2>&1 || true' EXIT
  docker run -d --name "$name" --network none \
    -e POSTGRES_HOST_AUTH_METHOD=trust \
    -e POSTGRES_USER=app -e POSTGRES_DB=appdb \
    postgres:18-alpine >/dev/null
  # Cek lewat TCP: server sementara saat inisialisasi hanya membuka unix socket.
  for _ in $(seq 60); do
    docker exec "$name" pg_isready -h 127.0.0.1 -U app -d appdb >/dev/null && break
    sleep 1
  done
  docker exec -i "$name" pg_restore -U app -d appdb --no-owner --exit-on-error <"$dump"
  docker exec "$name" psql -U app -d appdb -c '\dt' -c 'SELECT count(*) FROM notes'
  echo "OK: $dump bisa dipulihkan"
  exit 0
fi

[[ "${CONFIRM:-}" == yes ]] || { echo "butuh CONFIRM=yes" >&2; exit 1; }
docker compose exec -T db pg_restore --list <"$dump" >/dev/null
docker compose stop api
if ! BACKUP_DIR="$root/backups/pre-restore" KEEP_DAYS=3650 scripts/backup.sh; then
  docker compose start api
  echo "backup pengaman gagal, restore dibatalkan" >&2
  exit 1
fi
docker compose exec -T db dropdb -U app --force appdb
docker compose exec -T db createdb -U app appdb
docker compose exec -T db pg_restore -U app -d appdb --no-owner --exit-on-error <"$dump"
docker compose start api
echo "database appdb dipulihkan dari $dump"
```

Kirim script-nya ke server.

```bash
cd ~/devops-learning
chmod +x scripts/restore.sh
git add scripts/restore.sh
git commit -m "feat: restore database"
rsync -av compose.yaml scripts "$SERVER":/opt/devops-api/
```

Isi data, buat backup, lalu uji. Jalankan di server sebagai `deploy` (`ssh "$SERVER"`).

```bash
cd /opt/devops-api
curl -X POST http://127.0.0.1:8080/notes -d '{"text":"sebelum backup"}'
scripts/backup.sh
latest=$(ls -t backups/appdb-*.dump | head -n 1)
scripts/restore.sh "$latest"
```

Cocokkan jumlah baris dengan yang kamu harapkan, dan catat lama prosesnya. Itu bahan awal untuk target RTO. Selang antar backup (24 jam di sini) adalah kehilangan data terburuk, atau RPO-mu.

> [!WARNING]
> `--apply` menghapus database `appdb` lalu mengisinya dari file. Data yang masuk setelah backup dibuat hilang. Kalau restore gagal di tengah, API sengaja dibiarkan mati supaya tidak menulis ke database setengah jadi.

#### Langkah 11: Dokumentasikan prosedur rollback

Rollback otomatis menangkap kegagalan yang terlihat saat deploy. Bug yang muncul belakangan perlu rollback manual, dan prosedurnya harus sudah tertulis sebelum dibutuhkan.

```markdown file=docs/rollback.md
# Rollback devops-api

## Kapan
- `/ready` gagal atau error naik setelah rilis.

## Langkah
1. `ssh deploy@SERVER`, lalu `cd /opt/devops-api`.
2. Lihat riwayat: `grep ' OK ' deploy.log | tail -n 5`.
3. Pastikan image masih ada: `docker image ls devops-api`.
4. Jalankan `scripts/deploy.sh <tag-sebelumnya>`.
5. Verifikasi `curl -fsS http://127.0.0.1:8080/version` dan `/ready`.
6. Catat waktu, tag, penyebab, dan lama pemulihan.

## Database
- Rollback image tidak membatalkan perubahan schema atau data.
- Perubahan schema harus tetap bisa dipakai versi sebelumnya
  (tambah dulu, hapus pada rilis berikutnya).
- Restore backup hanya bila data rusak:
  `CONFIRM=yes scripts/restore.sh --apply <file>`.

## Kalau rollback gagal
- `docker compose ps`
- `docker compose logs --tail 100 api db`
- `df -h`
```

Latih sekali: deploy dua commit berbeda, lalu kembali ke tag pertama dengan mengikuti dokumen itu saja. Setelah itu commit `docs/rollback.md` dan push semua commit ke GitHub.

> [!NOTE]
> Setelah modul ini selesai di WSL, bebaskan port untuk lab Kubernetes: `sudo systemctl disable --now nginx devops-api-backup.timer`, lalu `docker compose down` di `/opt/devops-api` sebagai `deploy`. Volume database tetap ada.

### Uji gagal

**Deploy image rusak.** Beri tag `rusak` pada image yang bukan aplikasimu, lalu deploy. Jalankan di server sebagai `deploy`.

```bash
cd /opt/devops-api
docker pull alpine:3.25
docker tag alpine:3.25 devops-api:rusak     # shell kosong, langsung keluar
scripts/deploy.sh rusak; echo "exit=$?"
curl -s http://127.0.0.1:8080/version      # versi lama
grep -E 'GAGAL|ROLLBACK' deploy.log
docker rmi devops-api:rusak
```

**API mati di belakang Nginx.** Jalankan `docker compose stop api`, akses lewat Nginx, dan lihat `502`. Cari `Connection refused` di `/var/log/nginx/error.log` (butuh sudo), lalu `docker compose start api`.

**Backup rusak.** Potong sebuah dump dan pastikan uji restore menolaknya.

```bash
head -c 200 "$(ls -t backups/appdb-*.dump | head -n 1)" > backups/rusak.dump
scripts/restore.sh backups/rusak.dump; echo "exit=$?"    # bukan 0
rm backups/rusak.dump
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `502` dari Nginx | API mati atau port beda | `docker compose ps`, `logs api`, `ss -ltn` |
| Cloudflare `521` / `522` | Nginx mati atau firewall memblokir | Cek Nginx, UFW, firewall provider |
| Cloudflare `526` | Sertifikat origin tidak valid | Cek nama dan masa berlaku, pakai 6a atau 6b |
| Redirect loop | Cloudflare mode Flexible | Ganti ke Full (strict) |
| Certbot gagal challenge | DNS salah atau port 80 tertutup | `dig +short`, buka 80, set DNS only |
| `permission denied` ke `docker.sock` | `deploy` belum di group `docker` | `usermod -aG docker deploy`, login ulang |
| `port is already allocated` | Stack dev atau service lama jalan | `docker ps`, `ss -ltnp`, hentikan |
| `password authentication failed` | Volume dibuat dengan password lain | `ALTER USER`, lihat Modul 2 |
| Server lokal memakai data stack dev | Nama project sama | Set `COMPOSE_PROJECT_NAME` |
| `exec format error` | Arsitektur image berbeda | Build dengan `--platform` |
| `no space left on device` | Image, log, atau backup menumpuk | `df -h`, `docker system df` |

### Checklist

- [ ] Deploy Docker Compose ke VPS lab.
- [ ] Konfigurasikan Nginx sebagai reverse proxy ke API.
- [ ] Aktifkan HTTPS dengan Let's Encrypt atau solusi TLS yang sesuai.
- [ ] Atur firewall, SSH hardening, dan log rotation.
- [ ] Buat backup PostgreSQL terjadwal.
- [ ] Uji restore backup ke database kosong.
- [ ] Buat script deployment yang tervalidasi.
- [ ] Dokumentasikan prosedur rollback.
- [ ] Port 8080 dan 5432 terbukti tidak bisa diakses dari luar server.
- [ ] Deploy image rusak berakhir dengan rollback otomatis.
- [ ] Ada salinan backup di luar server.

Tanpa VPS, kerjakan item pertama pada server latihan lokal dan ulangi di VPS saat sudah punya.

### Referensi

- [Compose di production](https://docs.docker.com/compose/how-tos/production/)
- [Docker, firewall, dan UFW](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
- [Publish port](https://docs.docker.com/engine/network/port-publishing/)
- [Logging driver local](https://docs.docker.com/engine/logging/drivers/local/)
- [Nginx proxy module](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)
- [Certbot](https://certbot.eff.org/)
- [Dari 90 ke 45 hari (Let's Encrypt)](https://letsencrypt.org/2025/12/02/from-90-to-45)
- [Cloudflare Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)
- [Cloudflare Origin CA](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/)
- [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html) dan [pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html)
