## Modul 9: Deploy Go API ke Kubernetes

**Estimasi:** 6-8 jam. **Prasyarat:** Dockerfile `app/backend` dari Modul 2, cluster dan Traefik dari Modul 8.
**Hasil akhir:** `http://devops-api.localtest.me` dilayani 2 replica, catatan tersimpan di PostgreSQL, rolling update dan rollback terbukti.

### Kenapa modul ini

Aplikasi yang sama yang kamu jalankan dengan Compose sekarang masuk ke Kubernetes lengkap dengan hal yang menentukan stabilitasnya: probe, resource, security context, dan strategi update. Manifest di modul ini juga menjadi bahan chart Helm di Modul 10.

PostgreSQL di sini adalah database lab. Satu Pod dengan volume di disk lokal tidak punya replikasi, failover, atau backup. Untuk production awal, jalankan database di server atau layanan terpisah (Modul 3 membahas backup dan restore).

### Konsep inti

```text
curl http://devops-api.localtest.me   (127.0.0.1:80)
        |
        v
kind port mapping 80 -> NodePort 30080
        |
        v
Traefik            membaca Ingress dan EndpointSlice
        |
        v
Pod devops-api x2  (Service devops-api, port 80 -> 8080)
        |
        v  postgres:5432
Pod postgres-0 --- PVC pgdata-postgres-0
```

Traefik secara default mengirim request langsung ke IP Pod yang ada di EndpointSlice. Service tetap dibutuhkan karena ia yang menentukan Pod mana saja anggotanya.

#### Tiga probe

| Probe | Pertanyaan | Kalau gagal | Endpoint |
|---|---|---|---|
| startup | Sudah selesai start? | Container di-restart | `/health` |
| liveness | Proses masih sehat? | Container di-restart | `/health` |
| readiness | Boleh menerima trafik? | Dikeluarkan dari Service | `/ready` |

Selama startup probe belum sukses, dua probe lain belum dijalankan. Liveness sengaja tidak menyentuh database. Kalau liveness ikut mengecek database, gangguan database akan me-restart semua Pod API tanpa memperbaiki apa pun dan menambah badai koneksi saat database pulih.

#### Requests dan limits

**Requests** dipakai scheduler untuk memilih node, jadi ia adalah reservasi. **Limits** ditegakkan kernel lewat cgroup. Container yang melewati limit memori dimatikan (`OOMKilled`), sedangkan container yang melewati limit CPU diperlambat (throttling). Karena itu modul ini memasang limit memori tetapi tidak memasang limit CPU.

#### Security context

| Setting | Efek |
|---|---|
| `runAsNonRoot`, `runAsUser` | Proses tidak jalan sebagai root |
| `allowPrivilegeEscalation: false` | Tidak bisa naik hak lewat setuid |
| `readOnlyRootFilesystem` | Filesystem image tidak bisa ditulis |
| `capabilities.drop: ALL` | Mencabut semua Linux capability |
| `seccompProfile: RuntimeDefault` | Membatasi syscall |

Kalau ada celah di aplikasi, setting ini mempersempit apa yang bisa dilakukan penyerang.

#### Config dan secret dipisah

`LOG_LEVEL` dan `APP_PORT` masuk ConfigMap dan boleh ada di Git. `DATABASE_URL` dan `POSTGRES_PASSWORD` masuk Secret yang dibuat lewat perintah, sehingga nilainya tidak pernah masuk repo.

### Tutorial langkah demi langkah

#### Langkah 1: Siapkan aplikasi dan image

Sebelum deploy, pastikan aplikasimu berperilaku seperti ini:

- HTTP server mulai mendengarkan `APP_PORT` tanpa menunggu database tersambung. Retry koneksi berjalan di goroutine terpisah, supaya `/health` sudah menjawab saat database belum siap.
- `/ready` melakukan ping database dengan timeout sekitar 1 detik. Tanpa timeout, probe menggantung dan gagal dengan pesan yang menyesatkan.
- Kegagalan `CREATE TABLE IF NOT EXISTS` di-retry, jangan langsung `exit`. Dua replica yang start bersamaan di database kosong bisa bertabrakan, dan salah satunya menerima error `duplicate key`.
- Saat menerima `SIGTERM`, server berhenti menerima koneksi baru dan menyelesaikan request yang berjalan (`http.Server.Shutdown` dari stdlib).
- Aplikasi tidak menulis file ke disk, karena filesystem-nya akan dibuat read-only.

