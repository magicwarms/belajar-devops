# 8. Final project: deployment mirip production

Di final project kamu menyatukan semua modul menjadi satu platform kecil dengan alur end-to-end: dari commit di laptop sampai request pengguna, lengkap dengan monitoring, backup, dan prosedur saat rusak. Gunakan komponen sesuai kebutuhan dan jangan menambah kompleksitas sebelum kebutuhan serta kapasitas server kamu pahami.

Kriteria lulus setiap phase berupa perintah yang bisa dijalankan orang lain. Simpan output-nya di `docs/bukti/` sebagai catatan, setelah memastikan tidak ada secret di dalamnya.

> [!NOTE]
> Tanpa VPS, kerjakan dengan cluster k3d dari Modul 11. Item yang butuh server publik (OpenTofu ke provider, firewall, DNS publik, reboot sungguhan) tandai "tidak diuji" dengan alasannya. Satu VPS dengan K3s bukan high availability.

### Arsitektur target

```text
 laptop ── git push ──> GitHub Actions ── test, lint, build, scan ──> GHCR
   │                                                                   │
   │ SSH tunnel                          repo devops-gitops            │ pull
   │ (6443 tertutup)                            │                      │
   v                                            v                      v
 ┌── VPS Ubuntu Server 26.04 + K3s ───────────────────────────────────────┐
 │  Argo CD ──────────── sinkron ──────────> devops-api (replica)         │
 │                                              ^         │               │
 │  Traefik (TLS dari cert-manager) ────────────┘         v               │
 │     ^                                          PostgreSQL (PVC)        │
 │     │               Prometheus, Loki ──> Grafana       │               │
 │     │               Alertmanager ──> Discord      backup terenkripsi   │
 └─────┼──────────────────────────────────────────────────┼───────────────┘
       │ 80, 443                                          v
 Internet <── Cloudflare DNS                       disimpan di luar VPS
```

| Layer | Teknologi target | Modul |
|---|---|---|
| DNS / Edge | Cloudflare DNS; TLS; firewall | 11 |
| Infrastructure | OpenTofu | 4 |
| Configuration | Ansible | 5 |
| OS / Runtime | Ubuntu Server; K3s | 1, 11 |
| Ingress | Traefik | 9, 11 |
| Application | Go API | 2, 9 |
| Database / Cache | PostgreSQL; Redis opsional | 3, 9 |
| CI / Registry | GitHub Actions; GHCR | 6 |
| Packaging / GitOps | Helm; Argo CD | 10, 13 |
| Observability | Prometheus; Grafana; Loki; Alertmanager | 12 |
| Security / Backup | Trivy; SOPS; RBAC; pg_dump/pgBackRest; Velero | 11, 14 |

Velero dipakai sesuai kebutuhan untuk object cluster dan volume. Ia tidak menggantikan backup database yang konsisten, jadi data PostgreSQL tetap dicadangkan dengan `pg_dump` atau pgBackRest. Redis boleh ditambahkan bila kamu punya kebutuhan caching yang nyata.

**Kapasitas.** K3s sendiri meminta minimum 2 GB RAM, dan stack Modul 12 meminta sekitar 1,3 GiB. VPS 2 GB tidak cukup untuk semuanya. Pilih server yang lebih besar, atau jalankan Phase D di cluster lokal dan tulis keputusan itu di `docs/architecture.md`.

### Phase A: Infrastructure

Urutan kerja:

1. Buat server. Bila penyedia VPS punya provider di registry OpenTofu, definisikan server dan firewall penyedia dengan OpenTofu (pola Modul 4). Bila server sudah ada, impor (Modul 4 Langkah 6). Bila penyedia tidak punya API, buat manual dan catat spesifikasinya. Record DNS tetap bisa dikelola dengan provider Cloudflare (resource `cloudflare_dns_record` di versi 5).
2. Simpan state OpenTofu terenkripsi atau di backend dengan akses terbatas (Modul 4).
3. Konfigurasi SSH, user, firewall, dan package dengan Ansible. Buat inventory dan user otomasi seperti Modul 5 Langkah 11 (bila login root sudah mati, jalankan `bootstrap.yml` dengan `-e ansible_user=ops --ask-become-pass`), lalu jalankan playbook di bawah. `bootstrap.yml` memberi `deploy` sudo untuk Ansible, sedangkan perintah manual tetap memakai `ops`. Jangan jalankan `setup-server.yml` di node K3s: role `docker` dan `nginx` akan berebut port dan aturan iptables dengan Traefik.
4. Install K3s dengan versi dipin dan amankan kubeconfig (Modul 11 Langkah 7 dan 8).
5. Siapkan DNS, ingress, dan TLS (Modul 11 Langkah 11 sampai 15).

