## Modul 12: Monitoring & Observability

**Estimasi:** 10-14 jam. **Prasyarat:** Modul 9 dan 10 (release `devops-api` berjalan di kind). Modul 11 hanya untuk langkah yang menyebut K3s.
**Hasil akhir:** Prometheus men-scrape `devops-api`, Grafana menampilkan request rate, error rate, P95/P99, dan kondisi node, log Pod bisa dicari di Loki, dan alert benar-benar sampai ke channel Discord saat kamu merusak aplikasi.

### Kenapa modul ini

`/health` yang membalas 200 hanya membuktikan proses hidup. Ia tidak memberi tahu bahwa 8% request gagal sejak deploy terakhir, atau bahwa satu endpoint melambat karena query tanpa index. Observability memberi data untuk menjawab **mengapa**, dan alert membuat kamu tahu sebelum pengguna melapor.

### Konsep inti

| Sinyal | Menjawab | Contoh | Tool di modul ini |
|---|---|---|---|
| Metrics | Seberapa sering, seberapa lama | 120 request/detik | Prometheus |
| Logs | Apa yang terjadi persisnya | Pesan error satu request | Loki |
| Traces | Di bagian mana waktunya habis | HTTP 800 ms, query 750 ms | OpenTelemetry |

| Tool | Peran |
|---|---|
| Prometheus | Mengumpulkan dan menyimpan time-series metrics |
| Grafana | Dashboard dan visualisasi metrics serta logs |
| Loki | Agregasi dan query log |
| Alloy | Agen yang mengambil log Pod dan mengirimnya ke Loki |
| Node Exporter | Metrics level host |
| kube-state-metrics | Metrics kondisi object Kubernetes |
| Alertmanager | Routing dan pengelolaan alert |
| OpenTelemetry | Standar instrumentasi metrics, logs, traces |

```text
devops-api /metrics <──scrape── Prometheus ──alert──> Alertmanager ──> Discord
node-exporter       <──scrape──     ^
kube-state-metrics  <──scrape──     │ query
                                  Grafana
                                    │ query
Pod stdout ──> Alloy ──push──────> Loki
```

Prometheus memakai model **pull**: ia yang mengambil `/metrics` secara berkala. Keuntungannya, target yang mati langsung terlihat karena scrape gagal.

Setiap kombinasi nama metrik dan nilai label adalah satu **time series** yang disimpan di memori. Label dengan nilai tak terbatas membuat Prometheus kehabisan memori. Aturan ini berlaku juga untuk label Loki.

Promtail sudah end-of-life sejak Maret 2026, karena itu modul ini memakai Alloy. Chart Loki OSS juga pindah ke repo `grafana-community`.

### Tutorial langkah demi langkah

Semua file di modul ini ada di `kubernetes/monitoring/`. Pastikan context mengarah ke kind: `kubectl config use-context kind-devops-lab`.

> [!WARNING]
> Total memory request dari values di modul ini sekitar 1,3 GiB, di luar aplikasi dan komponen cluster, dan pemakaian nyata bisa lebih tinggi. Hapus cluster lab lain dulu (misalnya k3d dari Modul 11). Jangan memasang stack ini di VPS 2 GB.

#### Langkah 1: Namespace, repo Helm, dan secret

```bash
kubectl create namespace monitoring

helm repo add prometheus-community \
  https://prometheus-community.github.io/helm-charts
helm repo add grafana-community https://grafana-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

kubectl create secret generic grafana-admin -n monitoring \
  --from-literal=admin-user=admin \
  --from-literal=admin-password="$(openssl rand -base64 24)"
```

Siapkan receiver alert. Di Discord, buka pengaturan channel, menu Integrations, buat Webhook, lalu salin URL-nya. URL itu setara password, karena siapa pun yang memilikinya bisa mengirim pesan.

```bash
read -rs -p "Discord webhook URL: " HOOK; echo
kubectl create secret generic alertmanager-discord -n monitoring \
  --from-literal=webhook-url="$HOOK"
unset HOOK
```

Secret ini harus ada **sebelum** chart dipasang. Alertmanager me-mount-nya sebagai file, sehingga URL tidak pernah masuk values atau Git.

#### Langkah 2: Install kube-prometheus-stack

Chart ini memasang Prometheus Operator, Prometheus, Alertmanager, Grafana, Node Exporter, kube-state-metrics, serta dashboard dan alert bawaan. Operator membaca CRD seperti `ServiceMonitor` dan `PrometheusRule`, lalu membuat konfigurasi Prometheus untukmu.

