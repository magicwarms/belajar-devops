## Modul 14: Security & Production Hardening

**Estimasi:** 10-12 jam. **Prasyarat:** Modul 6 (image bertanda tangan), Modul 9-11 (cluster dan chart), Modul 13 (namespace dev dan prod).
**Hasil akhir:** cluster menolak Pod berbahaya, secret tersimpan terenkripsi di Git, trafik antar-Pod dibatasi, restore database teruji dengan durasi tercatat, dan runbook insiden ada di repo.

### Kenapa modul ini

Modul sebelumnya sudah memasang sebagian kontrol: SSH key (Modul 1), container non-root (Modul 2 dan 9), dan signature image (Modul 6). Modul ini memeriksa apakah kontrol itu benar-benar berlaku, menutup celah yang tersisa, dan menyiapkan langkah saat salah satunya gagal.

Kerjakan menurut paparan. Dahulukan yang bisa dijangkau dari internet (SSH, ingress, pipeline CI), lalu yang membatasi kerusakan setelah penyerang masuk (RBAC, NetworkPolicy), lalu pemulihan.

### Konsep inti

| Area | Praktik | Bukti | Langkah |
|---|---|---|---|
| Linux | SSH, least privilege, patching | dry-run patch | 1 |
| Container | non-root, minimal, read-only | `docker inspect` | 2 |
| Image scanning | Trivy dan remediation | exit code 0 | 3 |
| Secrets | SOPS, ESO, rotasi | nilai `ENC[...]` | 4, 5 |
| Kubernetes | RBAC, NetworkPolicy, PSA | `can-i`, timeout | 6-8 |
| Supply chain | signature, provenance, policy | `cosign verify` | 9, 10 |
| TLS | lifecycle dan renewal | cek kedaluwarsa | 11 |
| Akses | permission dan token | daftar token | 12 |
| Backup dan DR | restore, RTO/RPO, runbook | drill tercatat | 13, 14 |

Satu kontrol bisa gagal, jadi pasang beberapa lapis. Contohnya, kalau image berbahaya lolos dari scan, Pod Security dan NetworkPolicy masih membatasi apa yang bisa ia lakukan.

### Tutorial langkah demi langkah

Jalankan perintah dari `~/devops-learning` di WSL2, kecuali ditandai lain.

#### Langkah 1: Patching otomatis (WSL2 dan VPS)

Paket lama dengan patch yang sudah tersedia adalah jalan masuk yang murah bagi penyerang. `unattended-upgrades` memasang update keamanan Ubuntu setiap hari. SSH hardening dan firewall sudah dibahas di Modul 1, 3, dan 11.

```conf file=/etc/apt/apt.conf.d/20auto-upgrades
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
```

```conf file=/etc/apt/apt.conf.d/52unattended-upgrades-local
Unattended-Upgrade::Remove-Unused-Dependencies "true";

// Di VPS ubah menjadi "true" supaya patch kernel ikut aktif.
// Di WSL2 biarkan "false".
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Automatic-Reboot-Time "03:30";
```

```bash
sudo apt-get update && sudo apt-get install -y unattended-upgrades
sudo systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
sudo unattended-upgrade --dry-run --debug 2>&1 | grep -iE 'allowed origins|upgraded'
systemctl list-timers 'apt-daily*'
test -f /var/run/reboot-required && echo "perlu reboot" || echo "tidak perlu reboot"
```

Secara default hanya repository Ubuntu yang diurus. Docker Engine dari `download.docker.com` dan K3s tidak ikut diperbarui. Di VPS, jadwalkan sendiri update Docker, dan ulangi instalasi K3s dengan versi baru (Modul 11).

```bash
sudo apt-get install --only-upgrade docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin
```

Untuk least privilege, ingat bahwa user `deploy` masuk grup `docker`, dan grup itu setara root. Kalau kamu memakai playbook Modul 5, ia juga punya `NOPASSWD:ALL`. Pakai key-nya hanya untuk deploy, dan pisahkan key CI dari key pribadi (Modul 6).

#### Langkah 2: Audit hardening container

`compose.yaml` (Modul 2) sudah meminta filesystem read-only dan capability kosong. Periksa hasilnya pada container yang berjalan, karena file bisa berubah tanpa ada yang sadar.

```bash
docker compose up -d --wait
docker inspect -f 'user={{.Config.User}}
readonly={{.HostConfig.ReadonlyRootfs}}
privileged={{.HostConfig.Privileged}}
capdrop={{.HostConfig.CapDrop}}
security={{.HostConfig.SecurityOpt}}' "$(docker compose ps -q api)"
docker compose exec api touch /app/coba
```

Hasil yang benar: `user=10001:10001`, `readonly=true`, `privileged=false`, `capdrop=[ALL]`, `no-new-privileges:true`, dan `touch` gagal. Periksa juga bahwa tidak ada container yang memasang Docker socket, karena itu sama dengan memberi akses root ke host.

```bash
docker ps -q | xargs -r docker inspect \
  -f '{{.Name}} {{range .Mounts}}{{.Source}} {{end}}' |
  grep docker.sock || echo "aman"
```

Lakukan hal yang sama di Kubernetes.

