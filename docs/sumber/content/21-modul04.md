## Modul 4: Infrastructure as Code (OpenTofu)

**Estimasi:** 6-8 hari (1-2 jam per hari). **Prasyarat:** Modul 2, dan `docker ps` berjalan tanpa `sudo` di WSL2 (Modul 0).

**Hasil akhir:** container dan network lab dibuat dari kode, satu module dipakai dua kali, resource buatan manual berhasil di-import, dan state tersimpan terenkripsi di PostgreSQL dengan locking.

### Kenapa modul ini

Server yang dikonfigurasi lewat klik dan perintah manual sulit dibangun ulang, dan tidak ada riwayat siapa mengubah apa. IaC menaruh definisi infrastructure di file yang bisa direview lewat pull request dan diterapkan berulang. OpenTofu mengelola lifecycle resource (buat, ubah, hapus). Konfigurasi OS di dalam server adalah tugas Ansible di Modul 5. OpenTofu berlisensi open-source, sedangkan Terraform memakai Business Source License. Bahasa HCL dan konsepnya sama.

Kamu berlatih dengan provider Docker lokal karena gratis, cepat, dan kesalahan tidak menimbulkan tagihan. Pola yang sama berlaku untuk provider cloud atau VPS yang punya API.

### Konsep inti

| Konsep | Arti |
|---|---|
| Provider | Plugin penghubung OpenTofu ke API (di sini Docker) |
| Resource | Objek yang dibuat dan dikelola OpenTofu |
| Data source | Membaca objek yang sudah ada tanpa mengelolanya |
| Variable dan output | Input dan hasil sebuah konfigurasi |
| Module | Folder konfigurasi yang bisa dipakai ulang |
| Dependency | Urutan antar resource, biasanya dari referensi |
| State | Catatan pemetaan kode ke objek nyata |

Saat kamu menulis `docker_image.nginx.image_id` di sebuah container, OpenTofu tahu image harus dibuat lebih dulu. `depends_on` hanya diperlukan untuk hubungan yang tidak terlihat dari referensi.

```text
 file .tf  ---> tofu plan <--- state ---> objek nyata (Docker API)
   (keinginan)       |        (catatan)        (kenyataan)
                     v
                 tofu apply  ---> mengubah objek dan memperbarui state
```

| Perintah | Fungsi |
|---|---|
| `tofu init` | Unduh provider dan module, siapkan backend |
| `tofu fmt` | Rapikan format file |
| `tofu validate` | Cek sintaks dan tipe tanpa menyentuh infrastructure |
| `tofu plan` | Tampilkan perubahan yang akan dilakukan |
| `tofu apply` | Jalankan perubahan |
| `tofu destroy` | Hapus semua resource yang ada di state |
| `tofu import` | Daftarkan objek yang sudah ada ke state |

State sering berisi nilai sensitif dalam bentuk teks polos. Perlakukan file state seperti file password. Struktur folder modul ini:

```text
infrastructure/tofu/
  .gitignore
  nginx/              satu container (langkah 2)
  modules/container/  module reusable
  lab/                network + dua container
  import/             latihan import
  remote/             remote state, locking, enkripsi
```

Setiap folder selain `modules/` adalah root module terpisah dengan state sendiri. Port 8080 sudah dipakai API di Compose, jadi lab OpenTofu memakai 8081 dan 8082.

### Tutorial langkah demi langkah

#### Langkah 1: Pasang OpenTofu

Pakai installer resmi. Baca script-nya sebelum menjalankan, karena script itu memakai `sudo`.

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://get.opentofu.org/install-opentofu.sh \
  -o install-opentofu.sh
less install-opentofu.sh
chmod +x install-opentofu.sh
./install-opentofu.sh --install-method deb
rm -f install-opentofu.sh
tofu version
```

Berhasil kalau `tofu version` menampilkan 1.13.x atau yang lebih baru. Provider Docker tidak dipasang manual: `tofu init` mengunduhnya sesuai blok `required_providers`.

Buat dulu aturan ignore supaya state tidak pernah ikut commit.

```text file=infrastructure/tofu/.gitignore
# Direktori kerja dan provider
.terraform/

