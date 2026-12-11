## Modul 8: Kubernetes Hands-on dengan kind

**Estimasi:** 8-10 jam. **Prasyarat:** Docker Engine berjalan di WSL2 (Modul 2) dan konsep dari Modul 7.
**Hasil akhir:** cluster `devops-lab` (1 control plane, 2 worker) dengan Traefik, `http://web.localtest.me` menampilkan halaman Nginx, dan kamu sudah mencoba setiap jenis objek utama.

### Kenapa modul ini

kind (Kubernetes IN Docker) menjalankan setiap node Kubernetes sebagai satu container. Kamu mendapat cluster multi-node di laptop tanpa biaya cloud, dan kalau rusak kamu cukup menghapus lalu membuatnya lagi. Manifest yang kamu tulis di sini sama bentuknya dengan manifest untuk K3s di Modul 11.

kind bukan lingkungan production. Node-nya berbagi satu kernel dan satu disk, sehingga ketahanan terhadap kegagalan hardware tidak bisa diuji di sini.

### Konsep inti

Trafik dari browser ke Pod melewati beberapa lapisan. Pahami jalur ini karena sebagian besar masalah akses di kind terjadi di salah satu sambungannya.

```text
Windows / WSL2                       container "devops-lab-control-plane"
http://web.localtest.me:80  ------>  NodePort 30080
  (127.0.0.1)      extraPortMappings        |
                                            v
                                     Pod Traefik --- baca objek Ingress
                                            |
                                            v
                                     Pod web (dipilih lewat Service web)
```

- `localtest.me` adalah domain publik yang semua subdomainnya mengarah ke `127.0.0.1`, jadi kamu tidak perlu mengedit file hosts.
- **extraPortMappings** meneruskan port host ke port di container node. Pengaturan ini hanya bisa ditentukan saat cluster dibuat.
- **NodePort** membuka port yang sama di semua node, jadi Pod Traefik boleh berada di node mana pun.
- Ingress controller yang dipakai adalah Traefik. ingress-nginx, yang sering muncul di tutorial lama, sudah pensiun sejak Maret 2026.

### Tutorial langkah demi langkah

Semua perintah dijalankan di terminal WSL2, dari root repo `~/devops-learning`.

#### Langkah 1: Cek Docker dan kernel

```bash
docker version --format '{{.Server.Version}}'
stat -fc %T /sys/fs/cgroup
free -h
```

Perintah kedua harus mencetak `cgroup2fs`. Kubernetes versi baru menolak jalan di cgroup v1. Kalau hasilnya `tmpfs`, jalankan `wsl --update` dari PowerShell, tambahkan `kernelCommandLine = cgroup_no_v1=all` di bagian `[wsl2]` pada file `%UserProfile%\.wslconfig`, lalu jalankan `wsl --shutdown`.

Naikkan limit inotify. Beberapa node dalam satu kernel cepat menghabiskan limit bawaan, dan gejalanya Pod crash dengan pesan `too many open files`.

```bash
sudo tee /etc/sysctl.d/99-kind.conf > /dev/null <<'EOF'
fs.inotify.max_user_watches = 524288
fs.inotify.max_user_instances = 512
EOF
sudo sysctl --system
```

#### Langkah 2: Instal kubectl

Pakai repository apt resmi untuk Kubernetes 1.37. `kubectl` boleh berbeda paling jauh satu minor version dari cluster.

```bash
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg
sudo mkdir -p -m 755 /etc/apt/keyrings
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.37/deb/Release.key \
  | sudo gpg --dearmor -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg
sudo chmod 644 /etc/apt/keyrings/kubernetes-apt-keyring.gpg
echo 'deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg]' \
  'https://pkgs.k8s.io/core:/stable:/v1.37/deb/ /' \
  | sudo tee /etc/apt/sources.list.d/kubernetes.list
sudo apt-get update
sudo apt-get install -y kubectl
kubectl version --client
```

Opsional, aktifkan completion supaya kamu tidak mengetik nama Pod manual:

```bash
echo 'source <(kubectl completion bash)' >> ~/.bashrc
source ~/.bashrc
```

#### Langkah 3: Instal kind v0.33.0

Unduh binary beserta checksum-nya. Versi dipatok supaya node image yang dipakai sama dengan modul ini.

