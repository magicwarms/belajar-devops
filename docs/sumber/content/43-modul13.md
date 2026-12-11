## Modul 13: GitOps dengan Argo CD

**Estimasi:** 7-10 jam. **Prasyarat:** Modul 6 (image `sha-` di GHCR) dan Modul 8-10 (cluster `devops-lab`, Traefik, chart).

**Hasil akhir:** Argo CD menjalankan `devops-api` di `devops-dev` dan `devops-prod` dari repo `devops-gitops`. Image baru masuk ke dev lewat commit dari CI, naik ke prod lewat commit dan sync manual, dan mundur dengan `git revert`.

### Kenapa modul ini

Dengan `helm upgrade` dari laptop atau CI, pelaku deploy harus memegang kredensial cluster, dan tidak ada yang tahu apakah isi cluster masih sama dengan Git. **GitOps** membalik arahnya: controller di dalam cluster membaca Git, lalu menyamakan cluster dengannya. Riwayat deploy menjadi riwayat commit.

### Konsep inti

```text
repo devops-learning              repo devops-gitops            cluster kind
(kode, Dockerfile, CI)            (chart, values, argocd/)
      |                                  ^        ^
      | push                             |        | baca (read-only)
      v                                  |        |
  GitHub Actions --- commit tag baru ----+     Argo CD --> devops-dev   (auto)
      |                                             \----> devops-prod  (manual)
      v
    GHCR  <------------------------------------ pull image oleh node
```

| Istilah | Arti |
|---|---|
| Application | Satu sumber Git ke satu namespace |
| AppProject | Batas repo dan tujuan yang diizinkan |
| Sync | Menerapkan isi Git ke cluster |
| OutOfSync | Cluster berbeda dari Git |
| Health | Kondisi objek, terlepas dari sync |
| Self-heal | Membatalkan perubahan manual |
| Prune | Menghapus objek yang hilang dari Git |

Repo aplikasi dan repo konfigurasi dipisah karena tiga alasan. Hak tulisnya bisa berbeda, riwayat deploy tidak tercampur dengan riwayat kode, dan commit dari CI ke repo konfigurasi tidak memicu build ulang.

### Tutorial langkah demi langkah

#### Langkah 1: Pasang Argo CD

```bash
kubectl config use-context kind-devops-lab
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/install.yaml
kubectl -n argocd rollout status deploy/argocd-server --timeout=300s
kubectl -n argocd get pods
```

`--server-side` diperlukan karena CRD Argo CD terlalu besar untuk annotation yang dipakai apply biasa. Versi ditulis penuh di URL supaya pemasangan bisa diulang dengan hasil sama.

Pasang CLI dengan versi yang sama.

```bash
mkdir -p /tmp/argocd && cd /tmp/argocd
BASE=https://github.com/argoproj/argo-cd/releases/download/v3.6.6
curl -fsSLO "$BASE/argocd-linux-amd64"
curl -fsSLO "$BASE/cli_checksums.txt"
sha256sum -c --ignore-missing cli_checksums.txt
sudo install -m 0755 argocd-linux-amd64 /usr/local/bin/argocd
argocd version --client
cd ~/devops-learning
```

#### Langkah 2: Akses UI tanpa membukanya ke jaringan

Argo CD bisa mengubah apa saja yang diizinkan project-nya, jadi jangan beri Ingress di lab. Pakai port-forward yang hanya mendengar di `127.0.0.1`. Biarkan terminal pertama tetap berjalan.

```bash
kubectl -n argocd port-forward svc/argocd-server 8443:443
```

Di terminal kedua, login dengan password awal, ganti, lalu hapus Secret yang menyimpannya.

```bash
argocd admin initial-password -n argocd
argocd login localhost:8443 --username admin --insecure
argocd account update-password
kubectl -n argocd delete secret argocd-initial-admin-secret
```

`--insecure` melewati pemeriksaan sertifikat self-signed. Itu bisa diterima hanya karena koneksinya lewat loopback. UI ada di `https://localhost:8443`.

#### Langkah 3: Buat repo konfigurasi

