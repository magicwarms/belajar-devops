## Modul 6: CI/CD dengan GitHub Actions

**Estimasi:** 10-14 jam. **Prasyarat:** Modul 0-3 (repo `devops-learning` di GitHub dan `scripts/deploy.sh`). VPS opsional.

**Hasil akhir:** pull request yang gagal test terlihat merah, setiap commit di `main` menjadi image bertanda tangan di GHCR, dan server menjalankan image itu dengan health check dan rollback.

### Kenapa modul ini

Sampai Modul 5, kamu sendiri yang menjalankan test, build, dan deploy. Hasilnya bergantung pada ingatanmu dan isi laptop. Pipeline memindahkan urutan itu ke file yang di-review seperti kode, dijalankan di mesin bersih, dan meninggalkan log. Aturan yang dijaga: hanya image yang lolos pipeline yang sampai ke server.

### Konsep inti

```text
Pull request (ci.yaml)
  test ---------+
  lint ---------+--> build image --> scan Trivy
  lint workflow +

Push ke main atau git tag v* (release.yaml)
  ci.yaml tanpa build
    --> build --> scan --> push sha-xxxxxxx --> sign      (job build)
    --> verifikasi signature                              (job verify)
    --> deploy --> health check --> rollback bila gagal   (job deploy)
```

| Istilah | Arti |
|---|---|
| Workflow | File YAML di `.github/workflows/` |
| Job | Kumpulan step pada satu runner |
| Runner | Mesin sementara yang menjalankan job |
| Action | Step siap pakai dari repo lain |
| `GITHUB_TOKEN` | Token sementara untuk satu job |

#### Kenapa action di-pin ke commit SHA

Tag Git bisa dipindahkan ke commit lain. Pada 19 Maret 2026, penyerang yang memegang credential curian memaksa 76 dari 77 tag `aquasecurity/trivy-action` menunjuk ke kode pencuri credential, dan merilis Trivy v0.69.4 yang juga berisi malware. Workflow yang memakai `trivy-action@<tag>` menjalankan kode itu di runner, dengan akses ke secret job, tanpa satu baris pun berubah di repo korban ([advisory resmi](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)).

Commit SHA menunjuk satu isi yang tidak bisa diganti. Ada satu catatan dari insiden yang sama: SHA `trivy-action` yang lebih tua dari April 2025 masih memanggil action lain lewat tag. Jadi periksa juga dependency tidak langsung, dan pin versi tool yang diunduh action (`version:`).

#### Permission minimum

| Job | Permission | Untuk |
|---|---|---|
| CI (test, lint, build) | `contents: read` | Checkout |
| `build` (release) | `packages: write`, `id-token: write` | Push, signing |
| `verify` | `packages: read` | Membaca signature |
| `deploy` | `contents: read`, `packages: read` | Server pull image |

`id-token: write` mengizinkan job meminta token OIDC. Cosign menukarnya dengan sertifikat berumur pendek (**keyless signing**), sehingga tidak ada private key yang harus disimpan. Sertifikat itu memuat identitas workflow, dan identitas itulah yang diperiksa saat verifikasi.

> [!NOTE]
> Keyless signing mencatat identitas workflow (owner, repo, file, ref) di log transparansi publik Rekor, juga untuk repo private. Kalau nama repo tidak boleh diketahui publik, jangan pakai mode ini.

### Tutorial langkah demi langkah

#### Langkah 1: Workflow CI untuk pull request

Workflow ini berjalan di setiap PR ke `main`. Image baru dibangun setelah semua pemeriksaan lolos.

```yaml file=.github/workflows/ci.yaml
name: CI

on:
  pull_request:
    branches: [main]
  workflow_call:

permissions:
  contents: read

defaults:
  run:
    shell: bash

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  test:
    name: Unit test
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5 # v7.1.0
        with:
          go-version: "1.27"
          check-latest: true
          cache-dependency-path: app/backend/go.sum
      - name: Vet dan unit test
        working-directory: app/backend
        run: |
          go vet ./...
          go test -race -count=1 ./...

  lint:
    name: Lint
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5 # v7.1.0
        with:
          go-version: "1.27"
          check-latest: true
          cache-dependency-path: app/backend/go.sum
      - uses: golangci/golangci-lint-action@ba0d7d2ec06a0ea1cb5fa41b2e4a3ab91d21278a # v9.3.0
        with:
          version: v2.16.0
          working-directory: app/backend

  workflow-lint:
    name: Lint workflow
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/setup-go@d8cbb8045d7f43706b9177cceb36c1f91a6644d5 # v7.1.0
        with:
          go-version: "1.27"
          check-latest: true
          cache: false
      - run: go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.12

  build:
    name: Build dan scan image
    needs: [test, lint, workflow-lint]
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-24.04
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069 # v4.4.1
      - uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0
        with:
          context: app/backend
          load: true
          tags: devops-api:ci
      - uses: aquasecurity/trivy-action@ed142fd0673e97e23eac54620cfb913e5ce36c25 # v0.36.0
        with:
          version: v0.77.0
          image-ref: devops-api:ci
          severity: CRITICAL,HIGH
          ignore-unfixed: true
          exit-code: "1"
```