```yaml file=ansible/playbooks/k3s-node.yml
---
- name: Siapkan node K3s
  hosts: lab
  become: true
  pre_tasks:
    - name: Perbarui cache apt
      ansible.builtin.apt:
        update_cache: true
      changed_when: false

    - name: Pasang paket dasar
      ansible.builtin.apt:
        name: "{{ common_packages }}"
        state: present

  roles:
    - role: security

  post_tasks:
    - name: Izinkan trafik dari jaringan Pod dan Service K3s
      community.general.ufw:
        rule: allow
        from_ip: "{{ item }}"
      loop:
        - 10.42.0.0/16
        - 10.43.0.0/16
```

Kriteria lulus (dari laptop):

```bash
cd ~/devops-learning/ansible
ansible-playbook -i inventory/vps.ini playbooks/k3s-node.yml   # jalan kedua: changed=0
ssh -t ops@VPS_IP 'sudo ufw status verbose'
kubectl get nodes                                              # Ready
stat -c '%a' ~/.kube/k3s-vps.yaml                              # 600
nmap -Pn -p 6443,10250 VPS_IP                                  # filtered
dig +short A api.example.com                                   # VPS_IP
curl -sI https://api.example.com/health                        # 200 tanpa -k
```

Jika infrastructure dibuat dengan OpenTofu, `tofu plan -detailed-exitcode` di direktorinya harus keluar dengan kode 0 (tidak ada drift).

- [ ] Provision server menggunakan OpenTofu jika provider memiliki provider/API yang sesuai.
- [ ] Konfigurasikan SSH, user, firewall, dan package menggunakan Ansible.
- [ ] Install K3s dan amankan kubeconfig.
- [ ] Konfigurasikan DNS, ingress, dan TLS.

### Phase B: Application

1. Build Go API dengan `/health`, `/ready`, dan `/version` (kontrak di bagian Project utama), lalu image multi-stage non-root (Modul 2).
2. Push image ke GHCR dengan tag `sha-<7 karakter>`. Pertama kali boleh manual (Modul 3), setelah itu hanya lewat CI.
3. Deploy dengan chart Helm (Modul 10), nilai khusus K3s di `kubernetes/k3s/values-k3s.yaml` (Modul 11 Langkah 13).
4. Putuskan tempat database. StatefulSet dengan PVC local-path cukup untuk lab, tetapi datanya terikat ke satu disk. PostgreSQL di host atau layanan terkelola lebih aman untuk data yang penting. Tulis alasanmu di `docs/architecture.md`.
5. Pastikan data ada di persistent storage dan backup pertama sudah jadi (Modul 11 Langkah 16).

Kriteria lulus:

```bash
curl -s https://api.example.com/version        # commit = 7 karakter tag image
kubectl -n devops-lab get deploy,pvc           # semua replica siap, PVC Bound
curl -s -X POST https://api.example.com/notes -d '{"text":"bukti phase B"}'
kubectl -n devops-lab delete pod postgres-0
kubectl -n devops-lab rollout status statefulset/postgres
curl -s https://api.example.com/notes          # catatan tadi masih ada
ls -lh ~/backups/                              # ada appdb-*.dump.age
```

- [ ] Build Go API dengan health/version endpoint.
- [ ] Build dan push image ke GHCR.
- [ ] Deploy API dengan Helm.
- [ ] Deploy database sesuai keputusan arsitektur dan kebutuhan storage.
- [ ] Konfigurasikan persistent storage dan backup.

### Phase C: Automation

1. Workflow `ci.yaml` menjalankan test, lint, dan build image di setiap pull request (Modul 6). Aktifkan branch protection supaya PR merah tidak bisa di-merge.
2. Tambahkan image scan Trivy yang menggagalkan pipeline untuk temuan serius (Modul 6 dan 14). Action pihak ketiga di-pin ke commit SHA.
3. `release.yaml` push image bertag `sha-<7>`, lalu tag itu masuk ke `envs/prod/values.yaml` di repo `devops-gitops` (Modul 13). Jangan pernah memakai `latest`.
4. Hubungkan Argo CD ke repo GitOps (Modul 13). Setelah Argo CD mengelola aplikasi, berhenti memakai `helm upgrade` untuk release itu, karena dua pengelola akan saling menimpa.
5. Verifikasi health check, lalu latih rollback dengan `git revert` di repo GitOps.