Build image, lalu salin ke node kind. Node kind tidak bisa melihat image di Docker kamu, sehingga tanpa `kind load` Pod akan mencoba menariknya dari Docker Hub dan gagal.

```bash
cd ~/devops-learning
docker build --provenance=false -t devops-api:dev \
  --build-arg VERSION=0.1.0 \
  --build-arg COMMIT="$(git rev-parse --short=7 HEAD)" \
  app/backend
kind load docker-image devops-api:dev --name devops-lab
docker exec devops-lab-worker crictl images | grep devops-api
```

`--provenance=false` mencegah attestation yang bisa membuat `kind load` gagal dengan `content digest not found` pada Docker yang memakai containerd image store.

#### Langkah 2: Namespace dan ConfigMap

```yaml file=kubernetes/00-namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: devops-lab
  labels:
    # Tolak Pod yang jelas berbahaya, beri peringatan untuk yang belum ketat.
    pod-security.kubernetes.io/enforce: baseline
    pod-security.kubernetes.io/warn: restricted
    pod-security.kubernetes.io/audit: restricted
```

```yaml file=kubernetes/10-config.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: devops-api-config
  namespace: devops-lab
  labels:
    app.kubernetes.io/name: devops-api
data:
  APP_PORT: "8080"
  LOG_LEVEL: info
```

```bash
kubectl apply -f kubernetes/00-namespace.yaml -f kubernetes/10-config.yaml
```

> [!WARNING]
> Jangan menjalankan `kubectl apply -f kubernetes/`. Folder itu juga berisi `kind-config.yaml` dan file values Helm yang bukan objek Kubernetes. Sebutkan file satu per satu.

#### Langkah 3: Secret

```bash
PGPASS="$(openssl rand -hex 24)"
DBURL="postgres://app:${PGPASS}@postgres:5432/appdb?sslmode=disable"
kubectl -n devops-lab create secret generic devops-api-secret \
  --from-literal=POSTGRES_PASSWORD="$PGPASS" \
  --from-literal=DATABASE_URL="$DBURL"
unset PGPASS DBURL
kubectl -n devops-lab describe secret devops-api-secret
```

Password dibuat dalam bentuk hex supaya tidak ada karakter seperti `@`, `/`, atau `#` yang merusak parsing URL. `describe` hanya menampilkan nama key dan ukurannya.

> [!NOTE]
> Image PostgreSQL membaca `POSTGRES_PASSWORD` hanya saat data directory masih kosong. Mengganti Secret tidak mengganti password di database. Untuk rotasi: ubah password dengan `\password app` di `psql`, perbarui Secret, lalu `kubectl rollout restart` aplikasinya.

#### Langkah 4: PostgreSQL

PostgreSQL 18 memindahkan data directory ke `/var/lib/postgresql/18/docker`. Volume harus dipasang di `/var/lib/postgresql`, bukan di `/var/lib/postgresql/data` seperti di versi 17 ke bawah. UID `70` adalah user `postgres` di image Alpine.

```yaml file=kubernetes/20-postgres.yaml
apiVersion: v1
kind: Service
metadata:
  name: postgres
  namespace: devops-lab
spec:
  clusterIP: None
  selector:
    app.kubernetes.io/name: postgres
  ports:
    - name: postgres
      port: 5432
      targetPort: postgres
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: postgres
  namespace: devops-lab
spec:
  serviceName: postgres
  replicas: 1
  selector:
    matchLabels:
      app.kubernetes.io/name: postgres
  template:
    metadata:
      labels:
        app.kubernetes.io/name: postgres
    spec:
      automountServiceAccountToken: false
      terminationGracePeriodSeconds: 60
      securityContext:
        runAsNonRoot: true
        runAsUser: 70
        runAsGroup: 70
        fsGroup: 70
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: postgres
          image: postgres:18-alpine
          ports:
            - name: postgres
              containerPort: 5432
          env:
            - name: POSTGRES_USER
              value: app
            - name: POSTGRES_DB
              value: appdb
            - name: POSTGRES_PASSWORD
              valueFrom:
                secretKeyRef:
                  name: devops-api-secret
                  key: POSTGRES_PASSWORD
          # -h 127.0.0.1: server sementara saat initdb hanya membuka unix socket,
          # sehingga cek lewat TCP tidak melapor siap terlalu cepat.
          startupProbe:
            exec:
              command: ["pg_isready", "-h", "127.0.0.1", "-U", "app", "-d", "appdb"]
            periodSeconds: 5
            timeoutSeconds: 3
            failureThreshold: 30
          readinessProbe:
            exec:
              command: ["pg_isready", "-h", "127.0.0.1", "-U", "app", "-d", "appdb"]
            periodSeconds: 10
            timeoutSeconds: 3
          livenessProbe:
            exec:
              command: ["pg_isready", "-h", "127.0.0.1", "-U", "app", "-d", "appdb"]
            periodSeconds: 20
            timeoutSeconds: 3
            failureThreshold: 6
          resources:
            requests:
              cpu: 100m
              memory: 256Mi
            limits:
              memory: 512Mi
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          volumeMounts:
            - name: pgdata
              mountPath: /var/lib/postgresql
            - name: run
              mountPath: /var/run/postgresql
            - name: tmp
              mountPath: /tmp
      volumes:
        - name: run
          emptyDir: {}
        - name: tmp
          emptyDir: {}
  volumeClaimTemplates:
    - metadata:
        name: pgdata
      spec:
        accessModes: ["ReadWriteOnce"]
        resources:
          requests:
            storage: 1Gi
```

