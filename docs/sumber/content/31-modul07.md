## Modul 7: Kubernetes Architecture

**Estimasi:** 3-4 jam. **Prasyarat:** Modul 1 sampai 3. Latihan eksplorasi memakai cluster dari Modul 8 Langkah 1-5.
**Hasil akhir:** kamu bisa menjelaskan tugas tiap komponen cluster, menelusuri apa yang terjadi setelah `kubectl apply`, dan membuktikannya lewat event, `ownerReferences`, serta dua percobaan kegagalan.

### Kenapa modul ini

Di Modul 3 kamu menjalankan Compose di satu VPS. Docker bisa me-restart container yang crash, tetapi tidak bisa memindahkannya ke server lain saat host mati, dan tidak punya rolling update yang menunggu aplikasi siap. Kubernetes menambahkan kemampuan itu. Harganya adalah komponen yang jauh lebih banyak. Saat sesuatu macet, kamu perlu tahu komponen mana yang bertanggung jawab supaya tahu log dan event mana yang harus dibaca.

Banyak konsep sudah kamu kenal dengan nama lain.

| Di VPS | Di Kubernetes | Beda utama |
|---|---|---|
| systemd `Restart=always` | kubelet, Deployment | Bisa pindah node |
| Nginx `upstream` | Service | Anggota diperbarui otomatis |
| Nginx virtual host | Ingress | Ditulis sebagai objek API |
| File `.env` | ConfigMap, Secret | Disimpan di cluster |
| Docker volume | PersistentVolumeClaim | Disediakan lewat StorageClass |
| crontab | CronJob | Tiap eksekusi adalah Pod |

### Konsep inti

#### Desired state dan reconciliation

Kamu tidak menyuruh Kubernetes "jalankan container ini sekarang". Kamu menyimpan objek yang menyatakan keadaan yang diinginkan, misalnya "harus ada 2 Pod dengan image X". Bagian `spec` pada objek berisi keinginanmu, bagian `status` berisi keadaan nyata yang dilaporkan cluster.

Controller adalah program yang mengulang satu pola tanpa henti:

```text
ulangi selamanya:
    baca spec   (yang diinginkan)
    baca status (yang ada)
    kalau berbeda: lakukan satu langkah untuk mendekatkan keduanya
```

Controller bereaksi terhadap keadaan, bukan hanya terhadap kejadian. Kalau controller mati lima menit lalu hidup lagi, ia membaca keadaan terkini dan memperbaiki selisih yang ada. Karena itu Pod yang kamu hapus akan muncul lagi selama Deployment-nya masih menyatakan jumlah yang sama. Untuk menghentikan aplikasi, kamu mengubah desired state (scale ke 0 atau hapus Deployment), bukan membunuh Pod.

#### Control plane dan node

Cluster terdiri dari node, yaitu mesin (VM, server fisik, atau di kind sebuah container). Node control plane menjalankan komponen pengambil keputusan. Node worker menjalankan Pod aplikasimu.

```text
        kubectl / CI / Argo CD
                  |
                  | HTTPS (port 6443)
+-----------------v------------- control plane node --------------+
|                                                                |
|   etcd <------ kube-apiserver <------ kube-scheduler           |
|                    ^      ^                                    |
|                    |      +---------- kube-controller-manager  |
+--------------------|-------------------------------------------+
                     | watch objek, kirim status
        +------------+-------------+
        |                          |
+-------v----- worker 1 ----+  +---v--------- worker 2 -------+
| kubelet -> containerd     |  | kubelet -> containerd        |
| kube-proxy    CNI plugin  |  | kube-proxy    CNI plugin     |
| [Pod] [Pod]               |  | [Pod]                        |
+---------------------------+  +------------------------------+
```

Perhatikan arah panahnya: semua komponen berbicara lewat API server. Scheduler tidak memanggil kubelet, dan hanya API server yang membaca serta menulis etcd. Desain ini membuat satu tempat untuk autentikasi, otorisasi, dan audit.

#### Komponen dan tugasnya