Kriteria lulus:

```bash
gh run list --workflow ci.yaml --limit 3
gh run list --workflow release.yaml --limit 3
docker buildx imagetools inspect ghcr.io/GITHUB_USER/devops-api:sha-GANTI_SHA
kubectl -n argocd get applications              # Synced dan Healthy
curl -s https://api.example.com/version         # sama dengan tag di Git

# Rollback lewat Git, lalu cek versi kembali ke commit sebelumnya
git -C ~/devops-gitops revert --no-edit HEAD
git -C ~/devops-gitops push
curl -s https://api.example.com/version
```

- [ ] Buat GitHub Actions untuk test, lint, dan build.
- [ ] Tambahkan image scan.
- [ ] Update manifest/chart dengan image tag immutable.
- [ ] Hubungkan Argo CD ke GitOps repository.
- [ ] Verifikasi health check dan rollback.

### Phase D: Observability

1. Pasang kube-prometheus-stack di cluster target (Modul 12 Langkah 1 sampai 3).
2. Nyalakan `metrics.serviceMonitor.enabled` di values GitOps. Di K3s publik, terapkan `kubernetes/k3s/metrics-block.yaml`.
3. Pasang Loki dan Alloy (Modul 12 Langkah 9 dan 10).
4. Terapkan rule dan dashboard (Modul 12 Langkah 7 dan 8).
5. Uji pengiriman alert (Modul 12 Langkah 11).

Kriteria lulus, dengan port-forward Prometheus (Modul 12 Langkah 3) dan `kubectl -n monitoring port-forward svc/loki 3100` aktif:

```bash
# Satu baris "1" untuk tiap Pod devops-api
curl -sG http://localhost:9090/api/v1/query \
  --data-urlencode 'query=up{job="devops-api"}' |
  jq -r '.data.result[].value[1]'

# Tidak ada output berarti semua rule sehat
curl -s http://localhost:9090/api/v1/rules |
  jq -r '.data.groups[].rules[] | select(.health != "ok") | .name'

# Angka lebih dari 0 berarti log sudah masuk Loki
curl -sG http://localhost:3100/loki/api/v1/query_range \
  --data-urlencode 'query={namespace="devops-lab",app="devops-api"}' |
  jq '.data.result | length'
```

Kriteria terakhir: pesan `UjiKirim` dari `amtool` sampai di Discord.

- [ ] Install Prometheus dan Grafana.
- [ ] Install Loki dan konfigurasi log collection.
- [ ] Buat dashboard aplikasi dan infrastructure.
- [ ] Konfigurasikan alert dan uji delivery.

### Phase E: Production readiness

1. Periksa resource requests/limits dan ketiga probe (Modul 9 dan 10).
2. Terapkan RBAC dan NetworkPolicy yang relevan (Modul 14). K3s punya network policy controller bawaan.
3. Amankan secret: SOPS atau cara lain dari Modul 14, kubeconfig mode 600, enkripsi Secret K3s aktif.
4. Jadwalkan backup database (timer di bawah).
5. Uji restore di environment terpisah.
6. Jalankan skenario kegagalan di Bab 9.
7. Tulis `docs/architecture.md` (diagram dan keputusan), `docs/runbooks/devops-api.md`, dan prosedur incident response `docs/runbook-incident.md` (Modul 14 Langkah 14).

**NetworkPolicy dan sertifikat (K3s dengan HTTP-01).** `kubernetes/security/network-policies.yaml` dari Modul 14 sudah memuat `allow-acme-solver`, jadi Pod solver cert-manager tidak ikut terblokir. Setelah menerapkan policy di K3s, ulangi uji renewal Modul 11 Langkah 15 dengan issuer staging.

**Backup terjadwal (VPS).** Pasang script dari Modul 11 di lokasi milik root, supaya user lain tidak bisa mengubah script yang dijalankan sebagai root. Salin dulu script versi terbaru dengan `scp scripts/backup-k3s.sh ops@VPS_IP:`, lalu di VPS sebagai `ops`:

```bash
sudo install -m 755 -o root -g root ~/backup-k3s.sh /usr/local/sbin/backup-k3s.sh
```