File yang diawali `~/devops-gitops/` berada di repo baru ini, bukan di `devops-learning`.

```bash
cd ~
gh repo create devops-gitops --private --clone
cd ~/devops-gitops
mkdir -p charts envs/dev envs/prod argocd
cp -r ~/devops-learning/helm/devops-api charts/
```

Seluruh folder chart disalin, termasuk `templates/servicemonitor.yaml`. Mulai sekarang salinan inilah yang dibaca cluster. Kalau chart di repo aplikasi berubah, bawa perubahannya ke sini lewat commit.

#### Langkah 4: Values per environment

Setiap environment hanya menulis yang berbeda dari `values.yaml` chart.

```yaml file=~/devops-gitops/envs/dev/values.yaml
replicaCount: 1

image:
  # Huruf kecil semua.
  repository: ghcr.io/GITHUB_USER/devops-api
  # CI memperbarui baris ini.
  tag: sha-GANTI_SHA

imagePullSecrets:
  - name: ghcr-pull

config:
  LOG_LEVEL: debug

ingress:
  host: devops-api-dev.localtest.me
```

```yaml file=~/devops-gitops/envs/prod/values.yaml
replicaCount: 2

image:
  repository: ghcr.io/GITHUB_USER/devops-api
  # Hanya berubah lewat promosi yang di-review.
  tag: sha-GANTI_SHA

imagePullSecrets:
  - name: ghcr-pull

config:
  LOG_LEVEL: info

ingress:
  host: devops-api-prod.localtest.me
```

Isi `GITHUB_USER`, lalu ganti `sha-GANTI_SHA` dengan tag image yang sudah ada di GHCR.

```bash
cd ~/devops-gitops
git -C ~/devops-learning fetch origin
SHA="$(git -C ~/devops-learning rev-parse --short=7 origin/main)"
docker buildx imagetools inspect "ghcr.io/GITHUB_USER/devops-api:sha-$SHA" >/dev/null &&
  sed -i "s/sha-GANTI_SHA/sha-$SHA/" envs/dev/values.yaml envs/prod/values.yaml
helm lint charts/devops-api -f envs/dev/values.yaml
helm template devops-api charts/devops-api -n devops-prod \
  -f envs/prod/values.yaml | grep -E 'image:|host:|replicas:'
```

#### Langkah 5: Namespace, database, dan secret per environment

Dev tidak boleh bisa menyentuh data prod. Di lab, satu PostgreSQL di `devops-lab` dipakai bersama, tetapi tiap environment mendapat user dan database sendiri. Secret dibuat langsung di cluster dan tidak masuk Git.

```bash
HOST=postgres.devops-lab.svc.cluster.local:5432
for env in dev prod; do
  PASS="$(openssl rand -hex 24)"
  printf '%s\n' \
    "CREATE ROLE app_$env LOGIN PASSWORD '$PASS';" \
    "CREATE DATABASE appdb_$env OWNER app_$env;" \
    "REVOKE CONNECT ON DATABASE appdb_$env FROM PUBLIC;" |
    kubectl -n devops-lab exec -i postgres-0 -- \
      psql -U app -d appdb -v ON_ERROR_STOP=1
  kubectl create namespace "devops-$env"
  URL="postgres://app_$env:$PASS@$HOST/appdb_$env?sslmode=disable"
  kubectl -n "devops-$env" create secret generic devops-api-secret \
    --from-literal=DATABASE_URL="$URL"
done
unset PASS URL
```

Package GHCR private, jadi node butuh kredensial untuk menariknya. Pakai PAT `read:packages` dari Modul 6.

```bash
read -rsp 'PAT read:packages: ' PAT && echo
for env in dev prod; do
  kubectl -n "devops-$env" create secret docker-registry ghcr-pull \
    --docker-server=ghcr.io --docker-username=GITHUB_USER \
    --docker-password="$PAT"
done
unset PAT
```

#### Langkah 6: Beri Argo CD akses baca ke repo

Deploy key terikat pada satu repo dan secara default hanya bisa membaca. Argo CD mengenali kredensial dari Secret berlabel `repository`.

