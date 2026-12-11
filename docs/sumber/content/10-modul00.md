## Modul 0: Menyiapkan lab (WSL2, Docker, Git, GitHub)

**Estimasi:** 3-4 jam. **Prasyarat:** Windows 11 dengan virtualisasi aktif, hak administrator, dan akun GitHub.

**Hasil akhir:** Ubuntu 26.04 berjalan di WSL2 dengan systemd, `docker run hello-world` berhasil dari dalam Ubuntu, dan repo `devops-learning` ada di GitHub dengan satu pull request yang sudah di-merge.

### Kenapa modul ini

Modul berikutnya menganggap kamu bekerja di shell Linux. Server production, runner CI, dan container semuanya memakai Linux. Kalau lab-mu juga Linux, perintah yang berhasil di laptop punya peluang besar berhasil di server. WSL2 memberimu kernel Linux asli tanpa dual boot.

### Konsep inti

```text
Windows 11
├── PowerShell, browser, editor
└── WSL2 (satu VM ringan: satu kernel, satu network namespace)
    ├── Ubuntu-26.04     <- kamu bekerja di sini, repo ada di ~/devops-learning
    └── docker-desktop   <- Docker Engine milik Docker Desktop
                            (CLI dan socket tersedia di Ubuntu-26.04)
```

Semua distro WSL2 berbagi kernel dan network namespace, tetapi masing-masing punya filesystem, user, dan proses sendiri. Akibatnya, dua distro tidak bisa memakai port yang sama pada saat bersamaan.

| Lokasi di Ubuntu | Isi | Pakai untuk |
|---|---|---|
| `/home/USER` (`~`) | Filesystem Linux | Semua repo dan data lab |
| `/mnt/c` | Drive C: milik Windows | Tukar file sesekali |

Simpan repo di `~`. Akses file lewat `/mnt/c` jauh lebih lambat, dan permission Linux seperti `chmod 600` tidak berperilaku sama di sana.

| Istilah Git | Arti |
|---|---|
| Working tree | File yang sedang kamu edit |
| Staging area | Perubahan yang kamu pilih untuk commit berikutnya |
| Commit | Snapshot dengan pesan dan hash unik |
| Branch | Penunjuk ke satu rangkaian commit |
| Remote | Salinan repo di server, di sini GitHub |
| Pull request | Usulan merge yang bisa direview dan diperiksa CI |

### Tutorial langkah demi langkah

#### Langkah 1: Pasang Ubuntu 26.04 di WSL2

Buka PowerShell. Kalau kamu sudah memakai Docker Desktop, WSL biasanya sudah terpasang, jadi perbarui dulu lalu tambahkan distro baru.

```powershell
wsl --update
wsl --version
wsl --list --online
wsl --install -d Ubuntu-26.04
```

Kalau WSL belum pernah dipasang, jalankan `wsl --install -d Ubuntu-26.04` di PowerShell sebagai administrator, lalu restart Windows. Saat pertama dibuka, Ubuntu meminta username dan password Linux. Password ini dipakai oleh `sudo` dan terpisah dari password Windows.

```powershell
wsl --list --verbose
wsl --set-default Ubuntu-26.04
```

Kolom `VERSION` harus `2`. Kalau masih `1`, jalankan `wsl --set-version Ubuntu-26.04 2`.

> [!TIP]
> Secara default WSL2 memakai paling banyak setengah RAM Windows. Modul Kubernetes dan observability butuh memori cukup besar. Kalau perlu, buat file `.wslconfig` di folder `%UserProfile%` berisi `[wsl2]` dan `memory=8GB` pada dua baris terpisah, sesuaikan dengan RAM laptopmu, lalu jalankan `wsl --shutdown`.

#### Langkah 2: Pastikan systemd aktif

systemd adalah proses pertama (PID 1) yang menjalankan dan mengawasi service. Modul 1 bergantung padanya.