| Komponen | Letak | Fungsi |
|---|---|---|
| kube-apiserver | control plane | Pintu masuk tunggal API cluster |
| etcd | control plane | Menyimpan semua objek cluster |
| kube-scheduler | control plane | Memilih node untuk Pod baru |
| kube-controller-manager | control plane | Menjalankan controller bawaan |
| cloud-controller-manager | control plane | Integrasi API cloud (opsional) |
| kubelet | tiap node | Menjalankan Pod dan melaporkan status |
| kube-proxy | tiap node | Meneruskan trafik Service ke Pod |
| Container runtime | tiap node | Menarik image, menjalankan container |
| CNI plugin | tiap node | Memberi IP dan jaringan ke Pod |
| CoreDNS | add-on (Pod) | DNS internal cluster |
| Ingress controller | add-on (Pod) | Menerima HTTP dari luar cluster |

- **etcd** adalah satu-satunya tempat state cluster. Kehilangan etcd tanpa backup berarti kehilangan definisi semua objek. K3s single server memakai SQLite sebagai pengganti etcd secara default (Modul 11).
- **kubelet** adalah proses biasa di OS node (dikelola systemd), bukan Pod. Ia yang memanggil container runtime lewat antarmuka CRI.
- **Container runtime** di kind dan K3s adalah containerd. Image yang kamu bangun dengan Docker tetap bisa dijalankan karena formatnya standar OCI.
- **kube-proxy** memprogram aturan iptables atau nftables di node, sehingga koneksi ke IP virtual Service dibelokkan ke salah satu IP Pod.
- **CNI plugin** memastikan setiap Pod punya IP sendiri dan Pod di node berbeda bisa saling menjangkau. kind memakai kindnet, K3s memakai Flannel.
- **Ingress controller** tidak ikut terpasang di Kubernetes polos. Tanpa controller, objek Ingress tersimpan tetapi tidak berefek apa pun.

#### Apa yang terjadi saat `kubectl apply`

Misalkan kamu menjalankan `kubectl apply -f deployment.yaml` dengan 2 replica.

1. `kubectl` membaca kubeconfig (alamat API server, kredensial, namespace aktif), lalu membandingkan file dengan objek yang sudah ada.
2. API server mengautentikasi kamu, lalu memeriksa otorisasi (RBAC).
3. Admission controller berjalan. Mereka bisa mengubah objek (mengisi nilai default) atau menolaknya (kuota, kebijakan keamanan). Skema objek juga divalidasi.
4. API server menyimpan Deployment ke etcd dan membalas `created`. Saat ini belum ada container yang jalan.
5. Deployment controller melihat Deployment baru dan membuat ReplicaSet. ReplicaSet controller lalu membuat 2 objek Pod tanpa node.
6. Scheduler melihat Pod tanpa node. Ia menyaring node yang memenuhi syarat (resource requests, taint, volume), memberi skor, lalu menulis nama node ke Pod.
7. kubelet di node itu melihat ada Pod untuknya. Ia meminta containerd membuat sandbox (CNI memasang jaringan di tahap ini), menarik image, memasang volume, lalu menjalankan container.
8. kubelet menjalankan probe dan melaporkan status. Setelah Pod berstatus Ready, EndpointSlice controller memasukkan IP-nya ke daftar anggota Service, dan kube-proxy serta Ingress controller mulai mengirim trafik.

Konsekuensi praktisnya: `kubectl apply` yang sukses hanya berarti objek diterima. Pakai `kubectl rollout status` untuk memastikan aplikasi benar-benar jalan.

Secara default `kubectl apply` menghitung perubahan di sisi client dan menyimpan konfigurasi terakhir di annotation `kubectl.kubernetes.io/last-applied-configuration`. Ada juga mode server-side apply (`--server-side`), yang mencatat di server siapa pemilik tiap field. Helm 4 memakai mode ini (Modul 10).

#### Objek utama

Setiap manifest punya `apiVersion`, `kind`, `metadata` (nama, namespace, labels), dan umumnya `spec`. Label adalah pasangan key-value, dan selector memilih objek berdasarkan label. Service menemukan Pod lewat selector, bukan lewat nama.