```ini file=/etc/systemd/system/k3s-backup.service
[Unit]
Description=Backup datastore K3s dan database devops-api
After=k3s.service

[Service]
Type=oneshot
Environment=HOME=/root
Environment=BACKUP_OWNER=ops
Environment=AGE_RECIPIENT=age1GANTI
ExecStart=/usr/local/sbin/backup-k3s.sh
```

```ini file=/etc/systemd/system/k3s-backup.timer
[Unit]
Description=Jadwal backup harian K3s

[Timer]
OnCalendar=*-*-* 03:00:00
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
```

Ganti `age1GANTI` dengan public key-mu. Public key aman ditaruh di sini.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now k3s-backup.timer
sudo systemctl start k3s-backup.service
journalctl -u k3s-backup -n 20 --no-pager
```

Script menghentikan K3s sebentar saat menyalin datastore. Container tetap melayani request, tetapi API cluster tidak tersedia, jadi pilih jam sepi. Penyalinan ke luar server dijadwalkan dari mesin penerima.

**Restore di environment terpisah.** Salin backup ke laptop (Modul 11 Langkah 16), dekripsi dump terbaru, lalu uji dengan `scripts/restore.sh` dari Modul 3. Tanpa `--apply`, script itu memulihkan ke container PostgreSQL sementara yang kosong. `scripts/k8s-restore-drill.sh` dari Modul 14 berguna untuk cek cepat di kind, tetapi ia memulihkan di instance yang sama.

```bash
cd ~/devops-learning
tmp="$(mktemp -d)"
latest="$(ls -t ~/backups/appdb-*.dump.age | head -n 1)"
age -d -i ~/.config/age/backup.key -o "$tmp/appdb.dump" "$latest"
time scripts/restore.sh "$tmp/appdb.dump"
rm -rf "$tmp"
```

Pada jalur lokal tanpa script VPS, buat dump langsung dengan `kubectl exec ... pg_dump -Fc` ke folder `backups/`, lalu uji dengan perintah yang sama.

Kriteria lulus:

```bash
kubectl -n devops-lab get deploy devops-api -o yaml |
  grep -A6 -E 'resources:|livenessProbe:|readinessProbe:'

# Harus "no"
kubectl auth can-i get secrets -n devops-lab \
  --as=system:serviceaccount:devops-lab:default

# Harus "no response" setelah NetworkPolicy aktif (Modul 14 Langkah 7)
kubectl -n default run netcheck --rm -i --restart=Never \
  --image=postgres:18-alpine -- pg_isready -h postgres.devops-lab.svc -t 3

trivy fs --scanners secret --exit-code 1 ~/devops-learning
ssh -t ops@VPS_IP 'sudo k3s secrets-encrypt status'
ssh ops@VPS_IP 'systemctl list-timers k3s-backup.timer'
curl -s https://api.example.com/ready        # aplikasi tetap bisa ke database
```

Setelah NetworkPolicy aktif, periksa juga target Prometheus dan akses lewat Traefik, karena policy yang terlalu ketat memutus keduanya.

- [ ] Terapkan resource requests/limits dan probes.
- [ ] Terapkan RBAC dan NetworkPolicy yang relevan.
- [ ] Amankan secret dan credential.
- [ ] Jadwalkan backup database.
- [ ] Uji restore di environment terpisah.
- [ ] Simulasikan Pod failure dan deployment failure.
- [ ] Simulasikan restart VPS dan dokumentasikan recovery.
- [ ] Tulis runbook, diagram arsitektur, dan prosedur incident response.

### Template runbook

**Runbook** adalah langkah yang diikuti saat satu alert menyala. Nama bagian di bawah sama dengan nama alert di Modul 12, sehingga `runbook_url` mengarah tepat ke bagiannya.

```markdown file=docs/runbooks/devops-api.md
# Runbook devops-api

Perintah memakai namespace devops-lab. Catat waktu setiap tindakan.

## DevopsApiDown
- Dampak: semua request gagal.
- Cek: `kubectl -n devops-lab get deploy,pod` dan `get events --sort-by=.lastTimestamp`.
- Tindakan: bila baru ada rilis, rollback. Bila Pod Pending, cek kapasitas node.

## DevopsApiHighErrorRate
- Dampak: sebagian request dibalas 5xx.
- Cek: log error di Grafana, `{namespace="devops-lab", level="ERROR"}`.
- Cek: `kubectl -n devops-lab logs statefulset/postgres --tail=50`.
- Tindakan: rollback bila mulai setelah rilis. Bila data rusak, ikuti restore.

