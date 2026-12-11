## Modul 5: Ansible Configuration Management

**Estimasi:** 6-8 hari (1-2 jam per hari). **Prasyarat:** Modul 1 (SSH, UFW, systemd), Modul 2, dan Docker berjalan di WSL2.

**Hasil akhir:** satu playbook mengubah Ubuntu kosong menjadi server dengan user `deploy`, SSH tanpa password, UFW, Docker, dan Nginx, dan jalan kedua melaporkan `changed=0`.

### Kenapa modul ini

OpenTofu membuat resource, sedangkan Ansible mengonfigurasi OS dan software di dalamnya. Setup VPS manual biasanya hanya ada di ingatan dan history shell. Dengan playbook, server pengganti bisa disiapkan dari repo, perubahan bisa direview, dan konfigurasi yang melenceng bisa dikembalikan. Ansible bekerja lewat SSH tanpa agent, jadi server cukup punya Python.

### Konsep inti

| Istilah | Arti |
|---|---|
| Control node | Mesin yang menjalankan Ansible (WSL2 kamu) |
| Managed node | Server yang dikonfigurasi |
| Inventory | Daftar host, grup, dan cara menghubunginya |
| Module | Unit kerja, misalnya `ansible.builtin.apt` |
| Playbook dan task | Urutan module yang dijalankan pada sekelompok host |
| Role | Folder berisi tasks, handlers, templates, dan defaults |
| Handler | Task yang hanya jalan kalau dipicu perubahan |
| Template | File Jinja2 yang diisi variable |
| `become` | Menjalankan task dengan `sudo` |
| Facts | Informasi host yang dikumpulkan otomatis |

**Idempotency** berarti menjalankan playbook berulang menghasilkan keadaan yang sama. Module seperti `apt`, `user`, dan `template` memeriksa kondisi dulu, lalu hanya mengubah kalau berbeda. `command` dan `shell` tidak bisa memeriksa itu, jadi pakai hanya kalau tidak ada module yang cocok dan beri `changed_when` atau `creates`.

#### Memilih target lab

| Opsi | Kelebihan | Kekurangan |
|---|---|---|
| `localhost` (connection local) | Tanpa persiapan | Mengubah WSL kamu, SSH tidak teruji |
| Distro WSL kedua | Mirip VM | Berbagi network dengan distro lain |
| Container systemd + SSH | Sekali pakai, network terisolasi | Harus `privileged` |
| VPS | Paling nyata | Berbayar, risiko terkunci |

Modul ini memakai container systemd dan SSH. UFW hanya memengaruhi network container, dan kalau kamu terkunci, `docker compose exec` berperan sebagai console darurat. Semua distro WSL2 berbagi satu network stack, sehingga UFW di distro kedua ikut memengaruhi distro utama. Bagian VPS ada di langkah terakhir.

```text
 WSL2 (control node)                       container lab1 (managed node)
 +----------------------+  127.0.0.1:2222  +----------------------------+
 | ansible-playbook     | ---------------> | sshd :22     UFW           |
 | inventory, roles     |                  | dockerd      nginx :80     |
 +----------------------+  127.0.0.1:8090  +----------------------------+
```

Struktur folder:

```text
ansible/
  ansible.cfg  requirements.yml  vault.yml.example
  .ansible-lint  .gitignore
  inventory/hosts.ini  inventory/group_vars/all/main.yml
  playbooks/bootstrap.yml  playbooks/setup-server.yml
  roles/security/  roles/docker/  roles/nginx/
  lab/Dockerfile  lab/compose.yaml
```

### Tutorial langkah demi langkah

#### Langkah 1: Pasang ansible-core dan ansible-lint

Paket Ansible di repo Ubuntu bisa tertinggal, jadi pasang lewat `pipx` yang memberi virtualenv terpisah. ansible-core 2.22 butuh Python 3.13 atau lebih baru di control node, dan Ubuntu 26.04 sudah memenuhinya.

```bash
sudo apt update
sudo apt install -y pipx openssh-client
pipx ensurepath
exec "$SHELL" -l
pipx install 'ansible-core>=2.22,<2.23'
pipx inject --include-apps ansible-core ansible-lint
ansible --version
ansible-lint --version
```

