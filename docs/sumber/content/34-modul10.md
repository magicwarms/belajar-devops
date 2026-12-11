## Modul 10: Helm

**Estimasi:** 5-7 jam. **Prasyarat:** Modul 9 (aplikasi sudah jalan di cluster `devops-lab`).
**Hasil akhir:** chart `helm/devops-api` terpasang sebagai release `devops-api`, dan kamu sudah melakukan install, upgrade, serta rollback.

### Kenapa modul ini

Manifest di Modul 9 hanya cocok untuk satu environment. Begitu ada dev dan production, kamu akan menyalin file lalu mengubah image, host, dan jumlah replica di tiap salinan, dan salinan itu pelan-pelan berbeda. Helm memisahkan bentuk manifest (template) dari nilai per environment (values), dan mencatat setiap pemasangan sebagai revisi yang bisa dikembalikan. Chart ini juga yang akan dibaca Argo CD di Modul 13.

### Konsep inti

| Istilah | Arti |
|---|---|
| Chart | Paket berisi template dan nilai default |
| Values | Parameter yang mengisi template |
| Release | Satu pemasangan chart di cluster |
| Revision | Nomor riwayat release, naik tiap perubahan |

Helm merender template di sisi client, lalu mengirim hasilnya ke API server. Riwayat release disimpan sebagai Secret di namespace release, jadi tidak ada server Helm yang perlu dipasang.

Urutan prioritas values, dari yang terlemah: `values.yaml` di chart, file `-f` sesuai urutan penulisan, lalu `--set`. Map digabung per key, sedangkan list diganti seluruhnya.

#### Perbedaan penting di Helm 4

| Topik | Helm 3 | Helm 4 |
|---|---|---|
| Cara apply | Patch dari client | Server-side apply |
| Rollback otomatis | `--atomic` | `--rollback-on-failure` |
| Ganti paksa | `--force` | `--force-replace` |
| `--wait` | Aktif atau tidak | `watcher`, `legacy`, `hookOnly` |
| `--post-renderer` | Path program | Nama plugin |
| `registry login` | Boleh URL | Hanya nama domain |

- Server-side apply berlaku untuk release yang dipasang pertama kali dengan Helm 4. Release warisan Helm 3 tetap memakai cara lama saat di-upgrade, kecuali kamu memberi `--server-side`.
- Dengan server-side apply, mengubah field milik Helm lewat `kubectl` menimbulkan conflict pada upgrade berikutnya. Kamu akan mencobanya di bagian Uji gagal.
- Flag lama masih diterima dengan peringatan deprecated. Perbarui script CI kamu.
- Chart `apiVersion: v2` dari era Helm 3 tetap berjalan tanpa perubahan.

### Tutorial langkah demi langkah

Struktur yang akan kamu buat:

```text
helm/devops-api/
  Chart.yaml
  values.yaml
  values-dev.yaml
  values-prod.yaml
  templates/
    _helpers.tpl
    configmap.yaml
    deployment.yaml
    service.yaml
    ingress.yaml
    servicemonitor.yaml
    NOTES.txt
```

`helm create` bisa membuat kerangka, tetapi isinya jauh lebih banyak dari yang dibutuhkan. Menulis sendiri membuat kamu paham setiap barisnya. PostgreSQL sengaja tidak masuk chart: siklus hidup database berbeda dari aplikasi, dan `helm uninstall` atau rollback aplikasi tidak boleh menyentuh data.

#### Langkah 1: Chart.yaml dan values

`version` adalah versi chart. `appVersion` adalah versi aplikasi yang dipakai sebagai tag cadangan kalau `image.tag` kosong.

```yaml file=helm/devops-api/Chart.yaml
apiVersion: v2
name: devops-api
description: Go REST API untuk DevOps Lab
type: application
version: 0.1.0
appVersion: "0.1.0"
kubeVersion: ">=1.30.0-0"
```