## DevopsApiHighLatency
- Dampak: respons lambat.
- Cek: panel CPU dan memory, lalu query yang menunggu lock di `pg_stat_activity`.
- Tindakan: hentikan query penghalang, tambah replica, atau naikkan limit.

## ContainerMemoryNearLimit
- Dampak: container terancam OOMKill.
- Cek: panel memory per Pod, apakah naik terus (kebocoran) atau stabil tinggi.
- Tindakan: naikkan limit lewat values, atau perbaiki kebocoran.

## ContainerCPUNearLimit
- Dampak: container di-throttle sehingga latency naik.
- Cek: request rate. Apakah trafik naik atau ada loop di kode.
- Tindakan: tambah replica atau naikkan limit lewat values.

## Rollback
- GitOps: `git revert HEAD && git push` di repo devops-gitops.
- Tanpa GitOps: `helm rollback devops-api -n devops-lab`.

## Eskalasi
- Hubungi: GANTI_NAMA dan GANTI_KONTAK bila belum pulih dalam 30 menit.
```

### Template catatan insiden

Prosedur kerja saat insiden ada di `docs/runbook-incident.md` (Modul 14). Template di bawah dipakai sesudahnya untuk mencatat apa yang terjadi. Jangan menyalahkan orang: cari kondisi yang membuat kesalahan bisa terjadi dan lolos.

```markdown file=docs/incidents/TEMPLATE.md
# Insiden: judul singkat (YYYY-MM-DD)

## Ringkasan
Apa yang terjadi dalam dua atau tiga kalimat.

## Dampak
Pengguna dan endpoint terdampak, durasi, data hilang (bila ada).

## Timeline (UTC)
| Jam | Kejadian |
|---|---|
| 00:00 | Penyebab mulai |
| 00:00 | Alert diterima |
| 00:00 | Mitigasi dilakukan |
| 00:00 | Layanan pulih |

## Deteksi dan pemulihan
- Waktu deteksi:
- Waktu pemulihan:
- Dibanding target RTO dan RPO:

## Akar masalah

## Yang berjalan baik dan yang tidak

## Gap dan tindakan perbaikan
| Tindakan | Penanggung jawab | Tenggat |
|---|---|---|
|  |  |  |
```

# 9. Production readiness: uji skenario kegagalan

Domain yang bisa dibuka belum membuktikan sistem siap production. Rusakkan sistemmu dengan sengaja, ukur pemulihannya, dan simpan buktinya.

> [!WARNING]
> Semua skenario di bab ini merusak sesuatu. Jalankan hanya di lab milikmu, jangan pada sistem yang dipakai orang. Pastikan backup terbaru ada dan sudah pernah diuji restore sebelum mulai.

| Skenario | Hasil yang diharapkan |
|---|---|
| API Pod mati | Controller membuat Pod pengganti, service pulih |
| Deployment gagal | Failure terdeteksi; rollback tersedia, teruji |
| CPU/memory tinggi | Metrics terlihat; alert relevan dikirim |
| Database restart | Data tetap ada; aplikasi pulih sesuai desain |
| VPS restart | Service kembali; prosedur recovery jelas |
| Image invalid | Pipeline/deployment gagal secara terdeteksi |
| Secret berubah | Rotasi dan rollout tanpa membocorkan secret |
| Database hilang/korup | Backup dipulihkan sesuai target RPO/RTO |

### Persiapan

Tetapkan target sebelum menguji, misalnya RTO 15 menit dan RPO 24 jam. Tanpa target, kamu tidak bisa menilai hasilnya. Buka tiga hal: dashboard `devops-api`, channel alert, dan terminal yang menjalankan pemantau di bawah.

```bash file=scripts/probe.sh
#!/usr/bin/env bash
# Pakai: scripts/probe.sh https://api.example.com/ready
# Mencetak jam dan status code tiap detik, plus ringkasan saat Ctrl+C.
# Untuk sertifikat self-signed lab: CURL_OPTS=-k scripts/probe.sh URL
set -u

URL="${1:?pakai: scripts/probe.sh URL}"
LOG="${PROBE_LOG:-/tmp/probe-$(date +%Y%m%dT%H%M%S).log}"
CURL_OPTS="${CURL_OPTS:-}"
total=0
fail=0

summary() {
  echo
  echo "total=$total gagal=$fail log=$LOG"
  exit 0
}
trap summary INT TERM

