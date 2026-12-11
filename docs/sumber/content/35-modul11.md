## Modul 11: K3s di VPS

**Estimasi:** 8-12 jam. **Prasyarat:** Modul 1, 3, 9, 10. Image `devops-api` sudah ada di GHCR (Modul 6) untuk jalur VPS.
**Hasil akhir:** `devops-api` berjalan di K3s, diakses lewat HTTPS pada domainmu dengan sertifikat Let's Encrypt, API Kubernetes tidak terbuka ke internet, datastore K3s punya backup, dan kamu sudah membuktikan aplikasi pulih setelah VPS di-restart. Tanpa VPS, hasil yang sama kamu capai di k3d dengan sertifikat self-signed.

### Kenapa modul ini

kind bagus untuk belajar objek Kubernetes, tetapi ia tidak punya IP publik, DNS, sertifikat asli, reboot server, atau disk yang bisa penuh. Modul ini memindahkan chart dari Modul 10 ke server yang hidup terus, sehingga kamu menghadapi hal yang biasa kamu urus di VPS: firewall, akses admin, TLS, backup, dan pemulihan.

K3s dipilih karena satu binary sudah membawa komponen yang di cluster lain harus kamu pasang sendiri, dengan kebutuhan resource yang masuk akal untuk satu VPS.

> [!WARNING]
> Satu node K3s bukan high availability. Kalau VPS mati, semua layanan mati. Anggap ini lab mirip production, dan tulis keterbatasan itu di dokumentasi arsitekturmu.

### Konsep inti

#### Yang dibawa K3s

| Komponen | Fungsi | Catatan |
|---|---|---|
| containerd | Container runtime | Terpisah dari Docker |
| Flannel | Jaringan Pod (10.42.0.0/16) | VXLAN, port 8472/UDP |
| CoreDNS | DNS internal | Service di 10.43.0.0/16 |
| Traefik | Ingress controller | Port 80 dan 443 |
| ServiceLB | `LoadBalancer` tanpa cloud | Memakai port node |
| local-path | StorageClass default | Data di disk node |
| SQLite | Datastore cluster | Pengganti etcd pada 1 server |
| kube-router netpol | Menegakkan NetworkPolicy | Dipakai di Modul 14 |

K3s v1.37.3+k3s1 membawa Traefik 3.7.19 (chart 42.4.1). Di kind kamu memasang Traefik sendiri lewat Helm, jadi versinya bisa berbeda. Objek `Ingress` dengan `ingressClassName: traefik` tetap sama.

#### Alur request dan akses admin

```text
Browser ──HTTPS 443──> VPS_IP ──> ServiceLB ──> Traefik ──> Service ──> Pod API
                                                                          │
                                                                          v
                                                                    Pod postgres

Laptop ──SSH 22──> VPS ──> 127.0.0.1:6443 (API Kubernetes)
Internet ──> VPS_IP:6443   ditolak firewall
```

API server adalah pintu dengan hak penuh atas cluster. Kamu tidak membukanya ke internet. Laptopmu mencapainya lewat SSH tunnel, sehingga satu-satunya pintu admin dari luar adalah SSH dengan key.

#### Yang berbeda dari kind

| Hal | kind | K3s di VPS |
|---|---|---|
| Image lokal | `kind load docker-image` | Pull dari GHCR |
| Ingress | Traefik dipasang manual | Traefik bawaan |
| StorageClass default | `standard` | `local-path` |
| TLS | Tidak ada | cert-manager |

### Tutorial langkah demi langkah

#### Langkah 1: Pilih jalur

Ada dua jalur. Jalur **VPS** mengerjakan semua langkah kecuali Langkah 2. Jalur **lokal** mengerjakan Langkah 2, lalu melompat ke Langkah 9 dan seterusnya, dan melewati langkah bertanda **(VPS)**.

Di seluruh modul, ganti `VPS_IP` dengan IP publik VPS, `api.example.com` dengan subdomain milikmu, dan `GITHUB_USER` dengan username GitHub dalam huruf kecil. Semua pekerjaan admin di VPS memakai user `ops` yang punya sudo (Modul 3). Jangan memakai `deploy`, karena Modul 3 sengaja membuatnya tanpa sudo penuh.

#### Langkah 2: Jalur lokal dengan k3d

k3d menjalankan K3s di dalam container Docker. Kamu mendapat Traefik, ServiceLB, local-path, dan HelmChartConfig yang sama dengan K3s di VPS. Yang tidak bisa dilatih: systemd, firewall, DNS publik, dan reboot server sungguhan.

