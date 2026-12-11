# 10. Timeline belajar 16 minggu

| Minggu | Fokus | Modul | Deliverable |
|---|---|---|---|
| 1-2 | Lab, Linux, networking, Docker | 0, 1, 2 | Go API + PostgreSQL dengan Compose |
| 3 | Deploy Docker ke VPS | 3 | Nginx, TLS, backup, rollback manual |
| 4-5 | OpenTofu | 4 | Resource dan module IaC di lab lokal |
| 6 | Ansible | 5 | Setup server yang idempotent |
| 7 | CI/CD | 6 | Test, build, scan, push image |
| 8-10 | Kubernetes | 7, 8, 9 | Cluster kind dan aplikasi berjalan |
| 11 | Helm | 10 | Chart dan values per environment |
| 12 | K3s | 11 | Lab Kubernetes di VPS |
| 13 | Observability | 12 | Metrics, dashboard, log, alert |
| 14 | GitOps | 13 | Reconciliation lewat Argo CD |
| 15 | Security | 14 | RBAC, secret, scanning, TLS |
| 16 | Final project | - | Failure test, backup dan restore, runbook |

> [!NOTE]
> Timeline ini perkiraan, bukan tenggat. Kalau satu konsep belum kamu pahami, tambah waktunya. Kemampuan troubleshooting lebih penting daripada mengejar kalender.

### Rutinitas belajar mingguan

- [ ] Baca dokumentasi resmi dan catat konsep inti.
- [ ] Ikuti satu tutorial atau repository resmi sebagai referensi.
- [ ] Bangun ulang contoh tanpa menyalin seluruhnya.
- [ ] Uji minimal satu skenario gagal.
- [ ] Commit kode dan dokumentasi ke GitHub.
- [ ] Tulis apa yang berhasil, apa yang gagal, dan sebabnya.

# 11. GitHub repositories utama

Periksa README, aktivitas, rilis, lisensi, dan kompatibilitas sebelum memakai kode dari sebuah repo di environment nyata. Semua alamat di bawah aktif saat dicek pada Desember 2026.