while true; do
  # CURL_OPTS sengaja tanpa kutip supaya bisa berisi beberapa opsi.
  code="$(curl -s $CURL_OPTS -o /dev/null -m 2 -w '%{http_code}' "$URL")"
  total=$((total + 1))
  [[ "$code" == 2* ]] || fail=$((fail + 1))
  echo "$(date +%T) $code" | tee -a "$LOG"
  sleep 1
done
```

Jalankan dengan `chmod +x scripts/probe.sh` lalu `scripts/probe.sh URL`. Untuk k3d, URL-nya `https://devops-api.localtest.me:8443/ready` dengan `CURL_OPTS=-k`. Kode `000` berarti koneksi gagal atau timeout.

Bila Argo CD aktif dengan self-heal, perubahan manual lewat `kubectl` akan dikembalikan ke isi Git. Untuk skenario yang mengubah Deployment, matikan auto-sync dulu atau lakukan perubahan lewat Git, lalu nyalakan lagi setelahnya. Pada release Helm, field yang diubah lewat `kubectl` bisa membuat `helm upgrade` berikutnya conflict. Selesaikan dengan `--force-conflicts` setelah memastikan values di Git benar (Modul 10).

### Skenario 1: API Pod mati

**Picu.**

```bash
pod="$(kubectl -n devops-lab get pod \
  -l app.kubernetes.io/name=devops-api -o name | head -n 1)"
kubectl -n devops-lab delete "$pod"

# Matikan proses di dalam container (container di-restart di Pod yang sama)
kubectl -n devops-lab exec deploy/devops-api -- kill 1
```

**Amati.** Di terminal lain, `kubectl -n devops-lab get pods -w`. Pod baru muncul setelah `delete`, dan kolom `RESTARTS` naik setelah `kill`. Dengan minimal dua replica dan shutdown yang rapi, probe seharusnya tidak atau hampir tidak mencatat kegagalan. Kalau banyak gagal, periksa readiness probe dan penanganan SIGTERM.

**Pulihkan.** Otomatis. Lulus bila `kubectl -n devops-lab get deploy devops-api` kembali penuh tanpa perintah perbaikan. Ulangi dengan menghapus semua Pod sekaligus (`delete pod -l app.kubernetes.io/name=devops-api`) untuk melihat berapa lama layanan putus.

### Skenario 2: Deployment gagal

**Picu** dengan password database yang salah pada rollout baru.

```bash
kubectl -n devops-lab set env deployment/devops-api \
  DATABASE_URL='postgres://app:salah@postgres:5432/appdb?sslmode=disable'
kubectl -n devops-lab rollout status deployment/devops-api --timeout=90s
```

**Amati.** `rollout status` keluar dengan error, Pod baru `Running` tetapi `0/1`, dan Pod lama tetap melayani sehingga probe tetap 200. Readiness probe yang menjaga ini. Periksa `kubectl -n devops-lab describe pod` untuk event `Readiness probe failed`.

**Pulihkan.**

```bash
kubectl -n devops-lab rollout undo deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api
```

Untuk jalur GitOps, ubah nilai di repo `devops-gitops` dengan commit yang salah, lalu pulihkan dengan `git revert`. Untuk release Helm tanpa Argo CD, latih juga `helm upgrade` yang gagal lalu `helm rollback devops-api -n devops-lab`.

### Skenario 3: CPU/memory tinggi

**Picu** dengan Pod beban yang punya limit kecil. Alert di Modul 12 memantau semua container di namespace `devops-lab`.

```yaml file=kubernetes/lab/stress.yaml
apiVersion: v1
kind: Pod
metadata:
  name: stress
  namespace: devops-lab
spec:
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: stress
      image: alpine:3.25
      command: ["/bin/sh", "-c"]
      args:
        - |
          dd if=/dev/zero of=/dev/shm/beban bs=1M count=57
          while :; do :; done
      resources:
        requests:
          cpu: 50m
          memory: 64Mi
        limits:
          cpu: 200m
          memory: 64Mi
      securityContext:
        allowPrivilegeEscalation: false
        capabilities:
          drop: ["ALL"]
```

```bash
kubectl apply -f kubernetes/lab/stress.yaml
kubectl -n devops-lab top pod stress
```

**Amati.** `/dev/shm` ada di RAM, sehingga file itu dihitung sebagai memory container. Dalam beberapa menit `ContainerMemoryNearLimit` dan `ContainerCPUNearLimit` menjadi `Pending`, lalu `Firing`, lalu tiba di Discord. Catat selisih waktu antara `apply` dan pesan diterima. Bila Pod `OOMKilled`, turunkan `count`.