```bash
ssh-keygen -t ed25519 -N '' -C argocd-read -f /tmp/argocd_repo_key
gh repo deploy-key add /tmp/argocd_repo_key.pub \
  -R GITHUB_USER/devops-gitops --title argocd-read
kubectl -n argocd create secret generic repo-devops-gitops \
  --from-literal=type=git \
  --from-literal=url=git@github.com:GITHUB_USER/devops-gitops.git \
  --from-file=sshPrivateKey=/tmp/argocd_repo_key
kubectl -n argocd label secret repo-devops-gitops \
  argocd.argoproj.io/secret-type=repository
rm /tmp/argocd_repo_key /tmp/argocd_repo_key.pub
argocd repo list
```

Status repo harus `Successful`. Siapa pun yang bisa membaca Secret di namespace `argocd` mendapat key ini, jadi namespace itu hanya untuk admin cluster.

#### Langkah 7: AppProject dan Application

AppProject membatasi apa yang boleh dilakukan: hanya repo ini, hanya tiga namespace ini. Jangan taruh aplikasi di project `default`, yang mengizinkan semuanya.

```yaml file=~/devops-gitops/argocd/project.yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: devops
  namespace: argocd
spec:
  description: Aplikasi devops-api
  sourceRepos:
    - git@github.com:GITHUB_USER/devops-gitops.git
  destinations:
    - server: https://kubernetes.default.svc
      namespace: devops-dev
    - server: https://kubernetes.default.svc
      namespace: devops-staging
    - server: https://kubernetes.default.svc
      namespace: devops-prod
  clusterResourceWhitelist:
    - group: ""
      kind: Namespace
```

Dev memakai auto-sync dengan prune dan self-heal. `releaseName` menjaga nama objek tetap `devops-api`.

```yaml file=~/devops-gitops/argocd/app-dev.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: devops-api-dev
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: devops
  source:
    repoURL: git@github.com:GITHUB_USER/devops-gitops.git
    targetRevision: main
    path: charts/devops-api
    helm:
      releaseName: devops-api
      valueFiles:
        - ../../envs/dev/values.yaml
  destination:
    server: https://kubernetes.default.svc
    namespace: devops-dev
  syncPolicy:
    automated:
      enabled: true
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
```

Prod tidak punya blok `automated`, sehingga perubahan menunggu kamu menekan sync. Finalizer juga sengaja tidak dipakai: menghapus Application prod tidak ikut menghapus workload-nya.

```yaml file=~/devops-gitops/argocd/app-prod.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: devops-api-prod
  namespace: argocd
spec:
  project: devops
  source:
    repoURL: git@github.com:GITHUB_USER/devops-gitops.git
    targetRevision: main
    path: charts/devops-api
    helm:
      releaseName: devops-api
      valueFiles:
        - ../../envs/prod/values.yaml
  destination:
    server: https://kubernetes.default.svc
    namespace: devops-prod
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
```

Satu penyesuaian khusus kind: Traefik di NodePort tidak mengisi alamat di status Ingress, sehingga Argo CD menampilkan `Progressing` selamanya. Patch berikut menganggap Ingress sehat. Jangan pakai di cluster yang Ingress-nya mendapat alamat, karena menyembunyikan masalah nyata.

```yaml file=~/devops-gitops/argocd/argocd-cm-patch.yaml
data:
  resource.customizations.health.networking.k8s.io_Ingress: |
    hs = {}
    hs.status = "Healthy"
    return hs
```

Commit lebih dulu, karena Argo CD hanya membaca apa yang ada di GitHub.

```bash
cd ~/devops-gitops
git add -A
git commit -m "feat: chart, values, dan application devops-api"
git branch -M main
git push -u origin main
kubectl apply -f argocd/project.yaml -f argocd/app-dev.yaml -f argocd/app-prod.yaml
kubectl -n argocd patch configmap argocd-cm \
  --patch-file argocd/argocd-cm-patch.yaml
argocd app list
```

#### Langkah 8: Amati OutOfSync dan sync manual

Dev tersinkron sendiri. Prod berstatus `OutOfSync` dan `Missing` sampai kamu bertindak. Baca perbedaannya dulu, baru sync.