# State, backup state, dan plan (bisa berisi secret)
*.tfstate
*.tfstate.*
*.tfplan
tfplan

# Nilai variabel lokal
*.tfvars
*.tfvars.json

# Log crash
crash.log
crash.*.log
```

File `.terraform.lock.hcl` sengaja tidak di-ignore. Commit file itu supaya semua orang dan CI memakai versi dan checksum provider yang sama.

#### Langkah 2: Container Nginx pertama

Contoh lama yang sering beredar menulis `ports { internal = 80; external = 8080 }`. HCL tidak mengenal `;` sebagai pemisah, jadi setiap argument harus di baris sendiri. Versi provider juga sudah naik ke `~> 4.0`. Perubahan yang memutus kompatibilitas dari 3.x kecil: atribut `check_duplicate` di `docker_network` dihapus, build image memakai buildx secara default, dan container yang berhenti kini muncul sebagai perubahan di `plan`.

```hcl file=infrastructure/tofu/nginx/main.tf
terraform {
  required_version = ">= 1.13.0"
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 4.0"
    }
  }
}

provider "docker" {
  host = "unix:///var/run/docker.sock"
}

resource "docker_image" "nginx" {
  name         = "nginx:1.30-alpine"
  keep_locally = true
}

resource "docker_container" "web" {
  name  = "devops-tofu-nginx"
  image = docker_image.nginx.image_id

  ports {
    internal = 80
    external = 8081
    ip       = "127.0.0.1"
  }
}
```

`ip = "127.0.0.1"` membuat port hanya terbuka untuk mesin kamu. `keep_locally` mencegah `destroy` menghapus image yang mungkin dipakai container lain.

```bash
cd ~/devops-learning/infrastructure/tofu/nginx
tofu init
tofu fmt -check
tofu validate
tofu plan -out=tfplan
tofu apply tfplan
docker ps --filter name=devops-tofu-nginx
curl -I http://127.0.0.1:8081
tofu destroy
```

`apply tfplan` menjalankan persis rencana yang sudah kamu baca, tanpa menghitung ulang. Berhasil kalau `curl` membalas `200 OK` sebelum `destroy`.

#### Langkah 3: Module reusable untuk container

Module adalah folder berisi `.tf` dengan variable sebagai input dan output sebagai hasil. Module wajib mendeklarasikan `required_providers` sendiri. Tanpa itu OpenTofu mencari `hashicorp/docker` yang tidak ada.

```hcl file=infrastructure/tofu/modules/container/versions.tf
terraform {
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 4.0"
    }
  }
}
```

```hcl file=infrastructure/tofu/modules/container/variables.tf
variable "name" {
  description = "Nama container, juga dipakai sebagai alias DNS"
  type        = string
}

variable "image" {
  description = "ID image (disarankan) atau nama image"
  type        = string
}

variable "networks" {
  description = "Nama network yang disambungkan"
  type        = list(string)
}

variable "ports" {
  description = "Port yang dipublish ke 127.0.0.1"
  type = list(object({
    internal = number
    external = number
  }))
  default = []
}

variable "env" {
  description = "Environment variable container"
  type        = map(string)
  default     = {}
}

variable "files" {
  description = "Peta path di dalam container ke isi file"
  type        = map(string)
  default     = {}
}