**Pulihkan** dengan `kubectl delete -f kubernetes/lab/stress.yaml`. Pastikan pesan resolved juga datang.

### Skenario 4: Database restart

**Picu.** Catat jumlah data lebih dulu.

```bash
kubectl -n devops-lab exec postgres-0 -- \
  psql -U app -d appdb -tAc 'SELECT count(*) FROM notes'
kubectl -n devops-lab delete pod postgres-0
```

**Amati.** Probe mencatat 503 selama PostgreSQL turun, karena `/ready` gagal dan semua Pod API keluar dari Service. Kolom `RESTARTS` Pod API **tidak** boleh naik, karena `/health` tidak menyentuh database.

**Pulihkan.** Otomatis. StatefulSet membuat ulang Pod dengan PVC yang sama. Lulus bila jumlah data sama dan API pulih tanpa restart. Bila aplikasi tidak pulih sendiri, perbaiki penanganan koneksi pool.

### Skenario 5: VPS restart

**Picu.** Ikuti Modul 11 Langkah 17 (`sudo reboot`). Untuk lab lokal, simulasikan dengan `k3d cluster stop devops-k3s` lalu `k3d cluster start devops-k3s`, atau `docker restart devops-lab-control-plane` pada kind.

**Amati.** Waktu dari kegagalan pertama sampai `200` pertama di log probe, urutan Pod yang kembali, dan apakah monitoring ikut kembali. Periksa `kubectl get pods -A`.

**Pulihkan.** Seharusnya tanpa tindakan. Bila ada yang tidak kembali, ikuti urutan diagnosis di Modul 11, lalu tulis penyebab dan perbaikannya di runbook. Lulus bila orang lain bisa memulihkan sistem hanya dengan membaca dokumenmu.

### Skenario 6: Image invalid

**Picu di pipeline.** Rusakkan Dockerfile di branch terpisah dengan base image runtime yang tidak ada.

```bash
git switch -c uji/image-invalid
sed -i 's#^FROM alpine:3.25#FROM alpine:tag-tidak-ada#' app/backend/Dockerfile
git commit -am "test: image invalid"
git push -u origin uji/image-invalid
gh pr create --fill
gh pr checks --watch
```

**Picu di cluster** dengan tag yang tidak pernah di-push.

```bash
kubectl -n devops-lab set image deployment/devops-api \
  '*=ghcr.io/GITHUB_USER/devops-api:sha-0000000'
kubectl -n devops-lab get pods
```

**Amati.** CI harus merah dan PR tidak bisa di-merge. Kalau CI tetap hijau, workflow-mu belum membangun image di pull request, dan itu gap yang harus ditutup. Di cluster, Pod baru berstatus `ImagePullBackOff` sementara Pod lama tetap melayani.

**Pulihkan.**

```bash
kubectl -n devops-lab rollout undo deployment/devops-api
git switch main
gh pr close uji/image-invalid --delete-branch
```

### Skenario 7: Secret berubah

**Picu** rotasi password database. Password dikirim lewat stdin, sehingga tidak masuk shell history atau argumen proses.

```bash
NEW="$(openssl rand -hex 24)"
printf "ALTER ROLE app PASSWORD '%s';\n" "$NEW" |
  kubectl -n devops-lab exec -i postgres-0 -- \
    psql -U app -d appdb -q -v ON_ERROR_STOP=1

kubectl replace -f - <<EOF
apiVersion: v1
kind: Secret
metadata:
  name: devops-api-secret
  namespace: devops-lab
stringData:
  POSTGRES_PASSWORD: "$NEW"
  DATABASE_URL: "postgres://app:$NEW@postgres:5432/appdb?sslmode=disable"
EOF
unset NEW

kubectl -n devops-lab rollout restart deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api
```

Pakai `replace`, bukan `apply`: `apply` menyalin isi Secret ke annotation `last-applied-configuration`. Env dari Secret hanya dibaca saat container start, sehingga restart wajib.

**Amati.** Koneksi lama tetap hidup setelah `ALTER ROLE`, tetapi koneksi baru dari Pod lama gagal sampai Pod diganti. Cek bahwa log tidak memuat password:

```bash
kubectl -n devops-lab logs deploy/devops-api --since=10m | grep -ci 'postgres://'
```

Hasil yang benar `0`. Pastikan juga `git status` tidak menunjukkan file berisi password.