```bash
kubectl apply -f kubernetes/20-postgres.yaml
kubectl -n devops-lab rollout status statefulset/postgres --timeout=180s
kubectl -n devops-lab get pvc
kubectl -n devops-lab exec postgres-0 -- sh -c 'echo "$PGDATA"'
kubectl -n devops-lab exec postgres-0 -- psql -U app -d appdb -c '\conninfo'
```

PVC bernama `pgdata-postgres-0` harus `Bound`, dan `PGDATA` berisi `/var/lib/postgresql/18/docker`. `emptyDir` menyediakan tempat tulis untuk socket dan file sementara karena root filesystem read-only.

#### Langkah 5: Deployment dan Service

```yaml file=kubernetes/30-api.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: devops-api
  namespace: devops-lab
  labels:
    app.kubernetes.io/name: devops-api
spec:
  replicas: 2
  revisionHistoryLimit: 5
  progressDeadlineSeconds: 120
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      app.kubernetes.io/name: devops-api
  template:
    metadata:
      labels:
        app.kubernetes.io/name: devops-api
    spec:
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
              app.kubernetes.io/name: devops-api
      containers:
        - name: api
          image: devops-api:dev
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: 8080
          envFrom:
            - configMapRef:
                name: devops-api-config
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: devops-api-secret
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
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              memory: 128Mi
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
---
apiVersion: v1
kind: Service
metadata:
  name: devops-api
  namespace: devops-lab
  labels:
    app.kubernetes.io/name: devops-api
spec:
  type: ClusterIP
  selector:
    app.kubernetes.io/name: devops-api
  ports:
    - name: http
      port: 80
      targetPort: http
```

Keputusan penting di file ini:

- `maxUnavailable: 0` dan `maxSurge: 1` berarti Pod lama baru dimatikan setelah Pod baru Ready.
- `preStop` menunda `SIGTERM` 5 detik. Penghapusan IP Pod dari EndpointSlice dan Traefik berjalan paralel dengan penghentian container, jadi jeda ini mengurangi request yang masuk ke Pod yang sudah tutup.
- `topologySpreadConstraints` berusaha menaruh dua replica di worker berbeda.
- `progressDeadlineSeconds: 120` membuat rollout macet dilaporkan gagal setelah 2 menit, bukan 10 menit (default).

```bash
kubectl apply -f kubernetes/30-api.yaml
kubectl -n devops-lab rollout status deployment/devops-api
kubectl -n devops-lab exec deploy/devops-api -- id
kubectl -n devops-lab exec deploy/devops-api -- touch /app/coba
```

`id` harus menampilkan uid `10001`. Perintah `touch` harus gagal dengan `Read-only file system`.

#### Langkah 6: Ingress dan uji end-to-end

```yaml file=kubernetes/40-ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: devops-api
  namespace: devops-lab
  labels:
    app.kubernetes.io/name: devops-api
spec:
  ingressClassName: traefik
  rules:
    - host: devops-api.localtest.me
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: devops-api
                port:
                  name: http
```

```bash
kubectl apply -f kubernetes/40-ingress.yaml
curl -i http://devops-api.localtest.me/health
curl -i http://devops-api.localtest.me/ready
curl -s http://devops-api.localtest.me/version
curl -i -X POST -H 'Content-Type: application/json' \
  -d '{"text":"catatan pertama"}' http://devops-api.localtest.me/notes
curl -s http://devops-api.localtest.me/notes
```

