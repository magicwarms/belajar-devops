## Modul 1: Linux & Networking Fundamentals

**Estimasi:** 10-14 jam. **Prasyarat:** Modul 0.

**Hasil akhir:** `devops-api` versi minimal berjalan sebagai systemd service, kamu bisa menunjukkan proses mana yang memegang sebuah port dan membaca log-nya, login SSH hanya menerima key, dan alur request tercatat di `docs/network.md`.

### Kenapa modul ini

Docker, Ansible, dan Kubernetes membungkus hal yang sama: proses, user, file, dan socket. Saat muncul `502 Bad Gateway`, jawabannya ada di lapisan itu. Modul ini melatih urutan kerja yang kamu pakai terus: lihat gejala, cari prosesnya, cek port-nya, baca log-nya.

### Konsep inti

#### User, group, dan permission

Setiap file punya pemilik dan group. Permission `r` (4), `w` (2), dan `x` (1) diberikan terpisah untuk owner, group, dan others. Pada direktori, `x` berarti boleh masuk ke dalamnya.

| Mode | Arti | Dipakai untuk |
|---|---|---|
| `600` | Hanya owner baca dan tulis | Private key, `.env` |
| `640` | Owner tulis, group baca | Config berisi secret untuk satu service |
| `700` | Hanya owner, boleh masuk | `~/.ssh` |
| `755` | Semua baca dan eksekusi | Binary, direktori umum |

`chmod` mengubah mode, `chown` mengubah pemilik. `sudo` menjalankan satu perintah sebagai user lain (default root) sesuai aturan sudoers.

#### Proses dan signal

Setiap program yang berjalan adalah proses dengan PID, PID induk, dan user pemilik. Signal adalah pesan singkat dari kernel ke proses.

| Signal | Bisa ditangkap | Dipakai untuk |
|---|---|---|
| `SIGTERM` (15) | Ya | Minta berhenti rapi: `kill`, `systemctl stop`, `docker stop` |
| `SIGKILL` (9) | Tidak | Paksa mati, tanpa sempat membereskan |
| `SIGINT` (2) | Ya | Ctrl+C di terminal |
| `SIGHUP` (1) | Ya | Terminal putus; banyak daemon memakainya untuk reload |

Proses yang mati karena signal dilaporkan shell dengan exit status 128 ditambah nomor signal. `137` berarti `SIGKILL` (sering karena kehabisan memori), `143` berarti `SIGTERM`.

#### systemd dan journald

systemd menjalankan **unit**. Unit jenis `service` mendeskripsikan cara menjalankan satu proses: user, environment, dan kapan di-restart. `start` menjalankan sekarang, `enable` membuatnya ikut jalan saat boot. journald menampung stdout dan stderr setiap service, dan kamu membacanya dengan `journalctl`.

#### Jaringan dan alur request

```text
browser
  | 1. DNS   : api.example.com -> 203.0.113.10     (biasanya UDP/53)
  | 2. TCP   : handshake ke 203.0.113.10:443
  | 3. TLS   : kirim SNI, verifikasi sertifikat
  | 4. HTTP  : GET /health
  v
Nginx :443 ---> 127.0.0.1:8080 devops-api ---> PostgreSQL :5432 (Modul 2)
```

**TCP** membuat koneksi, menjamin urutan, dan mengirim ulang paket yang hilang. **UDP** mengirim datagram tanpa koneksi dan tanpa jaminan, dipakai DNS dan QUIC. **Port** membedakan layanan pada satu IP. **Socket** adalah ujung koneksi di dalam proses. Alamat listen menentukan siapa yang bisa tersambung: `127.0.0.1` hanya mesin itu sendiri, `0.0.0.0` atau `[::]` semua interface. **Routing table** menentukan paket keluar lewat gateway mana.

| Record DNS | Isi | Contoh pemakaian |
|---|---|---|
| `A` | Alamat IPv4 | Domain ke IP VPS |
| `AAAA` | Alamat IPv6 | Sama, untuk IPv6 |
| `CNAME` | Alias ke nama lain | `www` ke nama utama |
| `TXT` | Teks bebas | SPF, verifikasi domain, ACME DNS-01 |