`ansible-core` hanya berisi module dasar. UFW dan `authorized_key` datang dari collection yang versinya dikunci di file berikut.

```yaml file=ansible/requirements.yml
---
collections:
  - name: community.general
    version: ">=14.1.0,<15.0.0"
  - name: ansible.posix
    version: ">=2.2.0,<3.0.0"
```

```bash
cd ~/devops-learning/ansible
ansible-galaxy collection install -r requirements.yml
```

#### Langkah 2: Siapkan server lab

Image ini meniru VPS baru: Ubuntu 26.04 dengan systemd, SSH, dan Python, tanpa konfigurasi lain.

```dockerfile file=ansible/lab/Dockerfile
FROM ubuntu:26.04

ENV container=docker
RUN rm -f /usr/sbin/policy-rc.d \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      systemd systemd-sysv dbus openssh-server sudo python3 python3-apt \
      iproute2 ca-certificates curl kmod \
 && rm -rf /var/lib/apt/lists/* \
 && install -d -m 0700 /root/.ssh \
 && systemctl disable ssh.socket \
 && systemctl enable ssh.service

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
```

```yaml file=ansible/lab/compose.yaml
name: ansible-lab

services:
  target:
    build: .
    image: ansible-lab-target:26.04
    hostname: lab1
    privileged: true
    cgroup: private
    tmpfs:
      - /run
      - /run/lock
    volumes:
      # Docker di dalam container butuh filesystem biasa untuk datanya.
      - docker-data:/var/lib/docker
      - containerd-data:/var/lib/containerd
    ports:
      - "127.0.0.1:2222:22"
      - "127.0.0.1:8090:80"

volumes:
  docker-data:
  containerd-data:
```

> [!WARNING]
> Container `privileged` punya akses hampir penuh ke kernel host. Pakai hanya untuk lab ini, jangan jalankan software tak tepercaya di dalamnya, dan matikan setelah selesai.

Buat SSH key khusus lab, jalankan server, lalu pasang public key seperti yang dilakukan penyedia VPS saat membuat server.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/devops_lab -N '' -C devops-lab
docker info --format '{{.CgroupVersion}}'
cd ~/devops-learning/ansible/lab
docker compose up -d --build
docker compose exec -T target tee /root/.ssh/authorized_keys \
  < ~/.ssh/devops_lab.pub > /dev/null
docker compose exec target chmod 600 /root/.ssh/authorized_keys
docker compose exec target systemctl is-system-running --wait
```

`docker info` harus mencetak `2`, karena systemd di Ubuntu 26.04 butuh cgroup v2. Status `running` atau `degraded` cukup, karena beberapa unit memang tidak relevan di container. Key tanpa passphrase hanya boleh untuk lab.

Verifikasi host key sebelum percaya. Fingerprint dari dalam server harus sama dengan yang ditampilkan SSH.

```bash
docker compose exec target ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
ssh -i ~/.ssh/devops_lab -p 2222 root@127.0.0.1 hostname
```

Ketik `yes` setelah mencocokkan. Perintah harus mencetak `lab1`.

#### Langkah 3: ansible.cfg, inventory, dan ping

```ini file=ansible/ansible.cfg
[defaults]
inventory = ./inventory/hosts.ini
roles_path = ./roles
host_key_checking = True
retry_files_enabled = False
callback_result_format = yaml

[ssh_connection]
pipelining = True
ssh_args = -C -o ControlMaster=auto -o ControlPersist=60s -o IdentitiesOnly=yes
```

```ini file=ansible/inventory/hosts.ini
[lab]
lab1 ansible_host=127.0.0.1 ansible_port=2222

[lab:vars]
ansible_user=deploy
ansible_ssh_private_key_file=~/.ssh/devops_lab
ansible_python_interpreter=/usr/bin/python3
```

```yaml file=ansible/inventory/group_vars/all/main.yml
---
deploy_user: deploy
deploy_public_key_file: ~/.ssh/devops_lab.pub
deploy_dir: /opt/devops-api
common_packages:
  - ca-certificates
  - curl
  - git
  - jq