```bash
COLS='NAME:.metadata.name'
COLS+=',NONROOT:.spec.securityContext.runAsNonRoot'
COLS+=',READONLY:.spec.containers[*].securityContext.readOnlyRootFilesystem'
COLS+=',SA_TOKEN:.spec.automountServiceAccountToken'
kubectl -n devops-lab get pods -o custom-columns="$COLS"
```

Untuk minimal image, kunci base image ke digest supaya build hari ini dan bulan depan memakai isi yang sama. Ambil digest-nya, lalu tulis `FROM alpine:3.25@sha256:...` di Dockerfile. Dependabot dari Modul 6 akan membuka PR saat digest berubah. Tanpa pembaruan itu, pin digest membuat patch tidak pernah masuk.

```bash
docker buildx imagetools inspect alpine:3.25 --format '{{.Manifest.Digest}}'
```

#### Langkah 3: Scan dengan Trivy dan perbaiki

Pada Maret 2026 rilis Trivy sendiri pernah disusupi (Modul 6). Karena itu, pasang versi tertentu dan verifikasi signature-nya dengan Cosign yang sudah kamu pasang di Modul 6.

```bash
cd /tmp
BASE=https://github.com/aquasecurity/trivy/releases/download/v0.77.0
DEB=trivy_0.77.0_Linux-64bit.deb
curl -fsSLO "$BASE/$DEB"
curl -fsSLO "$BASE/$DEB.sigstore.json"
cosign verify-blob --bundle "$DEB.sigstore.json" \
  --certificate-identity-regexp '^https://github\.com/aquasecurity/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$DEB"
sudo dpkg -i "$DEB"
cd ~/devops-learning
```

Lanjutkan hanya kalau `cosign` mencetak `Verified OK`. Ada tiga jenis scan yang kamu pakai.

```bash
# 1. fs: dependency di go.sum, secret yang tertulis di file, dan salah konfigurasi
trivy fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL \
  --skip-dirs kubernetes/lab --exit-code 1 .

# 2. image: paket OS dan binary di dalam image
trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 devops-api:dev

# 3. config: Dockerfile, manifest, chart Helm, file IaC
trivy config --severity HIGH,CRITICAL --skip-dirs kubernetes/lab --exit-code 1 .
```

`kubernetes/lab/` dilewati karena berisi latihan Modul 8 yang sengaja polos. Perbaiki temuan menurut sumbernya.

| Sumber temuan | Perbaikan |
|---|---|
| Paket OS di base image | Naikkan base image, build dengan `--pull` |
| Dependency Go | `go get modul@versi`, `go mod tidy` |
| Standard library Go | Build ulang dengan Go terbaru |
| Salah konfigurasi | Ubah Dockerfile atau manifest |
| Belum ada perbaikan | Catat pengecualian dengan batas waktu |

Prioritaskan CRITICAL dan HIGH yang sudah punya perbaikan dan berada di jalur yang menerima input dari luar. Pengecualian harus punya alasan dan tanggal kedaluwarsa, supaya tidak menjadi daftar abaikan permanen.

```yaml file=.trivyignore.yaml
vulnerabilities:
  # Contoh bentuk. Ganti ID, alasan, dan tanggal sebelum dipakai.
  - id: CVE-0000-00000
    statement: Kode yang rentan tidak dipanggil. Disetujui GITHUB_USER.
    expired_at: 2027-03-01
```

Format YAML ini baru dibaca kalau kamu memberi `--ignorefile .trivyignore.yaml`. Di workflow Modul 6, pakai input `trivyignores: .trivyignore.yaml` pada step Trivy.

#### Langkah 4: Secret terenkripsi dengan SOPS dan age

Secret yang dibuat dengan `kubectl create secret` hanya ada di cluster. Kalau cluster hilang, nilainya ikut hilang. SOPS mengenkripsi **nilai** di dalam file YAML dan membiarkan nama key terbaca, sehingga file aman disimpan di Git dan diff-nya tetap berguna. age menyediakan pasangan kunci: public key untuk mengenkripsi, private key untuk membuka.

Git menyimpan history selamanya, jadi pakai key post-quantum yang tersedia sejak age 1.3. Paket `age` dari apt di Ubuntu 26.04 masih versi 1.2.1, jadi pasang `age-keygen` baru dengan Go dan panggil lewat path lengkapnya.

```bash
go install filippo.io/age/cmd/age-keygen@v1.4.0
cd /tmp
BASE=https://github.com/getsops/sops/releases/download/v3.13.3
curl -fsSLO "$BASE/sops-v3.13.3.linux.amd64"
curl -fsSLO "$BASE/sops-v3.13.3.checksums.txt"
curl -fsSLO "$BASE/sops-v3.13.3.checksums.sigstore.json"
cosign verify-blob --bundle sops-v3.13.3.checksums.sigstore.json \
  --certificate-identity-regexp '^https://github\.com/getsops/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  sops-v3.13.3.checksums.txt
sha256sum -c --ignore-missing sops-v3.13.3.checksums.txt
sudo install -m 0755 sops-v3.13.3.linux.amd64 /usr/local/bin/sops
cd ~/devops-learning
```

```bash
KEYGEN="$(go env GOPATH)/bin/age-keygen"
mkdir -p ~/.config/sops/age && chmod 700 ~/.config/sops/age
"$KEYGEN" -o ~/.config/sops/age/keys.txt
chmod 600 ~/.config/sops/age/keys.txt
```