```yaml file=kubernetes/monitoring/kps-values.yaml
# Komponen control plane di kind dan K3s tidak bisa di-scrape secara default.
kubeControllerManager:
  enabled: false
kubeScheduler:
  enabled: false
kubeEtcd:
  enabled: false
kubeProxy:
  enabled: false

prometheus:
  prometheusSpec:
    retention: 2d
    resources:
      requests:
        cpu: 100m
        memory: 512Mi
      limits:
        memory: 1Gi

prometheusOperator:
  resources:
    requests:
      cpu: 50m
      memory: 64Mi
    limits:
      memory: 192Mi

grafana:
  admin:
    existingSecret: grafana-admin
    userKey: admin-user
    passwordKey: admin-password
  additionalDataSources:
    - name: Loki
      uid: loki
      type: loki
      access: proxy
      url: http://loki.monitoring.svc.cluster.local:3100
  resources:
    requests:
      cpu: 50m
      memory: 192Mi
    limits:
      memory: 384Mi
  # Start pertama menjalankan migrasi database dan bisa lama di laptop.
  # Jeda ini mencegah liveness probe membunuh Grafana sebelum siap.
  livenessProbe:
    initialDelaySeconds: 180

kube-state-metrics:
  resources:
    requests:
      cpu: 10m
      memory: 32Mi
    limits:
      memory: 128Mi

prometheus-node-exporter:
  resources:
    requests:
      cpu: 10m
      memory: 24Mi
    limits:
      memory: 64Mi

alertmanager:
  alertmanagerSpec:
    secrets:
      - alertmanager-discord
    resources:
      requests:
        cpu: 10m
        memory: 32Mi
      limits:
        memory: 128Mi
  config:
    global:
      resolve_timeout: 5m
    route:
      receiver: "null"
      group_by: ["alertname", "namespace"]
      group_wait: 15s
      group_interval: 1m
      repeat_interval: 4h
      routes:
        - receiver: "null"
          matchers:
            - alertname =~ "Watchdog|InfoInhibitor"
        - receiver: discord
          matchers:
            - severity =~ "warning|critical"
    inhibit_rules:
      - source_matchers:
          - severity = "critical"
        target_matchers:
          - severity = "warning"
        equal: ["alertname", "namespace"]
    receivers:
      - name: "null"
      - name: discord
        discord_configs:
          - webhook_url_file: /etc/alertmanager/secrets/alertmanager-discord/webhook-url
            send_resolved: true
```

```bash
helm upgrade --install monitoring \
  prometheus-community/kube-prometheus-stack \
  --version 94.6.0 -n monitoring \
  -f kubernetes/monitoring/kps-values.yaml \
  --wait --timeout 10m

kubectl -n monitoring get pods
```

Berhasil bila semua Pod `Running`. `Watchdog` adalah alert yang sengaja selalu menyala. Di production ia dikirim ke layanan heartbeat eksternal, sehingga kamu tahu bila jalur alert itu sendiri mati.

Kalau kamu lebih memilih Telegram, buat bot lewat BotFather, simpan token sebagai Secret `alertmanager-telegram` (key `bot-token`), masukkan nama Secret itu ke `alertmanagerSpec.secrets`, dan ganti receiver dengan bentuk berikut.

```yaml
- name: telegram
  telegram_configs:
    - bot_token_file: /etc/alertmanager/secrets/alertmanager-telegram/bot-token
      chat_id: 123456789
```

#### Langkah 3: Buka Prometheus dan Grafana

Jalankan tiap port-forward di terminal sendiri. WSL2 meneruskan port ke browser Windows.

```bash
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
kubectl -n monitoring get secret grafana-admin \
  -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

Buka `http://localhost:9090`, menu Status, lalu Target health. Di `http://localhost:3000` login sebagai `admin`. Data source Prometheus sudah terhubung otomatis. Jangan membuat Ingress publik untuk dashboard ini tanpa autentikasi tambahan.

Di Prometheus, cek dua exporter:

```text
up{job="node-exporter"}
up{job="kube-state-metrics"}
```

Setiap hasil harus bernilai `1`. **Node Exporter** membaca CPU, memory, disk, dan network mesin. **kube-state-metrics** menerjemahkan status object (replica, restart, kondisi node) menjadi metrik. Di kind, semua node adalah container pada satu VM, sehingga angka Node Exporter tiap node adalah angka VM WSL2 yang sama.

Dashboard bawaan yang layak dibuka: **Node Exporter / Nodes**, **Kubernetes / Compute Resources / Namespace (Pods)**, dan **Kubernetes / Networking / Namespace (Pods)**.

#### Langkah 4: Instrumentasi aplikasi

Kamu menulis sendiri kodenya. Tambahkan library resmi `github.com/prometheus/client_golang` dengan `go get`, lalu pakai tiga paketnya: `prometheus` (tipe metrik), `promauto` (daftar otomatis ke registry default), dan `promhttp` (handler HTTP).

| Metrik | Tipe | Label |
|---|---|---|
| `http_requests_total` | Counter | `method`, `path`, `status` |
| `http_request_duration_seconds` | Histogram | `method`, `path` |

Perilaku yang harus dibangun:

1. Daftarkan kedua metrik **sekali** saat start. Registrasi ganda menyebabkan panic.
2. Pasang `promhttp.Handler()` pada route `GET /metrics`. Registry default otomatis ikut menyajikan metrik `go_*` dan `process_*`.
3. Tulis satu middleware yang membungkus router. Ia mencatat waktu mulai, membungkus `http.ResponseWriter` agar bisa membaca status, memanggil handler berikutnya, lalu menambah counter dan mengamati durasi.
4. Nilai status awal pembungkus adalah 200, karena handler yang tidak memanggil `WriteHeader` mengirim 200.
5. Ambil label `path` dari `Request.Pattern` (Go 1.23 ke atas) **setelah** router berjalan. Nilainya seperti `GET /notes`, jadi buang bagian method. Pattern kosong (404 atau 405) diberi nilai `other`.

Bawaan `promhttp.InstrumentHandlerCounter` hanya mengenal label `code` dan `method`, sehingga tidak cocok dengan kontrak label di atas. Karena itu middlewarenya ditulis sendiri.

Jebakan yang paling sering:

- **URL mentah sebagai label.** `/notes/1`, `/notes/2`, dan scanner yang menebak ribuan path akan menciptakan series baru terus. Selalu pakai pola route.
- **Method sembarang.** Client bisa mengirim method buatan sendiri. Petakan di luar GET, POST, PUT, PATCH, DELETE menjadi `other`.
- **Label tak terbatas** seperti user ID, request ID, query string, atau pesan error. Data seperti itu tempatnya di log.
- **Request disalin.** `Request.Pattern` diisi pada pointer request yang diterima router. Bila ada middleware di antara yang memanggil `r.WithContext`, middleware luar tidak melihat pattern-nya.
- **Panic tidak terhitung.** Letakkan middleware recovery di dalam middleware metrics supaya respons 500 tetap tercatat.

Histogram dengan `prometheus.DefBuckets` punya 11 bucket (5 ms sampai 10 s). Ditambah `+Inf`, `_sum`, dan `_count`, satu kombinasi `method` dan `path` menghasilkan 14 series. Tambahkan bucket tepat di target latency kamu bila perlu, karena persentil dihitung dengan interpolasi antar bucket.

Uji secara lokal sebelum build:

```bash
curl -s http://localhost:8080/notes > /dev/null
curl -s http://localhost:8080/metrics | grep '^http_requests_total'
```

Contoh output (nilai bisa beda):

```text
http_requests_total{method="GET",path="/notes",status="200"} 1
```

#### Langkah 5: Deploy dan ServiceMonitor

`ServiceMonitor` memberi tahu operator: scrape semua endpoint dari Service dengan label tertentu. Template-nya sudah ada di chart sejak Modul 10 dan tinggal diaktifkan. Label `release: monitoring` pada objek itu penting, karena Prometheus dari chart ini hanya memilih `ServiceMonitor` dan `PrometheusRule` berlabel nama release.

```yaml file=kubernetes/monitoring/values-metrics.yaml
replicaCount: 2
image:
  tag: metrics
metrics:
  serviceMonitor:
    enabled: true
```

```bash
docker build --provenance=false -t devops-api:metrics \
  --build-arg VERSION=0.3.0 \
  --build-arg COMMIT="$(git rev-parse --short=7 HEAD)" \
  app/backend
kind load docker-image devops-api:metrics --name devops-lab

helm upgrade devops-api helm/devops-api -n devops-lab \
  -f helm/devops-api/values-dev.yaml \
  -f kubernetes/monitoring/values-metrics.yaml \
  --wait --timeout 3m
kubectl -n devops-lab get servicemonitor
```

Setelah sekitar satu menit, `up{job="devops-api"}` di Prometheus harus menghasilkan dua series bernilai `1`, satu per Pod.

#### Langkah 6: PromQL untuk request rate, error rate, latency

Beri beban dari satu terminal:

```bash
while true; do
  curl -s -o /dev/null http://devops-api.localtest.me/notes
  curl -s -o /dev/null http://devops-api.localtest.me/version
  sleep 0.2
done
```

Coba query berikut satu per satu di Prometheus.

```text
# Request per detik, per path
sum by (path) (rate(http_requests_total{job="devops-api"}[5m]))

# Rasio error 5xx (0 sampai 1)
(sum(rate(http_requests_total{job="devops-api",status=~"5.."}[5m]))
  or vector(0))
/ sum(rate(http_requests_total{job="devops-api"}[5m]))

# Latency P95. Ganti 0.95 dengan 0.99 untuk P99
histogram_quantile(0.95, sum by (le, path)
  (rate(http_request_duration_seconds_bucket{job="devops-api"}[5m])))
```

`rate` menghitung kenaikan counter per detik dan tahan terhadap reset saat Pod restart. `or vector(0)` membuat rasio bernilai 0 saat belum pernah ada error, bukan "No data". Pada histogram, label `le` wajib ikut di `sum by`.