```bash
argocd app get devops-api-prod
argocd app diff devops-api-prod
argocd app sync devops-api-prod
argocd app wait devops-api-prod --health --timeout 180
curl -s http://devops-api-dev.localtest.me/version
curl -s http://devops-api-prod.localtest.me/version
```

`argocd app diff` keluar dengan exit code 1 saat ada perbedaan, jadi itu bukan error. Argo CD memeriksa repo secara berkala dalam hitungan menit. Tambahkan `--refresh` pada `argocd app get` kalau tidak mau menunggu.

#### Langkah 9: Uji self-heal dan prune sebelum mempercayainya

Ubah jumlah replica secara manual di kedua environment.

```bash
kubectl -n devops-dev scale deployment/devops-api --replicas=3
kubectl -n devops-prod scale deployment/devops-api --replicas=3
sleep 30
kubectl get deployment -A -l app.kubernetes.io/name=devops-api
argocd app list
```

Di dev, jumlahnya kembali ke 1. Di prod tetap 3 dan statusnya `OutOfSync`. Jalankan `argocd app sync devops-api-prod` untuk mengembalikannya.

Untuk prune, tambahkan objek lewat Git lalu hapus lagi.

```bash
cd ~/devops-gitops
cat > charts/devops-api/templates/percobaan.yaml <<'EOF'
apiVersion: v1
kind: ConfigMap
metadata:
  name: percobaan
data:
  catatan: hapus saya
EOF
git add charts && git commit -m "test: configmap percobaan" && git push
argocd app get devops-api-dev --refresh >/dev/null
argocd app wait devops-api-dev --sync --timeout 120
kubectl -n devops-dev get configmap percobaan

git rm charts/devops-api/templates/percobaan.yaml
git commit -m "test: hapus configmap percobaan" && git push
argocd app get devops-api-dev --refresh >/dev/null
argocd app wait devops-api-dev --sync --timeout 120
kubectl -n devops-dev get configmap percobaan      # NotFound
```

> [!WARNING]
> Prune juga menghapus objek yang hilang dari Git karena salah edit. Chart ini sengaja tidak memuat database atau PersistentVolumeClaim. Jangan nyalakan auto-prune untuk sumber yang memuat data sebelum kamu menguji akibatnya.

#### Langkah 10: CI memperbarui tag dev

CI tidak diberi akses ke cluster. Ia hanya menulis satu baris ke repo konfigurasi. `GITHUB_TOKEN` tidak bisa menulis ke repo lain, jadi pakai deploy key kedua yang punya hak tulis dan hanya berlaku di `devops-gitops`. PAT tidak dipakai karena haknya mengikuti akunmu.

```bash
ssh-keygen -t ed25519 -N '' -C gitops-write -f /tmp/gitops_write_key
gh repo deploy-key add /tmp/gitops_write_key.pub --allow-write \
  -R GITHUB_USER/devops-gitops --title ci-write
gh secret set GITOPS_DEPLOY_KEY -R GITHUB_USER/devops-learning \
  < /tmp/gitops_write_key
gh variable set GITOPS_ENABLED -R GITHUB_USER/devops-learning --body true
rm /tmp/gitops_write_key /tmp/gitops_write_key.pub
```

Workflow terpisah ini berjalan setelah Release sukses di `main`. Ia tidak menjalankan kode dari repo aplikasi.

```yaml file=.github/workflows/gitops.yaml
name: GitOps

on:
  workflow_run:
    workflows: [Release]
    types: [completed]
    branches: [main]

permissions: {}

concurrency:
  group: gitops-update
  cancel-in-progress: false

jobs:
  update-dev:
    name: Update tag dev
    if: >-
      vars.GITOPS_ENABLED == 'true' &&
      github.event.workflow_run.conclusion == 'success' &&
      github.event.workflow_run.event == 'push' &&
      github.event.workflow_run.head_repository.full_name == github.repository
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          repository: ${{ github.repository_owner }}/devops-gitops
          ref: main
          ssh-key: ${{ secrets.GITOPS_DEPLOY_KEY }}
      - name: Commit tag baru
        env:
          SHA: ${{ github.event.workflow_run.head_sha }}
        run: |
          TAG="sha-${SHA:0:7}"
          export TAG
          yq -i '.image.tag = strenv(TAG)' envs/dev/values.yaml
          git diff --quiet && { echo "tag sudah $TAG"; exit 0; }
          git config user.name 'github-actions[bot]'
          git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
          git commit -am "deploy(dev): devops-api $TAG"
          git push
```