`~/.config/sops/age/keys.txt` adalah lokasi yang dibaca SOPS secara default. Simpan salinannya di password manager. Tanpa file itu, secret terenkripsi tidak bisa dibuka lagi.

```yaml file=.sops.yaml
creation_rules:
  - path_regex: \.enc\.ya?ml$
    encrypted_regex: ^(data|stringData)$
    age: GANTI_AGE_PUBLIC_KEY
```

Isi public key (diawali `age1pq1`, sangat panjang), lalu enkripsi Secret yang sudah ada di cluster. Plaintext hanya lewat pipe dan tidak pernah ditulis ke disk.

```bash
sed -i "s/GANTI_AGE_PUBLIC_KEY/$("$KEYGEN" -y ~/.config/sops/age/keys.txt)/" .sops.yaml
mkdir -p kubernetes/secrets
ENC=kubernetes/secrets/devops-api-secret.enc.yaml
kubectl -n devops-lab get secret devops-api-secret -o json |
  jq '{apiVersion, kind, type, data,
       metadata: {name: .metadata.name, namespace: .metadata.namespace}}' |
  sops encrypt --filename-override "$ENC" --input-type json \
    --output-type yaml --output "$ENC"
grep -c 'ENC\[' "$ENC"
sops decrypt "$ENC" |
  kubectl apply --server-side --force-conflicts --dry-run=server -f -
git add .sops.yaml "$ENC"
```

Angka dari `grep` lebih besar dari nol berarti nilai sudah terenkripsi. Baris `git add` hanya menyiapkan commit. Periksa dengan `git diff --cached` sebelum commit.

Sekarang latih rotasi password. Urutannya penting: tulis file baru, ubah password di database, terapkan Secret, lalu restart Pod. Mengubah Secret saja tidak cukup, karena PostgreSQL membaca `POSTGRES_PASSWORD` hanya saat data directory kosong, dan environment variable di Pod tidak berubah tanpa restart.

```bash
NEW="$(openssl rand -hex 24)"
kubectl -n devops-lab create secret generic devops-api-secret \
  --from-literal=POSTGRES_PASSWORD="$NEW" \
  --from-literal=DATABASE_URL="postgres://app:$NEW@postgres:5432/appdb?sslmode=disable" \
  --dry-run=client -o json |
  sops encrypt --filename-override "$ENC" --input-type json \
    --output-type yaml --output "$ENC"
echo "ALTER USER app PASSWORD '$NEW';" |
  kubectl -n devops-lab exec -i postgres-0 -- psql -U app -d appdb
unset NEW
sops decrypt "$ENC" | kubectl apply --server-side --force-conflicts -f -
kubectl -n devops-lab rollout restart deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api
curl -s http://devops-api.localtest.me/ready
```

Di antara perintah `ALTER USER` dan selesainya restart, Pod lama tidak bisa membuka koneksi baru. Untuk rotasi tanpa jeda di production, siapkan dua user database yang dipakai bergantian.

> [!NOTE]
> Argo CD tidak mendekripsi file SOPS sendiri. Untuk GitOps penuh kamu butuh plugin seperti KSOPS, atau External Secrets di langkah berikut. Di lab, Secret cukup diterapkan manual seperti di atas.

#### Langkah 5: External Secrets Operator (konsep)

External Secrets Operator (ESO) menyalin nilai dari secret manager (Vault, OpenBao, AWS Secrets Manager, dan lainnya) ke objek `Secret` Kubernetes secara berkala. Di Git hanya ada petunjuk lokasi, bukan nilainya.

| Kondisi | Pilihan |
|---|---|
| Satu cluster, tim kecil, tanpa secret manager | SOPS |
| Sudah punya secret manager | ESO |
| Banyak cluster berbagi secret yang sama | ESO |
| Butuh audit log tiap pembacaan | Secret manager dan ESO |
| Rotasi dikelola pusat | ESO |

Bentuk konfigurasinya seperti ini. Blok ini ilustrasi dan butuh Vault atau OpenBao yang berjalan.

```yaml
apiVersion: external-secrets.io/v1
kind: SecretStore
metadata:
  name: vault
  namespace: devops-lab
spec:
  provider:
    vault:
      server: https://vault.example.com
      path: secret
      version: v2
      auth:
        kubernetes:
          mountPath: kubernetes
          role: devops-api
---
apiVersion: external-secrets.io/v1
kind: ExternalSecret
metadata:
  name: devops-api-secret
  namespace: devops-lab
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: vault
    kind: SecretStore
  target:
    name: devops-api-secret
  data:
    - secretKey: DATABASE_URL
      remoteRef:
        key: devops-api
        property: database_url
```

Instalasinya lewat chart `external-secrets/external-secrets` (versi 2.15.0, repository `https://charts.external-secrets.io`). Setelah ESO memperbarui `Secret`, Pod yang memakai environment variable tetap perlu di-restart. Secret manager juga menjadi komponen yang harus kamu backup dan jaga ketersediaannya.

#### Langkah 6: RBAC dan ServiceAccount

RBAC menjawab "siapa boleh melakukan apa pada resource mana". **Role** berlaku di satu namespace, **ClusterRole** di seluruh cluster, dan **RoleBinding** menempelkan Role ke user atau ServiceAccount. Buat akses baca-saja untuk memeriksa aplikasi, tanpa bisa membaca Secret atau masuk ke Pod.