```bash
cd /tmp
curl -fsSL -o kind-linux-amd64 \
  https://kind.sigs.k8s.io/dl/v0.33.0/kind-linux-amd64
curl -fsSL -o kind-linux-amd64.sha256sum \
  https://kind.sigs.k8s.io/dl/v0.33.0/kind-linux-amd64.sha256sum
sha256sum -c kind-linux-amd64.sha256sum
sudo install -m 0755 kind-linux-amd64 /usr/local/bin/kind
kind version
cd ~/devops-learning
```

#### Langkah 4: Instal Helm v4

Helm adalah package manager Kubernetes. Di modul ini kamu memakainya untuk memasang Traefik. Detail membuat chart ada di Modul 10.

```bash
cd /tmp
curl -fsSLO https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz
curl -fsSLO https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz.sha256sum
sha256sum -c helm-v4.3.3-linux-amd64.tar.gz.sha256sum
tar -xzf helm-v4.3.3-linux-amd64.tar.gz
sudo install -m 0755 linux-amd64/helm /usr/local/bin/helm
helm version
cd ~/devops-learning
```

Pastikan `helm version` menampilkan `v4`. Helm 3 hanya mendapat perbaikan keamanan sampai 10 Februari 2027.

#### Langkah 5: Buat cluster dan periksa node

```yaml file=kubernetes/kind-config.yaml
# Cluster lab: 1 control plane dan 2 worker.
# kind v0.33.0 memakai node image Kubernetes v1.37.0 secara default.
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: devops-lab
nodes:
  - role: control-plane
    extraPortMappings:
      # host 80 ke NodePort 30080 (Traefik, entrypoint web)
      - containerPort: 30080
        hostPort: 80
        listenAddress: "127.0.0.1"
        protocol: TCP
      # host 443 ke NodePort 30443 (Traefik, entrypoint websecure)
      - containerPort: 30443
        hostPort: 443
        listenAddress: "127.0.0.1"
        protocol: TCP
  - role: worker
  - role: worker
```

`listenAddress` dibatasi ke `127.0.0.1` supaya cluster lab tidak terbuka ke jaringan Wi-Fi. Kalau RAM laptop terbatas, hapus satu baris `- role: worker`. Pastikan port 80 dan 443 kosong, lalu buat cluster.

```bash
sudo ss -ltnp '( sport = :80 or sport = :443 )'
kind create cluster --name devops-lab --config kubernetes/kind-config.yaml
kubectl config current-context
kubectl get nodes -o wide
```

Tanpa `--config`, perintah `kind create cluster --name devops-lab` tetap membuat cluster, tetapi port 80 dan 443 tidak diteruskan. Context aktif harus `kind-devops-lab` dan semua node harus `Ready`.

```text
contoh, umur dan versi patch bisa beda
NAME                       STATUS   ROLES           AGE   VERSION
devops-lab-control-plane   Ready    control-plane   2m    v1.37.0
devops-lab-worker          Ready    <none>          2m    v1.37.0
devops-lab-worker2         Ready    <none>          2m    v1.37.0
```

#### Langkah 6: Namespace dan Pod Nginx pertama

Namespace mengelompokkan objek, sehingga latihan bisa dihapus sekaligus tanpa mengganggu yang lain.

```yaml file=kubernetes/lab/00-namespace.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: latihan
  labels:
    tujuan: belajar
```

```yaml file=kubernetes/lab/01-pod.yaml
apiVersion: v1
kind: Pod
metadata:
  name: nginx-tunggal
  namespace: latihan
  labels:
    app: nginx-tunggal
spec:
  containers:
    - name: nginx
      image: nginx:1.30-alpine
      ports:
        - name: http
          containerPort: 80
```

```bash
kubectl apply -f kubernetes/lab/00-namespace.yaml
kubectl apply -f kubernetes/lab/01-pod.yaml
kubectl -n latihan wait --for=condition=Ready pod/nginx-tunggal --timeout=90s
kubectl -n latihan get pod -o wide
kubectl -n latihan describe pod nginx-tunggal
kubectl -n latihan logs nginx-tunggal
kubectl -n latihan exec nginx-tunggal -- nginx -v
```

Baca bagian `Events` di output `describe`. Di situ tercatat node mana yang dipilih dan apakah image berhasil ditarik. Hapus Pod dengan `kubectl -n latihan delete pod nginx-tunggal`, lalu perhatikan bahwa ia tidak kembali. Pod tanpa controller tidak punya self-healing.

#### Langkah 7: Deployment, ReplicaSet, label, selector