**TTL** adalah lama (detik) resolver boleh menyimpan jawaban. Turunkan TTL sebelum memindahkan server, lalu naikkan lagi setelahnya. Pada record yang di-proxy Cloudflare, `dig` menampilkan IP Cloudflare, bukan IP VPS.

Pada HTTP, `502` berarti proxy tidak mendapat jawaban valid dari upstream, `503` berarti layanan menyatakan belum siap, dan `504` berarti upstream terlalu lambat. TLS memverifikasi identitas server lewat sertifikat (nama di SAN, rantai ke CA tepercaya, masa berlaku) dan mengenkripsi isinya.

#### Filesystem dan disk

Disk atau partisi dipasang (**mount**) ke sebuah direktori. `df` melaporkan pemakaian per filesystem, `du` menghitung ukuran file di sebuah direktori. Filesystem juga bisa kehabisan **inode** (jumlah file) walaupun ruang masih ada.

#### Beda WSL2 dan VPS

| Hal | WSL2 | VPS |
|---|---|---|
| Alamat IP | Privat, bisa berubah | IP publik tetap |
| Siapa bisa mengakses | Windows lewat `localhost` | Seluruh internet |
| UFW | `localhost` dari Windows biasanya lolos | Pertahanan utama |
| Service systemd | Mati saat distro berhenti | Jalan terus |
| `/etc/hosts`, `/etc/resolv.conf` | Dibuat ulang oleh WSL | Dikelola OS |

Tabel ini berlaku untuk mode jaringan default (NAT). Mode `mirrored` memungkinkan akses dari LAN setelah firewall Hyper-V mengizinkannya.

### Tutorial langkah demi langkah

#### Langkah 1: User non-root dan sudo seperlunya

User `deploy` dipakai lagi di Modul 3. Ia tidak masuk group `sudo`, dan hanya boleh melakukan satu hal sebagai root.

```bash
sudo adduser deploy
id deploy
sudo visudo -f /etc/sudoers.d/deploy-devops-api
```

```text file=/etc/sudoers.d/deploy-devops-api
deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart devops-api.service
```

```bash
sudo visudo -c
sudo -l -U deploy
```

Selalu edit sudoers lewat `visudo`, karena ia menolak file yang salah sintaks. Aturan di atas cocok persis dengan argumennya: `systemctl restart devops-api` tanpa `.service` akan ditolak.

Sekarang latih permission.

```bash
sudo install -d -o deploy -g deploy -m 0750 /srv/lab
sudo -u deploy sh -c 'echo rahasia > /srv/lab/catatan.txt'
sudo chmod 0640 /srv/lab/catatan.txt
cat /srv/lab/catatan.txt          # Permission denied
ls -ld /srv/lab
sudo usermod -aG deploy "$USER"
newgrp deploy                     # shell baru dengan group deploy
cat /srv/lab/catatan.txt          # berhasil lewat permission group
exit
sudo gpasswd -d "$USER" deploy
```

#### Langkah 2: Proses dan signal

```bash
sleep 300 &
pid=$!
ps -o pid,ppid,user,stat,cmd -p "$pid"
kill -TERM "$pid"
wait "$pid"; echo "exit=$?"       # 143
```

Ulangi dengan `kill -KILL` dan lihat hasilnya `137`. Biasakan `SIGTERM` dulu. `SIGKILL` bisa meninggalkan file setengah tertulis atau koneksi yang tidak ditutup.

#### Langkah 3: Dasar Bash scripting

Script berikut mengecek sebuah URL dengan percobaan berulang. Exit code-nya bisa dipakai script lain atau CI.