```yaml file=kubernetes/security/rbac.yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: devops-viewer
  namespace: devops-lab
automountServiceAccountToken: false
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: devops-viewer
  namespace: devops-lab
rules:
  - apiGroups: [""]
    resources: ["pods", "pods/log", "services", "events", "configmaps"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["apps"]
    resources: ["deployments", "replicasets", "statefulsets"]
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: devops-viewer
  namespace: devops-lab
subjects:
  - kind: ServiceAccount
    name: devops-viewer
    namespace: devops-lab
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: devops-viewer
```

```bash
kubectl apply -f kubernetes/security/rbac.yaml
AS=system:serviceaccount:devops-lab:devops-viewer
kubectl -n devops-lab auth can-i list pods --as="$AS"               # yes
kubectl -n devops-lab auth can-i get pods --subresource=log --as="$AS"   # yes
kubectl -n devops-lab auth can-i get secrets --as="$AS"             # no
kubectl -n devops-lab auth can-i create pods --subresource=exec --as="$AS"  # no
kubectl -n devops-lab auth can-i delete deployments --as="$AS"      # no
kubectl get clusterrolebindings -o wide | grep cluster-admin
```

Perintah terakhir menampilkan siapa yang memegang `cluster-admin`. Setiap nama di sana harus bisa kamu jelaskan. Aplikasi sendiri tidak memanggil API Kubernetes, sehingga chart Modul 10 mematikan token-nya dengan `automountServiceAccountToken: false`.

#### Langkah 7: NetworkPolicy

Tanpa NetworkPolicy, semua Pod bisa menghubungi semua Pod. Aturan ini hanya berlaku kalau CNI menegakkannya. kind sejak v0.24 menegakkannya lewat kindnet, dan K3s punya network policy controller bawaan yang aktif kecuali dijalankan dengan `--disable-network-policy`. Pada CNI tanpa dukungan, objeknya diterima tetapi tidak berefek, jadi selalu uji.

Kebijakan di bawah menutup semua ingress di `devops-lab`, lalu membuka jalur yang dibutuhkan saja: Traefik dan Prometheus ke API, serta API (dari namespace aplikasi) ke PostgreSQL. Egress API dibatasi ke DNS dan PostgreSQL.

```yaml file=kubernetes/security/network-policies.yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny-ingress
  namespace: devops-lab
spec:
  podSelector: {}
  policyTypes: ["Ingress"]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: api-ingress
  namespace: devops-lab
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: devops-api
  policyTypes: ["Ingress"]
  ingress:
    - from:
        # Traefik ada di namespace traefik (kind) atau kube-system (K3s).
        - namespaceSelector:
            matchExpressions:
              - key: kubernetes.io/metadata.name
                operator: In
                values: ["traefik", "kube-system"]
          podSelector:
            matchLabels:
              app.kubernetes.io/name: traefik
        # Prometheus dari Modul 12 mengambil /metrics.
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: monitoring
      ports:
        - protocol: TCP
          port: 8080
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: api-egress
  namespace: devops-lab
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: devops-api
  policyTypes: ["Egress"]
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
          podSelector:
            matchLabels:
              k8s-app: kube-dns
      ports:
        - protocol: UDP
          port: 53
        - protocol: TCP
          port: 53
    - to:
        - podSelector:
            matchLabels:
              app.kubernetes.io/name: postgres
      ports:
        - protocol: TCP
          port: 5432
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: postgres-ingress
  namespace: devops-lab
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: postgres
  policyTypes: ["Ingress"]
  ingress:
    - from:
        - namespaceSelector:
            matchExpressions:
              - key: kubernetes.io/metadata.name
                operator: In
                values: ["devops-lab", "devops-dev", "devops-staging", "devops-prod"]
          podSelector:
            matchLabels:
              app.kubernetes.io/name: devops-api
      ports:
        - protocol: TCP
          port: 5432
---
# Untuk insiden: Pod berlabel status=karantina tidak boleh masuk maupun keluar.
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: quarantine
  namespace: devops-lab
spec:
  podSelector:
    matchLabels:
      status: karantina
  policyTypes: ["Ingress", "Egress"]
---
# K3s dengan HTTP-01: Pod solver cert-manager harus bisa dihubungi saat renewal.
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-acme-solver
  namespace: devops-lab
spec:
  podSelector:
    matchLabels:
      acme.cert-manager.io/http01-solver: "true"
  policyTypes: ["Ingress"]
  ingress:
    - ports:
        - protocol: TCP
          port: 8089
```

NetworkPolicy bersifat menambah izin: Pod yang dipilih beberapa policy mendapat gabungan semua aturan `allow`. Karena itu policy `quarantine` baru efektif kalau Pod juga tidak lagi cocok dengan selector policy lain (lihat runbook di Langkah 14).

`allow-acme-solver` menjaga renewal TLS di K3s (Modul 11). Tanpa izin itu, default deny memblokir Pod solver HTTP-01, dan kegagalannya baru terasa saat sertifikat hampir habis. Setelah menerapkan policy di K3s, ulangi uji renewal Modul 11 Langkah 15 dengan issuer staging. Di kind, aturan ini tidak berefek.

Koneksi database yang sudah terbuka bisa tetap hidup setelah aturan diterapkan. Restart API supaya pengujian memakai koneksi baru.