```

User `deploy` belum ada, jadi ping pertama dijalankan sebagai root. `-e` mengalahkan nilai di inventory.

```bash
cd ~/devops-learning/ansible
ansible-inventory --graph
ansible lab -m ansible.builtin.ping -e ansible_user=root
```

Balasan `pong` berarti SSH dan Python bekerja. Ini bukan ping ICMP.

#### Langkah 4: Buat user deployment non-root

Playbook bootstrap hanya mengerjakan hal yang diperlukan agar `deploy` bisa mengambil alih.

```yaml file=ansible/playbooks/bootstrap.yml
---
- name: Siapkan user deploy
  hosts: lab
  become: true
  tasks:
    - name: Buat user deploy
      ansible.builtin.user:
        name: "{{ deploy_user }}"
        shell: /bin/bash
        create_home: true

    - name: Pasang public key untuk user deploy
      ansible.posix.authorized_key:
        user: "{{ deploy_user }}"
        key: "{{ lookup('ansible.builtin.file', deploy_public_key_file) }}"
        state: present

    - name: Beri sudo tanpa password untuk user deploy
      ansible.builtin.copy:
        dest: "/etc/sudoers.d/90-{{ deploy_user }}"
        content: "{{ deploy_user }} ALL=(ALL:ALL) NOPASSWD:ALL\n"
        owner: root
        group: root
        mode: "0440"
        validate: visudo -cf %s
```

`validate` menolak file sudoers yang rusak sebelum dipasang. `NOPASSWD` membuat otomasi tidak berhenti di prompt, dengan konsekuensi key `deploy` setara akses root. Kalau itu tidak bisa diterima, beri user password, hapus `NOPASSWD`, dan jalankan dengan `--ask-become-pass`.

```bash
ansible-playbook playbooks/bootstrap.yml -e ansible_user=root
ansible lab -m ansible.builtin.ping
ansible lab -b -a "id"
```

Ping tanpa `-e` sekarang memakai `deploy`, dan perintah terakhir mencetak `uid=0` lewat `sudo`.

#### Langkah 5: Role security (SSH dan UFW)

Hardening SSH adalah cara paling umum mengunci diri sendiri. Role ini memasang tiga pengaman: menolak jalan kalau kamu masih login sebagai root, memastikan port yang dipakai koneksi sama dengan port yang dibuka UFW, dan menguji koneksi baru sesudahnya.

```yaml file=ansible/roles/security/defaults/main.yml
---
security_ssh_port: 22
security_allowed_tcp_ports:
  - 80
  - 443
security_permit_root_login: "no"
security_password_authentication: "no"
```

`security_ssh_port` adalah port yang didengar `sshd` di dalam server (22), bukan 2222 yang dipublish Docker.

```yaml file=ansible/roles/security/tasks/main.yml
---
- name: Baca detail koneksi SSH yang sedang dipakai
  ansible.builtin.command: printenv SSH_CONNECTION
  become: false
  register: security_ssh_connection
  changed_when: false

- name: Tolak hardening yang bisa mengunci akses
  ansible.builtin.assert:
    that:
      - ansible_user | default('root') != 'root'
      - security_ssh_connection.stdout.split() | last | int == security_ssh_port | int
    fail_msg: >-
      Login sebagai user non-root dan samakan security_ssh_port dengan port sshd.

- name: Pasang UFW dan OpenSSH server
  ansible.builtin.apt:
    name:
      - ufw
      - openssh-server
    state: present

- name: Pasang konfigurasi hardening SSH
  ansible.builtin.template:
    src: 00-hardening.conf.j2
    dest: /etc/ssh/sshd_config.d/00-hardening.conf
    owner: root
    group: root
    mode: "0644"
    validate: /usr/sbin/sshd -t -f %s
  notify: Reload ssh

- name: Izinkan SSH sebelum firewall diaktifkan
  community.general.ufw:
    rule: allow
    port: "{{ security_ssh_port }}"
    proto: tcp

- name: Izinkan port aplikasi
  community.general.ufw:
    rule: allow
    port: "{{ item }}"
    proto: tcp
  loop: "{{ security_allowed_tcp_ports }}"