```bash file=scripts/healthcheck.sh
#!/usr/bin/env bash
# Pakai: scripts/healthcheck.sh [url] [jumlah-percobaan]
set -euo pipefail

url="${1:-http://127.0.0.1:8080/health}"
tries="${2:-10}"

for ((i = 1; i <= tries; i++)); do
  if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
    echo "OK: $url (percobaan $i)"
    exit 0
  fi
  echo "belum siap, percobaan $i/$tries" >&2
  sleep 1
done

echo "GAGAL: $url tidak sehat" >&2
exit 1
```

- `set -e` menghentikan script saat ada perintah gagal, `-u` menolak variabel yang belum diisi, dan `pipefail` membuat pipeline gagal kalau salah satu bagiannya gagal.
- `"${1:-nilai}"` mengambil argumen pertama atau nilai default. Selalu apit variabel dengan tanda kutip supaya spasi tidak memecahnya.
- `curl -f` mengembalikan exit code bukan nol pada status HTTP 400 ke atas.
- Pesan error dikirim ke stderr (`>&2`) supaya tidak tercampur dengan output normal.

```bash
chmod +x scripts/healthcheck.sh
scripts/healthcheck.sh http://127.0.0.1:9 2; echo "exit=$?"
```

#### Langkah 4: Pasang Go