```bash
curl -s https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | TAG=v5.9.0 bash

k3d cluster create devops-k3s \
  --image rancher/k3s:v1.37.3-k3s1 \
  --api-port 127.0.0.1:6445 \
  -p "127.0.0.1:8081:80@loadbalancer" \
  -p "127.0.0.1:8443:443@loadbalancer"

kubectl config use-context k3d-devops-k3s
kubectl get nodes
kubectl -n kube-system get pods
k3d image import devops-api:dev -c devops-k3s
```

Port 8081 dan 8443 dipakai supaya tidak bertabrakan dengan cluster kind yang memegang 80 dan 443. Berhasil bila node berstatus `Ready` dan Pod `traefik` serta `svclb-traefik` berjalan.

Kalau ingin latihan yang lebih dekat ke VPS, buat VM Ubuntu Server 26.04 (misalnya dengan VirtualBox), lalu kerjakan jalur VPS dengan IP VM. Tanpa IP publik, sertifikat asli hanya bisa diterbitkan lewat DNS-01 (Langkah 12).

#### Langkah 3: Cek kapasitas (VPS)

Dokumentasi K3s menetapkan minimum 2 core dan 2 GB RAM untuk server, **di luar** workload kamu. Kalau bisa memilih, ambil 4 GB, dan pasang stack monitoring Modul 12 di lab lokal saja.

Pastikan dulu user `ops` ada. VPS yang sudah dipakai di Modul 3 sudah memilikinya. Di VPS baru, login sebagai `root` dengan key dari penyedia, lalu buat user itu:

```bash
# di VPS, sebagai root, hanya bila ops belum ada
adduser ops
usermod -aG sudo ops
install -d -m 700 -o ops -g ops /home/ops/.ssh
install -m 600 -o ops -g ops /root/.ssh/authorized_keys /home/ops/.ssh/
```

Kalau penyedia sudah memberi user dengan sudo, atau kamu sudah menjalankan `bootstrap.yml` Modul 5 (yang memberi `deploy` sudo), pakai user itu di setiap tempat yang menyebut `ops`.

```bash
ssh ops@VPS_IP
nproc
free -h
df -h /
uname -m
. /etc/os-release && echo "$PRETTY_NAME"
sudo ss -lntp
```

Yang kamu cari: sisa disk cukup untuk image dan volume (disk penuh membuat kubelet mengusir Pod), arsitektur sesuai image yang dibangun CI (`x86_64` untuk image `linux/amd64`), dan daftar proses yang sudah memakai port 80 atau 443.

#### Langkah 4: Hardening SSH (VPS)

Lakukan ini **sebelum** ada cluster yang bisa diserang. Pastikan dulu `ssh ops@VPS_IP` dengan key berhasil dari terminal kedua (Modul 1). Jangan tutup sesi lama sampai verifikasi selesai.

Pasang file `/etc/ssh/sshd_config.d/00-hardening.conf` yang sama dengan Modul 1 Langkah 10. Nama file diawali `00-` karena sshd memakai nilai **pertama** yang ia baca, sedangkan image cloud sering membawa file lain yang menyalakan login password.

```bash
sudo sshd -t && sudo systemctl restart ssh
sudo sshd -T | grep -Ei 'passwordauth|permitrootlogin|allowtcpforwarding'
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y unattended-upgrades age
```

Berhasil bila hasilnya `passwordauthentication no` dan `permitrootlogin no`. `allowtcpforwarding` harus `yes`, karena tunnel di Langkah 8 membutuhkannya.

#### Langkah 5: Firewall (VPS)

Buka SSH, HTTP, dan HTTPS. Tambahkan dua aturan yang diminta dokumentasi K3s agar Pod bisa menghubungi API server dan layanan di node.

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow from 10.42.0.0/16 to any   # Pod
sudo ufw allow from 10.43.0.0/16 to any   # Service
sudo ufw enable
sudo ufw status verbose
```

Contoh di dokumentasi K3s juga membuka `6443/tcp`. Aturan itu diperlukan bila ada node agent atau `kubectl` yang menyambung langsung. Di sini hanya ada satu node dan aksesmu lewat SSH, jadi port itu tetap tertutup.

| Port | Dipakai untuk | Dibuka ke internet |
|---|---|---|
| 22/tcp | SSH | Ya |
| 80, 443/tcp | Traefik | Ya |
| 6443/tcp | API Kubernetes | Tidak |
| 10250/tcp | Kubelet | Tidak |
| 8472/udp | Flannel VXLAN | Tidak |
| 30000-32767 | NodePort | Tidak |

> [!WARNING]
> UFW tidak menyaring semua trafik cluster. NodePort, `hostPort`, dan ServiceLB bekerja lewat DNAT iptables, sehingga paketnya tidak melewati aturan INPUT milik UFW. Pasang juga firewall di panel penyedia VPS yang hanya mengizinkan 22, 80, dan 443. Firewall itu bekerja di luar server.

#### Langkah 6: Matikan layanan lama dan selamatkan data (VPS)

Lewati bila VPS masih kosong. Nginx dan Compose dari Modul 3 memakai port 80 dan 443 yang akan diambil ServiceLB, dan trafik akan dialihkan ke Traefik walaupun Nginx masih berjalan. Dump database dulu.

Jalankan sebagai `ops`. Direktori `/opt/devops-api` milik `deploy`, jadi perintah Compose dijalankan atas nama user itu.

```bash
sudo -u deploy sh -c 'cd /opt/devops-api &&
  docker compose exec -T db pg_dump -U app -d appdb -Fc' > ~/appdb-compose.dump