Merge file ini ke `main` lewat PR. `workflow_run` hanya dibaca dari branch default. Setelah Release berikutnya hijau, periksa hasilnya.

```bash
gh run list --workflow gitops.yaml --limit 3
git -C ~/devops-gitops pull
git -C ~/devops-gitops log --oneline -3
```

Kalau job `deploy` ke VPS gagal, Release dianggap gagal dan tag dev tidak diperbarui.

#### Langkah 11: Promosikan ke prod

Promosi adalah commit yang menyalin tag yang sudah teruji di dev. Tidak ada build ulang, jadi artefaknya sama persis. Lakukan lewat PR supaya ada jejak review. Kalau tag prod sudah sama dengan dev, belum ada yang perlu dipromosikan, jadi tunggu satu rilis baru.

```bash
cd ~/devops-gitops
git switch main && git pull
TAG="$(grep -oE 'sha-[0-9a-f]{7}' envs/dev/values.yaml)"
git switch -c "promote/$TAG"
sed -i -E "s/sha-[0-9a-f]{7}/$TAG/" envs/prod/values.yaml
git commit -am "deploy(prod): devops-api $TAG"
git push -u origin "promote/$TAG"
gh pr create --fill
gh pr diff
gh pr merge --squash --delete-branch
```

Merge belum mengubah prod. Periksa lalu sync.

```bash
argocd app get devops-api-prod --refresh
argocd app diff devops-api-prod
argocd app sync devops-api-prod
argocd app wait devops-api-prod --health --timeout 180
```

#### Langkah 12: Rollback dengan git revert

Kembalikan Git, lalu biarkan Argo CD menyamakan cluster. Sebelum revert, pastikan `git show` memang menampilkan commit promosi terakhir, bukan commit awal repo.

```bash
cd ~/devops-gitops
git switch main && git pull
HASH="$(git log -1 --format=%h -- envs/prod/values.yaml)"
git show --stat "$HASH"
git revert --no-edit "$HASH"
git push
argocd app get devops-api-prod --refresh
argocd app sync devops-api-prod
argocd app wait devops-api-prod --health --timeout 180
curl -s http://devops-api-prod.localtest.me/version
```

Hindari `argocd app rollback`. Perintah itu mengembalikan cluster sementara Git tetap menunjuk versi baru, sehingga sync berikutnya memasang lagi versi bermasalah. Ia juga ditolak saat auto-sync aktif. Rollback manifest tidak membatalkan perubahan schema database.

#### Langkah 13: Tambah environment staging

Pola yang sama berlaku untuk environment ketiga.

```bash
cd ~/devops-gitops
git switch main && git pull
mkdir -p envs/staging
sed 's/devops-api-prod\./devops-api-staging./' envs/prod/values.yaml \
  > envs/staging/values.yaml
sed 's/prod/staging/g' argocd/app-prod.yaml > argocd/app-staging.yaml
git add envs/staging argocd/app-staging.yaml
git commit -m "feat: environment staging" && git push
```

Ulangi kedua loop di Langkah 5 dengan `for env in staging`, lalu pasang Application-nya.

```bash
kubectl apply -f argocd/app-staging.yaml
argocd app sync devops-api-staging
curl -s http://devops-api-staging.localtest.me/version
```

Urutan promosi sekarang dev, staging, prod. Salin tag dengan cara Langkah 11 dari file environment sebelumnya.

#### Langkah 14: ApplicationSet (lanjutan)

Tiga file Application yang hampir sama bisa dibuat dari satu **ApplicationSet**. Berguna saat environment atau cluster bertambah. Blok ini ilustrasi: jangan diterapkan di atas Application yang sudah ada, dan ingat bahwa menghapus ApplicationSet menghapus semua Application buatannya.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: devops-api
  namespace: argocd