```bash
head -n 3 /etc/os-release
ps -p 1 -o comm=
systemctl is-system-running
```

Baris kedua harus mencetak `systemd`. Perintah terakhir mencetak `running` atau `degraded`. `degraded` berarti ada unit yang gagal, dan `systemctl --failed` menunjukkan yang mana.

Kalau PID 1 bukan systemd, tambahkan bagian berikut ke `/etc/wsl.conf` dengan `sudo nano /etc/wsl.conf` tanpa menghapus isi lain. Setelah itu jalankan `wsl --shutdown` di PowerShell dan buka Ubuntu lagi.

```ini
[boot]
systemd=true
```

> [!NOTE]
> Service systemd tidak menahan distro WSL tetap hidup. Setelah semua terminal ditutup, WSL bisa mematikan distro beserta service-nya. Di VPS hal ini tidak terjadi.

#### Langkah 3: Perbarui sistem dan pasang tool dasar

```bash
sudo apt update
sudo apt full-upgrade -y
sudo apt install -y git curl ca-certificates openssl jq unzip rsync make \
  openssh-client bind9-dnsutils lsof traceroute netcat-openbsd iputils-ping
```

Tool lain seperti OpenTofu, Ansible, dan kind dipasang di modul masing-masing, supaya kamu tahu masalah apa yang diselesaikannya saat memasang.

> [!NOTE]
> Ubuntu 26.04 memakai `sudo-rs` dan coreutils versi Rust secara default. Kalau sebuah script lama berperilaku beda, versi GNU masih tersedia dengan prefix `gnu`, misalnya `gnuls`.

#### Langkah 4: Siapkan Docker

Pilih **satu** cara. Dua Docker Engine yang aktif bersamaan membuat CLI bisa tersambung ke daemon yang salah, sehingga image dan container terlihat "hilang".

**Jalur utama: Docker Desktop dengan integrasi WSL.** Kamu sudah punya Docker Desktop, jadi pakai ini.

1. Buka Docker Desktop, masuk ke Settings > General, dan pastikan "Use the WSL 2 based engine" aktif.
2. Masuk ke Settings > Resources > WSL Integration.
3. Aktifkan toggle untuk `Ubuntu-26.04`, lalu klik Apply.
4. Tutup terminal Ubuntu dan buka yang baru.

```bash
docker version
docker compose version
docker run --rm hello-world
```

`docker version` harus menampilkan bagian `Client` dan `Server`. Kalau `Server` tidak muncul, CLI tidak bisa menghubungi daemon.

> [!NOTE]
> Docker Desktop gratis untuk pemakaian pribadi, pendidikan, open source non-komersial, dan perusahaan dengan kurang dari 250 karyawan serta pendapatan di bawah 10 juta USD per tahun. Di luar itu perlu langganan berbayar.

**Alternatif: Docker Engine di dalam Ubuntu.** Pakai cara ini kalau kamu tidak memakai Docker Desktop. Matikan dulu toggle integrasi untuk `Ubuntu-26.04`. Perintah yang sama dipakai di VPS pada Modul 3.

```bash
sudo apt update
sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

Jalankan `wsl --shutdown` di PowerShell (atau logout lalu login di VPS) supaya keanggotaan group berlaku, kemudian uji dengan `docker run --rm hello-world`.

> [!WARNING]
> Anggota group `docker` setara dengan root, karena bisa me-mount `/` milik host ke dalam container. Tambahkan hanya user yang memang boleh memegang root.

#### Langkah 5: Konfigurasi Git

Email di commit tersimpan permanen di history. Pakai alamat noreply dari GitHub (Settings > Emails, aktifkan "Keep my email addresses private") supaya email pribadimu tidak ikut tersebar.

```bash
git config --global user.name "NAMA_KAMU"
git config --global user.email "GITHUB_ID+GITHUB_USER@users.noreply.github.com"
git config --global init.defaultBranch main
git config --global pull.ff only
git config --global core.autocrlf input
git config --global --list
```

`pull.ff only` membuat `git pull` berhenti kalau branch lokal dan remote bercabang, sehingga kamu memutuskan sendiri cara menggabungkannya.

#### Langkah 6: SSH key dan login GitHub

SSH memakai pasangan kunci. Private key tetap di laptop, public key kamu daftarkan ke GitHub. Isi passphrase saat diminta, supaya file kunci yang tercuri tidak langsung bisa dipakai.

```bash
ssh-keygen -t ed25519 -C "wsl-devops-github" -f ~/.ssh/id_ed25519
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519
```

Pasang GitHub CLI (`gh`) dari repository resminya, karena paket bawaan Ubuntu lebih lama.

```bash
sudo mkdir -p -m 755 /etc/apt/keyrings
curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg |
  sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture)" \
  "signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg]" \
  "https://cli.github.com/packages stable main" |
  sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