ls -lh ~/appdb-compose.dump
sudo -u deploy sh -c 'cd /opt/devops-api && docker compose down'   # tanpa -v
sudo systemctl disable --now nginx
sudo systemctl disable --now devops-api-backup.timer   # timer dari Modul 3
```

Ini membuat layanan lama mati sampai Langkah 15 selesai. Di lab itu tidak masalah. Untuk layanan yang dipakai orang, siapkan VPS baru lalu pindahkan DNS.

#### Langkah 7: Install K3s (VPS)

Tulis konfigurasi sebagai file, bukan flag di perintah instalasi. Installer tidak mengelola file ini, jadi konfigurasi tetap ada saat kamu menjalankan installer lagi untuk upgrade.

```yaml file=/etc/rancher/k3s/config.yaml
write-kubeconfig-mode: "0600"
secrets-encryption: true
```

`secrets-encryption` mengenkripsi objek Secret di datastore. Tanpa itu, Secret tersimpan hanya dalam bentuk base64. Buat direktori `/etc/rancher/k3s` dulu, tulis filenya, lalu install dengan versi yang dipin.

```bash
sudo mkdir -p /etc/rancher/k3s
sudo nano /etc/rancher/k3s/config.yaml

curl -sfL https://get.k3s.io -o install-k3s.sh
less install-k3s.sh      # baca dulu sebelum menjalankan sebagai root
sudo env INSTALL_K3S_VERSION='v1.37.3+k3s1' sh install-k3s.sh

sudo systemctl is-active k3s
sudo k3s kubectl get nodes
sudo k3s kubectl get pods -A
sudo k3s secrets-encrypt status
```

Berhasil bila node `Ready`, Pod di `kube-system` berstatus `Running` atau `Completed`, dan status enkripsi `Enabled`. Job `helm-install-traefik` yang `Completed` itu normal.

#### Langkah 8: Kubeconfig dan SSH tunnel (VPS)

`/etc/rancher/k3s/k3s.yaml` berisi client certificate dengan hak `system:masters`, yaitu hak penuh. Perlakukan seperti private key root. Kubernetes tidak bisa mencabut satu client certificate. Kalau file ini bocor, kamu harus merotasi CA cluster.

Di VPS, sebagai `ops`, buat salinan sementara yang bisa dibaca user itu.

```bash
sudo install -m 600 -o ops -g ops /etc/rancher/k3s/k3s.yaml ~/k3s.yaml
```

Di laptop (WSL), ambil salinannya, hapus yang di server, ganti port lokal, lalu buka tunnel.

```bash
mkdir -p ~/.kube
scp ops@VPS_IP:k3s.yaml ~/.kube/k3s-vps.yaml
ssh ops@VPS_IP 'rm ~/k3s.yaml'
chmod 600 ~/.kube/k3s-vps.yaml
sed -i 's#127.0.0.1:6443#127.0.0.1:16443#' ~/.kube/k3s-vps.yaml

export KUBECONFIG=~/.kube/k3s-vps.yaml
kubectl config rename-context default k3s-vps

ssh -f -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:16443:127.0.0.1:6443 ops@VPS_IP
kubectl get nodes
```

Alamat server di file tetap `127.0.0.1`, yang sudah tercantum di sertifikat API server, sehingga kamu tidak perlu `tls-san`. Tutup tunnel dengan `pkill -f '16443:127.0.0.1:6443'`.

Pastikan dari laptop bahwa API tidak terbuka.

```bash
sudo apt install -y nmap
nmap -Pn -p 22,80,443,6443,10250 VPS_IP
```

Berhasil bila 6443 dan 10250 berstatus `filtered`. K3s memperbarui sertifikat di `k3s.yaml` saat start, jadi salin ulang bila suatu hari `kubectl` ditolak karena sertifikat kedaluwarsa. Jangan pernah menaruh file kubeconfig di dalam repo.

Mulai langkah berikut, semua `kubectl` dan `helm` dijalankan dari laptop, di root repo `devops-learning`.

#### Langkah 9: Namespace, Secret, dan PostgreSQL

Chart tidak berisi PostgreSQL maupun Secret. Buat Secret langsung di cluster dengan password acak baru. Jangan pakai ulang password lab kind.

```bash
kubectl apply -f kubernetes/00-namespace.yaml