variable "memory_mb" {
  description = "Batas memori dalam MB"
  type        = number
  default     = 128
}
```

```hcl file=infrastructure/tofu/modules/container/main.tf
resource "docker_container" "this" {
  name    = var.name
  image   = var.image
  restart = "unless-stopped"

  # memory_swap disamakan dengan memory (tanpa swap). Kalau dikosongkan,
  # Docker mengisinya sendiri dan plan terus melaporkan perubahan.
  memory      = var.memory_mb
  memory_swap = var.memory_mb

  env = [for key, value in var.env : "${key}=${value}"]

  log_driver = "json-file"
  log_opts = {
    "max-size" = "10m"
    "max-file" = "3"
  }

  dynamic "networks_advanced" {
    for_each = var.networks
    content {
      name    = networks_advanced.value
      aliases = [var.name]
    }
  }

  dynamic "ports" {
    for_each = var.ports
    content {
      internal = ports.value.internal
      external = ports.value.external
      ip       = "127.0.0.1"
    }
  }

  dynamic "upload" {
    for_each = var.files
    content {
      file    = upload.key
      content = upload.value
    }
  }
}
```

```hcl file=infrastructure/tofu/modules/container/outputs.tf
output "name" {
  value = docker_container.this.name
}

output "id" {
  value = docker_container.this.id
}
```

`dynamic` membuat blok berulang sesuai isi variable, sehingga module yang sama melayani container dengan atau tanpa port.

#### Langkah 4: Network dan dua container dengan variables

Root module `lab/` membuat satu network, satu container `app` yang membalas teks, dan satu container `web` sebagai reverse proxy ke `app` lewat nama.

```hcl file=infrastructure/tofu/lab/versions.tf
terraform {
  required_version = ">= 1.13.0"
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 4.0"
    }
  }
}

provider "docker" {
  host = "unix:///var/run/docker.sock"
}
```

```hcl file=infrastructure/tofu/lab/variables.tf
variable "name_prefix" {
  description = "Awalan nama semua resource"
  type        = string
  default     = "devops-tofu"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.name_prefix))
    error_message = "name_prefix: 3-31 karakter huruf kecil, angka, atau minus."
  }
}

variable "image" {
  description = "Image untuk kedua container"
  type        = string
  default     = "nginx:1.30-alpine"
}

variable "web_port" {
  description = "Port host untuk reverse proxy (8080 sudah dipakai Compose)"
  type        = number
  default     = 8082

  validation {
    condition     = var.web_port >= 1024 && var.web_port != 8080
    error_message = "web_port harus 1024 ke atas dan bukan 8080."
  }
}

variable "demo_token" {
  description = "Contoh nilai sensitif untuk melihat isi state"
  type        = string
  default     = "GANTI_TOKEN"
  sensitive   = true
}
```

```hcl file=infrastructure/tofu/lab/main.tf
# Data source: membaca network bawaan tanpa mengelolanya.
data "docker_network" "default_bridge" {
  name = "bridge"
}

resource "docker_network" "app" {
  name = "${var.name_prefix}-net"
}

resource "docker_image" "nginx" {
  name         = var.image
  keep_locally = true
}

module "app" {
  source = "../modules/container"

  name     = "${var.name_prefix}-app"
  image    = docker_image.nginx.image_id
  networks = [docker_network.app.name]
  env      = { DEMO_TOKEN = var.demo_token }
  files = {
    "/etc/nginx/conf.d/default.conf" = file("${path.module}/templates/app.conf")
  }
}

module "web" {
  source = "../modules/container"