```bash
kubectl apply -f kubernetes/security/network-policies.yaml
kubectl -n devops-lab rollout restart deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api
curl -s http://devops-api.localtest.me/ready          # Traefik, API, dan DB tersambung

# dua perintah berikut HARUS gagal: namespace default tidak diizinkan
kubectl -n default run np-api --rm -i --restart=Never --image=busybox:1.38 -- \
  wget -qO- -T 3 http://devops-api.devops-lab.svc/health
kubectl -n default run np-db --rm -i --restart=Never --image=postgres:18-alpine -- \
  pg_isready -h postgres.devops-lab.svc -t 3
```

Hasil yang benar: `wget` melapor `download timed out`, dan `pg_isready` melapor `no response`. `kubectl port-forward` tetap bisa menembus karena ia tidak melewati jaringan Pod, jadi batasi juga siapa yang boleh melakukannya lewat RBAC.

#### Langkah 8: Pod Security Admission

Pod Security Admission bawaan Kubernetes memeriksa Pod terhadap tiga standar: `privileged`, `baseline`, dan `restricted`. Modul 9 memasang `enforce: baseline` dan `warn: restricted`. Manifest dan chart kamu sudah memenuhi `restricted`, jadi naikkan levelnya. Dry run di server lebih dulu menunjukkan Pod yang akan melanggar.

```bash
kubectl label --dry-run=server --overwrite namespace devops-lab \
  pod-security.kubernetes.io/enforce=restricted
```

Kalau tidak ada peringatan, terapkan. Namespace `devops-dev`, `devops-staging`, dan `devops-prod` berasal dari Modul 13. Hapus dari daftar yang belum kamu buat.

```bash
for ns in devops-lab devops-dev devops-staging devops-prod; do
  kubectl label --overwrite namespace "$ns" \
    pod-security.kubernetes.io/enforce=restricted \
    pod-security.kubernetes.io/enforce-version=v1.37 \
    pod-security.kubernetes.io/warn=restricted
done
sed -i 's/enforce: baseline/enforce: restricted/' kubernetes/00-namespace.yaml
kubectl -n devops-lab run root-pod --image=nginx:1.30-alpine
```

Perintah terakhir harus ditolak dengan `violates PodSecurity "restricted:v1.37"`. `enforce-version` dikunci supaya upgrade cluster tidak diam-diam mengubah aturan.

#### Langkah 9: Kyverno, satu policy untuk image

Pod Security tidak mengatur image mana yang boleh jalan. Kyverno bisa. Pasang dengan chart 3.10.0 (Kyverno 1.20, mendukung Kubernetes 1.34-1.37).

```bash
helm repo add kyverno https://kyverno.github.io/kyverno/
helm repo update
helm upgrade --install kyverno kyverno/kyverno -n kyverno --create-namespace \
  --version 3.10.0 --wait --timeout 5m
```

> [!NOTE]
> Kyverno 1.20 tidak lagi menjalankan `ClusterPolicy`, yang masih dipakai banyak tutorial. Pakai tipe berbasis CEL di `policies.kyverno.io`, seperti `ValidatingPolicy`.

Policy ini menolak image tanpa tag atau bertag `latest`, dan mewajibkan image `devops-api` dari GHCR memakai tag `sha-` atau digest. Image lokal `devops-api:dev` tetap lolos. Kyverno juga otomatis menerapkannya pada Deployment dan controller lain.

```yaml file=kubernetes/security/kyverno-image-policy.yaml
apiVersion: policies.kyverno.io/v1
kind: ValidatingPolicy
metadata:
  name: require-immutable-image
spec:
  validationActions:
    - Deny
  matchConstraints:
    namespaceSelector:
      matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values: ["devops-lab", "devops-dev", "devops-staging", "devops-prod"]
    resourceRules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE", "UPDATE"]
        resources: ["pods"]
  variables:
    - name: images
      expression: >-
        (object.spec.containers + object.spec.?initContainers.orValue([]))
        .map(c, c.image)
  validations:
    - expression: >-
        variables.images.all(i, i.contains('@sha256:') ||
        (i.matches(':[^/]+$') && !i.endsWith(':latest')))
      message: Image wajib punya tag selain latest, atau digest.
    - expression: >-
        variables.images.all(i, !i.matches('^ghcr[.]io/[^/]+/devops-api[:@]') ||
        i.matches('/devops-api(:sha-[0-9a-f]{7})?(@sha256:[0-9a-f]{64})?$'))
      message: Image devops-api dari GHCR wajib memakai tag sha-xxxxxxx atau digest.
```

```bash
kubectl apply -f kubernetes/security/kyverno-image-policy.yaml
kubectl get validatingpolicies
kubectl -n devops-lab set image deployment/devops-api api=nginx:latest --dry-run=server
```

Perintah terakhir harus ditolak oleh webhook Kyverno dengan pesan policy. `--dry-run=server` melewati admission tanpa mengubah apa pun.

#### Langkah 10: Verifikasi signature dengan Cosign

Signature yang tidak pernah diperiksa tidak melindungi apa pun. Verifikasi image dari Modul 6 dengan identitas yang ketat: hanya workflow `release.yaml` milik repo kamu. Untuk package private, jalankan `docker login ghcr.io` dulu.