PGPASS="$(openssl rand -hex 24)"
DBURL="postgres://app:${PGPASS}@postgres:5432/appdb?sslmode=disable"
kubectl create secret generic devops-api-secret -n devops-lab \
  --from-literal=POSTGRES_PASSWORD="$PGPASS" \
  --from-literal=DATABASE_URL="$DBURL"
unset PGPASS DBURL

kubectl apply -f kubernetes/20-postgres.yaml
kubectl -n devops-lab rollout status statefulset/postgres
kubectl -n devops-lab get pvc
```

`openssl rand -hex` menghasilkan karakter yang aman di dalam URL. Jangan apply `10-config.yaml`: ConfigMap aplikasi dibuat oleh chart, dan dua pemilik untuk objek yang sama membuat Helm menolak install. Berhasil bila PVC `Bound`.

Kalau kamu membuat dump di Langkah 6, pulihkan sekarang.

```bash
ssh ops@VPS_IP 'cat ~/appdb-compose.dump' |
  kubectl exec -i -n devops-lab postgres-0 -- \
    pg_restore -U app -d appdb --clean --if-exists --no-owner
```

#### Langkah 10: Image pull secret GHCR (bila package private)

Kalau package GHCR kamu public, lewati. Untuk package private, GHCR hanya menerima personal access token **classic**. Beri scope `read:packages` saja, karena token ini tersimpan di cluster.

```bash
read -rs -p "GHCR token: " GHCR_TOKEN; echo
kubectl create secret docker-registry ghcr-pull -n devops-lab \
  --docker-server=ghcr.io \
  --docker-username=GITHUB_USER \
  --docker-password="$GHCR_TOKEN"
unset GHCR_TOKEN
```

Chart dari Modul 10 punya key `imagePullSecrets`, jadi kamu cukup menyebut nama Secret ini di file values Langkah 13.

#### Langkah 11: Konfigurasi Traefik dengan HelmChartConfig (VPS)

Jangan mengedit `/var/lib/rancher/k3s/server/manifests/traefik.yaml`. K3s menimpanya setiap start. Kamu menambahkan objek `HelmChartConfig` bernama sama, dan nilainya digabung ke instalasi Traefik.

```yaml file=kubernetes/k3s/traefik-config.yaml
apiVersion: helm.cattle.io/v1
kind: HelmChartConfig
metadata:
  name: traefik
  namespace: kube-system
spec:
  valuesContent: |-
    ports:
      web:
        http:
          redirections:
            entryPoint:
              to: websecure
              scheme: https
              permanent: true
    service:
      spec:
        externalTrafficPolicy: Local
    accessLog:
      enabled: true
```

Tiga hal yang diubah: HTTP dialihkan ke HTTPS, IP asli client diteruskan (`externalTrafficPolicy: Local`), dan access log dinyalakan untuk dikumpulkan Loki. Nama key mengikuti versi chart Traefik. Contoh lama di internet sering memakai `service.type`, yang sudah pindah ke `service.spec.type`.

```bash
kubectl apply -f kubernetes/k3s/traefik-config.yaml
sleep 30                          # beri waktu Job helm-install-traefik berjalan
kubectl -n kube-system get jobs
kubectl -n kube-system rollout status deploy/traefik
kubectl -n kube-system get deploy traefik -o yaml | grep -E 'redirections|accesslog'
```

Berhasil bila perintah terakhir menampilkan argumen redirection dan accesslog. Pengalihan di atas mengarah ke port 443. Karena itu jangan apply file ini di k3d yang memetakan HTTPS ke 8443.

#### Langkah 12: DNS dan cert-manager

**DNS (VPS).** Di Cloudflare, buat record `A` dengan nama `api` berisi `VPS_IP`, dengan Proxy status **DNS only**. Hapus record `AAAA` untuk nama itu kecuali VPS memang melayani IPv6, karena Let's Encrypt mengutamakan IPv6 bila ada.

```bash
dig +short A api.example.com
dig +short AAAA api.example.com
```

**cert-manager** meminta sertifikat, menyimpannya sebagai Secret, dan memperbaruinya. Pasang dengan versi yang dipin.

```bash
helm install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --version v1.21.3 -n cert-manager --create-namespace \
  --set crds.enabled=true