- `pull_request`, bukan `pull_request_target`. Yang kedua berjalan dengan token dan secret repo utama, sehingga berbahaya untuk mem-build kode dari PR.
- `workflow_call` membuat workflow release memakai ulang pemeriksaan yang sama.
- `persist-credentials: false` mencegah token tertinggal di konfigurasi Git runner.
- `ignore-unfixed` hanya menggagalkan pipeline untuk CVE yang sudah punya perbaikan, jadi kegagalannya selalu bisa kamu tindak.
- Runner memakai `ubuntu-24.04` karena actionlint 1.7.12 belum mengenal label `ubuntu-26.04`. Aplikasi dibangun di dalam container, jadi OS runner tidak menentukan isi image.

#### Langkah 2: Workflow release

Satu file memuat tiga job setelah test: bangun dan tanda tangani, verifikasi, lalu deploy.

```yaml file=.github/workflows/release.yaml
name: Release

on:
  push:
    branches: [main]
    tags: ["v*.*.*"]
  workflow_dispatch:
    inputs:
      tag:
        description: Deploy ulang tag sha-xxxxxxx. Kosong berarti build commit ini.
        required: false
        type: string

permissions: {}

defaults:
  run:
    shell: bash

env:
  OIDC_ISSUER: https://token.actions.githubusercontent.com
  IDENTITY: "^https://github[.]com/${{ github.repository }}/\
    [.]github/workflows/release[.]yaml@refs/(heads/main|tags/v.*)$"

jobs:
  test:
    name: Test dan lint
    if: ${{ !inputs.tag }}
    uses: ./.github/workflows/ci.yaml
    permissions:
      contents: read

  build:
    name: Build, scan, push, sign
    needs: test
    if: github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/v')
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    permissions:
      contents: read
      packages: write
      id-token: write
    outputs:
      tag: ${{ steps.vars.outputs.tag }}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false

      - id: vars
        name: Nama image dan tag
        run: |
          owner="${GITHUB_REPOSITORY_OWNER,,}"
          sha="${GITHUB_SHA:0:7}"
          {
            echo "image=ghcr.io/$owner/devops-api"
            echo "tag=sha-$sha"
            echo "sha=$sha"
          } >>"$GITHUB_OUTPUT"

      - uses: docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069 # v4.4.1
      - uses: sigstore/cosign-installer@881c63bd87e38389154debd8331404ce7ca8a3ab # v4.1.4
        with:
          cosign-release: v3.1.6
      - uses: docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550 # v4.8.0
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - id: cek
        name: Cek apakah commit ini sudah punya image
        env:
          REF: ${{ steps.vars.outputs.image }}:${{ steps.vars.outputs.tag }}
        run: |
          if digest="$(docker buildx imagetools inspect "$REF" \
            --format '{{.Manifest.Digest}}' 2>/dev/null)"; then
            echo "digest=$digest" >>"$GITHUB_OUTPUT"
          fi

      - id: meta
        uses: docker/metadata-action@dc802804100637a589fabce1cb79ff13a1411302 # v6.2.0
        with:
          images: ${{ steps.vars.outputs.image }}
          flavor: latest=false
          tags: type=raw,value=${{ steps.vars.outputs.tag }}

      - name: Build untuk di-scan
        if: steps.cek.outputs.digest == ''
        uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0
        with:
          context: app/backend
          load: true
          provenance: false
          tags: devops-api:scan
          build-args: |
            VERSION=${{ steps.vars.outputs.tag }}
            COMMIT=${{ steps.vars.outputs.sha }}

      - name: Scan image dengan Trivy
        if: steps.cek.outputs.digest == ''
        uses: aquasecurity/trivy-action@ed142fd0673e97e23eac54620cfb913e5ce36c25 # v0.36.0
        with:
          version: v0.77.0
          image-ref: devops-api:scan
          severity: CRITICAL,HIGH
          ignore-unfixed: true
          exit-code: "1"

      - id: push
        name: Push dengan SBOM dan provenance
        if: steps.cek.outputs.digest == ''
        uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0
        with:
          context: app/backend
          push: true
          sbom: true
          provenance: mode=max
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          build-args: |
            VERSION=${{ steps.vars.outputs.tag }}
            COMMIT=${{ steps.vars.outputs.sha }}

      - name: Sign dengan Cosign (keyless)
        if: steps.cek.outputs.digest == ''
        env:
          REF: ${{ steps.vars.outputs.image }}@${{ steps.push.outputs.digest }}
        run: cosign sign --yes "$REF"

      - name: Tambah tag versi untuk git tag
        if: github.ref_type == 'tag'
        env:
          IMAGE: ${{ steps.vars.outputs.image }}
          DIGEST: ${{ steps.cek.outputs.digest || steps.push.outputs.digest }}
        run: |
          cosign verify "$IMAGE@$DIGEST" \
            --certificate-identity-regexp "$IDENTITY" \
            --certificate-oidc-issuer "$OIDC_ISSUER" >/dev/null
          docker buildx imagetools create \
            --tag "$IMAGE:${GITHUB_REF_NAME#v}" "$IMAGE@$DIGEST"

  verify:
    name: Verifikasi signature
    needs: build
    if: >-
      ${{ !cancelled() && (needs.build.result == 'success' ||
      (needs.build.result == 'skipped' && inputs.tag)) }}
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    permissions:
      packages: read
    outputs:
      image: ${{ steps.verify.outputs.image }}
      tag: ${{ steps.verify.outputs.tag }}
    steps:
      - uses: sigstore/cosign-installer@881c63bd87e38389154debd8331404ce7ca8a3ab # v4.1.4
        with:
          cosign-release: v3.1.6
      - uses: docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550 # v4.8.0
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: verify
        name: Cek tag dan signature
        env:
          TAG: ${{ inputs.tag || needs.build.outputs.tag }}
        run: |
          [[ "$TAG" =~ ^sha-[0-9a-f]{7}$ ]] || { echo "tag tidak valid"; exit 1; }
          image="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/devops-api"
          cosign verify "$image:$TAG" \
            --certificate-identity-regexp "$IDENTITY" \
            --certificate-oidc-issuer "$OIDC_ISSUER" >/dev/null
          {
            echo "image=$image"
            echo "tag=$TAG"
          } >>"$GITHUB_OUTPUT"

  deploy:
    name: Deploy ke server
    needs: verify
    if: >-
      ${{ !cancelled() && needs.verify.result == 'success' &&
      (vars.DEPLOY_ENABLED == 'true' || (vars.DEPLOY_ENABLED == 'manual' &&
      github.event_name == 'workflow_dispatch')) }}
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    environment: production
    concurrency:
      group: deploy-production
      cancel-in-progress: false
    permissions:
      contents: read
      packages: read
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false

      - name: Siapkan SSH
        env:
          VPS_HOST: ${{ secrets.VPS_HOST }}
          VPS_SSH_KEY: ${{ secrets.VPS_SSH_KEY }}
          VPS_KNOWN_HOSTS: ${{ secrets.VPS_KNOWN_HOSTS }}
        run: |
          install -d -m 700 ~/.ssh
          install -m 600 /dev/null ~/.ssh/id_deploy
          printf '%s\n' "$VPS_SSH_KEY" >~/.ssh/id_deploy
          printf '%s\n' "$VPS_KNOWN_HOSTS" >~/.ssh/known_hosts
          printf '%s\n' 'Host vps' "  HostName $VPS_HOST" '  User deploy' \
            '  IdentityFile ~/.ssh/id_deploy' '  IdentitiesOnly yes' \
            '  StrictHostKeyChecking yes' >~/.ssh/config

      - name: Kirim compose.yaml dan scripts
        run: rsync -av compose.yaml scripts vps:/opt/devops-api/

      - name: Deploy dengan rollback otomatis
        env:
          IMAGE: ${{ needs.verify.outputs.image }}
          TAG: ${{ needs.verify.outputs.tag }}
          TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          cmd="bash /opt/devops-api/scripts/ci-deploy.sh"
          # shellcheck disable=SC2029
          printf '%s' "$TOKEN" | ssh vps "$cmd '$IMAGE' '$TAG' '$GITHUB_ACTOR'"

      - name: Health check di server
        run: ssh vps 'curl -fsS --max-time 5 http://127.0.0.1:8080/ready'

      - name: Health check lewat URL publik
        if: vars.APP_URL != ''
        env:
          APP_URL: ${{ vars.APP_URL }}
          TAG: ${{ needs.verify.outputs.tag }}
        run: |
          curl -fsS --retry 5 --retry-delay 3 --max-time 10 "$APP_URL/ready"
          curl -fsS --max-time 10 "$APP_URL/version" |
            grep -F "\"commit\":\"${TAG#sha-}"
```