```yaml file=kubernetes/lab/02-web.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: latihan
spec:
  replicas: 3
  selector:
    matchLabels:
      app: web
  template:
    metadata:
      labels:
        app: web
        tier: frontend
    spec:
      containers:
        - name: nginx
          image: nginx:1.30-alpine
          ports:
            - name: http
              containerPort: 80
          readinessProbe:
            httpGet:
              path: /
              port: http
          resources:
            requests:
              cpu: 10m
              memory: 16Mi
            limits:
              memory: 64Mi
---
apiVersion: v1
kind: Service
metadata:
  name: web
  namespace: latihan
spec:
  type: ClusterIP
  selector:
    app: web
  ports:
    - name: http
      port: 80
      targetPort: http
```

```bash
kubectl apply -f kubernetes/lab/02-web.yaml
kubectl -n latihan rollout status deployment/web
kubectl -n latihan get deployment,replicaset,pod --show-labels
kubectl -n latihan get pods -l tier=frontend
```

Deployment membuat ReplicaSet, dan ReplicaSet menjaga jumlah Pod yang cocok dengan selector-nya. Buktikan dengan mengeluarkan satu Pod dari selector:

```bash
POD="$(kubectl -n latihan get pods -l app=web -o name | head -n 1)"
kubectl -n latihan label "$POD" app=karantina --overwrite
kubectl -n latihan get pods -L app
kubectl -n latihan delete pod -l app=karantina
```

ReplicaSet langsung membuat Pod baru karena hanya melihat 2 Pod berlabel `app=web`. Pod yang dilabeli ulang tetap hidup tanpa menerima trafik. Teknik ini berguna untuk memeriksa Pod bermasalah tanpa mengurangi kapasitas.

#### Langkah 8: Service ClusterIP dan port-forward

Service memberi satu nama dan IP virtual yang tetap di depan Pod yang IP-nya berganti-ganti. Tipe `ClusterIP` hanya bisa dijangkau dari dalam cluster.

```bash
kubectl -n latihan get service web
kubectl -n latihan get endpointslices -l kubernetes.io/service-name=web
kubectl -n latihan port-forward service/web 8081:80
```

Biarkan `port-forward` berjalan, lalu dari terminal lain jalankan `curl -i http://localhost:8081`. Tekan `Ctrl+C` setelah selesai. `port-forward` menembus lewat API server ke satu Pod saja, jadi pakai untuk debugging, bukan untuk melayani user atau menguji load balancing.

#### Langkah 9: ConfigMap dan Secret

ConfigMap menyimpan konfigurasi biasa, Secret menyimpan kredensial. Keduanya bisa disuntikkan sebagai environment variable atau file.

```yaml file=kubernetes/lab/03-config.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: latihan-config
  namespace: latihan
data:
  SAPAAN: halo dari ConfigMap
  app.properties: |
    mode=lab
    fitur_baru=false
---
apiVersion: v1
kind: Secret
metadata:
  name: latihan-secret
  namespace: latihan
type: Opaque
stringData:
  API_TOKEN: GANTI_PASSWORD
---
apiVersion: v1
kind: Pod
metadata:
  name: konsumen
  namespace: latihan
spec:
  terminationGracePeriodSeconds: 5
  containers:
    - name: shell
      image: busybox:1.38
      command: ["sh", "-c", "sleep 3600"]
      env:
        - name: SAPAAN
          valueFrom:
            configMapKeyRef:
              name: latihan-config
              key: SAPAAN
        - name: API_TOKEN
          valueFrom:
            secretKeyRef:
              name: latihan-secret
              key: API_TOKEN
      volumeMounts:
        - name: config
          mountPath: /etc/app
          readOnly: true
  volumes:
    - name: config
      configMap:
        name: latihan-config
```

```bash
kubectl apply -f kubernetes/lab/03-config.yaml
kubectl -n latihan wait --for=condition=Ready pod/konsumen --timeout=90s
kubectl -n latihan exec konsumen -- sh -c 'echo "$SAPAAN"; cat /etc/app/app.properties'
kubectl -n latihan get secret latihan-secret -o jsonpath='{.data.API_TOKEN}' | base64 -d
```

Perintah terakhir menunjukkan bahwa siapa pun yang boleh membaca Secret bisa melihat nilainya. Ubah `SAPAAN` di file, apply lagi, lalu bandingkan: environment variable tetap lama sampai Pod dibuat ulang, sedangkan file di `/etc/app/SAPAAN` berubah setelah beberapa saat.