- name: Tolak koneksi masuk secara default
  community.general.ufw:
    direction: incoming
    default: deny

- name: Izinkan koneksi keluar secara default
  community.general.ufw:
    direction: outgoing
    default: allow

- name: Aktifkan UFW
  community.general.ufw:
    state: enabled

- name: Terapkan perubahan SSH sekarang
  ansible.builtin.meta: flush_handlers

- name: Tutup koneksi lama
  ansible.builtin.meta: reset_connection

- name: Pastikan koneksi SSH baru masih berhasil
  ansible.builtin.wait_for_connection:
    timeout: 60
```

```yaml file=ansible/roles/security/handlers/main.yml
---
- name: Reload ssh
  ansible.builtin.service:
    name: ssh
    state: reloaded
```

```text file=ansible/roles/security/templates/00-hardening.conf.j2
# Dikelola Ansible. sshd memakai nilai pertama yang ia temui, dan file
# berawalan 00 dibaca sebelum file lain seperti 50-cloud-init.conf.
PermitRootLogin {{ security_permit_root_login }}
PasswordAuthentication {{ security_password_authentication }}
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
```

#### Langkah 6: Role Docker

Role ini memakai repo apt resmi Docker lewat `deb822_repository`, format yang menggantikan `apt-key`. `daemon.json` ditulis sebelum install supaya rotasi log berlaku sejak start pertama.

```yaml file=ansible/roles/docker/defaults/main.yml
---
docker_packages:
  - docker-ce
  - docker-ce-cli
  - containerd.io
  - docker-buildx-plugin
  - docker-compose-plugin
docker_users:
  - "{{ deploy_user }}"
docker_log_max_size: 10m
docker_log_max_file: "3"
```

```yaml file=ansible/roles/docker/tasks/main.yml
---
- name: Pasang prasyarat repo Docker
  ansible.builtin.apt:
    name:
      - ca-certificates
      - python3-debian
    state: present

- name: Tambahkan repo apt resmi Docker
  ansible.builtin.deb822_repository:
    name: docker
    types: deb
    uris: https://download.docker.com/linux/ubuntu
    suites: "{{ ansible_facts['distribution_release'] }}"
    components: stable
    signed_by: https://download.docker.com/linux/ubuntu/gpg
    state: present

- name: Buat direktori konfigurasi Docker
  ansible.builtin.file:
    path: /etc/docker
    state: directory
    mode: "0755"

- name: Atur rotasi log daemon Docker
  ansible.builtin.template:
    src: daemon.json.j2
    dest: /etc/docker/daemon.json
    mode: "0644"
    validate: python3 -m json.tool %s
  notify: Restart docker

- name: Pasang Docker Engine, Buildx, dan Compose
  ansible.builtin.apt:
    name: "{{ docker_packages }}"
    state: present
    update_cache: true

- name: Pastikan service Docker aktif
  ansible.builtin.service:
    name: docker
    state: started
    enabled: true

- name: Masukkan user ke grup docker
  ansible.builtin.user:
    name: "{{ item }}"
    groups: docker
    append: true
  loop: "{{ docker_users }}"
```

```yaml file=ansible/roles/docker/handlers/main.yml
---
- name: Restart docker
  ansible.builtin.service:
    name: docker
    state: restarted
```

```text file=ansible/roles/docker/templates/daemon.json.j2
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "{{ docker_log_max_size }}",
    "max-file": "{{ docker_log_max_file }}"
  }
}
```

Facts dibaca dari `ansible_facts[...]`. Bentuk lama seperti `ansible_distribution_release` sudah deprecated dan tidak tersedia secara default mulai ansible-core 2.24. Anggota grup `docker` setara root, jadi masukkan hanya user deploy.

#### Langkah 7: Role Nginx dengan template

```yaml file=ansible/roles/nginx/defaults/main.yml
---
nginx_site_name: devops-api
nginx_server_name: "_"
nginx_upstream_port: 8080
```

```yaml file=ansible/roles/nginx/tasks/main.yml
---
- name: Pasang Nginx
  ansible.builtin.apt:
    name: nginx
    state: present