  name     = "${var.name_prefix}-web"
  image    = docker_image.nginx.image_id
  networks = [docker_network.app.name]
  ports    = [{ internal = 80, external = var.web_port }]
  files = {
    # Referensi module.app.name membuat "web" dibuat setelah "app".
    "/etc/nginx/conf.d/default.conf" = templatefile(
      "${path.module}/templates/proxy.conf.tftpl",
      { upstream = module.app.name }
    )
  }
}
```

```nginx file=infrastructure/tofu/lab/templates/app.conf
server {
    listen 80;

    location / {
        default_type text/plain;
        return 200 "halo dari container app ($hostname)\n";
    }
}
```

```nginx file=infrastructure/tofu/lab/templates/proxy.conf.tftpl
server {
    listen 80;
    # DNS bawaan Docker. Variabel memaksa Nginx resolve ulang nama upstream.
    resolver 127.0.0.11 valid=10s;

    location / {
        set $backend http://${upstream}:80;
        proxy_pass $backend;
        proxy_set_header Host $host;
    }
}
```

Di template `.tftpl`, `${upstream}` diisi OpenTofu, sedangkan `$backend` dan `$host` tanpa kurung kurawal dibiarkan untuk Nginx. Tanpa `resolver`, Nginx menyimpan IP `app` dari saat start dan proxy rusak kalau container `app` diganti.

```hcl file=infrastructure/tofu/lab/outputs.tf
output "web_url" {
  description = "URL reverse proxy"
  value       = "http://127.0.0.1:${var.web_port}"
}

output "containers" {
  value = [module.app.name, module.web.name]
}

output "default_bridge_driver" {
  value = data.docker_network.default_bridge.driver
}
```

```hcl file=infrastructure/tofu/lab/terraform.tfvars.example
# Salin menjadi terraform.tfvars (di-ignore Git) lalu sesuaikan.
name_prefix = "devops-tofu"
image       = "nginx:1.30-alpine"
web_port    = 8082
demo_token  = "GANTI_TOKEN"
```

```bash
cd ~/devops-learning/infrastructure/tofu/lab
cp terraform.tfvars.example terraform.tfvars
tofu init
tofu fmt -recursive -check ..
tofu validate
tofu apply
curl http://127.0.0.1:8082
tofu output
```

`curl` harus membalas teks dari container `app`, padahal kamu hanya mengakses `web`. Itu membuktikan keduanya terhubung lewat network dan DNS.

Nilai variable diambil dari default, `terraform.tfvars`, environment `TF_VAR_nama`, atau `-var`. Coba `tofu plan -var web_port=80` dan baca pesan validasinya.

#### Langkah 5: State, perubahan, dan drift

```bash
tofu state list
tofu state show module.web.docker_container.this
tofu plan -var web_port=8084
```

Rencana terakhir menandai container `web` `must be replaced`, karena port tidak bisa diubah pada container yang sudah ada. Baca bagian itu di setiap plan: mengganti database dengan cara yang sama berarti kehilangan data kalau volume tidak dipisah. Jangan apply rencana tersebut.

Drift adalah perbedaan antara state dan kenyataan akibat perubahan di luar OpenTofu. Buat drift, lalu perbaiki.

```bash
docker stop devops-tofu-web
tofu plan
tofu apply
docker rm -f devops-tofu-app
tofu plan -detailed-exitcode; echo "exit=$?"
tofu apply
curl http://127.0.0.1:8082
```

`-detailed-exitcode` mengembalikan 0 kalau tidak ada perubahan, 2 kalau ada, dan 1 kalau error. CI terjadwal bisa memakainya untuk mendeteksi drift. Kalau kenyataanlah yang benar, ubah kode agar cocok, atau pakai `tofu apply -refresh-only` untuk mencatat kondisi nyata ke state tanpa mengubah infrastructure.

Saat memindahkan resource ke module, alamatnya di state berubah dan OpenTofu akan menghapus lalu membuat ulang. Blok `moved` mencegahnya. Contoh ilustrasi:

```hcl
moved {
  from = docker_container.web
  to   = module.web.docker_container.this
}
```

Sekarang lihat nilai sensitif.

```bash
tofu plan -var demo_token=NILAI_BARU
grep -o 'DEMO_TOKEN=[A-Za-z_]*' terraform.tfstate
git check-ignore -v terraform.tfstate terraform.tfvars
```

`plan` menyamarkan nilai sebagai `(sensitive value)`, tetapi `grep` menemukannya polos di state. `sensitive = true` hanya menyembunyikan output CLI. Perintah terakhir harus menunjukkan bahwa kedua file di-ignore.

#### Langkah 6: Import resource yang sudah ada

Buat volume dan network secara manual untuk meniru resource lama yang belum dikelola kode.

```hcl file=infrastructure/tofu/import/main.tf
terraform {
  required_version = ">= 1.13.0"
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 4.0"
    }
  }
}