```bash
IMAGE=ghcr.io/GITHUB_USER/devops-api:sha-GANTI_SHA
REPO='https://github\.com/GITHUB_USER/devops-learning'
IDENTITY="^$REPO/\.github/workflows/release\.yaml@refs/(heads/main|tags/v.*)\$"
cosign verify "$IMAGE" \
  --certificate-identity-regexp "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Ganti `devops-learning` di `REPO` dengan nama repo lain. Verifikasi harus gagal dengan `no matching CertificateIdentity`. Path image memakai huruf kecil, sedangkan identitas memakai huruf besar-kecil persis seperti di GitHub.

Kyverno bisa melakukan pemeriksaan yang sama saat admission. Mulai dengan `Audit` supaya kamu melihat hasilnya tanpa memblokir deploy.

```yaml file=kubernetes/security/kyverno-verify-signature.yaml
apiVersion: policies.kyverno.io/v1
kind: ImageValidatingPolicy
metadata:
  name: verify-devops-api-signature
spec:
  validationActions:
    - Audit
  webhookConfiguration:
    timeoutSeconds: 30
  matchConstraints:
    namespaceSelector:
      matchExpressions:
        - key: kubernetes.io/metadata.name
          operator: In
          values: ["devops-lab", "devops-dev", "devops-staging", "devops-prod"]
    resourceRules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE", "UPDATE"]
        resources: ["pods"]
  matchImageReferences:
    - glob: ghcr.io/GITHUB_USER/devops-api*
  # Package private: buat secret docker-registry ghcr-pull di namespace kyverno,
  # lalu aktifkan dua baris berikut.
  # credentials:
  #   secrets: ["ghcr-pull"]
  validationConfigurations:
    mutateDigest: false
    verifyDigest: false
    required: true
  attestors:
    - name: release
      cosign:
        keyless:
          identities:
            - issuer: https://token.actions.githubusercontent.com
              subjectRegExp: "^https://github[.]com/GITHUB_USER/devops-learning/\
                [.]github/workflows/release[.]yaml@refs/(heads/main|tags/v.*)$"
        ctlog:
          url: https://rekor.sigstore.dev
  validations:
    - expression: >-
        images.containers.map(i, verifyImageSignatures(i, [attestors.release]))
        .all(n, n > 0)
      message: Image tidak punya signature dari workflow release repo ini.
```

```bash
kubectl apply -f kubernetes/security/kyverno-verify-signature.yaml
kubectl -n devops-dev rollout restart deployment/devops-api
kubectl -n devops-dev get policyreports
```

`mutateDigest: false` mencegah Kyverno menulis ulang image di Deployment, yang akan membuat Argo CD terus melihat perbedaan dengan Git. Setelah laporan bersih untuk semua image yang sah, ubah `Audit` menjadi `Deny`.

#### Langkah 11: Lifecycle dan renewal TLS

Sertifikat kedaluwarsa memutus layanan sama pastinya dengan server mati. Renewal otomatis sudah kamu pasang di Modul 3 (VPS dengan Nginx) dan Modul 11 (cert-manager di K3s). Yang perlu ditambahkan adalah pemeriksaan dari luar, yang tidak bergantung pada mekanisme renewal itu sendiri.

```bash file=scripts/check-tls.sh
#!/usr/bin/env bash
# Gagal bila sertifikat host kedaluwarsa dalam N hari.
# Pemakaian: ./scripts/check-tls.sh HOST [HARI] [PORT]
set -euo pipefail

HOST="${1:?pemakaian: check-tls.sh HOST [HARI] [PORT]}"
DAYS="${2:-14}"
PORT="${3:-443}"

CERT="$(openssl s_client -connect "$HOST:$PORT" -servername "$HOST" \
  </dev/null 2>/dev/null | openssl x509)" || {
  echo "GAGAL: tidak bisa mengambil sertifikat dari $HOST:$PORT" >&2
  exit 2
}

openssl x509 -noout -subject -issuer -enddate <<<"$CERT"

if openssl x509 -noout -checkend "$((DAYS * 86400))" <<<"$CERT" >/dev/null; then
  echo "OK: masih berlaku lebih dari $DAYS hari"
else
  echo "PERINGATAN: kedaluwarsa dalam $DAYS hari atau kurang" >&2
  exit 1
fi
```

```bash
chmod +x scripts/check-tls.sh
./scripts/check-tls.sh github.com            # OK
./scripts/check-tls.sh github.com 4000       # sengaja gagal, exit code 1
echo "$?"
```

Jalankan untuk domainmu dari mesin lain lewat cron, dan kirim alert kalau exit code bukan 0. Uji juga mekanisme renewal-nya: `sudo certbot renew --dry-run` untuk Certbot, atau `cmctl renew` untuk cert-manager (Modul 11).

#### Langkah 12: Tinjau permission dan token

Buat daftar semua kredensial yang kamu buat sepanjang lab. Token yang tidak kamu ingat tidak akan pernah kamu cabut.

| Kredensial | Dipakai di | Hak minimum |
|---|---|---|
| `GITHUB_TOKEN` | Workflow | `permissions` per job |
| Key SSH deploy | Release ke VPS | User `deploy` |
| Deploy key GitOps | Workflow GitOps | Tulis, satu repo |
| Deploy key Argo CD | Argo CD | Baca, satu repo |
| PAT classic | Pull image di cluster | `read:packages` |
| Key age | SOPS dan backup | Hanya laptopmu |

Atur default `GITHUB_TOKEN` menjadi read-only dan wajibkan action di-pin ke SHA. Perintah kedua membuat workflow yang memakai tag langsung gagal.

```bash
R=GITHUB_USER/devops-learning
gh api -X PUT "repos/$R/actions/permissions/workflow" \
  -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false