Paket Go di Ubuntu 26.04 lebih lama daripada versi yang dipakai dokumen ini, jadi pakai arsip resmi dan verifikasi checksum-nya. Untuk mesin ARM, ganti nama file dan checksum sesuai halaman [go.dev/dl](https://go.dev/dl/).

> [!WARNING]
> `rm -rf /usr/local/go` menghapus instalasi Go lama di lokasi itu. Pastikan kamu tidak menyimpan file sendiri di sana.

```bash
GOTAR=go1.27.5.linux-amd64.tar.gz
GOSHA=174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91
curl -fsSLO "https://go.dev/dl/$GOTAR"
echo "$GOSHA  $GOTAR" | sha256sum -c -
sudo rm -rf /usr/local/go
sudo tar -C /usr/local -xzf "$GOTAR"
echo 'export PATH=$PATH:/usr/local/go/bin:$HOME/go/bin' >> ~/.profile
source ~/.profile
go version
```

#### Langkah 5: Tulis devops-api versi minimal

Aplikasi lengkap butuh PostgreSQL yang baru ada di Modul 2. Sekarang tulis versi pertama: cukup `/health` dan `/version` yang bekerja. Kodenya kamu tulis sendiri di `app/backend/cmd/server/` dengan perilaku berikut.

1. Dua variabel string level package di `package main`: `version` (nilai awal `dev`) dan `commit` (nilai awal `none`).
2. Baca `APP_PORT` (default `8080`) dan `LOG_LEVEL` (default `info`). `DATABASE_URL` boleh kosong.
3. Tulis log JSON ke stdout dengan `log/slog`. Level bisa kamu ubah dari string memakai method `UnmarshalText` pada `slog.Level`.
4. Daftarkan route di `http.ServeMux` dengan pola method dan path: `GET /health` dan `GET /version` membalas JSON sesuai kontrak. `GET /ready`, `GET /notes`, dan `POST /notes` membalas 503 selama database belum ada.
5. Isi header `Content-Type: application/json` sebelum menulis status code.
6. Jalankan `http.Server` pada alamat `:APP_PORT` dan isi `ReadHeaderTimeout`.
7. Tangkap `SIGINT` dan `SIGTERM` dengan `signal.NotifyContext`. Jalankan `ListenAndServe` di goroutine, lalu panggil `Shutdown` dengan batas 10 detik saat context selesai.
8. Kalau `ListenAndServe` gagal (misalnya port sudah dipakai), catat error dan keluar dengan exit code bukan nol.

Jebakan yang sering terjadi:

- `ListenAndServe` langsung mengembalikan `http.ErrServerClosed` begitu `Shutdown` dipanggil. Anggap itu normal. `main` harus menunggu `Shutdown` selesai, kalau tidak request yang sedang berjalan terputus.
- `-ldflags -X` hanya bisa mengisi variabel string, bukan `const`. Nama variabel yang salah tidak menimbulkan error, nilainya tetap default.
- Alamat `127.0.0.1:8080` berjalan di sini tetapi gagal di container pada Modul 2.

```bash
cd ~/devops-learning/app/backend
go mod init github.com/GITHUB_USER/devops-learning/app/backend
# tulis kode di cmd/server/, lalu:
go vet ./...
go run ./cmd/server
```

Di terminal kedua, cek status code, lalu tekan Ctrl+C di terminal pertama dan pastikan ada log shutdown.

```bash
curl -i http://127.0.0.1:8080/health     # 200
curl -i http://127.0.0.1:8080/version    # 200, version "dev"
curl -i http://127.0.0.1:8080/ready      # 503
```

Commit hasilnya sebelum lanjut, karena langkah berikutnya memakai hash commit.

#### Langkah 6: Jalankan sebagai systemd service

Build binary, lalu pasang di lokasi sistem. Service berjalan sebagai user khusus tanpa shell, sehingga celah di aplikasi tidak langsung memberi akses ke akunmu.

```bash
cd ~/devops-learning/app/backend
CGO_ENABLED=0 go build -trimpath \
  -ldflags "-X main.version=0.1.0 -X main.commit=$(git rev-parse --short=7 HEAD)" \
  -o bin/devops-api ./cmd/server
sudo install -m 0755 bin/devops-api /usr/local/bin/devops-api
sudo useradd --system --user-group --no-create-home \
  --shell /usr/sbin/nologin devops-api
sudo install -d -m 0755 /etc/devops-api
sudo nano /etc/devops-api/devops-api.env
```

```ini file=/etc/devops-api/devops-api.env
APP_PORT=8080
LOG_LEVEL=info
```

```bash
sudo nano /etc/systemd/system/devops-api.service
```

```ini file=/etc/systemd/system/devops-api.service
[Unit]
Description=devops-api
Wants=network-online.target
After=network-online.target

[Service]
Type=exec
User=devops-api
Group=devops-api
EnvironmentFile=/etc/devops-api/devops-api.env
ExecStart=/usr/local/bin/devops-api
Restart=on-failure
RestartSec=2
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectHome=yes
ProtectSystem=strict

[Install]
WantedBy=multi-user.target
```

`Type=exec` membuat `systemctl start` gagal kalau binary tidak bisa dijalankan. Baris `Protect...` dan `Private...` membatasi apa yang bisa disentuh proses.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now devops-api
systemctl status devops-api --no-pager
curl -s http://127.0.0.1:8080/version
journalctl -u devops-api -n 20 --no-pager
journalctl -u devops-api -o cat | jq -R 'fromjson? | select(.level == "ERROR")'
```

`daemon-reload` wajib setiap kali file unit berubah. Perintah terakhir menyaring log error aplikasi: `journalctl -p` tidak membaca field `level` di dalam JSON. `journalctl -u devops-api -f` mengikuti log secara langsung.

#### Langkah 7: Pasang Nginx dan periksa dengan systemctl

```bash
sudo apt install -y nginx
systemctl status nginx --no-pager
sudo nginx -t
curl -sI http://127.0.0.1/ | head -n 3
```

`nginx -t` memvalidasi config. Setelah mengubah config, pakai `sudo systemctl reload nginx` (koneksi aktif tidak diputus), bukan `restart`. Konfigurasi reverse proxy dikerjakan di Modul 3.

#### Langkah 8: Amati socket, routing, DNS, HTTP, dan TLS

```bash
sudo ss -ltnup                       # port TCP/UDP yang listen beserta prosesnya
ip -br addr
ip route
ip route get 1.1.1.1                 # gateway dan interface yang dipakai
dig +noall +answer A example.com     # kolom kedua adalah TTL (detik)
dig +short AAAA example.com
dig +noall +answer CNAME www.github.com
dig +short TXT github.com
dig @1.1.1.1 +tcp +short example.com # resolver tertentu, lewat TCP
ping -c 3 1.1.1.1
traceroute 1.1.1.1
```

Di WSL2 mode NAT, hop pada `traceroute` bisa tidak lengkap. Bandingkan nanti dengan hasil dari VPS.

```bash
curl -sS -o /dev/null https://example.com -w \
  'dns=%{time_namelookup} tcp=%{time_connect} tls=%{time_appconnect}\n'
openssl s_client -connect example.com:443 -servername example.com </dev/null \
  2>/dev/null | openssl x509 -noout -subject -issuer -dates
```

Angka `curl` bersifat kumulatif sejak awal request, jadi selisih antar nilai menunjukkan tahap yang lambat. `curl -v` menampilkan header request dan response.

#### Langkah 9: Firewall dengan UFW

Prinsipnya: tolak semua koneksi masuk, lalu buka yang dibutuhkan. Izinkan SSH **sebelum** mengaktifkan firewall, karena urutan terbalik di VPS mengunci kamu di luar.

```bash
sudo apt install -y ufw
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw enable
sudo ufw status verbose
```

Akses lewat `localhost` tidak cocok untuk menguji firewall. Di PowerShell, ambil IP WSL lalu akses lewat IP itu.

```powershell
wsl hostname -I
curl.exe --max-time 5 http://IP_WSL/
curl.exe --max-time 5 http://IP_WSL:8080/health
```

Port 80 menjawab dan port 8080 timeout. Jalankan `sudo ufw allow 8080/tcp`, ulangi, lalu cabut dengan `sudo ufw delete allow 8080/tcp`.

> [!NOTE]
> Setelah latihan, jalankan `sudo ufw disable` di WSL. Semua distro WSL2 berbagi network namespace, sehingga rule yang tertinggal bisa mengganggu lab Docker dan Kubernetes. Di VPS, UFW tetap aktif.

#### Langkah 10: SSH key dan hardening

Pakai kunci terpisah untuk login server. Kalau satu kunci bocor, yang lain tetap aman.

```bash
sudo apt install -y openssh-server
systemctl status ssh.socket --no-pager
ssh-keygen -t ed25519 -C "wsl-deploy" -f ~/.ssh/id_ed25519_deploy
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519_deploy
ssh-copy-id -i ~/.ssh/id_ed25519_deploy.pub deploy@localhost
```

Ubuntu memakai socket activation: systemd mendengar di port 22 dan baru menjalankan `sshd` saat ada koneksi. Tambahkan alias berikut ke `~/.ssh/config` (buat filenya kalau belum ada).

```conf
Host lab
    HostName localhost
    User deploy
    IdentityFile ~/.ssh/id_ed25519_deploy
    IdentitiesOnly yes
```

```bash
ssh lab 'id'          # harus berhasil dengan key sebelum lanjut
```

Baru setelah login key terbukti berhasil, matikan login password.

```bash
sudo systemctl start ssh
ls /etc/ssh/sshd_config.d/
sudo nano /etc/ssh/sshd_config.d/00-hardening.conf
```

```conf file=/etc/ssh/sshd_config.d/00-hardening.conf
PermitRootLogin no
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
MaxAuthTries 3
X11Forwarding no
```

OpenSSH memakai nilai **pertama** yang ia temukan untuk tiap opsi. Nama `00-` memastikan file ini dibaca sebelum file lain, misalnya `50-cloud-init.conf` di VPS yang sering menyalakan password.

```bash
sudo sshd -t
sudo systemctl restart ssh
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin) '
ssh lab 'echo login key ok'
ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password \
  deploy@localhost          # Permission denied (publickey)
