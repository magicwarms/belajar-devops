# 7. Level 4, Production: Observability, GitOps, Security

**Estimasi:** 4-6 minggu.

Aplikasi sudah bisa di-deploy. Level ini menjawab tiga pertanyaan operasional: bagaimana kamu tahu ada yang rusak, bagaimana perubahan masuk ke cluster dengan jejak yang jelas, dan bagaimana membatasi kerusakan saat ada celah keamanan.

| Modul | Hasil yang bisa dibuktikan |
|---|---|
| 12: Observability | Dashboard, log, dan alert yang terkirim saat aplikasi dirusak. |
| 13: GitOps | Perubahan di Git otomatis diterapkan, rollback lewat Git revert. |
| 14: Security | Image di-scan, secret terenkripsi, akses Pod dibatasi, restore teruji. |

> [!WARNING]
> Stack monitoring lengkap memakan RAM. Di laptop dengan Docker yang dibatasi 8 GB, hapus workload lab lain sebelum memasangnya. Jangan memaksakannya di VPS kecil.