- Image di-build di runner, di-scan, baru di-push. Image yang gagal scan tidak pernah sampai ke registry.
- Tag `sha-` tidak ditimpa: kalau commit itu sudah punya image, build dilewati. GHCR sendiri tidak melarang menimpa tag, jadi aturan ini dijaga oleh workflow.
- Git tag `v1.2.0` hanya menambah label versi untuk manusia. Deploy dan verifikasi selalu memakai `sha-`.
- Memberi git tag pada commit lama juga men-deploy commit lama itu. Beri tag hanya pada commit terbaru di `main`.
- **SBOM** adalah daftar komponen di image, **provenance** adalah catatan cara image dibangun. `mode=max` merekam build arg, jadi jangan pernah mengirim secret lewat build arg.
- Job `verify` adalah gerbang: deploy hanya jalan kalau signature berasal dari `release.yaml` pada `main` atau tag `v*`.
- Job `deploy` mati sampai variabel `DEPLOY_ENABLED` diisi.

#### Langkah 3: Persiapan deploy di sisi server

`scripts/deploy.sh` (Modul 3) sudah menarik image, menunggu `/ready`, mencocokkan `/version`, dan rollback. Yang kurang hanya persiapan: login registry sementara, mengisi `IMAGE` di `.env`, dan memberi nama baru pada image lokal lama.