> [!WARNING]
> Secret di file ini hanya contoh dengan nilai palsu. Jangan commit Secret berisi nilai asli, dan jangan pakai ulang Secret lab di production. Modul 9 membuat Secret lewat perintah, Modul 14 membahas enkripsi dengan SOPS.

#### Langkah 10: PersistentVolume dan PersistentVolumeClaim

**PersistentVolume (PV)** adalah storage yang tersedia di cluster. **PersistentVolumeClaim (PVC)** adalah permintaan storage dari aplikasi. **StorageClass** membuat PV otomatis saat ada PVC (dynamic provisioning), sehingga kamu jarang menulis PV manual. kind menyediakan StorageClass default `standard` yang menyimpan data di disk node.

```yaml file=kubernetes/lab/04-pvc.yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: data-latihan
  namespace: latihan
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 1Gi
---
apiVersion: v1
kind: Pod
metadata:
  name: penulis
  namespace: latihan
spec:
  terminationGracePeriodSeconds: 5
  containers:
    - name: shell
      image: busybox:1.38
      command: ["sh", "-c", "date >> /data/log.txt; sleep 3600"]
      volumeMounts:
        - name: data
          mountPath: /data
  volumes:
    - name: data
      persistentVolumeClaim:
        claimName: data-latihan
```

```bash
kubectl get storageclass
kubectl apply -f kubernetes/lab/04-pvc.yaml
kubectl -n latihan wait --for=condition=Ready pod/penulis --timeout=90s
kubectl -n latihan get pvc
kubectl get pv
kubectl -n latihan delete pod penulis
kubectl apply -f kubernetes/lab/04-pvc.yaml
kubectl -n latihan wait --for=condition=Ready pod/penulis --timeout=90s
kubectl -n latihan exec penulis -- cat /data/log.txt
```

File berisi dua baris waktu, artinya data bertahan walaupun Pod diganti. PVC sempat `Pending` sampai ada Pod yang memakainya karena StorageClass ini bermode `WaitForFirstConsumer`: volume dibuat di node tempat Pod dijadwalkan.

> [!WARNING]
> Reclaim policy StorageClass `standard` adalah `Delete`. Menghapus PVC ikut menghapus datanya. `ReadWriteOnce` juga berarti volume hanya bisa dipasang oleh satu node pada satu waktu.

#### Langkah 11: Pasang Traefik dengan Helm

```yaml file=kubernetes/traefik-values.yaml
# Values untuk chart traefik/traefik 43.1.0 di cluster kind.
service:
  spec:
    # kind tidak punya cloud load balancer, jadi Service dibuat NodePort.
    type: NodePort

ports:
  web:
    # Harus sama dengan containerPort di kind-config.yaml.
    nodePort: 30080
  websecure:
    nodePort: 30443
```

```bash
helm repo add traefik https://traefik.github.io/charts
helm repo update
helm show chart traefik/traefik --version 43.1.0
helm upgrade --install traefik traefik/traefik --version 43.1.0 \
  --namespace traefik --create-namespace \
  -f kubernetes/traefik-values.yaml \
  --wait --timeout 5m
kubectl -n traefik get pods,svc
kubectl get ingressclass
curl -i http://localhost/
```

Jawaban `404 page not found` dari `curl` adalah hasil yang benar. Itu membuktikan jalur host, NodePort, dan Traefik sudah tersambung, tetapi belum ada aturan routing.

#### Langkah 12: Ingress dan DNS di dalam cluster

```yaml file=kubernetes/lab/05-ingress.yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: web
  namespace: latihan
spec:
  ingressClassName: traefik
  rules:
    - host: web.localtest.me
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: web
                port:
                  name: http
```

```bash
kubectl apply -f kubernetes/lab/05-ingress.yaml
kubectl -n latihan get ingress
curl -i http://web.localtest.me
```

Buka juga `http://web.localtest.me` dari browser Windows. WSL2 meneruskan `localhost` Windows ke WSL. Kolom `ADDRESS` Ingress boleh kosong karena Service Traefik bertipe NodePort.

Di dalam cluster, CoreDNS memberi setiap Service nama `<service>.<namespace>.svc.cluster.local`. Dari namespace yang sama kamu cukup memakai `<service>`.

```bash
kubectl -n latihan run dns --rm -i --restart=Never --image=busybox:1.38 -- \
  nslookup web.latihan.svc.cluster.local
kubectl -n latihan run tes --rm -i --restart=Never --image=busybox:1.38 -- \
  wget -qO- -T 3 http://web
kubectl -n default run tes --rm -i --restart=Never --image=busybox:1.38 -- \
  wget -qO- -T 3 http://web.latihan
```