gh api -X PUT "repos/$R/actions/permissions" \
  -F enabled=true -f allowed_actions=all -F sha_pinning_required=true
gh api "repos/$R/actions/permissions"
gh secret list -R "$R"
gh variable list -R "$R"
gh repo deploy-key list -R GITHUB_USER/devops-gitops
```

Hapus yang tidak dipakai, dan beri tanggal kedaluwarsa pada PAT.

#### Langkah 13: Restore drill, RTO, dan RPO

**RPO** adalah banyaknya data yang boleh hilang, ditentukan oleh jarak antar-backup. Backup harian berarti kamu bisa kehilangan sampai 24 jam data. **RTO** adalah lama pemulihan yang boleh terjadi, dan angkanya hanya bisa diketahui dengan berlatih. Backup terjadwal untuk VPS dengan Compose sudah kamu pasang di Modul 3. Untuk K3s, Modul 11 menyediakan script `scripts/backup-k3s.sh`, sedangkan timer systemd-nya dipasang di proyek akhir (Phase E). Untuk cluster kind, jalankan latihan restore ini.

```bash file=scripts/k8s-restore-drill.sh
#!/usr/bin/env bash
# Latihan restore: dump database lab, pulihkan ke database sementara, bandingkan.
set -euo pipefail

NS="${NS:-devops-lab}"
POD="${POD:-postgres-0}"
TARGET=restore_drill
DUMP="$(mktemp)"

in_pod() { kubectl -n "$NS" exec "$POD" -- "$@"; }
count_notes() { in_pod psql -U app -d "$1" -tAc 'select count(*) from notes'; }

cleanup() {
  in_pod dropdb -U app --if-exists "$TARGET" || true
  rm -f "$DUMP"
}
trap cleanup EXIT

expected="$(count_notes appdb)"
start=$SECONDS

in_pod pg_dump -U app -d appdb -Fc >"$DUMP"
in_pod createdb -U app "$TARGET"
kubectl -n "$NS" exec -i "$POD" -- \
  pg_restore -U app -d "$TARGET" --exit-on-error <"$DUMP"

actual="$(count_notes "$TARGET")"
echo "baris sumber=$expected hasil restore=$actual"
echo "durasi backup dan restore: $((SECONDS - start)) detik"

if [[ "$expected" != "$actual" ]]; then
  echo "GAGAL: jumlah baris berbeda" >&2
  exit 1
fi
echo "OK: restore berhasil"
```

```bash
chmod +x scripts/k8s-restore-drill.sh
./scripts/k8s-restore-drill.sh
```

Jalankan saat tidak ada yang menulis data. Catat durasinya di runbook. Durasi nyata saat bencana lebih lama, karena mencakup menyadari masalah, menyiapkan server, dan mengambil backup dari luar. Dump database tidak mencakup objek Kubernetes. Simpan manifest di Git, dan pertimbangkan Velero untuk mencadangkan objek cluster serta volume.

#### Langkah 14: Runbook incident response

Saat insiden, kamu tidak punya waktu merancang prosedur. Tulis sekarang, lalu latih satu skenario.

```markdown file=docs/runbook-incident.md
# Runbook Incident Response: devops-api

## Peran dan kontak

- Penanggung jawab insiden: GITHUB_USER
- Kanal komunikasi: GANTI_KANAL
- Catatan insiden: docs/incidents/TANGGAL-judul.md

## Tingkat keparahan

| Level | Contoh | Respons |
|---|---|---|
| SEV1 | Data bocor, layanan mati, secret production bocor | Segera |
| SEV2 | Error rate tinggi, satu komponen gagal | Hari yang sama |
| SEV3 | Temuan scan tanpa tanda eksploitasi | Terjadwal |

## Urutan kerja

1. Catat waktu mulai, gejala, dan siapa yang menemukan.
2. Simpan bukti sebelum mengubah apa pun: log, events, daftar Pod, digest image.
3. Batasi dampak (containment).
4. Hapus penyebab.
5. Pulihkan layanan dan verifikasi `/ready` serta `/version`.
6. Tulis postmortem dalam 3 hari kerja, tanpa menyalahkan orang.

## Simpan bukti

- `kubectl -n devops-lab get pods -o yaml > pods.yaml`
- `kubectl -n devops-lab get events --sort-by=.metadata.creationTimestamp`
- `kubectl -n devops-lab logs deploy/devops-api --all-containers > api.log`
- VPS: `docker compose logs --no-color > compose.log` dan `journalctl -u ssh`

## Skenario: secret bocor (token, password, private key)

1. Cabut atau ganti secret itu. Menghapus commit tidak cukup.
2. Rotasi password database (Modul 14, Langkah 4).
3. Hapus deploy key atau PAT di GitHub, lalu buat yang baru.
4. Periksa log akses sejak waktu bocor.

## Skenario: pipeline atau image dicurigai