```bash file=scripts/ci-deploy.sh
#!/usr/bin/env bash
# Dijalankan di server. Token registry dibaca dari stdin.
# Pakai: scripts/ci-deploy.sh <image> <tag> <user-registry>
set -euo pipefail

cd "$(dirname "$0")/.."

IMAGE="${1:?image}"
TAG="${2:?tag}"
REGISTRY_USER="${3:?user}"

# Credential registry hanya ada selama script ini berjalan.
DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
docker login ghcr.io --username "$REGISTRY_USER" --password-stdin

# Versi sebelumnya mungkin masih image lokal dari Modul 3. Beri nama GHCR
# supaya rollback otomatis tetap punya sasaran.
prev="$(sed -n 's/^IMAGE_TAG=//p' .env)"
if [[ -n "$prev" ]] && docker image inspect "devops-api:$prev" >/dev/null 2>&1; then
  docker image inspect "$IMAGE:$prev" >/dev/null 2>&1 ||
    docker tag "devops-api:$prev" "$IMAGE:$prev"
fi

if grep -q '^IMAGE=' .env; then
  sed -i "s#^IMAGE=.*#IMAGE=$IMAGE#" .env
else
  echo "IMAGE=$IMAGE" >>.env
fi

scripts/deploy.sh "$TAG"
```

Token dikirim lewat stdin supaya tidak muncul di daftar proses atau history shell.

#### Langkah 4: Lint workflow dengan actionlint

Kesalahan di file workflow biasanya baru terlihat setelah push. **actionlint** memeriksa sintaks, expression `${{ }}`, nama output antar-job, dan menjalankan shellcheck pada blok `run`.

```bash
sudo apt-get install -y shellcheck
cd ~/devops-learning
chmod +x scripts/ci-deploy.sh
go run github.com/rhysd/actionlint/cmd/actionlint@v1.7.12 && echo "workflow lolos"
```

Baca temuan dari atas: tiap baris menyebut file, nomor baris, dan aturannya.

#### Langkah 5: Pull request pertama

```bash
git switch -c ci/pipeline
git add .github scripts/ci-deploy.sh
git commit -m "ci: pipeline test, lint, build, release"
git push -u origin ci/pipeline
gh pr create --fill
gh pr checks --watch
```