provider "docker" {
  host = "unix:///var/run/docker.sock"
}

# Cara 1: import block, ikut direview lewat plan.
import {
  to = docker_volume.manual
  id = "devops-manual-vol"
}

resource "docker_volume" "manual" {
  name = "devops-manual-vol"
}

# Cara 2: perintah tofu import, karena ID network baru diketahui saat runtime.
resource "docker_network" "manual" {
  name = "devops-manual-net"
}
```

```bash
docker volume create devops-manual-vol
docker network create devops-manual-net
cd ~/devops-learning/infrastructure/tofu/import
tofu init
tofu import docker_network.manual \
  "$(docker network inspect -f '{{.Id}}' devops-manual-net)"
tofu plan
tofu apply
tofu plan
```

Plan pertama harus berisi 1 import tanpa add atau destroy, dan plan terakhir `No changes`. Kalau plan menunjukkan `replace`, kodemu belum cocok dengan objek asli: sesuaikan argument sampai perubahan hilang sebelum apply. Import container lebih rumit karena provider tidak membaca balik semua atribut (misalnya `ports`), sehingga sering muncul rencana replace. `tofu plan -generate-config-out=generated.tf` bisa membuat draft kode untuk resource yang punya import block.

Setelah selesai, `tofu destroy` akan menghapus kedua objek karena sekarang dikelola. Untuk melepas dari state tanpa menghapus, pakai `tofu state rm docker_volume.manual`.

#### Langkah 7: Remote state dan locking

State lokal hanya ada di laptopmu. Tim butuh state bersama dan locking supaya dua `apply` tidak berjalan bersamaan. Backend `pg` memakai PostgreSQL dan advisory lock, sehingga bisa dilatih penuh di lokal. Latihan ini memakai `terraform_data` bawaan agar fokus ke state.

```hcl file=infrastructure/tofu/remote/main.tf
terraform {
  required_version = ">= 1.13.0"
}

variable "demo_revision" {
  type    = number
  default = 1
}

variable "demo_secret" {
  type      = string
  default   = "GANTI_SECRET_DEMO"
  sensitive = true
}

resource "terraform_data" "demo" {
  input = {
    revision = var.demo_revision
    secret   = var.demo_secret
  }
}

output "revision" {
  value = var.demo_revision
}
```

```yaml file=infrastructure/tofu/remote/state-db.compose.yaml
name: tofu-state

services:
  state-db:
    image: postgres:18-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: tofu
      POSTGRES_DB: tofu_state
      POSTGRES_PASSWORD: ${TOFU_STATE_PASSWORD:?Muat dulu file env state}
    ports:
      - "127.0.0.1:5433:5432"
    volumes:
      - state-data:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U tofu -d tofu_state"]
      interval: 5s
      timeout: 3s
      retries: 10

volumes:
  state-data:
```

```hcl file=infrastructure/tofu/remote/backend.tf.example
# Salin menjadi backend.tf untuk memindahkan state ke PostgreSQL.
# Koneksi dibaca dari PG_CONN_STR, PGUSER, dan PGPASSWORD.
terraform {
  backend "pg" {}
}
```

Mulai dengan state lokal.

```bash
cd ~/devops-learning/infrastructure/tofu/remote
tofu init
tofu apply
grep -c 'GANTI_SECRET_DEMO' terraform.tfstate
```

Simpan kredensial di luar repo, lalu jalankan database state.

```bash
f=~/.config/devops-lab/tofu-state.env
if [ ! -f "$f" ]; then
  mkdir -p "$(dirname "$f")"
  PASS=$(openssl rand -hex 24)
  (umask 077; cat > "$f" <<EOF
TOFU_STATE_PASSWORD=$PASS
PGUSER=tofu
PGPASSWORD=$PASS
PG_CONN_STR='postgres://127.0.0.1:5433/tofu_state?sslmode=disable'
EOF
  )