| Objek | Dipakai untuk | Catatan |
|---|---|---|
| Pod | Satu atau beberapa container | Unit terkecil, bisa hilang |
| ReplicaSet | Menjaga jumlah Pod | Dibuat oleh Deployment |
| Deployment | Aplikasi stateless | Rolling update dan rollback |
| StatefulSet | Aplikasi stateful | Nama dan volume tetap |
| DaemonSet | Satu Pod per node | Agent log, metrics, CNI |
| Job, CronJob | Tugas sampai selesai | Migrasi, backup |
| Service | Alamat tetap untuk Pod | DNS dan load balancing |
| Ingress | Routing HTTP dari luar | Butuh Ingress controller |
| ConfigMap, Secret | Konfigurasi dan kredensial | Secret hanya base64 |
| PV, PVC | Storage persisten | PVC adalah permintaan |
| Namespace | Mengelompokkan objek | Bukan isolasi jaringan |

> [!WARNING]
> Secret bukan enkripsi. Nilainya hanya di-encode base64, dan secara default tersimpan tanpa enkripsi di etcd. Batasi siapa yang boleh membacanya (Modul 14).

### Tutorial langkah demi langkah

Kerjakan setelah cluster `devops-lab` dari Modul 8 Langkah 5 berjalan.

#### Langkah 1: Temukan komponen di cluster

```bash
kubectl get nodes -o wide
kubectl get pods -n kube-system -o wide
docker exec devops-lab-control-plane ls /etc/kubernetes/manifests
```

Di kind, API server, scheduler, controller manager, dan etcd berjalan sebagai **static Pod**: kubelet membacanya langsung dari file di direktori `manifests`, sehingga mereka bisa hidup sebelum API server ada.

```text
contoh (akhiran acak akan berbeda)
coredns-xxxxxxxxxx-xxxxx                          DNS cluster
etcd-devops-lab-control-plane                     static Pod
kindnet-xxxxx                                     CNI, satu per node
kube-apiserver-devops-lab-control-plane           static Pod
kube-controller-manager-devops-lab-control-plane  static Pod
kube-proxy-xxxxx                                  satu per node
kube-scheduler-devops-lab-control-plane           static Pod
```

Kamu tidak akan melihat kubelet dan containerd di daftar ini. Cek dengan `docker exec devops-lab-worker systemctl status kubelet containerd`.

#### Langkah 2: Telusuri satu apply

```bash
kubectl create namespace arsitektur
kubectl -n arsitektur create deployment web --image=nginx:1.30-alpine --replicas=2
kubectl -n arsitektur rollout status deployment/web
kubectl -n arsitektur get events --sort-by=.metadata.creationTimestamp
```

Cocokkan kolom `REASON` dengan alur di atas: `ScalingReplicaSet` (Deployment controller), `SuccessfulCreate` (ReplicaSet controller), `Scheduled` (scheduler), lalu `Pulling`, `Created`, `Started` (kubelet).

Buktikan rantai kepemilikan Pod, ReplicaSet, Deployment:

```bash
kubectl -n arsitektur get pods \
  -o 'custom-columns=POD:.metadata.name,PEMILIK:.metadata.ownerReferences[0].name'
kubectl -n arsitektur get replicaset \
  -o 'custom-columns=RS:.metadata.name,PEMILIK:.metadata.ownerReferences[0].name'
```

Kalau ingin melihat bahwa `kubectl` hanyalah client HTTP, tambahkan `-v=6`. Output akan mencantumkan URL API yang dipanggil.

```bash
kubectl -n arsitektur get pods -v=6
```

#### Langkah 3: Tonton reconciliation

Buka dua terminal. Di terminal pertama jalankan `kubectl -n arsitektur get pods -w`. Di terminal kedua hapus satu Pod, lalu ubah jumlah replica.

```bash
POD="$(kubectl -n arsitektur get pods -l app=web -o name | head -n 1)"
kubectl -n arsitektur delete "$POD"
kubectl -n arsitektur scale deployment/web --replicas=4
```

Pod pengganti punya nama baru dan IP baru. Ia bukan Pod lama yang dihidupkan kembali. Inilah alasan kamu tidak boleh menyimpan data di filesystem Pod atau mengandalkan IP Pod.

#### Langkah 4: Baca skema langsung dari cluster