sudo apt update
sudo apt install -y gh
```

```bash
gh auth login --hostname github.com --git-protocol ssh --web
```

Saat ditanya, pilih untuk meng-upload `~/.ssh/id_ed25519.pub`. Salin kode yang tampil, buka URL yang dicetak di browser Windows, lalu setujui. Kalau lebih suka manual, salin isi `cat ~/.ssh/id_ed25519.pub` ke GitHub Settings > SSH and GPG keys > New SSH key.

```bash
ssh -T git@github.com
```

Pada koneksi pertama, SSH menampilkan fingerprint server. Bandingkan dengan fingerprint Ed25519 resmi GitHub sebelum menjawab `yes`: `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`. Hasil yang benar berbentuk seperti ini (contoh):

```text
Hi GITHUB_USER! You've successfully authenticated,
but GitHub does not provide shell access.
```

#### Langkah 7: Buat repo devops-learning

Buat struktur folder yang akan diisi modul demi modul. Git tidak melacak folder kosong, jadi tiap folder diberi file `.gitkeep`.

```bash
mkdir -p ~/devops-learning && cd ~/devops-learning
for d in app/backend docker infrastructure/tofu ansible .github/workflows \
  kubernetes helm scripts docs; do
  mkdir -p "$d" && touch "$d/.gitkeep"
done
printf '# devops-learning\n\nLab belajar DevOps.\n' > README.md
```

`.gitignore` harus ada **sebelum** commit pertama. File yang sudah masuk history tetap bisa dibaca walaupun kemudian dihapus.

```gitignore file=.gitignore
# Secret dan konfigurasi lokal
.env
.env.*
!.env.example
*.pem
*.key
*.agekey
keys.txt
*.kubeconfig
kubeconfig

# OpenTofu / Terraform (.terraform.lock.hcl tetap di-commit)
.terraform/
*.tfstate
*.tfstate.*
*.tfvars
*.tfplan

# Ansible
*.retry
.vault_pass*

# Hasil build
bin/
*.test
coverage.out