fi
set -a; . "$f"; set +a
docker compose -f state-db.compose.yaml up -d --wait
```

Pindahkan state ke backend baru. Jawab `yes` saat ditanya apakah state lama disalin.

```bash
cp backend.tf.example backend.tf
tofu init -migrate-state
tofu state list
docker compose -f state-db.compose.yaml exec state-db psql -U tofu -d tofu_state \
  -c "select name, left(data, 60) from terraform_remote_state.states"
```

> [!WARNING]
> Setelah memastikan state ada di database, hapus salinan lokal yang masih berisi secret polos: `rm -f terraform.tfstate terraform.tfstate.backup`.

Uji locking dengan dua terminal. Di terminal pertama jalankan perintah ini dan biarkan menunggu di prompt `Enter a value`.

```bash
tofu apply -var demo_revision=2
```

Di terminal kedua:

```bash
cd ~/devops-learning/infrastructure/tofu/remote
set -a; . ~/.config/devops-lab/tofu-state.env; set +a
tofu plan
tofu plan -lock-timeout=60s
```

`plan` pertama gagal dengan `Error acquiring the state lock`. Yang kedua menunggu sampai kamu menjawab di terminal pertama. Lock `pg` lepas sendiri saat koneksi putus, sehingga backend ini tidak mendukung `force-unlock`. Jangan pakai `-lock=false` untuk mengakali lock.

Alternatif tanpa server database adalah backend `s3` dengan `use_lockfile = true` ke storage S3-compatible. Pastikan penyedianya mendukung conditional write sebelum mengandalkan locking-nya.

#### Langkah 8: Enkripsi state

OpenTofu bisa mengenkripsi state dan plan di sisi client, sehingga database hanya melihat ciphertext. Karena state sudah ada dalam bentuk polos, konfigurasi migrasi memakai `fallback` ke metode `unencrypted`.

```hcl file=infrastructure/tofu/remote/encryption.tf.example
# Salin menjadi encryption.tf untuk mengenkripsi state dan plan.
variable "state_passphrase" {
  type      = string
  sensitive = true
}

terraform {
  encryption {
    key_provider "pbkdf2" "main" {
      passphrase = var.state_passphrase
    }

    method "aes_gcm" "main" {
      keys = key_provider.pbkdf2.main
    }

    # Hanya untuk migrasi: izinkan membaca data lama yang belum terenkripsi.
    method "unencrypted" "migrate" {}

    state {
      method = method.aes_gcm.main
      fallback {
        method = method.unencrypted.migrate
      }
    }

    plan {
      method = method.aes_gcm.main
      fallback {
        method = method.unencrypted.migrate
      }
    }
  }
}
```

Passphrase minimal 16 karakter. Di lab simpan di file di luar repo, di tim simpan di secret manager.

```bash
p=~/.config/devops-lab/tofu-passphrase
[ -f "$p" ] || (umask 077; openssl rand -base64 32 > "$p")
export TF_VAR_state_passphrase="$(cat "$p")"
cp encryption.tf.example encryption.tf
tofu apply
docker compose -f state-db.compose.yaml exec state-db psql -U tofu -d tofu_state \
  -c "select name, left(data, 60) from terraform_remote_state.states"
```

Berhasil kalau kolom `data` tidak lagi memperlihatkan `resources` polos dan memuat metadata enkripsi. Setelah itu hapus kedua blok `fallback` dan blok `method "unencrypted"`, lalu tambahkan `enforced = true` supaya OpenTofu menolak menulis atau membaca data polos. Bentuk akhirnya:

```hcl
    state {
      method   = method.aes_gcm.main
      enforced = true
    }

    plan {
      method   = method.aes_gcm.main
      enforced = true
    }