1. Nonaktifkan workflow: `gh workflow disable release.yaml`.
2. Rotasi semua secret yang bisa dibaca workflow.
3. Verifikasi image yang berjalan dengan `cosign verify`.
4. Rollback ke tag terakhir yang terverifikasi (Modul 6 atau Modul 13).

## Skenario: Pod aplikasi diretas

1. Isolasi Pod dengan perintah di bawah. Kedua label wajib diubah bersamaan.
   `kubectl -n devops-lab label pod NAMA_POD --overwrite
   status=karantina app.kubernetes.io/name=karantina`
2. Pod keluar dari Service, penggantinya dibuat, dan policy `quarantine`
   memutus koneksi baru dari dan ke Pod itu.
3. Ambil log dan salin isi yang dibutuhkan, lalu hapus Pod.
4. Cari jalan masuknya sebelum menganggap selesai.

## Skenario: database hilang atau rusak

1. Hentikan penulisan: scale aplikasi ke 0.
2. Pulihkan backup terbaru ke database atau server baru, bukan menimpa bukti.
3. Hitung data yang hilang sejak backup (RPO aktual).
4. Arahkan aplikasi ke database hasil restore, lalu verifikasi.

## Target dan hasil latihan

| Tanggal | Skenario | RTO target | RTO aktual |
|---|---|---|---|
| GANTI_TANGGAL | Restore database | 30 menit | |

## Template postmortem

- Ringkasan dan dampak
- Garis waktu
- Akar masalah
- Yang membantu dan yang menghambat
- Tindakan perbaikan, pemilik, dan tenggat
```

### Uji gagal

Rusak aturan egress dengan sengaja. Hapus akses ke PostgreSQL, restart, lalu amati.

```bash
kubectl -n devops-lab patch networkpolicy api-egress --type=json \
  -p '[{"op":"remove","path":"/spec/egress/1"}]'
kubectl -n devops-lab rollout restart deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api --timeout=60s
kubectl -n devops-lab get pods
curl -s http://devops-api.localtest.me/ready
kubectl apply -f kubernetes/security/network-policies.yaml
kubectl -n devops-lab rollout status deployment/devops-api
```

Pod baru tetap `0/1 Ready` dan rollout macet, tetapi Pod lama terus melayani berkat `maxUnavailable: 0`. Setelah aturan diterapkan kembali, Pod baru menjadi Ready.

Coba juga membuka secret tanpa key, dan scan image lama. Keduanya harus gagal.

```bash
SOPS_AGE_KEY_FILE=/dev/null sops decrypt kubernetes/secrets/devops-api-secret.enc.yaml
trivy image --severity CRITICAL --exit-code 1 nginx:1.20
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `no matching creation rules` | Nama file tidak cocok | Akhiri dengan `.enc.yaml` |
| `Failed to get the data key` | Key age tidak ditemukan | Cek `SOPS_AGE_KEY_FILE` |
| `violates PodSecurity` | `securityContext` kurang | Samakan dengan Modul 9 |
| NetworkPolicy tidak berefek | CNI tidak menegakkan | Cek CNI, uji ulang |
| `/ready` 503 setelah policy | Egress atau label salah | `describe networkpolicy` |
| Policy Kyverno tidak jalan | Memakai `ClusterPolicy` | Pakai `ValidatingPolicy` |
| `UNAUTHORIZED` saat verifikasi | Package private | Isi `credentials` atau login |
| Identity mismatch | Huruf atau ref beda | Cek `GITHUB_USER` dan branch |
| Semua deploy ditolak webhook | Kyverno tidak sehat | `kubectl -n kyverno get pods` |

### Checklist

- [ ] Scan Docker image dengan Trivy dan perbaiki vulnerability prioritas.
- [ ] Jalankan workload sebagai non-root.
- [ ] Terapkan RBAC least privilege.
- [ ] Batasi komunikasi Pod dengan NetworkPolicy jika CNI mendukungnya.
- [ ] Kelola secret secara terenkripsi dan batasi akses.
- [ ] Tinjau permission GitHub Actions dan token registry.
- [ ] Verifikasi TLS dan proses renewal.
- [ ] Buat backup database dan uji restore.
- [ ] Dokumentasikan prosedur incident response.
- [ ] Aktifkan update keamanan otomatis dan cek hasil dry run.
- [ ] Rotasi password database tanpa menulis nilainya ke Git.
- [ ] Terapkan Pod Security `restricted` dan satu policy Kyverno.
- [ ] Verifikasi signature image dengan identitas workflow yang tepat.
- [ ] Catat RTO dan RPO dari latihan restore.

### Referensi

- [Automatic updates di Ubuntu Server](https://ubuntu.com/server/docs/how-to/software/automatic-updates/)
- [Trivy](https://trivy.dev/docs/latest/)
- [Trivy di GitHub](https://github.com/aquasecurity/trivy)
- [SOPS](https://github.com/getsops/sops)
- [age](https://github.com/FiloSottile/age)
- [External Secrets Operator](https://external-secrets.io/latest/)
- [RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)
- [Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/)
- [Kyverno](https://kyverno.io/docs/)
- [Cosign verify](https://docs.sigstore.dev/cosign/verifying/verify/)
- [cert-manager](https://cert-manager.io/docs/)
- [Velero](https://velero.io/docs/)