```yaml file=helm/devops-api/values.yaml
replicaCount: 2

image:
  repository: devops-api
  tag: dev
  pullPolicy: IfNotPresent

# Isi kalau registry privat, contoh: [{name: ghcr-pull}]
imagePullSecrets: []

containerPort: 8080

service:
  port: 80

# Setiap key menjadi environment variable lewat ConfigMap.
config:
  LOG_LEVEL: info

# Secret dibuat di luar chart dan harus punya key DATABASE_URL.
existingSecret: devops-api-secret

ingress:
  enabled: true
  className: traefik
  host: devops-api.localtest.me
  annotations: {}
  tls:
    enabled: false
    secretName: devops-api-tls

resources:
  requests:
    cpu: 50m
    memory: 64Mi
  limits:
    memory: 128Mi

metrics:
  serviceMonitor:
    # Aktifkan setelah Prometheus Operator terpasang (Modul 12).
    enabled: false
    labels:
      release: monitoring
```

```yaml file=helm/devops-api/values-dev.yaml
replicaCount: 1

config:
  LOG_LEVEL: debug
```

```yaml file=helm/devops-api/values-prod.yaml
replicaCount: 3

image:
  # Ganti GITHUB_USER dengan username GitHub, huruf kecil semua.
  repository: ghcr.io/GITHUB_USER/devops-api
  # Ganti dengan tag sha dari image yang lolos CI. Jangan pakai latest.
  tag: sha-GANTI_SHA

ingress:
  host: api.example.com
  tls:
    enabled: true
    secretName: devops-api-tls

resources:
  requests:
    cpu: 100m
    memory: 96Mi
  limits:
    memory: 256Mi
```

File per environment hanya berisi yang berbeda. `api.example.com` adalah placeholder, dan Secret TLS-nya disiapkan di Modul 11.

#### Langkah 2: Template

`_helpers.tpl` menyimpan potongan yang dipakai berulang. File berawalan `_` tidak dirender sebagai objek.

```text file=helm/devops-api/templates/_helpers.tpl
{{/* Nama dasar chart. */}}
{{- define "devops-api.name" -}}
{{- .Chart.Name | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/* Nama resource. Release "devops-api" menghasilkan nama "devops-api". */}}
{{- define "devops-api.fullname" -}}
{{- if contains .Chart.Name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}

{{/* Label selector. Selector Deployment tidak bisa diubah setelah dibuat. */}}
{{- define "devops-api.selectorLabels" -}}
app.kubernetes.io/name: {{ include "devops-api.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* Label umum untuk semua objek. */}}
{{- define "devops-api.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{ include "devops-api.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}
```

```yaml file=helm/devops-api/templates/configmap.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ include "devops-api.fullname" . }}-config
  labels:
    {{- include "devops-api.labels" . | nindent 4 }}
data:
  APP_PORT: {{ .Values.containerPort | quote }}
  {{- range $key, $value := .Values.config }}
  {{ $key }}: {{ $value | quote }}
  {{- end }}
```

Annotation `checksum/config` di Deployment berisi hash ConfigMap. Kalau config berubah, template Pod ikut berubah sehingga rollout terjadi otomatis, dan kamu tidak perlu `rollout restart` seperti di Modul 9.

```yaml file=helm/devops-api/templates/deployment.yaml
{{- $name := include "devops-api.fullname" . -}}
{{- $tag := .Values.image.tag | default .Chart.AppVersion -}}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ $name }}
  labels:
    {{- include "devops-api.labels" . | nindent 4 }}
spec:
  replicas: {{ .Values.replicaCount }}
  revisionHistoryLimit: 5
  progressDeadlineSeconds: 120
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      {{- include "devops-api.selectorLabels" . | nindent 6 }}
  template:
    metadata:
      annotations:
        checksum/config: >-
          {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}
      labels:
        {{- include "devops-api.labels" . | nindent 8 }}
    spec:
      {{- with .Values.imagePullSecrets }}
      imagePullSecrets:
        {{- toYaml . | nindent 8 }}
      {{- end }}
      automountServiceAccountToken: false
      terminationGracePeriodSeconds: 30
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        runAsGroup: 10001
        seccompProfile:
          type: RuntimeDefault
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              {{- include "devops-api.selectorLabels" . | nindent 14 }}
      containers:
        - name: api
          image: "{{ .Values.image.repository }}:{{ $tag }}"
          imagePullPolicy: {{ .Values.image.pullPolicy }}
          ports:
            - name: http
              containerPort: {{ .Values.containerPort }}
          envFrom:
            - configMapRef:
                name: {{ $name }}-config
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: {{ required "existingSecret wajib diisi" .Values.existingSecret }}
                  key: DATABASE_URL
          startupProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 2
            failureThreshold: 30
          livenessProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 10
            timeoutSeconds: 2
            failureThreshold: 3
          readinessProbe:
            httpGet:
              path: /ready
              port: http
            periodSeconds: 5
            timeoutSeconds: 2
            failureThreshold: 2
          lifecycle:
            preStop:
              sleep:
                seconds: 5
          resources:
            {{- toYaml .Values.resources | nindent 12 }}
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
```