```

> [!WARNING]
> Kalau passphrase hilang, state tidak bisa dibuka lagi. Simpan cadangannya terpisah dari backup state.

Backup state lewat `pg_dump`, yang menyimpan data tetap terenkripsi. `tofu state pull` sebaliknya mencetak state polos, jadi jangan simpan hasilnya sembarangan.

```bash
(umask 077; docker compose -f state-db.compose.yaml exec -T state-db \
  pg_dump -U tofu tofu_state > ~/tofu-state-$(date +%F).sql)
```

Bersihkan lab setelah selesai. Urutannya penting: destroy dulu selagi state masih bisa dibaca.

```bash
tofu destroy
docker compose -f state-db.compose.yaml down -v
rm backend.tf encryption.tf
rm -rf .terraform
cd ../lab && tofu destroy
```

> [!WARNING]
> `down -v` menghapus database state. Di luar lab, kehilangan state berarti OpenTofu tidak lagi tahu resource mana yang ia kelola.

### Uji gagal

Tambahkan container bernama sama dengan yang dikelola kode, lalu apply.

```bash
cd ~/devops-learning/infrastructure/tofu/lab
tofu destroy
docker run -d --name devops-tofu-web nginx:1.30-alpine
tofu apply
```

Apply gagal dengan konflik nama, tetapi resource lain sudah terlanjur dibuat dan tercatat di state. OpenTofu tidak melakukan rollback otomatis. Hapus container liar, lalu apply lagi: hanya resource yang belum ada yang dibuat.

```bash
docker rm -f devops-tofu-web
tofu plan
tofu apply
tofu destroy
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `permission denied` pada docker.sock | User belum di grup `docker` | `sudo usermod -aG docker $USER`, login ulang |
| Provider `hashicorp/docker` tidak ditemukan | Module tanpa `required_providers` | Tambahkan `versions.tf` di module |
| `port is already allocated` | Port host sudah dipakai | Ganti `web_port` atau hentikan pemakainya |
| `Error acquiring the state lock` | Proses lain memegang lock | Tunggu atau hentikan proses itu |
| `connection refused` saat init | Database state belum jalan | `docker compose ... up -d --wait` |
| Gagal dekripsi state | Passphrase salah atau tidak diset | Export `TF_VAR_state_passphrase` yang benar |
| `Backend initialization required` | Konfigurasi backend berubah | `tofu init -migrate-state` |

### Checklist

- [ ] Pahami provider, resource, data source, variables, outputs, modules, dependencies.
- [ ] Pahami lifecycle: init, fmt, validate, plan, apply, destroy, import.
- [ ] Install OpenTofu dan Docker provider.
- [ ] Buat container Nginx melalui code.
- [ ] Buat Docker network dan dua container yang saling terhubung.
- [ ] Gunakan variables untuk image, port, dan nama resource.
- [ ] Buat module reusable untuk container.
- [ ] Pelajari perubahan state dan drift.
- [ ] Import resource yang sudah ada ke state (di lab).
- [ ] Pelajari remote state dan locking sebelum kerja tim.
- [ ] Pastikan state/secret tidak masuk Git.
- [ ] Enkripsi state dan simpan passphrase terpisah.
- [ ] Buat backup state dan tahu cara memulihkannya.

### Referensi

- [OpenTofu Docs](https://opentofu.org/docs/)
- [OpenTofu: state encryption](https://opentofu.org/docs/language/state/encryption/)
- [OpenTofu: backend pg](https://opentofu.org/docs/language/settings/backends/pg/)
- [OpenTofu: import](https://opentofu.org/docs/language/import/)
- [Docker Provider di GitHub](https://github.com/kreuzwerker/terraform-provider-docker)
- [Terraform Tutorials](https://developer.hashicorp.com/terraform/tutorials)
- [Terraform Guides di GitHub](https://github.com/hashicorp/terraform-guides)