`POST` membalas `201` dan catatan muncul di `GET /notes`. Kalau `/version` menampilkan nilai kosong atau default, periksa `-ldflags` di Dockerfile.

#### Langkah 7: Dua replica dan self-healing

```bash
kubectl -n devops-lab get pods -l app.kubernetes.io/name=devops-api -o wide
kubectl -n devops-lab get endpointslices -l kubernetes.io/service-name=devops-api
kubectl -n devops-lab logs -l app.kubernetes.io/name=devops-api --prefix --tail=5
POD="$(kubectl -n devops-lab get pods -l app.kubernetes.io/name=devops-api -o name \
  | head -n 1)"
kubectl -n devops-lab delete "$POD"
kubectl -n devops-lab get pods -w
```

EndpointSlice memuat dua IP. Setelah satu Pod dihapus, ReplicaSet langsung membuat pengganti, dan Pod yang tersisa tetap melayani. Tekan `Ctrl+C` untuk keluar dari mode watch.

#### Langkah 8: Tentukan requests dan limits dari pengukuran

Angka di `30-api.yaml` adalah tebakan awal. Ukur dulu dengan metrics-server. Di kind, sertifikat kubelet tidak ditandatangani CA cluster, sehingga perlu flag `--kubelet-insecure-tls`. Flag itu hanya untuk lab.

```bash
URL=https://github.com/kubernetes-sigs/metrics-server/releases/download
kubectl apply -f "$URL/v0.9.1/components.yaml"
kubectl -n kube-system patch deployment metrics-server --type=json -p \
  '[{"op":"add","path":"/spec/template/spec/containers/0/args/-",
     "value":"--kubelet-insecure-tls"}]'
kubectl -n kube-system rollout status deployment/metrics-server
```

Beri beban dari satu terminal:

```bash
for i in $(seq 1 3000); do
  curl -s -o /dev/null http://devops-api.localtest.me/notes
done
```

Selama beban berjalan, jalankan `kubectl top pods -n devops-lab --containers` beberapa kali dari terminal lain. Data pertama muncul sekitar satu menit setelah metrics-server siap.

Cara memakai hasilnya: set requests mendekati pemakaian saat beban normal, set limit memori di atas puncak dengan ruang cadangan, lalu ulangi pengukuran setelah aplikasi berubah. `kubectl top` hanya memberi potret sesaat. Riwayat pemakaian baru tersedia dengan Prometheus di Modul 12. Untuk Go, environment variable `GOMEMLIMIT` yang sedikit di bawah limit membuat garbage collector bekerja lebih keras sebelum Pod kena `OOMKilled`.

#### Langkah 9: Rolling update ke image baru

Setiap perubahan butuh tag baru. Kalau kamu memakai tag yang sama, spec Deployment tidak berubah dan tidak ada rollout.

```bash
docker build --provenance=false -t devops-api:v2 \
  --build-arg VERSION=0.2.0 \
  --build-arg COMMIT="$(git rev-parse --short=7 HEAD)" \
  app/backend
kind load docker-image devops-api:v2 --name devops-lab
```

Di terminal kedua, pantau versi yang dijawab selama update:

```bash
while true; do
  curl -s -m 2 -w ' %{http_code}\n' http://devops-api.localtest.me/version
  sleep 0.5
done
```

Di terminal pertama:

```bash
kubectl -n devops-lab set image deployment/devops-api api=devops-api:v2
kubectl -n devops-lab annotate deployment/devops-api \
  kubernetes.io/change-cause="versi 0.2.0" --overwrite
kubectl -n devops-lab rollout status deployment/devops-api
kubectl -n devops-lab rollout history deployment/devops-api
```

Jawaban `/version` berpindah dari `0.1.0` ke `0.2.0` (selama transisi keduanya bergantian). Setelah itu ubah `image` di `kubernetes/30-api.yaml` menjadi `devops-api:v2`. Kalau tidak, `kubectl apply` berikutnya mengembalikan versi lama. `kubectl diff -f kubernetes/30-api.yaml` menunjukkan selisih antara file dan cluster.

#### Langkah 10: Image gagal dan rollout undo