kubectl -n cert-manager rollout status deploy/cert-manager-webhook
```

> [!NOTE]
> Saat modul ini ditulis, tabel dukungan cert-manager 1.21 mencantumkan Kubernetes sampai 1.36. Cek halaman supported releases (lihat Referensi). Kalau sudah ada rilis yang mencantumkan 1.37, pakai rilis itu.

**Issuer HTTP-01 (VPS).** Let's Encrypt memverifikasi domain dengan mengambil file lewat port 80. Selalu mulai dari **staging**: sertifikatnya tidak dipercaya browser, tetapi batas request-nya jauh lebih longgar. Production hanya mengizinkan 5 sertifikat untuk kumpulan nama yang sama per 7 hari, dan 5 validasi gagal per nama per jam.

```yaml file=kubernetes/k3s/cluster-issuers.yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-staging
spec:
  acme:
    server: https://acme-staging-v02.api.letsencrypt.org/directory
    privateKeySecretRef:
      name: letsencrypt-staging-account
    solvers:
      - http01:
          ingress:
            ingressClassName: traefik
---
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-prod
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    privateKeySecretRef:
      name: letsencrypt-prod-account
    solvers:
      - http01:
          ingress:
            ingressClassName: traefik
```

**Issuer DNS-01 Cloudflare (alternatif).** cert-manager membuktikan kepemilikan dengan membuat record TXT lewat API Cloudflare. Pakai ini bila port 80 tidak bisa diakses, butuh wildcard, record kamu selalu di-proxy, atau cluster tidak punya IP publik. Buat API token dengan izin `Zone - DNS - Edit` dan `Zone - Zone - Read`, dibatasi ke satu zone.

```yaml file=kubernetes/k3s/cluster-issuer-dns01.yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: letsencrypt-dns01
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    privateKeySecretRef:
      name: letsencrypt-dns01-account
    solvers:
      - dns01:
          cloudflare:
            apiTokenSecretRef:
              name: cloudflare-api-token
              key: api-token
```

Secret untuk `ClusterIssuer` harus berada di namespace `cert-manager`.

```bash
read -rs -p "Cloudflare API token: " CF_TOKEN; echo
kubectl create secret generic cloudflare-api-token -n cert-manager \
  --from-literal=api-token="$CF_TOKEN"
unset CF_TOKEN
```

**Issuer self-signed (jalur lokal).** Tanpa domain publik, alur cert-manager tetap bisa dilatih.

```yaml file=kubernetes/k3s/cluster-issuer-selfsigned.yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: selfsigned
spec:
  selfSigned: {}
```

Apply file yang sesuai jalurmu, lalu pastikan kolom `READY` bernilai `True`.

```bash
kubectl apply -f kubernetes/k3s/cluster-issuers.yaml        # VPS
kubectl apply -f kubernetes/k3s/cluster-issuer-selfsigned.yaml  # lokal
kubectl get clusterissuer
```

#### Langkah 13: Deploy chart

Nilai khusus K3s disimpan di file terpisah yang ditumpuk di atas `values-prod.yaml`, supaya chart dari Modul 10 tidak berubah. `values-prod.yaml` sudah memakai host `api.example.com` dan TLS Secret `devops-api-tls`. Ganti `sha-GANTI_SHA` dengan tag yang benar-benar ada di GHCR.

```yaml file=kubernetes/k3s/values-k3s.yaml
image:
  repository: ghcr.io/GITHUB_USER/devops-api
  tag: sha-GANTI_SHA
# Hapus blok imagePullSecrets bila package GHCR kamu public.
imagePullSecrets:
  - name: ghcr-pull
ingress:
  enabled: true
  className: traefik
  host: api.example.com
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-staging
  tls:
    enabled: true
    secretName: devops-api-tls
```

Jalur VPS:

```bash
helm upgrade --install devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-prod.yaml \
  -f kubernetes/k3s/values-k3s.yaml \
  --wait --timeout 5m
```

Jalur lokal memakai image `devops-api:dev` yang diimpor di Langkah 2. Default chart sudah menunjuk image itu dan host `devops-api.localtest.me`, jadi cukup nyalakan TLS:

```bash
helm upgrade --install devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml \
  --set ingress.tls.enabled=true \
  --set-string 'ingress.annotations.cert-manager\.io/cluster-issuer=selfsigned' \
  --wait --timeout 5m
```

#### Langkah 14: Verifikasi Service, Ingress, dan sertifikat

```bash
kubectl -n devops-lab get deploy,pod,svc,ingress,certificate
kubectl -n devops-lab get endpointslices
```

Semua Pod harus `Running` dan `READY 1/1`, EndpointSlice berisi IP Pod, dan Certificate `READY True`. Uji aplikasinya. Opsi `-k` dipakai karena sertifikat staging dan self-signed memang tidak dipercaya.

```bash
# VPS
curl -k https://api.example.com/version
curl -k https://api.example.com/ready
curl -sI http://api.example.com/health

