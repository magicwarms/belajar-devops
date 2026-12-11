# 5. Level 2, Intermediate: OpenTofu, Ansible, CI/CD

**Estimasi:** 3-4 minggu.

Di Level 1 kamu menyiapkan server dan men-deploy dengan tangan. Level ini memindahkan pekerjaan itu ke file yang bisa direview, disimpan di Git, dan dijalankan ulang.

| Modul | Hasil yang bisa dibuktikan |
|---|---|
| 4: Infrastructure as Code | Container, network, dan module dibuat lewat OpenTofu. |
| 5: Ansible | Server dikonfigurasi ulang dari nol dengan satu perintah, tanpa efek ganda. |
| 6: CI/CD | Pull request dites otomatis, image di-scan lalu dikirim ke GHCR. |

> [!NOTE]
> Pembagian tugasnya: OpenTofu membuat resource (server, network, DNS record), Ansible mengatur isi server (user, paket, konfigurasi), CI/CD mengirim versi aplikasi baru.