# Data operasional
backups/
*.dump
deploy.log
.deploy.lock
```

`.gitattributes` memaksa akhir baris LF. Script shell dengan akhir baris Windows (CRLF) gagal dijalankan dengan pesan `bad interpreter`.

```text file=.gitattributes
* text=auto eol=lf
```

```bash
git init
git add .
git status
git commit -m "chore: struktur awal repo lab"
gh repo create devops-learning --private --source=. --remote=origin --push
```

Baca output `git status` sebelum commit. Pastikan tidak ada file berisi password, token, atau private key.

> [!TIP]
> Jangan menulis pola `server` tanpa path di `.gitignore` untuk membuang binary. Pola itu juga membuang folder `cmd/server/`.

#### Langkah 8: Latih alur branch dan pull request

Walaupun kamu bekerja sendiri, pull request memberimu tempat membaca ulang diff. Mulai Modul 6, CI juga berjalan di setiap pull request.

```bash
git switch -c docs/catatan-lab
printf '# Lab\n\nUbuntu 26.04 di WSL2, Docker, GitHub CLI.\n' > docs/lab.md
git add docs/lab.md
git commit -m "docs: catat setup lab"
git push -u origin docs/catatan-lab
gh pr create --fill
gh pr diff
gh pr merge --squash --delete-branch
git switch main
git pull
git log --oneline -n 3
```

`--squash` menggabungkan semua commit di branch menjadi satu commit di `main`, sehingga history tetap mudah dibaca dan di-revert. Kalau kamu memakai VS Code, pasang ekstensi WSL lalu jalankan `code .` dari folder repo.

### Uji gagal

**Daemon Docker mati.** Keluar dari Docker Desktop (Quit), lalu jalankan `docker ps`. Kamu akan melihat error tidak bisa tersambung ke daemon, atau `docker: command not found`. Jalankan Docker Desktop lagi dan ulangi. Kebiasaan yang perlu dibentuk: saat Docker bermasalah, cek `docker version` dan lihat apakah bagian `Server` ada.

**Private key terlalu terbuka.** SSH menolak kunci yang bisa dibaca user lain.

```bash
chmod 644 ~/.ssh/id_ed25519
ssh -o IdentityAgent=none -T git@github.com   # UNPROTECTED PRIVATE KEY FILE
chmod 600 ~/.ssh/id_ed25519
ssh -T git@github.com
```

**Secret hampir ter-commit.** Buktikan `.gitignore` bekerja dan cari tahu aturan mana yang berlaku.

```bash
cd ~/devops-learning
echo 'POSTGRES_PASSWORD=GANTI_PASSWORD' > .env
git status --short            # .env tidak muncul
git check-ignore -v .env      # menunjukkan file dan baris aturan
rm .env
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| Unduhan distro macet di 0% | Masalah Microsoft Store | Tambahkan `--web-download` |
| Error `0x80370102` | Virtualisasi mati | Aktifkan di BIOS dan fitur Virtual Machine Platform |
| `docker: command not found` | Integrasi WSL mati | Aktifkan toggle distro, buka terminal baru |
| `permission denied` di `docker.sock` | User belum di group `docker` | `usermod -aG docker`, lalu `wsl --shutdown` |
| `Permission denied (publickey)` | Key belum terdaftar atau dimuat | `ssh-add`, cek halaman SSH keys GitHub |
| `bad interpreter: ^M` | Akhir baris CRLF | Pakai `.gitattributes`, simpan ulang sebagai LF |
| Git lambat, semua file berubah | Repo ada di `/mnt/c` | Clone ulang ke `~` |

### Checklist

- [ ] Pastikan Ubuntu tersedia melalui WSL2 atau VM.
- [ ] `ps -p 1 -o comm=` mencetak `systemd`.
- [ ] Install Docker Engine dan Docker Compose; verifikasi `docker run hello-world`.
- [ ] Hanya satu cara Docker yang aktif (Desktop atau Engine di WSL).
- [ ] Git memakai email noreply dan branch default `main`.
- [ ] `ssh -T git@github.com` berhasil dan fingerprint server sudah dicocokkan.
- [ ] Buat repository GitHub bernama devops-learning.
- [ ] `.gitignore` menolak `.env`, state, dan private key.
- [ ] Satu pull request sudah dibuat dan di-merge.

### Referensi

- [Install WSL (Microsoft Learn)](https://learn.microsoft.com/en-us/windows/wsl/install)
- [systemd di WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd)
- [Docker Desktop dengan WSL 2](https://docs.docker.com/desktop/features/wsl/)
- [Install Docker Engine di Ubuntu](https://docs.docker.com/engine/install/ubuntu/)
- [Connecting to GitHub with SSH](https://docs.github.com/en/authentication/connecting-to-github-with-ssh)
- [GitHub SSH key fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)
- [Pro Git](https://git-scm.com/book/en/v2)
- [GitHub CLI manual](https://cli.github.com/manual/)