# lokal
curl -k https://devops-api.localtest.me:8443/version
```

Berhasil bila `/version` menampilkan commit yang kamu deploy dan, di VPS, request HTTP dibalas redirect ke HTTPS. Kalau Certificate belum `Ready`, telusuri rantainya: `Certificate`, `CertificateRequest`, `Order`, lalu `Challenge`.

```bash
kubectl -n devops-lab get certificaterequest,order,challenge
kubectl -n devops-lab describe challenge
```

#### Langkah 15: Pindah ke sertifikat production dan uji renewal (VPS)

Setelah staging berhasil, ubah annotation di `values-k3s.yaml` menjadi `letsencrypt-prod`, lalu jalankan lagi perintah `helm upgrade` dari Langkah 13. cert-manager melihat issuer berubah dan menerbitkan sertifikat baru.

```bash
echo | openssl s_client -connect api.example.com:443 \
  -servername api.example.com 2>/dev/null |
  openssl x509 -noout -issuer -dates
curl https://api.example.com/version
```

Issuer tidak boleh lagi mengandung kata `STAGING`, dan `curl` harus berhasil tanpa `-k`.

Renewal otomatis harus kamu buktikan, bukan diasumsikan. Lihat jadwalnya, paksa satu kali renewal dengan `cmctl`, lalu pastikan nomor revisi naik.

```bash
curl -fsSL -o cmctl \
  https://github.com/cert-manager/cmctl/releases/download/v2.6.2/cmctl_linux_amd64
sudo install -m 755 cmctl /usr/local/bin/cmctl && rm cmctl

CERT=devops-api-tls
FIELDS='{.status.revision} {.status.renewalTime} {.status.notAfter}{"\n"}'
kubectl -n devops-lab get certificate $CERT -o jsonpath="$FIELDS"
cmctl renew $CERT -n devops-lab
sleep 90
kubectl -n devops-lab get certificate $CERT -o jsonpath="$FIELDS"
```

Satu renewal paksa aman. Jangan mengulanginya berkali-kali terhadap issuer production.

Masa berlaku sertifikat Let's Encrypt akan memendek: 64 hari mulai 10 Februari 2027 dan 45 hari mulai 16 Februari 2028 untuk profil default. Let's Encrypt juga sudah berhenti mengirim email peringatan kedaluwarsa sejak Juni 2025. Pantau `notAfter` sendiri.

Kalau ingin menyalakan proxy Cloudflare (awan oranye), lakukan setelah sertifikat production aktif dan set SSL/TLS mode **Full (strict)**. Dengan proxy aktif, renewal yang gagal sampai sertifikat kedaluwarsa akan menghasilkan error 526 dan HTTP-01 ikut macet. DNS-01 tidak punya masalah ini.

#### Langkah 16: Backup datastore K3s dan database (VPS)

Ada dua hal berbeda yang perlu dicadangkan. **State cluster** (semua objek, termasuk Secret dan sertifikat) ada di SQLite pada `/var/lib/rancher/k3s/server/db`, dan token server wajib ikut karena dipakai mengenkripsi data di dalamnya. **Data PostgreSQL** ada di volume local-path dan tidak ikut dalam backup datastore, jadi di-dump terpisah.

```bash file=scripts/backup-k3s.sh
#!/usr/bin/env bash
# Jalankan di VPS: sudo env AGE_RECIPIENT=age1... bash backup-k3s.sh
set -euo pipefail
umask 077

: "${AGE_RECIPIENT:?isi AGE_RECIPIENT dengan public key age}"
OWNER="${BACKUP_OWNER:-${SUDO_USER:-}}"
: "${OWNER:?jalankan lewat sudo, atau isi BACKUP_OWNER}"
DEST="/home/${OWNER}/k3s-backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

install -d -m 700 -o "$OWNER" -g "$OWNER" "$DEST"

k3s kubectl exec -n devops-lab postgres-0 -- \
  pg_dump -U app -d appdb -Fc |
  age -r "$AGE_RECIPIENT" > "$DEST/appdb-$STAMP.dump.age"

# SQLite disalin saat K3s berhenti supaya isinya konsisten.
# Container tetap berjalan, hanya API cluster yang tidak tersedia.
trap 'systemctl start k3s' EXIT
systemctl stop k3s
tar -C / -czf - \
  var/lib/rancher/k3s/server/db \
  var/lib/rancher/k3s/server/token \
  etc/rancher/k3s/config.yaml |
  age -r "$AGE_RECIPIENT" > "$DEST/k3s-state-$STAMP.tar.gz.age"