```bash
kubectl -n devops-lab set image deployment/devops-api api=devops-api:tidak-ada
kubectl -n devops-lab rollout status deployment/devops-api --timeout=150s
kubectl -n devops-lab get pods
curl -i http://devops-api.localtest.me/version
kubectl -n devops-lab rollout undo deployment/devops-api
kubectl -n devops-lab rollout status deployment/devops-api
```

`rollout status` berakhir dengan error, satu Pod baru berstatus `ImagePullBackOff`, dan dua Pod lama tetap menjawab. Itu efek `maxUnavailable: 0`. `rollout undo` kembali ke revisi sebelumnya, dan `--to-revision=N` memilih revisi tertentu. Rollback ini hanya mengembalikan template Pod. Perubahan ConfigMap, Secret, dan skema database tidak ikut mundur.

#### Langkah 11: Alat troubleshooting

Urutan yang efisien: lihat status, baca events, lalu baca log.

```bash
kubectl -n devops-lab get pods
kubectl -n devops-lab describe pod -l app.kubernetes.io/name=devops-api
kubectl -n devops-lab get events --sort-by=.metadata.creationTimestamp
kubectl -n devops-lab logs deploy/devops-api --tail=50
POD="$(kubectl -n devops-lab get pods -l app.kubernetes.io/name=devops-api -o name \
  | head -n 1)"
kubectl -n devops-lab logs "$POD" --previous
kubectl -n devops-lab debug -it "$POD" --image=busybox:1.38 --target=api
```

`logs --previous` menampilkan log container sebelum restart terakhir, dan hanya ada kalau pernah restart. `debug` menempelkan container sementara ke Pod yang sedang jalan, berguna saat image aplikasimu tidak punya shell atau alat jaringan.

Environment variable dari ConfigMap tidak diperbarui di Pod yang sudah jalan. Setelah mengubah `10-config.yaml`, apply lalu jalankan `kubectl -n devops-lab rollout restart deployment/devops-api`.

#### Langkah 12: Lanjutan, Gateway API HTTPRoute

Gateway API adalah penerus Ingress. Perannya dipisah: pengelola cluster memiliki `GatewayClass` dan `Gateway`, tim aplikasi memiliki `HTTPRoute`. Routing berdasarkan header dan pembagian bobot trafik menjadi bagian dari spec, bukan annotation khusus controller. Ingress tetap didukung, jadi bagian ini opsional.

Urutannya penting: pasang CRD Gateway API dulu, karena chart Traefik tidak menyertakannya.

```bash
GWAPI=https://github.com/kubernetes-sigs/gateway-api/releases/download
kubectl apply --server-side -f "$GWAPI/v1.7.0/standard-install.yaml"
```

Aktifkan provider-nya. Gateway bawaan chart bernama `traefik-gateway` di namespace `traefik`, dan secara default hanya menerima route dari namespace yang sama. Karena aplikasi ada di `devops-lab`, listener harus dibuka untuk namespace lain.

```yaml file=kubernetes/traefik-values-gateway.yaml
providers:
  kubernetesGateway:
    enabled: true

gateway:
  listeners:
    web:
      # Default hanya menerima route dari namespace traefik. Di cluster bersama,
      # pakai from: Selector supaya tidak semua namespace boleh menempel.
      namespacePolicy:
        from: All
```

```yaml file=kubernetes/50-httproute.yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: devops-api
  namespace: devops-lab
spec:
  parentRefs:
    - name: traefik-gateway
      namespace: traefik
      sectionName: web
  hostnames:
    - devops-api-gw.localtest.me
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /
      backendRefs:
        - name: devops-api
          port: 80
```

```bash
helm upgrade traefik traefik/traefik --version 43.1.0 -n traefik \
  -f kubernetes/traefik-values.yaml \
  -f kubernetes/traefik-values-gateway.yaml --wait
kubectl get gatewayclass
kubectl -n traefik get gateway
kubectl apply -f kubernetes/50-httproute.yaml
kubectl -n devops-lab describe httproute devops-api
curl -i http://devops-api-gw.localtest.me/version
```

Di output `describe`, kondisi `Accepted` dan `ResolvedRefs` harus `True`. Host dibuat berbeda dari Ingress supaya kamu bisa membandingkan keduanya.

### Uji gagal

Pertama, matikan database.

```bash
kubectl -n devops-lab scale statefulset/postgres --replicas=0
kubectl -n devops-lab get pods
curl -i http://devops-api.localtest.me/ready
kubectl -n devops-lab scale statefulset/postgres --replicas=1
kubectl -n devops-lab rollout status statefulset/postgres
curl -s http://devops-api.localtest.me/notes
```