- name: Tulis konfigurasi site dari template
  ansible.builtin.template:
    src: site.conf.j2
    dest: "/etc/nginx/sites-available/{{ nginx_site_name }}"
    mode: "0644"
  notify: Reload nginx

- name: Aktifkan site
  ansible.builtin.file:
    src: "/etc/nginx/sites-available/{{ nginx_site_name }}"
    dest: "/etc/nginx/sites-enabled/{{ nginx_site_name }}"
    state: link
  notify: Reload nginx

- name: Nonaktifkan site bawaan
  ansible.builtin.file:
    path: /etc/nginx/sites-enabled/default
    state: absent
  notify: Reload nginx

- name: Pastikan Nginx aktif
  ansible.builtin.service:
    name: nginx
    state: started
    enabled: true
```

```yaml file=ansible/roles/nginx/handlers/main.yml
---
- name: Validasi konfigurasi Nginx
  ansible.builtin.command: nginx -t
  changed_when: false
  listen: Reload nginx

- name: Muat ulang Nginx
  ansible.builtin.service:
    name: nginx
    state: reloaded
  listen: Reload nginx
```

Kedua handler mendengarkan nama yang sama dan jalan sesuai urutan di file. Kalau `nginx -t` gagal, reload tidak terjadi dan Nginx tetap melayani konfigurasi lama.

```nginx file=ansible/roles/nginx/templates/site.conf.j2
# Dikelola Ansible. Perubahan manual akan ditimpa.
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name {{ nginx_server_name }};

    location = /nginx-health {
        default_type text/plain;
        return 200 "ok\n";
    }

    location / {
        proxy_pass http://127.0.0.1:{{ nginx_upstream_port }};
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

#### Langkah 8: Playbook utama dan menjalankannya

```yaml file=ansible/playbooks/setup-server.yml
---
- name: Siapkan server aplikasi
  hosts: lab
  become: true
  pre_tasks:
    - name: Perbarui cache apt
      ansible.builtin.apt:
        update_cache: true
      changed_when: false

    - name: Pasang paket dasar
      ansible.builtin.apt:
        name: "{{ common_packages }}"
        state: present

  roles:
    - role: security
    - role: docker
    - role: nginx

  post_tasks:
    - name: Buat direktori deploy
      ansible.builtin.file:
        path: "{{ deploy_dir }}"
        state: directory
        owner: "{{ deploy_user }}"
        group: "{{ deploy_user }}"
        mode: "0750"

    - name: Tulis password database dari Vault ke file env
      ansible.builtin.lineinfile:
        path: "{{ deploy_dir }}/.env"
        regexp: "^POSTGRES_PASSWORD="
        line: "POSTGRES_PASSWORD={{ vault_postgres_password }}"
        create: true
        owner: "{{ deploy_user }}"
        group: "{{ deploy_user }}"
        mode: "0600"
      when: vault_postgres_password is defined
      no_log: true
```

`lineinfile` hanya mengurus satu baris, sehingga `IMAGE_TAG` yang ditulis script deploy di file yang sama tidak tertimpa.

```yaml file=ansible/.ansible-lint
---
profile: production
exclude_paths:
  - .ansible/
  - lab/
```

```text file=ansible/.gitignore
*.retry
.ansible/
.vault_pass*
```

Periksa dulu, lalu jalankan.

```bash
cd ~/devops-learning/ansible
ansible-playbook playbooks/setup-server.yml --syntax-check
ansible-lint
ansible-playbook playbooks/setup-server.yml
```

`--check --diff` berguna setelah server pernah disiapkan, untuk melihat perubahan tanpa menerapkannya. Pada server kosong mode itu gagal di tengah karena task berikutnya butuh paket yang belum benar-benar dipasang.

Verifikasi hasilnya:

```bash
ansible lab -b -a "sshd -T" | grep -Ei "permitrootlogin|passwordauthentication"
ansible lab -b -a "ufw status verbose"
ssh -i ~/.ssh/devops_lab -p 2222 deploy@127.0.0.1 docker run --rm hello-world
curl -i http://127.0.0.1:8090/nginx-health
curl -I http://127.0.0.1:8090/
ssh -i ~/.ssh/devops_lab -p 2222 root@127.0.0.1 true
```

Hasil yang benar: kedua opsi SSH bernilai `no`, UFW aktif dengan 22, 80, dan 443, `hello-world` jalan tanpa `sudo`, `/nginx-health` membalas 200, dan login root ditolak. Path `/` membalas 502 karena aplikasi belum berjalan di port 8080 server lab. Itu wajar sampai kamu men-deploy aplikasi.

> [!WARNING]
> Di server sungguhan, biarkan satu sesi SSH tetap terbuka saat menjalankan role security, dan pastikan kamu tahu cara membuka console dari panel penyedia.

#### Langkah 9: Uji idempotency

```bash
ansible-playbook playbooks/setup-server.yml
```

Jalan kedua harus berakhir seperti ini (contoh, angka `ok` bisa beda):

```text
PLAY RECAP *****************************************************************
lab1 : ok=NN  changed=0  unreachable=0  failed=0  skipped=1  rescued=0
```

Task yang selalu `changed` menandakan sesuatu tidak idempotent. Jalankan dengan `--diff` untuk melihat apa yang terus berubah.

#### Langkah 10: Simpan secret dengan Ansible Vault

File secret boleh masuk Git kalau terenkripsi. Password vault disimpan di luar repo.

```yaml file=ansible/vault.yml.example
---
vault_postgres_password: GANTI_PASSWORD
```

```bash
cd ~/devops-learning/ansible
mkdir -p ~/.ansible
(umask 077; openssl rand -base64 32 > ~/.ansible/vault-devops)
export ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible/vault-devops
cp vault.yml.example inventory/group_vars/all/vault.yml
ansible-vault encrypt inventory/group_vars/all/vault.yml
ansible-vault edit inventory/group_vars/all/vault.yml
head -1 inventory/group_vars/all/vault.yml
ansible-playbook playbooks/setup-server.yml
ansible lab -b -a "ls -l /opt/devops-api/.env"
```

Di editor, ganti `GANTI_PASSWORD` dengan nilai acak. `head -1` harus mencetak `$ANSIBLE_VAULT;1.1;AES256`. Kalau yang muncul YAML biasa, jangan commit. File `.env` di server harus berizin `-rw-------` milik `deploy`.

Setelah `vault.yml` ada, semua perintah yang membaca inventory butuh password vault, termasuk `ping`. Simpan `export` tadi di profil shell atau tambahkan `--vault-password-file`. `no_log: true` mencegah nilai muncul di output. ansible-core 2.22 juga menyamarkan secret yang ia kenal sebagai `$REDACTED$`, tetapi tetap tulis `no_log`. Untuk tim, pertimbangkan secret manager atau SOPS (lihat Modul 14).

#### Langkah 11: Pakai di VPS (opsional)

> [!NOTE]
> Langkah ini khusus VPS Ubuntu 26.04. Lewati kalau kamu hanya memakai lab.

Buat inventory terpisah dengan nama grup yang sama, sehingga playbook dan `group_vars` tidak berubah. Ganti IP contoh dan buat key berpassphrase.

```ini
# inventory/vps.ini
[lab]
vps1 ansible_host=203.0.113.10

[lab:vars]
ansible_user=deploy
ansible_ssh_private_key_file=~/.ssh/devops_vps
ansible_python_interpreter=/usr/bin/python3
deploy_public_key_file=~/.ssh/devops_vps.pub
```

```bash
ssh-keygen -t ed25519 -f ~/.ssh/devops_vps -C devops-vps
eval "$(ssh-agent -s)" && ssh-add ~/.ssh/devops_vps
ssh-copy-id -i ~/.ssh/devops_vps.pub root@203.0.113.10
ansible-playbook -i inventory/vps.ini playbooks/bootstrap.yml -e ansible_user=root
ansible-playbook -i inventory/vps.ini playbooks/setup-server.yml
```

Port yang dipublish Docker melewati aturan UFW, karena Docker mengalihkan paket sebelum mencapai chain yang diatur UFW. Publish ke `127.0.0.1` seperti di `compose.yaml` Modul 2, dan biarkan Nginx yang menghadap internet.

### Uji gagal

Buat drift pada firewall, amati dampaknya, lalu biarkan playbook memperbaiki.

```bash
ansible lab -b -m community.general.ufw -a "rule=allow port=80 proto=tcp delete=true"
curl -m 5 http://127.0.0.1:8090/nginx-health
ansible-playbook playbooks/setup-server.yml
curl http://127.0.0.1:8090/nginx-health
```

`curl` pertama gagal (timeout atau empty reply), playbook melaporkan `changed` pada aturan port, dan `curl` kedua berhasil. Lalu coba jalankan hardening sebagai root.

```bash
ansible-playbook playbooks/setup-server.yml -e ansible_user=root
```

Perintah ini gagal karena root sudah tidak boleh login. Pada server yang belum di-hardening, task `assert` yang menghentikannya. Terakhir, hapus satu tanda `;` di `site.conf.j2` dan jalankan playbook: handler gagal di `nginx -t`, sementara `curl` ke `/nginx-health` tetap berhasil. Kembalikan tanda itu dan jalankan lagi.

Untuk berlatih pemulihan, masuk lewat console lab dengan `docker compose exec target bash` dari folder `ansible/lab`. Untuk mengulang dari nol:

```bash
cd ~/devops-learning/ansible/lab
docker compose down -v
ssh-keygen -R "[127.0.0.1]:2222"
```

> [!WARNING]
> `down -v` menghapus server lab beserta semua data Docker di dalamnya.

Sesudahnya, ulangi dari perintah `docker compose up` di Langkah 2, termasuk pemasangan public key.

### Troubleshooting

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `Permission denied (publickey)` | Key atau user salah | Cek bootstrap sudah jalan, uji `ssh -v` |
| `HOST IDENTIFICATION HAS CHANGED` | Server lab dibuat ulang | `ssh-keygen -R "[127.0.0.1]:2222"` |
| `ansible.cfg` diabaikan | Repo di `/mnt/c` (world writable) | Pindahkan repo ke `~/devops-learning` |
| `couldn't resolve module/action` | Collection belum dipasang | `ansible-galaxy collection install -r ...` |
| Container lab langsung berhenti | Host masih memakai cgroup v1 | Lihat paragraf di bawah |
| `no vault secrets found` | Password vault belum diset | Export `ANSIBLE_VAULT_PASSWORD_FILE` |
| `docker.sock: permission denied` | Sesi lama belum punya grup baru | Login ulang, atau tunggu 60 detik |

Kalau `docker info` mencetak `1`, tambahkan `kernelCommandLine=cgroup_no_v1=all` di bawah `[wsl2]` pada file `.wslconfig` di folder profil Windows, lalu jalankan `wsl --shutdown` dari PowerShell.

### Checklist

- [ ] Pahami playbook idempotent, inventory, roles, handlers, variables, templates, become.
- [ ] Buat inventory untuk host lab.
- [ ] Jalankan ansible ping ke host.
- [ ] Buat playbook update package cache dan install paket.
- [ ] Buat user deployment non-root.
- [ ] Konfigurasikan Docker menggunakan role.
- [ ] Konfigurasikan SSH dan UFW secara aman.
- [ ] Deploy konfigurasi Nginx menggunakan template.
- [ ] Jalankan playbook dua kali dan periksa idempotency.
- [ ] Simpan secret dengan Ansible Vault atau secret manager; jangan hardcode.
- [ ] Lolos `ansible-lint` tanpa pelanggaran.
- [ ] Tahu cara masuk lewat console kalau SSH terkunci.

### Referensi

- [Ansible Docs](https://docs.ansible.com/)
- [Playbook roles](https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_reuse_roles.html)
- [Ansible Vault](https://docs.ansible.com/projects/ansible/latest/vault_guide/index.html)
- [ansible-lint](https://docs.ansible.com/projects/lint/)
- [Docker Docs: UFW dan firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
- [Ansible di GitHub](https://github.com/ansible/ansible)
- [Ansible for DevOps](https://github.com/geerlingguy/ansible-for-devops)
- [Ansible Docker Role](https://github.com/geerlingguy/ansible-role-docker)