chown -R "$OWNER:$OWNER" "$DEST"
find "$DEST" -type f -name '*.age' -mtime +14 -delete
ls -lh "$DEST"
```

Buat pasangan key age di laptop. Private key tidak pernah naik ke server.

```bash
sudo apt install -y age
mkdir -p ~/.config/age && chmod 700 ~/.config/age
age-keygen -o ~/.config/age/backup.key      # catat baris "Public key"
scp scripts/backup-k3s.sh ops@VPS_IP:
ssh -t ops@VPS_IP 'sudo env AGE_RECIPIENT=age1GANTI bash backup-k3s.sh'
mkdir -p ~/backups
scp 'ops@VPS_IP:k3s-backups/*.age' ~/backups/
```

Backup yang hanya ada di VPS ikut hilang bersama VPS. Simpan salinan private key di password manager, karena tanpa key itu backup tidak bisa dibuka. Timer systemd untuk script ini dibuat di Phase E final project, dengan pola yang sama seperti Modul 3. Penyalinan ke luar server dijadwalkan dari mesin penerima.

Uji bahwa dump bisa dibaca:

```bash
LATEST="$(ls -t ~/backups/appdb-*.dump.age | head -n1)"
age -d -i ~/.config/age/backup.key "$LATEST" |
  kubectl exec -i -n devops-lab postgres-0 -- pg_restore -l | head -n 15
```

Untuk memulihkan state K3s, pasang K3s dengan **versi yang sama**, dekripsi arsip, salin ke server, lalu timpa direktori datastore.

> [!WARNING]
> Perintah berikut mengganti seluruh state cluster. Objek yang dibuat setelah backup akan hilang.

```bash
sudo systemctl stop k3s
sudo mv /var/lib/rancher/k3s/server/db /var/lib/rancher/k3s/server/db.lama
sudo tar -C / -xzf k3s-state.tar.gz
sudo systemctl start k3s
```

#### Langkah 17: Restart VPS dan pemulihan (VPS)

Reboot yang kamu rencanakan jauh lebih murah daripada reboot pertama yang terjadi tengah malam. Di laptop, jalankan pemantau sederhana di satu terminal.

```bash
while true; do
  printf '%s ' "$(date +%T)"
  curl -s -o /dev/null -m 2 -w '%{http_code}\n' https://api.example.com/ready
  sleep 2
done
```

Di terminal lain:

```bash
ssh -t ops@VPS_IP 'sudo reboot'
```

Setelah server kembali, periksa berurutan.

```bash
ssh -t ops@VPS_IP 'systemctl is-active k3s; sudo ufw status | head -n 3'
pkill -f '16443:127.0.0.1:6443'
ssh -f -N -L 127.0.0.1:16443:127.0.0.1:6443 ops@VPS_IP
kubectl get nodes
kubectl get pods -A
```

Catat selisih waktu antara kegagalan pertama dan `200` pertama di `docs/`. Berhasil bila semua pulih tanpa kamu mengetik perintah perbaikan.

Urutan diagnosis bila tidak pulih:

1. `systemctl status k3s` dan `sudo journalctl -u k3s -b --no-pager | tail -n 100`.
2. `df -h /` untuk disk penuh. Bersihkan image yang tidak dipakai dengan `sudo k3s crictl rmi --prune`.
3. `sudo ss -lntp` untuk proses lain yang merebut port, misalnya Nginx yang ternyata masih enabled.
4. `kubectl describe node` untuk kondisi `MemoryPressure` atau `DiskPressure`.
5. `kubectl -n devops-lab describe pod` dan `get events` untuk aplikasi.

Untuk upgrade K3s, buat backup, baca release notes (perhatikan versi Traefik), lalu jalankan installer dengan `INSTALL_K3S_VERSION` baru. Untuk membongkar total, installer menyediakan `/usr/local/bin/k3s-uninstall.sh`.

> [!WARNING]
> `k3s-uninstall.sh` menghapus cluster beserta volume local-path, termasuk data PostgreSQL.

### Uji gagal

Kerjakan tiga percobaan ini di lab, tulis gejala yang kamu lihat, lalu pulihkan. Untuk jalur lokal, ganti host dan file values sesuai Langkah 13.

**1. Tag image tidak ada.**

```bash
helm upgrade devops-api helm/devops-api -n devops-lab \
  --reuse-values --set image.tag=sha-ffffff0