**Pulihkan.** Bila rollout macet, periksa apakah password di Secret sama dengan di database, lalu ulangi kedua perintah dengan nilai baru. Bila Secret dikelola SOPS atau Argo CD (Modul 14), lakukan rotasi di file terenkripsi di Git, atau nilai lama akan dikembalikan.

### Skenario 8: Database hilang atau korup

> [!WARNING]
> Perintah berikut menghapus tabel `notes`. Buat backup segar dan pastikan filenya bisa dibaca sebelum melanjutkan.

**Picu.** Pastikan folder `backups/` ada di `.gitignore`.

```bash
mkdir -p backups
kubectl -n devops-lab exec postgres-0 -- \
  pg_dump -U app -d appdb -Fc > backups/uji.dump
ls -lh backups/uji.dump
date -u +%T
kubectl -n devops-lab exec postgres-0 -- \
  psql -U app -d appdb -c 'DROP TABLE notes;'
```

**Amati.** `/notes` membalas 500 dan `DevopsApiHighErrorRate` menyala bila ada trafik ke `/notes`. `/ready` tetap 200, karena ping database masih sukses. Jalankan probe ke `/notes` untuk skenario ini. Perhatikan juga: bila Pod API restart, `CREATE TABLE IF NOT EXISTS` membuat tabel kosong, aplikasi tampak sehat, dan datanya tetap hilang.

**Pulihkan** ke database baru, periksa, lalu tukar nama. Database lama disimpan untuk diperiksa.

```bash
# -i hanya untuk perintah yang membaca stdin, supaya baris tempelan tidak tertelan
PG="kubectl -n devops-lab exec postgres-0 --"
PGI="kubectl -n devops-lab exec -i postgres-0 --"

$PG createdb -U app appdb_restore
$PGI pg_restore -U app -d appdb_restore --no-owner --exit-on-error \
  < backups/uji.dump
$PG psql -U app -d appdb_restore -c 'SELECT count(*) FROM notes'

$PGI psql -U app -d postgres -v ON_ERROR_STOP=1 <<'SQL'
ALTER DATABASE appdb ALLOW_CONNECTIONS false;
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'appdb';
ALTER DATABASE appdb RENAME TO appdb_rusak;
ALTER DATABASE appdb_restore RENAME TO appdb;
SQL

date -u +%T
curl -s https://api.example.com/notes
```

RTO aktual adalah selisih kedua jam yang kamu catat. RPO aktual adalah data yang ditulis setelah dump dibuat. Latih juga dengan dump terjadwal yang terenkripsi, bukan dump segar, supaya angka RPO-nya realistis. Hapus `appdb_rusak` setelah yakin tidak dibutuhkan.

### Metrik reliability

| Metrik | Arti | Cara mengukur di lab |
|---|---|---|
| Availability | Persentase waktu layanan tersedia | 1 - gagal/total dari probe |
| Error rate | Proporsi request yang gagal | Recording rule Modul 12 |
| Latency P95/P99 | Waktu respons persentil tinggi | Dashboard Modul 12 |
| RTO | Target waktu pemulihan layanan | Ditetapkan, lalu diuji |
| RPO | Target kehilangan data maksimum | Selang antar backup |
| MTTR | Rata-rata waktu pemulihan | Rata-rata catatan insiden |
| Change failure rate | Proporsi perubahan yang gagal | Rilis gagal / total rilis |

RTO dan RPO adalah target, sedangkan MTTR dan durasi restore adalah hasil pengukuran. Bandingkan keduanya. Contoh hitungan availability: target 99,5% dalam 30 hari berarti jatah downtime sekitar 3,6 jam.

### Catat hasilnya

Isi satu baris per skenario di `docs/failure-tests.md`.

```markdown file=docs/failure-tests.md
# Hasil uji kegagalan

| Skenario | Tanggal | Durasi pemulihan | Gap dan tindakan |
|---|---|---|---|
| API Pod mati | | | |
| Deployment gagal | | | |
| CPU/memory tinggi | | | |
| Database restart | | | |
| VPS restart | | | |
| Image invalid | | | |
| Secret berubah | | | |
| Database hilang/korup | | | |
```

### Checklist

- [ ] Uji Pod deletion dan self-healing.
- [ ] Uji rollout failure dan rollback.
- [ ] Uji alert dengan kondisi terkontrol.
- [ ] Uji database restore ke instance/environment baru.
- [ ] Uji restart VPS dan recovery.
- [ ] Catat durasi pemulihan aktual.
- [ ] Dokumentasikan gap yang ditemukan dan tindakan perbaikan.