```yaml file=helm/devops-api/templates/service.yaml
apiVersion: v1
kind: Service
metadata:
  name: {{ include "devops-api.fullname" . }}
  labels:
    {{- include "devops-api.labels" . | nindent 4 }}
spec:
  type: ClusterIP
  selector:
    {{- include "devops-api.selectorLabels" . | nindent 4 }}
  ports:
    - name: http
      port: {{ .Values.service.port }}
      targetPort: http
```

```yaml file=helm/devops-api/templates/ingress.yaml
{{- if .Values.ingress.enabled }}
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {{ include "devops-api.fullname" . }}
  labels:
    {{- include "devops-api.labels" . | nindent 4 }}
  {{- with .Values.ingress.annotations }}
  annotations:
    {{- toYaml . | nindent 4 }}
  {{- end }}
spec:
  ingressClassName: {{ .Values.ingress.className }}
  {{- if .Values.ingress.tls.enabled }}
  tls:
    - hosts:
        - {{ .Values.ingress.host | quote }}
      secretName: {{ .Values.ingress.tls.secretName }}
  {{- end }}
  rules:
    - host: {{ .Values.ingress.host | quote }}
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {{ include "devops-api.fullname" . }}
                port:
                  name: http
{{- end }}
```

Template ini baru menghasilkan objek kalau Prometheus Operator ada. Dengan nilai default ia kosong.

```yaml file=helm/devops-api/templates/servicemonitor.yaml
{{- if .Values.metrics.serviceMonitor.enabled }}
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: {{ include "devops-api.fullname" . }}
  labels:
    {{- include "devops-api.labels" . | nindent 4 }}
    {{- with .Values.metrics.serviceMonitor.labels }}
    {{- toYaml . | nindent 4 }}
    {{- end }}
spec:
  selector:
    matchLabels:
      {{- include "devops-api.selectorLabels" . | nindent 6 }}
  endpoints:
    - port: http
      path: /metrics
      interval: 30s
{{- end }}
```

```text file=helm/devops-api/templates/NOTES.txt
{{- $name := include "devops-api.fullname" . -}}
{{- $ns := .Release.Namespace -}}
{{- $scheme := ternary "https" "http" .Values.ingress.tls.enabled -}}
Release {{ .Release.Name }} revisi {{ .Release.Revision }} di namespace {{ $ns }}.

Cek rollout:
  kubectl -n {{ $ns }} rollout status deploy/{{ $name }}

{{ if .Values.ingress.enabled -}}
Akses aplikasi:
  curl {{ $scheme }}://{{ .Values.ingress.host }}/version
{{- else -}}
Akses lewat port-forward:
  kubectl -n {{ $ns }} port-forward svc/{{ $name }} 8081:{{ .Values.service.port }}
{{- end }}
```

#### Langkah 3: Lint dan render

Periksa chart sebelum menyentuh cluster. `lint` mencari kesalahan struktur, `template` menampilkan YAML hasil render.

```bash
cd ~/devops-learning
helm lint helm/devops-api --strict -f helm/devops-api/values-dev.yaml
helm lint helm/devops-api --strict -f helm/devops-api/values-prod.yaml
helm template devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml
helm template devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-prod.yaml --show-only templates/ingress.yaml
```