P95 sebesar 300 ms berarti 95% request selesai dalam 300 ms atau kurang. Rata-rata bisa terlihat baik padahal sebagian pengguna menunggu beberapa detik.

Kubelet terus memanggil `/health` dan `/ready`. Request itu membuat rasio error terlihat lebih kecil dari yang dialami pengguna, sehingga aturan di langkah berikut mengecualikannya.

#### Langkah 7: Recording rule dan alert

**Recording rule** menghitung query berkala dan menyimpannya sebagai metrik baru, sehingga dashboard dan alert memakai definisi yang sama. **Alerting rule** menyala bila ekspresinya mengembalikan hasil selama durasi `for`.

```yaml file=kubernetes/monitoring/devops-api-rules.yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: devops-api
  namespace: monitoring
  labels:
    release: monitoring
spec:
  groups:
    - name: devops-api.recording
      rules:
        - record: devops_api:http_requests:rate5m
          expr: |
            sum by (path) (rate(http_requests_total{
              job="devops-api",path!~"/health|/ready|/metrics"}[5m]))
        - record: devops_api:http_errors:ratio5m
          expr: |
            (sum(rate(http_requests_total{job="devops-api",status=~"5..",
              path!~"/health|/ready|/metrics"}[5m])) or vector(0))
            /
            sum(rate(http_requests_total{job="devops-api",
              path!~"/health|/ready|/metrics"}[5m]))
        - record: devops_api:http_latency_seconds:p95
          expr: |
            histogram_quantile(0.95, sum by (le) (rate(
              http_request_duration_seconds_bucket{
                job="devops-api",path!~"/health|/ready|/metrics"}[5m])))
        - record: devops_api:http_latency_seconds:p99
          expr: |
            histogram_quantile(0.99, sum by (le) (rate(
              http_request_duration_seconds_bucket{
                job="devops-api",path!~"/health|/ready|/metrics"}[5m])))
        - record: devops_lab:pod_cpu_cores:rate5m
          expr: |
            sum by (pod) (rate(container_cpu_usage_seconds_total{
              namespace="devops-lab",container!=""}[5m]))
        - record: devops_lab:pod_memory:bytes
          expr: |
            sum by (pod) (container_memory_working_set_bytes{
              namespace="devops-lab",container!=""})
        - record: devops_lab:pod_restarts:total
          expr: |
            sum by (pod) (kube_pod_container_status_restarts_total{
              namespace="devops-lab"})
        - record: devops_lab:node_disk_used:ratio
          expr: |
            max by (instance) (
              1 - node_filesystem_avail_bytes{fstype=~"ext4|xfs"}
                / node_filesystem_size_bytes{fstype=~"ext4|xfs"})
    - name: devops-api.alerts
      rules:
        - alert: DevopsApiDown
          expr: absent(up{job="devops-api"} == 1)
          for: 1m
          labels:
            severity: critical
            namespace: devops-lab
          annotations:
            summary: Tidak ada Pod devops-api yang bisa di-scrape
            description: Cek Deployment, Pod, dan event di namespace devops-lab.
            runbook_url: docs/runbooks/devops-api.md#devopsapidown
        - alert: DevopsApiHighErrorRate
          expr: devops_api:http_errors:ratio5m > 0.05
          for: 1m
          labels:
            severity: critical
            namespace: devops-lab
          annotations:
            summary: Lebih dari 5 persen request gagal
            description: "Rasio error {{ $value | humanizePercentage }}."
            runbook_url: docs/runbooks/devops-api.md#devopsapihigherrorrate
        - alert: DevopsApiHighLatency
          expr: devops_api:http_latency_seconds:p95 > 0.5
          for: 2m
          labels:
            severity: warning
            namespace: devops-lab
          annotations:
            summary: Latency P95 di atas 500 ms
            description: "P95 saat ini {{ $value | humanizeDuration }}."
            runbook_url: docs/runbooks/devops-api.md#devopsapihighlatency
        - alert: ContainerMemoryNearLimit
          expr: |
            max by (namespace, pod, container) (
              container_memory_working_set_bytes{
                namespace="devops-lab",container!=""})
            / max by (namespace, pod, container) (
              kube_pod_container_resource_limits{
                namespace="devops-lab",resource="memory"})
            > 0.85
          for: 2m
          labels:
            severity: warning
          annotations:
            summary: "Memory {{ $labels.pod }} di atas 85 persen limit"
            description: Container akan di-OOMKill bila melewati limit.
            runbook_url: docs/runbooks/devops-api.md#containermemorynearlimit
        - alert: ContainerCPUNearLimit
          expr: |
            sum by (namespace, pod, container) (rate(
              container_cpu_usage_seconds_total{
                namespace="devops-lab",container!=""}[2m]))
            / max by (namespace, pod, container) (
              kube_pod_container_resource_limits{
                namespace="devops-lab",resource="cpu"})
            > 0.9
          for: 2m
          labels:
            severity: warning
          annotations:
            summary: "CPU {{ $labels.pod }} mentok di limit"
            description: Container sedang di-throttle.
            runbook_url: docs/runbooks/devops-api.md#containercpunearlimit
```