```

> [!WARNING]
> Di VPS, biarkan satu sesi SSH tetap terbuka saat mengubah config SSH, dan uji login dari terminal baru. Kalau gagal, sesi lama masih bisa dipakai memperbaiki. Kalau kamu mengubah `Port`, jalankan `sudo systemctl daemon-reload` lalu `sudo systemctl restart ssh.socket`.

#### Langkah 11: Disk, mount, dan log rotation

```bash
df -h
df -i
sudo du -xh --max-depth=1 /var | sort -h | tail -n 5
lsblk
findmnt /
free -h
top                   # P urut CPU, M urut memori, q keluar
```

Latih mount tanpa menambah disk, memakai file sebagai disk virtual.

> [!WARNING]
> `mkfs` menghapus isi targetnya. Pastikan targetnya file lab, bukan device seperti `/dev/sda`.

```bash
truncate -s 200M ~/disk-lab.img
mkfs.ext4 -F ~/disk-lab.img
sudo mkdir -p /mnt/disk-lab
sudo mount -o loop ~/disk-lab.img /mnt/disk-lab
findmnt /mnt/disk-lab
df -h /mnt/disk-lab
sudo umount /mnt/disk-lab
rm ~/disk-lab.img
```

Mount seperti ini hilang saat reboot. Di VPS, mount permanen ditulis di `/etc/fstab` memakai UUID dari `sudo blkid`, lalu diuji dengan `sudo mount -a` sebelum reboot.

Log yang tidak dirotasi memenuhi disk. Buat contoh aturan logrotate.

```bash
sudo install -d -m 0755 /var/log/devops-lab
echo "baris uji" | sudo tee /var/log/devops-lab/app.log
sudo nano /etc/logrotate.d/devops-lab
```

```conf file=/etc/logrotate.d/devops-lab
/var/log/devops-lab/*.log {
    daily
    rotate 7
    compress
    delaycompress
    missingok
    notifempty
    create 0640 root adm
}
```

```bash
sudo logrotate --debug /etc/logrotate.d/devops-lab    # simulasi
sudo logrotate --force /etc/logrotate.d/devops-lab
ls -l /var/log/devops-lab
journalctl --disk-usage
```

journald punya batas sendiri. Kalau disk server kecil, buat folder `/etc/systemd/journald.conf.d`, isi file `size.conf` di dalamnya dengan `[Journal]` dan `SystemMaxUse=500M` pada dua baris, lalu restart `systemd-journald`.

#### Langkah 12: Dokumentasikan port, DNS, dan alur request

| Pertanyaan | Perintah |
|---|---|
| Apakah prosesnya hidup? | `systemctl status`, `ps aux`, `top` |
| Siapa memegang port 8080? | `sudo ss -ltnp`, `sudo lsof -iTCP:8080 -sTCP:LISTEN` |
| Apakah ia menjawab? | `curl -v` |
| Apakah DNS benar? | `dig +short` |
| Bagaimana jalur ke host itu? | `ping`, `ip route get`, `traceroute` |
| Apakah memori atau disk habis? | `free -h`, `df -h`, `df -i`, `du` |
| Kenapa gagal? | `journalctl -u NAMA -n 50` |

Isi file berikut dengan hasil pengamatanmu sendiri, lalu commit.

```markdown file=docs/network.md
# Port, DNS, dan alur request

## Port yang listen

| Port | Proses | Alamat listen | Boleh diakses dari |
|---|---|---|---|
| 22 | sshd (socket systemd) | 0.0.0.0, [::] | admin |
| 80 | nginx | 0.0.0.0, [::] | publik |
| 8080 | devops-api | [::] | mesin ini (dibatasi firewall) |

## DNS record

| Nama | Tipe | Nilai | TTL | Proxy |
|---|---|---|---|---|
| api.example.com | A | 203.0.113.10 | auto | ya/tidak |

## Alur request

browser -> DNS -> (Cloudflare) -> Nginx :443 -> 127.0.0.1:8080 -> PostgreSQL
```

### Uji gagal

**Port bentrok.** Rebut port 8080 dengan proses lain, lalu start service.

```bash
sudo systemctl stop devops-api
python3 -m http.server 8080 >/dev/null 2>&1 &
sudo systemctl start devops-api
systemctl status devops-api --no-pager        # activating (auto-restart)
journalctl -u devops-api -n 10 --no-pager     # address already in use
sudo lsof -iTCP:8080 -sTCP:LISTEN             # pelakunya
kill %1
sleep 5; systemctl is-active devops-api       # active lagi
```

`systemctl start` tampak berhasil karena binary-nya memang jalan, lalu mati saat membuka port. Kalau unit berakhir `failed` karena terlalu sering restart, jalankan `sudo systemctl reset-failed devops-api` lalu start lagi.

**SIGTERM dan SIGKILL.** `Restart=on-failure` menganggap `SIGTERM` sebagai berhenti normal.

```bash
sudo kill -TERM "$(systemctl show -p MainPID --value devops-api)"
sleep 3; systemctl is-active devops-api       # inactive
sudo systemctl start devops-api
sudo kill -KILL "$(systemctl show -p MainPID --value devops-api)"
sleep 3; systemctl is-active devops-api       # active, di-restart systemd
```

**Binary tidak bisa dieksekusi.** Jalankan `sudo chmod 0644 /usr/local/bin/devops-api` lalu `sudo systemctl restart devops-api`. Status menunjukkan `status=203/EXEC`. Perbaiki dengan `chmod 0755` dan restart.

**Disk terpakai oleh file yang sudah dihapus.** Ruang baru kembali setelah proses yang membukanya berhenti. `du` tidak melihat file itu, `lsof` melihatnya.

```bash
python3 -c 'import time; f=open("/tmp/besar.log","w")
f.write("x"*50_000_000); f.flush(); time.sleep(600)' &
sleep 2; rm /tmp/besar.log
sudo lsof +L1
kill %1
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `status=217/USER` | User di unit tidak ada | `useradd`, cek ejaan `User=` |
| `status=226/NAMESPACE` | Sandbox unit gagal diterapkan | Baca journal, nonaktifkan baris satu per satu |
| `Failed to load environment files` | Path `EnvironmentFile` salah | Buat file, `daemon-reload` |
| `/version` tetap `dev` | Nama di `-X` salah | Pakai `main.version` dan `main.commit` |
| `Permission denied (publickey)` | Key atau permission salah | `ssh -v`, cek `~/.ssh` 700, `authorized_keys` 600 |
| Password masih diterima | File lain dibaca lebih dulu | `sshd -T`, pakai prefix `00-` |
| `Missing privilege separation directory` | `sshd` belum pernah start | `sudo systemctl start ssh`, ulangi |

### Checklist

- [ ] Siapkan Ubuntu VM/WSL2 atau server lab.
- [ ] Buat user non-root dengan akses sudo seperlunya.
- [ ] Konfigurasikan SSH key dan verifikasi login key sebelum menonaktifkan password login.
- [ ] Konfigurasikan UFW dan hanya buka port yang dibutuhkan.
- [ ] Install Nginx dan periksa status dengan systemctl.
- [ ] Jalankan aplikasi Go sebagai systemd service.
- [ ] Troubleshoot service menggunakan journalctl, ss, curl, top, df, dan lsof.
- [ ] Dokumentasikan port, DNS record, dan alur request.
- [ ] `SIGTERM` menghentikan service dengan rapi, `SIGKILL` memicu restart.
- [ ] Log rotation diuji dengan `logrotate --force`.
- [ ] `scripts/healthcheck.sh` mengembalikan exit code yang benar.

Sebelum masuk Modul 2, bebaskan port 8080 dengan `sudo systemctl disable --now devops-api`.

### Referensi

- [Bash Reference Manual](https://www.gnu.org/software/bash/manual/bash.html)
- [systemd.service](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)
- [OpenSSH server di Ubuntu](https://documentation.ubuntu.com/server/how-to/security/openssh-server/)
- [Firewall di Ubuntu](https://documentation.ubuntu.com/server/how-to/security/firewalls/)
- [Jaringan di WSL](https://learn.microsoft.com/en-us/windows/wsl/networking)
- [Install Go](https://go.dev/doc/install)
- [Paket net/http](https://pkg.go.dev/net/http) dan [log/slog](https://pkg.go.dev/log/slog)
- [The Book of Secret Knowledge](https://github.com/trimstray/the-book-of-secret-knowledge)
- [Linux Upskill Challenge](https://linuxupskillchallenge.org/)