| Repository | Isi | Modul |
|---|---|---|
| [docker/getting-started](https://github.com/docker/getting-started) | Tutorial dasar Docker | 2 |
| [docker/awesome-compose](https://github.com/docker/awesome-compose) | Contoh multi-container | 2, 3 |
| [opentofu/opentofu](https://github.com/opentofu/opentofu) | Implementasi IaC open-source | 4 |
| [hashicorp/terraform-guides](https://github.com/hashicorp/terraform-guides) | Contoh pola IaC, sesuaikan ke OpenTofu | 4 |
| [geerlingguy/ansible-for-devops](https://github.com/geerlingguy/ansible-for-devops) | Contoh automation server | 5 |
| [geerlingguy/ansible-role-docker](https://github.com/geerlingguy/ansible-role-docker) | Role instalasi Docker | 5 |
| [kubernetes/examples](https://github.com/kubernetes/examples) | Contoh workload Kubernetes | 8, 9 |
| [kubernetes-sigs/kind](https://github.com/kubernetes-sigs/kind) | Cluster Kubernetes lokal | 8 |
| [cloudnativedevops/demo](https://github.com/cloudnativedevops/demo) | Aplikasi contoh cloud-native | 9 |
| [helm/helm](https://github.com/helm/helm) | Package manager Kubernetes | 10 |
| [k3s-io/k3s](https://github.com/k3s-io/k3s) | Kubernetes ringan | 11 |
| [traefik/traefik](https://github.com/traefik/traefik) | Ingress dan reverse proxy | 8, 11 |
| [cert-manager/cert-manager](https://github.com/cert-manager/cert-manager) | Otomatisasi sertifikat TLS | 11 |
| [kubernetes-sigs/gateway-api](https://github.com/kubernetes-sigs/gateway-api) | Penerus Ingress | 9 |
| [prometheus/prometheus](https://github.com/prometheus/prometheus) | Metrics dan alerting | 12 |
| [grafana/grafana](https://github.com/grafana/grafana) | Dashboard observability | 12 |
| [grafana/loki](https://github.com/grafana/loki) | Agregasi log | 12 |
| [grafana/alloy](https://github.com/grafana/alloy) | Collector log dan telemetry | 12 |
| [argoproj/argocd-example-apps](https://github.com/argoproj/argocd-example-apps) | Contoh aplikasi GitOps | 13 |
| [aquasecurity/trivy](https://github.com/aquasecurity/trivy) | Vulnerability scanning | 6, 14 |
| [getsops/sops](https://github.com/getsops/sops) | Enkripsi file secret | 14 |

### Latihan tambahan

- [roadmap.sh DevOps](https://roadmap.sh/devops): peta skill untuk melihat topik di luar dokumen ini.
- [90DaysOfDevOps](https://github.com/MichaelCade/90DaysOfDevOps): latihan harian dengan topik berurutan.
- [devops-exercises](https://github.com/bregman-arie/devops-exercises): soal untuk menguji pemahaman konsep.
- [Site Reliability Engineering](https://sre.google/sre-book/table-of-contents/): buku gratis dari Google tentang operasi layanan.

# 12. Tugas pertama (minggu 1-2)

Mulai dari fondasi. Jangan memasang seluruh stack DevOps sekaligus. Daftar ini merangkum hasil Modul 0 sampai 2, jadi kerjakan bersama tutorialnya dan dokumentasikan hasilnya.

- [ ] Ubuntu tersedia lewat WSL2 atau VM (Modul 0).
- [ ] Docker Engine dan Docker Compose terpasang, `docker run hello-world` berhasil.
- [ ] Repository GitHub `devops-learning` sudah dibuat.
- [ ] Go REST API sederhana dengan endpoint `/health` dan `/version` berjalan.
- [ ] API sudah di-container-kan dengan Dockerfile multi-stage dan runtime non-root.
- [ ] API dan PostgreSQL berjalan lewat Docker Compose.
- [ ] API mengakses database lewat nama service di network Compose.
- [ ] PostgreSQL memakai volume persisten.
- [ ] Container dibuat ulang dan data tetap ada.
- [ ] `README.md` berisi command, arsitektur, dan catatan troubleshooting.

### Struktur repository

```text
devops-learning/
├── app/backend/          kode Go, Dockerfile, .dockerignore
├── docker/               config Nginx
├── compose.yaml
├── .env.example
├── infrastructure/tofu/
├── ansible/
├── .github/workflows/
├── kubernetes/
├── helm/devops-api/
├── scripts/              deploy.sh, backup.sh, restore.sh
├── docs/                 runbook dan diagram
└── README.md
```

# 13. Prinsip akhir dan definisi selesai

- **Belajar bertahap:** satu tool dipelajari untuk menyelesaikan masalah nyata.
- **Dokumentasi utama:** pakai dokumentasi resmi dan repository upstream.
- **Biaya:** software bisa gratis, tetapi VPS, bandwidth, domain, storage, dan menit runner tetap bisa berbayar.
- **Resource:** jangan memaksakan monitoring stack lengkap di VPS kecil. Mulai di cluster lokal.
- **Security:** jangan membuka Kubernetes API server, Docker socket, database, atau dashboard admin ke internet tanpa kontrol akses.
- **Production:** satu VPS dengan K3s adalah lab mirip production, bukan high availability.

> [!NOTE]
> **Definisi selesai:** kamu bisa menjelaskan arsitekturnya, membangun ulang environment dari repository, melakukan deployment dengan aman, menemukan akar masalah lewat log dan metrics, melakukan rollback, dan memulihkan data dari backup.

### Catatan pribadi dan hasil eksperimen

Isi kolom di bawah langsung di PDF reader, lalu simpan.

[[notes:8]]