`DevopsApiDown` memakai `absent`, bukan `up == 0`. Saat semua Pod hilang, targetnya ikut hilang dari Prometheus, sehingga tidak ada series `up` bernilai 0 untuk dicocokkan.

Tekanan resource di level node sudah ditangani alert bawaan seperti `NodeMemoryHighUtilization` dan `NodeFilesystemAlmostOutOfSpace`. File ini menambah tekanan di level container. Angka ambang di atas adalah titik awal, sesuaikan dengan hasil pengukuranmu.

```bash
kubectl apply -f kubernetes/monitoring/devops-api-rules.yaml
```

Cek di `http://localhost:9090/rules`. Semua rule harus berstatus `ok`.

#### Langkah 8: Dashboard

Grafana punya sidecar yang memuat ConfigMap berlabel `grafana_dashboard: "1"`. Dashboard yang disimpan sebagai file bisa direview di Git dan muncul lagi setelah Grafana dibuat ulang. Perubahan lewat UI tidak tersimpan untuk dashboard jenis ini.

```yaml file=kubernetes/monitoring/dashboard-devops-api.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: dashboard-devops-api
  namespace: monitoring
  labels:
    grafana_dashboard: "1"
data:
  devops-api.json: |
    {
      "uid": "devops-api", "title": "devops-api", "schemaVersion": 39,
      "time": {"from": "now-1h", "to": "now"}, "refresh": "30s",
      "panels": [
        {"id": 1, "type": "timeseries", "title": "Request/detik per path",
         "gridPos": {"x": 0, "y": 0, "w": 8, "h": 8},
         "fieldConfig": {"defaults": {"unit": "reqps"}},
         "targets": [{"expr": "devops_api:http_requests:rate5m",
                      "legendFormat": "{{path}}"}]},
        {"id": 2, "type": "timeseries", "title": "Rasio error 5xx",
         "gridPos": {"x": 8, "y": 0, "w": 8, "h": 8},
         "fieldConfig": {"defaults": {"unit": "percentunit"}},
         "targets": [{"expr": "devops_api:http_errors:ratio5m"}]},
        {"id": 3, "type": "timeseries", "title": "Latency P95 dan P99",
         "gridPos": {"x": 16, "y": 0, "w": 8, "h": 8},
         "fieldConfig": {"defaults": {"unit": "s"}},
         "targets": [
           {"expr": "devops_api:http_latency_seconds:p95", "legendFormat": "P95"},
           {"expr": "devops_api:http_latency_seconds:p99", "legendFormat": "P99"}]},
        {"id": 4, "type": "timeseries", "title": "CPU per Pod (core)",
         "gridPos": {"x": 0, "y": 8, "w": 8, "h": 8},
         "targets": [{"expr": "devops_lab:pod_cpu_cores:rate5m",
                      "legendFormat": "{{pod}}"}]},
        {"id": 5, "type": "timeseries", "title": "Memory per Pod",
         "gridPos": {"x": 8, "y": 8, "w": 8, "h": 8},
         "fieldConfig": {"defaults": {"unit": "bytes"}},
         "targets": [{"expr": "devops_lab:pod_memory:bytes",
                      "legendFormat": "{{pod}}"}]},
        {"id": 6, "type": "timeseries", "title": "Restart Pod",
         "gridPos": {"x": 16, "y": 8, "w": 8, "h": 8},
         "targets": [{"expr": "devops_lab:pod_restarts:total",
                      "legendFormat": "{{pod}}"}]},
        {"id": 7, "type": "timeseries", "title": "Node CPU",
         "gridPos": {"x": 0, "y": 16, "w": 6, "h": 8},
         "fieldConfig": {"defaults": {"unit": "percentunit"}},
         "targets": [{"expr": "instance:node_cpu_utilisation:rate5m",
                      "legendFormat": "{{instance}}"}]},
        {"id": 8, "type": "timeseries", "title": "Node memory",
         "gridPos": {"x": 6, "y": 16, "w": 6, "h": 8},
         "fieldConfig": {"defaults": {"unit": "percentunit"}},
         "targets": [{"expr": "instance:node_memory_utilisation:ratio",
                      "legendFormat": "{{instance}}"}]},
        {"id": 9, "type": "timeseries", "title": "Node disk",
         "gridPos": {"x": 12, "y": 16, "w": 6, "h": 8},
         "fieldConfig": {"defaults": {"unit": "percentunit"}},
         "targets": [{"expr": "devops_lab:node_disk_used:ratio",
                      "legendFormat": "{{instance}}"}]},
        {"id": 10, "type": "timeseries", "title": "Node network",
         "gridPos": {"x": 18, "y": 16, "w": 6, "h": 8},
         "fieldConfig": {"defaults": {"unit": "Bps"}},
         "targets": [
           {"expr": "instance:node_network_receive_bytes_excluding_lo:rate5m",
            "legendFormat": "rx {{instance}}"},
           {"expr": "instance:node_network_transmit_bytes_excluding_lo:rate5m",
            "legendFormat": "tx {{instance}}"}]},
        {"id": 11, "type": "stat", "title": "Node Ready",
         "gridPos": {"x": 0, "y": 24, "w": 8, "h": 6},
         "targets": [{
           "expr": "kube_node_status_condition{condition=\"Ready\",status=\"true\"}",
           "legendFormat": "{{node}}"}]},
        {"id": 12, "type": "logs", "title": "Log error devops-api",
         "gridPos": {"x": 8, "y": 24, "w": 16, "h": 6},
         "datasource": {"type": "loki", "uid": "loki"},
         "targets": [{"expr": "{namespace=\"devops-lab\", level=\"ERROR\"}"}]}
      ]
    }
```