Di PR hanya `ci.yaml` yang berjalan, tanpa push ke registry. Setelah hijau, merge dan amati workflow Release.

```bash
gh pr merge --squash --delete-branch
gh run watch
```

Supaya PR merah tidak bisa di-merge, buat ruleset untuk `main` di Settings > Rules > Rulesets dengan required status checks `Unit test`, `Lint`, `Lint workflow`, dan `Build dan scan image`. Pada plan Free, fitur ini hanya tersedia untuk repo public. Di repo private, biasakan menunggu `gh pr checks` sebelum merge.

#### Langkah 6: Periksa image di GHCR

Buka halaman repo, lalu Packages. Package baru bersifat private. Entri bertag `sha256-...` menyimpan signature Cosign, jadi jangan dihapus.

Pasang Cosign di WSL2. Checksum ini hanya menangkap unduhan rusak, karena berasal dari tempat yang sama dengan file-nya.

```bash
mkdir -p /tmp/cosign && cd /tmp/cosign
BASE=https://github.com/sigstore/cosign/releases/download/v3.1.6
curl -fsSLO "$BASE/cosign_3.1.6_amd64.deb"
curl -fsSLO "$BASE/cosign_checksums.txt"
sha256sum -c --ignore-missing cosign_checksums.txt
sudo dpkg -i cosign_3.1.6_amd64.deb
cosign version
cd ~/devops-learning
```

Untuk membaca package private dari laptop, buat personal access token (classic) dengan scope `read:packages` saja dan tanggal kedaluwarsa. Docker menyimpannya di `~/.docker/config.json` tanpa enkripsi.

```bash
read -rsp 'PAT read:packages: ' PAT && echo
printf '%s' "$PAT" | docker login ghcr.io -u GITHUB_USER --password-stdin
unset PAT
```

Lalu verifikasi signature, provenance, dan SBOM. Ganti `GANTI_SHA` dengan hasil `git rev-parse --short=7 origin/main`.

```bash
IMAGE=ghcr.io/GITHUB_USER/devops-api:sha-GANTI_SHA
IDENTITY='^https://github[.]com/GITHUB_USER/devops-learning/[.]github/workflows/'
IDENTITY+='release[.]yaml@refs/(heads/main|tags/v.*)$'
cosign verify "$IMAGE" \
  --certificate-identity-regexp "$IDENTITY" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
docker buildx imagetools inspect "$IMAGE" --format '{{json .Provenance}}' |
  jq . | head -n 20
docker buildx imagetools inspect "$IMAGE" --format '{{json .SBOM}}' |
  jq . | head -n 20
```

Path image selalu huruf kecil, sedangkan identitas memakai huruf besar-kecil persis seperti username di GitHub.

#### Langkah 7: Siapkan akses deploy

**Tanpa VPS**, biarkan `DEPLOY_ENABLED` kosong. Job `deploy` dilewati, dan kamu tetap bisa melatih langkah yang sama pada server latihan lokal dari Modul 3. Ganti `GITHUB_USER` di path image dengan huruf kecil.

```bash
cd ~/devops-learning
rsync -av compose.yaml scripts lab:/opt/devops-api/
read -rsp 'PAT read:packages: ' PAT && echo
printf '%s' "$PAT" | ssh lab "bash /opt/devops-api/scripts/ci-deploy.sh \
  ghcr.io/GITHUB_USER/devops-api sha-GANTI_SHA GITHUB_USER"
unset PAT
```

**Dengan VPS** dari Modul 3, buat key khusus CI supaya bisa dicabut tanpa mengganggu key pribadimu. Opsi `restrict` mematikan forwarding dan terminal interaktif untuk key itu.

```bash
ssh-keygen -t ed25519 -N '' -C ci-deploy -f ~/.ssh/id_ed25519_ci
printf 'restrict %s\n' "$(cat ~/.ssh/id_ed25519_ci.pub)" |
  ssh vps 'cat >> ~/.ssh/authorized_keys'
ssh -i ~/.ssh/id_ed25519_ci -o IdentitiesOnly=yes deploy@IP_VPS 'docker version'
```

Runner tidak boleh menerima host key apa saja. Ambil host key VPS, lalu cocokkan fingerprint-nya lewat koneksi `vps` yang sudah kamu percaya. Kedua fingerprint harus sama.