spec:
  goTemplate: true
  goTemplateOptions: ["missingkey=error"]
  generators:
    - list:
        elements:
          - env: dev
          - env: staging
          - env: prod
  template:
    metadata:
      name: "devops-api-{{.env}}"
    spec:
      project: devops
      source:
        repoURL: git@github.com:GITHUB_USER/devops-gitops.git
        targetRevision: main
        path: charts/devops-api
        helm:
          releaseName: devops-api
          valueFiles:
            - "../../envs/{{.env}}/values.yaml"
      destination:
        server: https://kubernetes.default.svc
        namespace: "devops-{{.env}}"
```

### Uji gagal

Promosikan tag yang tidak pernah dibangun.

```bash
cd ~/devops-gitops
git switch main && git pull
sed -i -E "s/sha-[0-9a-f]{7}/sha-0000000/" envs/prod/values.yaml
git commit -am "test: tag yang tidak ada" && git push
argocd app get devops-api-prod --refresh >/dev/null
argocd app sync devops-api-prod
argocd app wait devops-api-prod --health --timeout 180
kubectl -n devops-prod get pods
curl -s http://devops-api-prod.localtest.me/version
```

`wait` gagal, Pod baru berstatus `ImagePullBackOff`, dan Pod lama tetap melayani berkat `maxUnavailable: 0`. Perhatikan bahwa `Synced` hanya berarti cluster sama dengan Git, bukan bahwa aplikasinya sehat. Pulihkan lewat Git.

```bash
git revert --no-edit HEAD && git push
argocd app get devops-api-prod --refresh >/dev/null
argocd app sync devops-api-prod
argocd app wait devops-api-prod --health --timeout 180
```

Lalu hapus Deployment dev dengan `kubectl -n devops-dev delete deployment devops-api` dan amati self-heal membuatnya lagi.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `ComparisonError` | Key atau URL repo salah | `argocd repo list` |
| `destination ... not permitted` | Batas AppProject | Tambah namespace |
| `Progressing` terus | Ingress tanpa alamat | Patch health Ingress |
| `ImagePullBackOff` | Tag atau `ghcr-pull` | `kubectl describe pod` |
| `CreateContainerConfigError` | Secret belum dibuat | Ulangi Langkah 5 |
| `/ready` 503 | URL database salah | `kubectl logs` |
| Selalu `OutOfSync` | Field diubah controller lain | `argocd app diff` |
| Workflow GitOps dilewati | Variabel belum diset | Cek `GITOPS_ENABLED` |
| Push dari CI ditolak | Deploy key tanpa hak tulis | `--allow-write` |
| Sync gagal tidak diulang | Commit sama sudah dicoba | Commit perbaikan |

### Checklist

- [ ] Pisahkan repository application source dan environment configuration.
- [ ] Install Argo CD.
- [ ] Daftarkan aplikasi dari Git repository.
- [ ] Amati status OutOfSync dan Synced.
- [ ] Uji manual sync dan automated sync.
- [ ] Pahami self-heal dan prune sebelum mengaktifkannya.
- [ ] Gunakan environment dev/staging/prod dengan values terpisah.
- [ ] Lakukan rollback melalui Git revert.
- [ ] Lindungi akses Argo CD dan credential repository.
- [ ] CI memperbarui tag dev tanpa memegang kredensial cluster.
- [ ] Prod hanya berubah lewat PR dan sync manual.

### Referensi

- [Argo CD](https://argo-cd.readthedocs.io/en/stable/)
- [argoproj/argo-cd](https://github.com/argoproj/argo-cd)
- [argoproj/argocd-example-apps](https://github.com/argoproj/argocd-example-apps)
- [Automated sync](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/)
- [Declarative setup](https://argo-cd.readthedocs.io/en/stable/operator-manual/declarative-setup/)
- [ApplicationSet](https://argo-cd.readthedocs.io/en/stable/operator-manual/applicationset/)
- [OpenGitOps](https://opengitops.dev/)