```bash
kubectl apply -f kubernetes/monitoring/dashboard-devops-api.yaml
```

Dalam satu menit dashboard `devops-api` muncul di menu Dashboards. Nilai `Node Ready` harus `1` untuk tiap node. Panel log masih error sampai Loki terpasang.

#### Langkah 9: Loki

Loki hanya mengindeks label, bukan isi log, sehingga jauh lebih ringan daripada mesin pencari teks penuh. Mode **Monolithic** menjalankan semua komponen dalam satu proses. Storage `filesystem` cukup untuk lab. Untuk production, Loki memakai object storage seperti S3 atau R2.

```yaml file=kubernetes/monitoring/loki-values.yaml
deploymentMode: Monolithic

loki:
  auth_enabled: false
  commonConfig:
    replication_factor: 1
  storage:
    type: filesystem
  schemaConfig:
    configs:
      - from: "2024-04-01"
        store: tsdb
        object_store: filesystem
        schema: v13
        index:
          prefix: index_
          period: 24h
  limits_config:
    retention_period: 72h
  compactor:
    retention_enabled: true
    delete_request_store: filesystem

singleBinary:
  replicas: 1
  persistence:
    size: 5Gi
  resources:
    requests:
      cpu: 100m
      memory: 256Mi
    limits:
      memory: 768Mi

# Mode lain harus bernilai 0 karena default chart-nya bukan 0.
write:
  replicas: 0
read:
  replicas: 0
backend:
  replicas: 0

# Komponen yang tidak dibutuhkan di lab. Cache memcached default memakan banyak RAM.
gateway:
  enabled: false
chunksCache:
  enabled: false
resultsCache:
  enabled: false
lokiCanary:
  enabled: false
test:
  enabled: false
sidecar:
  rules:
    enabled: false
```

`auth_enabled: false` mematikan multi-tenancy. Artinya siapa pun yang bisa menjangkau Service Loki bisa membaca dan menulis log, jadi jangan pernah mengeksposnya keluar cluster.

```bash
helm upgrade --install loki grafana-community/loki \
  --version 21.6.7 -n monitoring \
  -f kubernetes/monitoring/loki-values.yaml \
  --wait --timeout 5m

kubectl -n monitoring get statefulset,svc,pvc | grep loki
```

#### Langkah 10: Alloy

Alloy menemukan Pod lewat API Kubernetes, membaca log-nya, memberi label, lalu mengirimnya ke Loki. Komponen `loki.source.kubernetes` membaca log lewat API, sehingga tidak perlu akses filesystem node. Satu replica cukup untuk lab. Cluster besar biasanya memakai DaemonSet yang masing-masing membaca log di node sendiri.

```yaml file=kubernetes/monitoring/alloy-values.yaml
crds:
  create: false

controller:
  type: deployment
  replicas: 1

rbac:
  rules:
    - apiGroups: [""]
      resources: ["pods", "pods/log", "namespaces"]
      verbs: ["get", "list", "watch"]

alloy:
  enableReporting: false
  resources:
    requests:
      cpu: 50m
      memory: 128Mi
    limits:
      memory: 256Mi
  configMap:
    content: |
      discovery.kubernetes "pods" {
        role = "pod"
      }

      discovery.relabel "pods" {
        targets = discovery.kubernetes.pods.targets

        rule {
          source_labels = ["__meta_kubernetes_namespace"]
          target_label  = "namespace"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_name"]
          target_label  = "pod"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_container_name"]
          target_label  = "container"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_label_app_kubernetes_io_name"]
          target_label  = "app"
        }
      }

      loki.source.kubernetes "pods" {
        targets    = discovery.relabel.pods.output
        forward_to = [loki.process.json.receiver]
      }

      loki.process "json" {
        stage.json {
          expressions = { level = "level" }
        }
        stage.labels {
          values = { level = "" }
        }
        forward_to = [loki.write.default.receiver]
      }

      loki.write "default" {
        endpoint {
          url = "http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push"
        }
      }
```