Dalam beberapa detik Pod API menjadi `0/1 Ready` tanpa restart. Traefik menjawab `503` untuk semua path, termasuk `/health`, karena tidak ada endpoint yang Ready. Setelah database kembali, Pod pulih sendiri dan catatan lama masih ada.

Kedua, rusak liveness probe.

```bash
kubectl -n devops-lab patch deployment devops-api --type=json -p \
  '[{"op":"replace",
     "path":"/spec/template/spec/containers/0/livenessProbe/httpGet/path",
     "value":"/salah"}]'
kubectl -n devops-lab rollout status deployment/devops-api
kubectl -n devops-lab get pods -w
```

Rollout dinyatakan sukses karena Pod baru sempat Ready, lalu container di-restart berulang. Events menyebut `Liveness probe failed` dengan status `404`. Pelajarannya: rollout yang sukses belum tentu stabil, jadi pantau kolom `RESTARTS` setelah deploy. Perbaiki dengan `kubectl -n devops-lab rollout undo deployment/devops-api`.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `ErrImagePull` image lokal | Belum di-`kind load` | Load ulang, cek nama tag |
| `content digest not found` | containerd image store | Lihat paragraf di bawah |
| `CreateContainerConfigError` | Secret atau key tidak ada | `describe pod`, cek Secret |
| `non-numeric user` | `USER` berupa nama | Set `runAsUser` angka |
| `read-only file system` | Aplikasi menulis ke disk | Pasang `emptyDir` |
| `CrashLoopBackOff` | App exit atau liveness | `logs --previous`, events |
| Pod `0/1 Ready` | `/ready` membalas 503 | Cek postgres, `DATABASE_URL` |
| `password authentication failed` | Secret diganti setelah init | Samakan password di database |
| `OOMKilled` | Limit memori kecil | Ukur, lalu naikkan |
| `Insufficient memory` | Requests terlalu besar | Turunkan requests |
| `404` dari Traefik | Host tidak cocok | Cek Ingress dan header Host |
| `503` dari Traefik | Tidak ada endpoint Ready | `get endpointslices` |

Kalau `kind load docker-image` tetap gagal dengan `content digest not found`, kirim image lewat arsip satu platform:

```bash
docker save --platform linux/amd64 -o /tmp/devops-api.tar devops-api:dev
kind load image-archive /tmp/devops-api.tar --name devops-lab
```

> [!WARNING]
> `kubectl -n devops-lab delete pvc pgdata-postgres-0` menghapus database lab secara permanen. PVC dari StatefulSet tidak ikut terhapus saat StatefulSet dihapus, jadi data lama (dan password lamanya) akan dipakai lagi pada deploy berikutnya.

### Checklist

- [ ] Buat namespace, ConfigMap, Secret, Deployment, Service, dan Ingress.
- [ ] Deploy Go API menggunakan Deployment.
- [ ] Expose API menggunakan Service ClusterIP.
- [ ] Jalankan dua replicas dan verifikasi.
- [ ] Tambahkan readiness, liveness, dan startup probe sesuai kebutuhan.
- [ ] Tetapkan CPU/memory requests dan limits berdasarkan pengukuran.
- [ ] Hapus satu Pod dan amati self-healing.
- [ ] Lakukan rolling update ke image baru.
- [ ] Simulasikan image gagal dan gunakan rollout undo.
- [ ] Troubleshoot dengan `kubectl logs`, `describe`, dan `get events`.
- [ ] Kelola konfigurasi non-secret dan secret secara terpisah.
- [ ] Verifikasi container non-root dengan root filesystem read-only.
- [ ] Matikan database dan buktikan data tetap ada setelah pulih.
- [ ] Opsional: akses aplikasi lewat `HTTPRoute`.

### Referensi

- [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- [Liveness, Readiness, Startup Probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/)
- [Resource Management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/)
- [Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
- [Debug Applications](https://kubernetes.io/docs/tasks/debug/debug-application/)
- [metrics-server](https://github.com/kubernetes-sigs/metrics-server)
- [Image resmi PostgreSQL](https://github.com/docker-library/docs/blob/master/postgres/README.md)
- [Gateway API](https://gateway-api.sigs.k8s.io/)
- [Cloud Native DevOps Demo](https://github.com/cloudnativedevops/demo)