kubectl -n devops-lab get pods
curl -k https://api.example.com/version
```

Pod baru berstatus `ImagePullBackOff`, sedangkan Pod lama tetap melayani request karena rolling update menunggu Pod baru siap. Pulihkan dengan `helm rollback devops-api -n devops-lab`.

**2. Host Ingress salah.**

```bash
curl -k -i -H 'Host: salah.example.com' https://VPS_IP/version
```

Traefik membalas `404 page not found` karena tidak ada router yang cocok. Ingat bentuk 404 ini: kalau muncul pada domain yang benar, masalahnya di Ingress, bukan di aplikasi.

**3. Challenge ACME gagal (VPS).** Pakai issuer staging dan nama yang tidak punya record DNS.

```bash
helm upgrade devops-api helm/devops-api -n devops-lab --reuse-values \
  --set ingress.host=belum-ada.example.com \
  --set ingress.tls.secretName=uji-gagal-tls \
  --set-string \
  'ingress.annotations.cert-manager\.io/cluster-issuer=letsencrypt-staging'
sleep 30
kubectl -n devops-lab get certificate,challenge
kubectl -n devops-lab describe challenge
```

Challenge tertahan `pending` dengan alasan terkait DNS. Pulihkan dengan `helm rollback`, lalu hapus Certificate dan Secret `uji-gagal-tls` bila masih ada.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `kubectl` connection refused | Tunnel putus | Buka ulang tunnel SSH |
| Traefik `LoadBalancer` pending | Port 80/443 dipakai | Matikan Nginx lama |
| PVC `Pending` | `storageClassName` kind | Hapus field itu dari manifest |
| `ImagePullBackOff` 401/403 | Pull secret salah | Cek token, `imagePullSecrets` |
| `exec format error` | Arsitektur image beda | Build untuk platform server |
| Challenge pending lama | DNS, port 80, atau AAAA | `describe challenge` |
| Sertifikat `TRAEFIK DEFAULT CERT` | Secret TLS belum ada | Periksa Certificate |
| Browser error 526 | Origin tanpa cert valid | DNS only, terbitkan ulang |
| Semua IP client sama | SNAT di ServiceLB | `externalTrafficPolicy: Local` |
| Helm: invalid ownership | Objek dibuat manual | Hapus objek, biarkan chart |

### Checklist

- [ ] Siapkan VPS lab dan cek kapasitas CPU/RAM/disk (atau cluster k3d untuk jalur lokal).
- [ ] Amankan SSH dan firewall sebelum membuka akses cluster.
- [ ] Pasang firewall penyedia VPS yang hanya membuka 22, 80, dan 443.
- [ ] Install K3s sesuai dokumentasi resmi dengan versi yang dipin.
- [ ] Amankan kubeconfig dan jangan commit ke Git.
- [ ] Akses API lewat SSH tunnel dan buktikan 6443 tidak bisa dijangkau dari internet.
- [ ] Deploy Go API dan verifikasi Service/Ingress.
- [ ] Konfigurasikan Traefik atau ingress controller pilihan lewat `HelmChartConfig`.
- [ ] Arahkan DNS Cloudflare ke endpoint yang benar.
- [ ] Konfigurasikan TLS (staging dulu, lalu production) dan verifikasi renewal.
- [ ] Buat backup datastore, token, dan database, lalu salin ke luar VPS dalam keadaan terenkripsi.
- [ ] Uji restart VPS dan pastikan prosedur pemulihan diketahui.
- [ ] Jalankan tiga uji gagal dan catat hasilnya.

### Referensi

- [K3s Requirements](https://docs.k3s.io/installation/requirements)
- [K3s Configuration](https://docs.k3s.io/installation/configuration)
- [K3s Cluster Access](https://docs.k3s.io/cluster-access)
- [K3s Networking Services: Traefik dan ServiceLB](https://docs.k3s.io/networking/networking-services)
- [K3s HelmChartConfig](https://docs.k3s.io/add-ons/helm)
- [K3s Secrets Encryption](https://docs.k3s.io/security/secrets-encryption)
- [K3s Backup and Restore](https://docs.k3s.io/datastore/backup-restore)
- [k3d](https://k3d.io/stable/)
- [cert-manager HTTP-01](https://cert-manager.io/docs/configuration/acme/http01/)
- [cert-manager Cloudflare DNS-01](https://cert-manager.io/docs/configuration/acme/dns01/cloudflare/)
- [cert-manager Supported Releases](https://cert-manager.io/docs/releases/)
- [Let's Encrypt Rate Limits](https://letsencrypt.org/docs/rate-limits/)
- [K3s di GitHub](https://github.com/k3s-io/k3s)
- [Kubernetes Examples](https://github.com/kubernetes/examples)
- [Cloud Native DevOps Demo](https://github.com/cloudnativedevops/demo)