```bash
kubectl api-resources
kubectl explain deployment.spec.strategy
kubectl explain pod.spec.containers.readinessProbe
```

`kubectl explain` menampilkan dokumentasi field sesuai versi API server yang kamu pakai, jadi lebih bisa dipercaya daripada contoh lama di blog.

### Uji gagal

Percobaan pertama: matikan scheduler dengan memindahkan file static Pod-nya.

> [!WARNING]
> Lakukan hanya di cluster lab. Di cluster sungguhan ini menghentikan penjadwalan semua Pod baru.

```bash
docker exec devops-lab-control-plane \
  mv /etc/kubernetes/manifests/kube-scheduler.yaml /root/
kubectl -n arsitektur run tanpa-scheduler --image=nginx:1.30-alpine
kubectl -n arsitektur get pod tanpa-scheduler -o wide
kubectl -n arsitektur describe pod tanpa-scheduler
```

Pod tetap `Pending`, kolom `NODE` kosong, dan tidak ada event `Scheduled`. Pod lain tetap melayani karena kubelet tidak bergantung pada scheduler untuk Pod yang sudah punya node. Kembalikan scheduler, lalu Pod itu akan dijadwalkan.

```bash
docker exec devops-lab-control-plane \
  mv /root/kube-scheduler.yaml /etc/kubernetes/manifests/
kubectl -n arsitektur get pod tanpa-scheduler -o wide -w
```

Percobaan kedua: matikan satu node worker.

```bash
docker stop devops-lab-worker
kubectl get nodes -w
```

Setelah sekitar satu menit tanpa heartbeat, node menjadi `NotReady`. Pod di node itu belum langsung dipindah: secara default Pod menoleransi node yang tidak terjangkau selama 300 detik, supaya gangguan jaringan singkat tidak memicu pemindahan massal. Tunggu lewat dari itu, lalu cek `kubectl -n arsitektur get pods -o wide`. Pod pengganti milik Deployment muncul di node lain, sedangkan Pod lama tertahan `Terminating` sampai kubelet-nya kembali. Pod tanpa controller seperti `tanpa-scheduler` tidak diganti kalau ikut berada di node itu.

```bash
docker start devops-lab-worker
kubectl get nodes
kubectl delete namespace arsitektur
```

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| Pod `Pending` tanpa event | Scheduler tidak jalan | Cek Pod di `kube-system` |
| Pod `Pending`, `FailedScheduling` | Resource atau taint | Baca `describe pod` |
| Deployment ada, Pod tidak ada | Pod ditolak admission | `describe replicaset` |
| `ContainerCreating` lama | CNI, volume, atau image | `describe pod`, lihat Events |
| Node `NotReady` | kubelet atau runtime mati | `journalctl -u kubelet` di node |
| `kubectl` gagal terhubung | Context salah, cluster mati | `kubectl config get-contexts` |

### Checklist

- [ ] Jelaskan beda desired state (`spec`) dan keadaan nyata (`status`).
- [ ] Sebutkan fungsi API server, etcd, scheduler, dan controller manager.
- [ ] Sebutkan fungsi kubelet, kube-proxy, container runtime, dan CNI plugin.
- [ ] Ceritakan alur dari `kubectl apply` sampai Pod menerima trafik tanpa melihat catatan.
- [ ] Jelaskan beda Cluster, Node, Pod, Deployment, dan Service.
- [ ] Temukan static Pod control plane di cluster kind.
- [ ] Telusuri rantai Deployment, ReplicaSet, Pod lewat `ownerReferences`.
- [ ] Matikan scheduler di lab dan jelaskan gejalanya.
- [ ] Matikan satu worker dan amati pemindahan Pod.

### Referensi

- [Kubernetes Components](https://kubernetes.io/docs/concepts/overview/components/)
- [Cluster Architecture](https://kubernetes.io/docs/concepts/architecture/)
- [Controllers](https://kubernetes.io/docs/concepts/architecture/controller/)
- [Objects In Kubernetes](https://kubernetes.io/docs/concepts/overview/working-with-objects/)
- [Server-Side Apply](https://kubernetes.io/docs/reference/using-api/server-side-apply/)