```bash
ssh-keyscan -t ed25519 IP_VPS > /tmp/vps_known_hosts
ssh-keygen -lf /tmp/vps_known_hosts
ssh vps 'ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub'
```

Simpan sebagai secret, lalu hapus salinan private key di laptop.

```bash
gh secret set VPS_HOST --body 'IP_VPS'
gh secret set VPS_SSH_KEY < ~/.ssh/id_ed25519_ci
gh secret set VPS_KNOWN_HOSTS < /tmp/vps_known_hosts
gh variable set APP_URL --body 'https://api.example.com'
rm ~/.ssh/id_ed25519_ci /tmp/vps_known_hosts
```

`APP_URL` opsional. Isi kalau domainmu sudah bisa diakses dari internet.

> [!WARNING]
> User `deploy` ada di grup `docker`, sehingga key ini setara akses root di server (apalagi kalau Modul 5 memberi `NOPASSWD:ALL`). Siapa pun yang bisa mengubah workflow di repo bisa memakainya.

#### Langkah 8: Environment dan approval

`environment: production` mengelompokkan riwayat deploy dan, bila tersedia, menahan job sampai disetujui.

| Repo | Required reviewers | Cara approval |
|---|---|---|
| Public | Tersedia | Settings > Environments |
| Private (Free, Pro, Team) | Tidak tersedia | `DEPLOY_ENABLED=manual` |

Untuk repo public, buat environment `production`, tambahkan dirimu sebagai required reviewer, dan batasi deployment ke branch `main` serta tag `v*`. Untuk repo private, set `DEPLOY_ENABLED` ke `manual`: deploy hanya berjalan saat kamu sendiri menjalankan `gh workflow run release.yaml --ref main`. Itu approval versi sederhana. Pada plan Free, environment secrets juga tidak tersedia di repo private, sehingga modul ini memakai repository secrets.

> [!WARNING]
> Mengubah repo menjadi public membuka seluruh history. Periksa dulu bahwa tidak ada `.env`, private key, atau dump database yang pernah di-commit.

#### Langkah 9: Deploy dan health check

```bash
gh variable set DEPLOY_ENABLED --body true      # atau: manual
gh workflow run release.yaml --ref main
gh run watch
ssh vps 'tail -n 3 /opt/devops-api/deploy.log'
```

Menjalankan Release lagi untuk commit yang sama aman, karena image yang sudah ada tidak dibangun ulang. Health check berlapis dua. `deploy.sh` memeriksa dari dalam server dan melakukan rollback bila gagal. Step URL publik memeriksa jalur Nginx, TLS, dan DNS. Kegagalan di step kedua tidak memicu rollback, jadi periksa proxy dan DNS.

#### Langkah 10: Rollback

Rollback otomatis sudah ditangani `deploy.sh`. Untuk bug yang baru ketahuan belakangan, deploy ulang tag lama. Signature-nya tetap diverifikasi. Tulis prosedurnya.

```markdown file=docs/rollback-pipeline.md
# Rollback lewat pipeline

## Kapan

- Rilis lolos deploy, tetapi perilakunya salah.

## Langkah

1. Cari tag baik terakhir di server:
   `ssh vps "grep ' OK ' /opt/devops-api/deploy.log | tail -n 5"`
2. Deploy ulang:
   `gh workflow run release.yaml --ref main -f tag=sha-xxxxxxx`
3. Pantau dengan `gh run watch`.
4. Pastikan `/version` menampilkan commit dari tag itu.
5. Perbaiki penyebabnya di `main` dengan `git revert` atau commit baru.

## Catatan

- Rollback image tidak membatalkan perubahan schema atau data.
- Push berikutnya ke `main` akan men-deploy versi baru lagi.
- Kalau GitHub tidak bisa diakses, pakai prosedur manual di `docs/rollback.md`.
  Image dari registry terlihat dengan `docker image ls 'ghcr.io/*/devops-api'`.
```

#### Langkah 11: Perbarui pin secara berkala

SHA yang tidak pernah diperbarui akan tertinggal patch. Dependabot membuka PR yang mengganti SHA beserta komentar versinya. `cooldown` menunda rilis baru 7 hari, memberi waktu agar rilis yang disusupi ketahuan lebih dulu.

```yaml file=.github/dependabot.yml
version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
  - package-ecosystem: docker
    directory: /app/backend
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
  - package-ecosystem: gomod
    directory: /app/backend
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
```