#### Langkah 13: Job dan CronJob

Deployment menganggap container yang selesai sebagai kegagalan dan menjalankannya lagi. Untuk tugas yang memang harus selesai (migrasi database, backup), pakai Job. CronJob membuat Job sesuai jadwal.

```yaml file=kubernetes/lab/06-job.yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: hitung
  namespace: latihan
spec:
  backoffLimit: 2
  ttlSecondsAfterFinished: 600
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: hitung
          image: busybox:1.38
          command: ["sh", "-c", "for i in 1 2 3 4 5; do echo langkah $i; sleep 1; done"]
---
apiVersion: batch/v1
kind: CronJob
metadata:
  name: jam
  namespace: latihan
spec:
  schedule: "*/1 * * * *"
  timeZone: Asia/Jakarta
  concurrencyPolicy: Forbid
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 1
  jobTemplate:
    spec:
      backoffLimit: 1
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: jam
              image: busybox:1.38
              command: ["date"]
```

```bash
kubectl apply -f kubernetes/lab/06-job.yaml
kubectl -n latihan wait --for=condition=complete job/hitung --timeout=90s
kubectl -n latihan logs job/hitung
kubectl -n latihan create job jam-manual --from=cronjob/jam
kubectl -n latihan get cronjob,job,pod
kubectl -n latihan patch cronjob jam -p '{"spec":{"suspend":true}}'
```

`concurrencyPolicy: Forbid` mencegah eksekusi baru selama yang lama belum selesai, penting untuk backup. `create job --from` berguna untuk menguji CronJob tanpa menunggu jadwal.

#### Langkah 14: StatefulSet

Pod StatefulSet punya nama berurutan (`catatan-0`, `catatan-1`), DNS sendiri lewat **headless Service** (`clusterIP: None`), dan PVC masing-masing dari `volumeClaimTemplates`. Pakai untuk database dan sistem yang anggotanya tidak bisa saling menggantikan.

```yaml file=kubernetes/lab/07-statefulset.yaml
apiVersion: v1
kind: Service
metadata:
  name: catatan
  namespace: latihan
spec:
  clusterIP: None
  selector:
    app: catatan
---
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: catatan
  namespace: latihan
spec:
  serviceName: catatan
  replicas: 2
  selector:
    matchLabels:
      app: catatan
  template:
    metadata:
      labels:
        app: catatan
    spec:
      terminationGracePeriodSeconds: 5
      containers:
        - name: shell
          image: busybox:1.38
          command: ["sh", "-c", "hostname >> /data/id.txt; sleep 3600"]
          volumeMounts:
            - name: data
              mountPath: /data
  volumeClaimTemplates:
    - metadata:
        name: data
      spec:
        accessModes: ["ReadWriteOnce"]
        resources:
          requests:
            storage: 100Mi
```

```bash
kubectl apply -f kubernetes/lab/07-statefulset.yaml
kubectl -n latihan rollout status statefulset/catatan
kubectl -n latihan get pods,pvc
kubectl -n latihan run dns --rm -i --restart=Never --image=busybox:1.38 -- \
  nslookup catatan-0.catatan.latihan.svc.cluster.local
kubectl -n latihan delete pod catatan-0
kubectl -n latihan rollout status statefulset/catatan
kubectl -n latihan exec catatan-0 -- cat /data/id.txt
```

Pod pengganti memakai nama dan PVC yang sama, sehingga file berisi dua baris. StatefulSet tidak mereplikasi data antar anggota. Replikasi tetap tugas aplikasinya.

#### Langkah 15: DaemonSet

DaemonSet menjalankan satu Pod di setiap node, termasuk node yang baru bergabung. Agent log dan metrics di Modul 12 memakai pola ini.

```yaml file=kubernetes/lab/08-daemonset.yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: info-node
  namespace: latihan
spec:
  selector:
    matchLabels:
      app: info-node
  template:
    metadata:
      labels:
        app: info-node
    spec:
      terminationGracePeriodSeconds: 5
      tolerations:
        - key: node-role.kubernetes.io/control-plane
          operator: Exists
          effect: NoSchedule
      containers:
        - name: shell
          image: busybox:1.38
          command: ["sh", "-c", "echo agent di $NODE_NAME; sleep 3600"]
          env:
            - name: NODE_NAME
              valueFrom:
                fieldRef:
                  fieldPath: spec.nodeName
```