Baca hasil render dan bandingkan dengan `kubernetes/30-api.yaml`. Render values prod harus memuat blok `tls`. Pesan `INFO` tentang icon bisa diabaikan.

#### Langkah 4: Singkirkan objek dari Modul 9

Coba pasang dulu tanpa membersihkan apa pun:

```bash
helm install devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml
```

Perintah ini gagal dengan `invalid ownership metadata`. Helm menolak mengambil alih objek yang tidak ia buat. Hapus objek aplikasi dari Modul 9. Namespace, Secret, dan PostgreSQL tetap dipertahankan.

> [!WARNING]
> Perintah ini membuat aplikasi tidak bisa diakses sampai release terpasang. Jangan tambahkan `statefulset`, `pvc`, atau `secret` ke daftar.

```bash
kubectl -n devops-lab delete ingress/devops-api service/devops-api \
  deployment/devops-api configmap/devops-api-config
```

> [!NOTE]
> Helm punya `--take-ownership` untuk mengadopsi objek yang sudah ada. Untuk Deployment ini adopsi tidak cukup, karena selector chart menambah label `instance` dan selector bersifat immutable. Pada objek yang dibuat `kubectl apply`, server-side apply juga bisa menuntut `--force-conflicts`.

File `kubernetes/30-api.yaml`, `40-ingress.yaml`, dan `10-config.yaml` tetap berguna sebagai referensi, tetapi jangan di-apply lagi selama Helm yang mengelola aplikasi. Dua sumber kebenaran akan saling menimpa.

#### Langkah 5: Install

```bash
helm install devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml --wait --timeout 3m
helm list -n devops-lab
helm status devops-api -n devops-lab
helm get values devops-api -n devops-lab
helm get manifest devops-api -n devops-lab
kubectl get secret -n devops-lab -l owner=helm
curl -s http://devops-api.localtest.me/version
```

Tanpa `--wait`, Helm 4 hanya menunggu hook, lalu melapor sukses walaupun Pod masih gagal. Release baru berada di revisi 1, dan `/version` menjawab `0.1.0` dari image `devops-api:dev` yang kamu load di Modul 9.

#### Langkah 6: Upgrade

Naikkan ke image `v2` dari Modul 9 dan tambah satu replica.

```bash
helm upgrade devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml \
  --set image.tag=v2 --set replicaCount=2 \
  --wait --rollback-on-failure --timeout 3m
curl -s http://devops-api.localtest.me/version
helm history devops-api -n devops-lab
```

Sertakan file `-f` yang sama di setiap upgrade. Begitu kamu memberi `-f` atau `--set`, Helm mulai lagi dari default chart dan tidak membawa nilai `--set` sebelumnya. Untuk environment yang serius, simpan semua nilai di file yang masuk Git, bukan di `--set`.

Di CI, bentuk `helm upgrade --install` bisa dipakai untuk pemasangan pertama maupun berikutnya.

#### Langkah 7: Rollback

```bash
helm rollback devops-api 1 -n devops-lab --wait --timeout 3m
helm history devops-api -n devops-lab
curl -s http://devops-api.localtest.me/version
```

Angka `1` adalah revisi tujuan. Rollback tidak menghapus riwayat, melainkan membuat revisi baru (revisi 3) berisi manifest revisi 1. Objek di luar chart, termasuk Secret dan data database, tidak ikut mundur.

#### Langkah 8: Memakai chart dan dependency pihak lain

Chart pihak ketiga berjalan dengan hak yang kamu berikan, sering kali termasuk `ClusterRole`. Periksa dulu siapa penerbitnya (repository resmi proyek, atau tanda verified publisher di Artifact Hub), versinya, dan isi manifest-nya. Contoh dengan chart Traefik yang sudah kamu pasang:

```bash
helm search repo traefik/traefik --versions | head -n 5
helm show chart traefik/traefik --version 43.1.0
helm show values traefik/traefik --version 43.1.0 > /tmp/traefik-defaults.yaml
helm template traefik traefik/traefik --version 43.1.0 -n traefik \
  -f kubernetes/traefik-values.yaml | grep -E 'image:|kind: ClusterRole'
```

Selalu pakai `--version`. Kalau suatu chart perlu menjadi dependency chart kamu, deklarasikan di `Chart.yaml` seperti ilustrasi di bawah, jalankan `helm dependency update`, lalu commit `Chart.lock`. Chart `devops-api` tidak butuh dependency.

```yaml
dependencies:
  - name: nama-chart
    version: "1.2.3"
    repository: https://charts.example.com
    condition: nama-chart.enabled
```

### Uji gagal

Pertama, upgrade dengan image yang tidak ada.

```bash
helm upgrade devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml --set image.tag=tidak-ada \
  --wait --rollback-on-failure --timeout 60s
helm history devops-api -n devops-lab
kubectl -n devops-lab get pods
```

Setelah timeout, Helm mencatat revisi gagal lalu mengembalikan release ke revisi yang terakhir sukses. Selama proses itu Pod lama tetap melayani karena `maxUnavailable: 0`.

Kedua, ubah objek di belakang Helm.

```bash
kubectl -n devops-lab scale deployment/devops-api --replicas=4
helm upgrade devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml
```

Upgrade gagal dengan conflict pada `.spec.replicas`, karena field itu sekarang dimiliki `kubectl`. Ini melindungi kamu dari menimpa perubahan orang lain tanpa sadar. Putuskan nilai mana yang benar. Kalau Git yang benar, ambil alih field-nya:

```bash
helm upgrade devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml --force-conflicts --wait
kubectl -n devops-lab get deployment devops-api
```

> [!TIP]
> Kalau kelak kamu memakai HorizontalPodAutoscaler, hapus field `replicas` dari template saat autoscaling aktif supaya keduanya tidak berebut.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `invalid ownership metadata` | Objek dibuat `kubectl` | Hapus atau adopsi |
| `field is immutable` | Selector berubah | Buat ulang Deployment |
| `conflict with "kubectl"` | Field diubah manual | Samakan values atau paksa |
| `another operation ... in progress` | Release `pending` | `helm history`, lalu rollback |
| `nil pointer evaluating` | Key values hilang | `helm template --debug` |
| `YAML parse error` | Indentasi template | `helm template --debug` |
| Nilai lama hilang | `-f` tidak disertakan | Ulangi semua `-f` |
| `InvalidImageName` | Placeholder atau huruf besar | Perbaiki `image.repository` |

`helm uninstall devops-api -n devops-lab` menghapus objek milik release. Secret dan PostgreSQL tetap ada karena tidak termasuk chart. Biarkan release terpasang kalau kamu akan melanjutkan ke modul berikutnya.

### Checklist

- [ ] Buat Helm chart untuk Go API.
- [ ] Pindahkan replica count dan image tag ke `values.yaml`.
- [ ] Buat `values-dev.yaml` dan `values-prod.yaml`.
- [ ] Render manifest dengan `helm template`.
- [ ] Install dan upgrade release.
- [ ] Lakukan rollback Helm release.
- [ ] Gunakan dependency/chart resmi hanya setelah memeriksa sumber dan versinya.
- [ ] Jalankan `helm lint --strict` untuk dev dan prod.
- [ ] Buktikan `--rollback-on-failure` bekerja dengan image yang salah.
- [ ] Jelaskan penyebab conflict server-side apply dan cara menyelesaikannya.

### Referensi

- [Helm 4 Overview](https://helm.sh/docs/overview/)
- [Charts](https://helm.sh/docs/topics/charts/)
- [Chart Template Guide](https://helm.sh/docs/chart_template_guide/)
- [Chart Best Practices](https://helm.sh/docs/chart_best_practices/)
- [helm upgrade](https://helm.sh/docs/helm/helm_upgrade/)
- [Artifact Hub](https://artifacthub.io/)
- [Helm di GitHub](https://github.com/helm/helm)