```bash
helm upgrade --install alloy grafana/alloy \
  --version 1.16.0 -n monitoring \
  -f kubernetes/monitoring/alloy-values.yaml --wait
kubectl -n monitoring logs deploy/alloy -c alloy --tail=20
```

Di Grafana, buka Explore, pilih data source Loki, lalu coba:

```text
{namespace="devops-lab", app="devops-api"}
{namespace="devops-lab", app="devops-api"} | json | status >= 500
{namespace="devops-lab", level="ERROR"} |= "database"
```

Query pertama harus menampilkan log JSON aplikasi. Nama field setelah `| json` mengikuti key yang kamu tulis lewat `slog`, jadi query kedua hanya bekerja bila aplikasimu mencatat field `status`. Hanya `level` yang dijadikan label karena nilainya sedikit. Jangan jadikan ID atau path mentah sebagai label.

#### Langkah 11: Uji pengiriman alert

Uji jalur kirimnya dulu, terpisah dari rule. Perintah ini menyuntikkan alert buatan ke Alertmanager.

```bash
kubectl -n monitoring exec \
  alertmanager-monitoring-kube-prometheus-alertmanager-0 -c alertmanager -- \
  amtool alert add UjiKirim severity=warning namespace=devops-lab \
  --annotation=summary="Uji pengiriman" \
  --alertmanager.url=http://localhost:9093
```

Pesan harus muncul di Discord dalam sekitar 15 detik (`group_wait`). Alert buatan akan resolve sendiri setelah beberapa menit.

Alert **actionable** menjawab tiga hal tanpa membuka kode: apa yang rusak, seberapa parah, dan langkah pertama yang harus dilakukan. Alert yang selalu diabaikan harus diperbaiki ambangnya atau dihapus. Bila alert bawaan berisik di lab, buat silence dari UI Alertmanager.

```bash
kubectl -n monitoring port-forward \
  svc/monitoring-kube-prometheus-alertmanager 9093
```

#### Langkah 12: Tutup /metrics dari internet (K3s)

Ingress chart meneruskan semua path, termasuk `/metrics`. Di VPS, itu membocorkan nama route, volume trafik, dan versi Go ke siapa saja. Prometheus men-scrape Pod langsung, jadi path ini boleh ditolak di Traefik. Router dengan path lebih panjang mendapat prioritas lebih tinggi.

```yaml file=kubernetes/k3s/metrics-block.yaml
apiVersion: traefik.io/v1alpha1
kind: Middleware
metadata:
  name: deny-metrics
  namespace: devops-lab
spec:
  ipAllowList:
    sourceRange:
      - 127.0.0.1/32
    rejectStatusCode: 404
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: devops-api-metrics-deny
  namespace: devops-lab
  annotations:
    traefik.ingress.kubernetes.io/router.middlewares:
      devops-lab-deny-metrics@kubernetescrd
spec:
  ingressClassName: traefik
  tls:
    - hosts:
        - api.example.com
      secretName: devops-api-tls
  rules:
    - host: api.example.com
      http:
        paths:
          - path: /metrics
            pathType: Prefix
            backend:
              service:
                name: devops-api
                port:
                  name: http
```

Apply di cluster K3s, lalu pastikan `curl -i https://api.example.com/metrics` membalas `404` sementara `/version` tetap 200.

#### Langkah 13: OpenTelemetry dan traces

Metrics memberi tahu endpoint mana yang lambat. **Trace** memberi tahu bagian mana dari satu request yang menghabiskan waktu. Satu trace berisi beberapa **span** (request HTTP, query database, panggilan API lain) yang tersusun bertingkat. ID trace diteruskan antar service lewat header `traceparent` (W3C Trace Context).

OpenTelemetry adalah standar vendor-netral untuk itu. Alurnya: SDK di aplikasi mengirim data dengan protokol OTLP ke collector (Alloy bisa berperan sebagai collector), lalu collector meneruskannya ke backend trace seperti Grafana Tempo atau Jaeger.

Untuk latihan lanjutan di Go, pakai SDK `go.opentelemetry.io/otel`, instrumentasi HTTP `otelhttp`, dan hook tracing untuk `pgx` dari pustaka pihak ketiga seperti `otelpgx`. Konfigurasi endpoint lewat `OTEL_EXPORTER_OTLP_ENDPOINT` dan `OTEL_SERVICE_NAME`. Sertakan `trace_id` di setiap baris log `slog`, sehingga dari satu log kamu bisa melompat ke trace-nya. Backend trace tidak dipasang di modul ini.

### Uji gagal

Jalankan loop beban dari Langkah 6 selama ketiga percobaan. Catat jam kamu merusak, jam alert tiba, dan jam pulih.