```bash
kubectl apply -f kubernetes/lab/08-daemonset.yaml
kubectl -n latihan rollout status daemonset/info-node
kubectl -n latihan get pods -l app=info-node -o wide
kubectl -n latihan logs -l app=info-node --prefix
```

Dengan dua worker kamu melihat tiga Pod. `tolerations` mengizinkan Pod masuk ke control plane yang diberi taint. Hapus bagian itu dan jumlahnya turun menjadi dua.

### Uji gagal

Pertama, image yang tidak ada.

```bash
kubectl -n latihan run salah-image --image=nginx:tag-yang-tidak-ada
kubectl -n latihan get pod salah-image
kubectl -n latihan describe pod salah-image
kubectl -n latihan delete pod salah-image
```

Status berpindah antara `ErrImagePull` dan `ImagePullBackOff`. Events menyebut tag yang tidak ditemukan.

Kedua, selector Service yang salah.

```bash
kubectl -n latihan patch service web -p '{"spec":{"selector":{"app":"salah"}}}'
kubectl -n latihan get endpointslices -l kubernetes.io/service-name=web
curl -i http://web.localtest.me
kubectl apply -f kubernetes/lab/02-web.yaml
curl -i http://web.localtest.me
```

Semua Pod `Running`, tetapi Traefik menjawab `503` karena Service tidak punya endpoint. Saat aplikasi tidak bisa diakses, selalu cek EndpointSlice sebelum menyalahkan aplikasinya.

Setelah selesai, bersihkan latihan. Cluster dan Traefik tetap dipakai di Modul 9.

```bash
kubectl delete namespace latihan
```

> [!WARNING]
> Perintah di atas menghapus semua objek dan data PVC di namespace `latihan`. `kind delete cluster --name devops-lab` menghapus seluruh cluster beserta semua datanya.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `port is already allocated` | Port 80/443 dipakai | Stop Nginx atau Compose lama |
| `too many open files` | Limit inotify | Ulangi Langkah 1 |
| kubelet gagal start | WSL masih cgroup v1 | Ulangi Langkah 1 |
| `localhost:8080 refused` | kubeconfig kosong | `kind export kubeconfig --name devops-lab` |
| `ImagePullBackOff` | Nama, tag, atau akses | `describe pod`, baca Events |
| Pod `Pending` | Resource atau PVC | `describe pod` dan `get pvc` |
| Ingress `404` | Host atau class salah | Samakan `host`, cek class |
| Domain tidak resolve | DNS router memblokir | `curl --resolve` atau file hosts |
| Cluster mati setelah reboot | Container node berhenti | `docker start` ketiga node |

Untuk domain yang tidak resolve, tes tanpa DNS dengan `curl --resolve web.localtest.me:80:127.0.0.1 http://web.localtest.me`.

### Checklist

- [ ] Install Docker, kubectl, kind, dan Helm.
- [ ] Buat cluster lokal `devops-lab` dengan `kind create cluster` dan file konfigurasi.
- [ ] Periksa node dengan `kubectl get nodes`.
- [ ] Deploy Nginx dan periksa Pod.
- [ ] Buat Service ClusterIP dan akses melalui port-forward.
- [ ] Pelajari Namespace, Labels, Selectors, dan ReplicaSets.
- [ ] Buat ConfigMap dan Secret (jangan gunakan secret lab di production).
- [ ] Pelajari PersistentVolume dan PersistentVolumeClaim.
- [ ] Pelajari Ingress dan DNS service di dalam cluster.
- [ ] Pelajari Jobs, CronJobs, StatefulSets, dan DaemonSets.
- [ ] Pasang Traefik dengan Helm dan akses `web.localtest.me`.
- [ ] Buktikan Service tanpa endpoint menghasilkan `503`, lalu perbaiki.

### Referensi

- [kind Quick Start](https://kind.sigs.k8s.io/docs/user/quick-start/)
- [kind Known Issues](https://kind.sigs.k8s.io/docs/user/known-issues/)
- [Install kubectl on Linux](https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/)
- [Installing Helm](https://helm.sh/docs/intro/install/)
- [Traefik Helm Chart](https://github.com/traefik/traefik-helm-chart)
- [Service](https://kubernetes.io/docs/concepts/services-networking/service/)
- [Persistent Volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)
- [DNS for Services and Pods](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/)
- [StatefulSets](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/)
- [Kubernetes Examples](https://github.com/kubernetes/examples)
- [kind di GitHub](https://github.com/kubernetes-sigs/kind)