Sebelum merge, baca changelog dan pastikan SHA memang milik versi yang disebut. Contoh:

```bash
gh api repos/actions/checkout/commits/v7.0.1 --jq .sha
```

Hasilnya harus sama dengan SHA di workflow. Versi tool di `with:` (Trivy, Cosign, golangci-lint, actionlint) tidak diurus Dependabot, jadi cek sebulan sekali. Kewajiban pin SHA di level repo diaktifkan di Modul 14.

Commit file dari dua langkah terakhir lewat PR seperti biasa.

### Uji gagal

**Test gagal.** Di branch baru, ubah satu nilai yang diharapkan di salah satu test-mu, push, dan buka PR. `Unit test` harus merah dan `Build dan scan image` dilewati. Kembalikan perubahannya.

**Image yang lolos CI tetapi tidak bisa start.**

```bash
git switch -c uji/image-rusak
sed -i 's#^ENTRYPOINT .*#ENTRYPOINT ["/bin/false"]#' app/backend/Dockerfile
git commit -am "test: image sengaja rusak"
git push -u origin uji/image-rusak
gh pr create --fill
gh pr checks --watch
gh pr merge --squash --delete-branch
```

CI tetap hijau karena tidak menjalankan container. Pada workflow Release, job `deploy` gagal dan `deploy.sh` mengembalikan versi lama. Pada mode `manual`, picu dulu dengan `gh workflow run`.

```bash
ssh vps 'grep -E "GAGAL|ROLLBACK" /opt/devops-api/deploy.log | tail -n 2'
curl -s https://api.example.com/version      # versi sebelumnya
```

Pulihkan `main` lewat PR.

```bash
git switch main && git pull
git switch -c uji/pulihkan
git revert --no-edit HEAD
git push -u origin uji/pulihkan
gh pr create --fill
gh pr checks --watch
gh pr merge --squash --delete-branch
```

**Tag yang tidak pernah dibangun.** Jalankan `gh workflow run release.yaml --ref main -f tag=sha-0000000`. Job `verify` harus gagal dan `deploy` dilewati.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `denied: permission_denied` saat push | Package dibuat manual | Beri repo akses Write di package |
| `Resource not accessible` | `permissions` kurang | Cek blok `permissions` |
| Job `deploy` dilewati | `DEPLOY_ENABLED` kosong | `gh variable set` |
| `Host key verification failed` | `known_hosts` salah | Ulangi `ssh-keyscan` |
| `Permission denied (publickey)` | Key belum terpasang | Cek `authorized_keys` |
| `no matching CertificateIdentity` | Identitas beda | Cek ref dan huruf besar-kecil |
| `no signatures found` | Push manual atau sign gagal | Hapus versi itu, jalankan ulang |
| Trivy exit code 1 | CVE sudah ada perbaikan | Naikkan base image atau modul |
| `.env: No such file` | Server belum disiapkan | Modul 3 Langkah 2 |

### Checklist

- [ ] Pull request menjalankan unit test.
- [ ] Tambahkan lint/static checks.
- [ ] Build Docker image hanya setelah test lolos.
- [ ] Gunakan tag Git SHA/immutable tag.
- [ ] Push ke GHCR dengan credential scope minimum.
- [ ] Jalankan Trivy image scan.
- [ ] Deploy hanya image yang lolos pipeline.
- [ ] Tambahkan post-deploy health check.
- [ ] Dokumentasikan rollback.
- [ ] Pin GitHub Actions ke versi/commit terverifikasi dan update secara berkala.
- [ ] `actionlint` lolos tanpa temuan.
- [ ] Signature, SBOM, dan provenance image sudah kamu periksa sendiri.
- [ ] Rollback terbukti dengan image yang sengaja rusak.

### Referensi

- [GitHub Actions](https://docs.github.com/en/actions)
- [Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)
- [actions/starter-workflows](https://github.com/actions/starter-workflows)
- [Environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
- [Trivy](https://github.com/aquasecurity/trivy)
- [Advisory insiden Trivy](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)
- [Cosign](https://github.com/sigstore/cosign)
- [Build attestations (SBOM dan provenance)](https://docs.docker.com/build/metadata/attestations/)
- [OCI Image Spec](https://github.com/opencontainers/image-spec)
- [actionlint](https://github.com/rhysd/actionlint)