**1. Service down.**

```bash
kubectl -n devops-lab scale deployment/devops-api --replicas=0
# tunggu pesan DevopsApiDown di Discord, sekitar 2 menit
kubectl -n devops-lab scale deployment/devops-api --replicas=2
```

**2. Error rate.** Ganti nama tabel, sehingga ping database tetap sukses tetapi query gagal.

> [!WARNING]
> Dua percobaan berikut mengganggu database. Lakukan hanya di lab, dan jangan restart aplikasi selama percobaan, karena `CREATE TABLE IF NOT EXISTS` akan membuat tabel kosong baru.

```bash
kubectl -n devops-lab exec postgres-0 -- psql -U app -d appdb \
  -c 'ALTER TABLE notes RENAME TO notes_uji;'
# tunggu DevopsApiHighErrorRate, lalu lihat panel log error
kubectl -n devops-lab exec postgres-0 -- psql -U app -d appdb \
  -c 'ALTER TABLE notes_uji RENAME TO notes;'
```

**3. Latency.** Kunci tabel selama 4 menit.

```bash
kubectl -n devops-lab exec postgres-0 -- psql -U app -d appdb -c \
  'BEGIN; LOCK TABLE notes; SELECT pg_sleep(240); COMMIT;'
```

Loop beban melambat karena menunggu lock, dan alert latency atau error menyala, tergantung timeout query di aplikasimu. Kalau tidak ada yang menyala, periksa apakah query punya batas waktu (`context` dengan timeout).

Perhatikan juga kasus yang **tidak** terlihat dari metrik aplikasi. Saat PostgreSQL mati total, `/ready` gagal, semua Pod keluar dari Service, dan Traefik membalas 503 tanpa pernah menyentuh aplikasimu. Counter aplikasi tidak mencatat 503 itu. Karena itu availability sebaiknya juga diukur dari sisi luar (ingress atau probe eksternal).

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| Target `devops-api` tidak ada | Label `release` hilang | Cek ServiceMonitor |
| Target `DOWN` 404 | `/metrics` belum ada | Cek image dan route |
| Alertmanager `ContainerCreating` | Secret Discord tidak ada | Buat secret, tunggu |
| Alert `Firing`, tidak terkirim | Route atau webhook salah | Log Alertmanager |
| Panel "No data" | Belum ada trafik | Beri beban, cek rentang waktu |
| Loki `CrashLoopBackOff` | Values schema salah | `logs sts/loki` |
| Loki kosong | Alloy gagal push | `logs deploy/alloy` |
| Node Exporter error mount | Mount host ditolak | `hostRootFsMount.enabled: false` |
| Pod `Pending` | Memory kurang | Hapus workload lain |

Key `hostRootFsMount.enabled` berada di bawah `prometheus-node-exporter` pada values.

### Checklist

- [ ] Install Prometheus dan scrape target yang dibutuhkan.
- [ ] Install Grafana dan hubungkan data source Prometheus.
- [ ] Buat dashboard CPU, memory, disk, dan network.
- [ ] Tambahkan Node Exporter.
- [ ] Tambahkan kube-state-metrics untuk object Kubernetes.
- [ ] Buat dashboard Pod restart count dan node health.
- [ ] Instrumentasikan Go API dengan Prometheus client.
- [ ] Pantau request rate, error rate, dan latency P95/P99.
- [ ] Install Loki dan kumpulkan log aplikasi/container.
- [ ] Buat alert untuk error rate, resource pressure, dan service down.
- [ ] Uji bahwa alert benar-benar terkirim dan actionable.
- [ ] Pastikan label metrik memakai pola route, bukan URL mentah.
- [ ] Pastikan webhook dan password Grafana tidak ada di Git.
- [ ] Tolak `/metrics` dari internet bila aplikasi publik.
- [ ] Jelaskan perbedaan metrics, logs, dan traces dengan contoh dari aplikasimu.

### Referensi

- [kube-prometheus-stack](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack)
- [PromQL Basics](https://prometheus.io/docs/prometheus/latest/querying/basics/)
- [Histograms and Summaries](https://prometheus.io/docs/practices/histograms/)
- [Metric and Label Naming](https://prometheus.io/docs/practices/naming/)
- [Alertmanager Configuration](https://prometheus.io/docs/alerting/latest/configuration/)
- [Loki Documentation](https://grafana.com/docs/loki/latest/)
- [Alloy: Logs di Kubernetes](https://grafana.com/docs/alloy/latest/collect/logs-in-kubernetes/)
- [OpenTelemetry untuk Go](https://opentelemetry.io/docs/languages/go/)
- [Prometheus](https://github.com/prometheus/prometheus)
- [Prometheus Go Client](https://github.com/prometheus/client_golang)
- [Grafana](https://github.com/grafana/grafana)
- [Loki](https://github.com/grafana/loki)
