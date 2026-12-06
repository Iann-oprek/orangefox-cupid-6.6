# OrangeFox untuk Xiaomi 12 (cupid), kernel 6.6

Build melalui **GitHub Actions**, menggunakan kernel dari [Joshabys-Xiaomi-12-Org/android_kernel_xiaomi_sm8450](https://github.com/Joshabys-Xiaomi-12-Org/android_kernel_xiaomi_sm8450/tree/lineage-24.0-6.6). Status port: **eksperimental, belum diuji pada perangkat**.

## Jalankan build

1. Masukkan isi folder proyek ini ke root repository GitHub Anda, termasuk direktori tersembunyi `.github`. Direktori `.reference` dan `device` lokal tidak perlu diunggah.
2. Buka **Actions → OrangeFox cupid - kernel 6.6 → Run workflow**.
3. Gunakan runner `ubuntu-22.04`, lalu jalankan workflow.
4. Setelah kedua job berhasil, unduh artifact **OrangeFox-Unofficial-cupid-6.6**. Isinya `recovery.img`, ZIP installer OrangeFox, `SHA256SUMS`, dan metadata sumber.

Workflow dijalankan manual dan tidak membutuhkan PAT atau repository secrets. Token workflow hanya memiliki izin baca. Log tetap diunggah saat suatu job gagal.

Jika job kernel sudah berhasil dan Anda hanya memperbaiki recovery, masukkan ID run tersebut pada input `kernel_run_id`. Job kernel akan dilewati dan job recovery mengambil artifact dari run itu pada repository yang sama. Kosongkan input untuk membangun ulang semuanya. Artifact yang telah kedaluwarsa tidak bisa dipakai ulang.

## Apa yang dibangun

Job pertama menyiapkan platform kernel Android 15/6.6, lalu menjalankan target Bazel/Kleaf upstream `//vendor/xiaomi/sm8450-build:sm8450_dist` dengan produk audio `cupid`. Kernel utama, modul internal, modul eksternal, dan device tree dibangun bersama. Repo kernel pengguna dipasang pada `vendor/xiaomi/sm8450-kernel`, sesuai layout build upstream.

Job kedua menyinkronkan OrangeFox `fox_12.1`, mengambil device tree cupid dari yarpiin, menerapkan `device-overrides`, lalu mengganti kernel prebuilt dan modul 5.10 lama. Daftar awal 241 modul recovery berasal dari branch 6.6 `sm8450-common`; dependency tambahan dimasukkan otomatis. Importer memeriksa format ARM64, versi Image, vermagic, dependency, dan checksum sebelum menyiapkan device tree.

Cabang `fox_12.1` adalah versi basis build Android, bukan nomor kernel atau versi Android ROM yang wajib dipasang. Port ini memakai basis tersebut karena device tree cupid berasal dari basis yang sama. Dukungan dekripsi Android baru tetap perlu diuji.

## Kernel pada perangkat cupid

Konfigurasi upstream menetapkan `BOARD_EXCLUDE_KERNEL_FROM_RECOVERY_IMAGE := true` dengan boot header v4. Karena itu, **recovery memakai kernel dari partisi `boot` ROM**. Menginstal `recovery.img` saja tidak mengubah kernel ROM menjadi 6.6.

Modul yang dikemas harus cocok dengan kernel boot, DTB/DTBO, vendor_boot, dan modul ROM. Kesamaan nomor 6.6 saja tidak menjamin ABI cocok. Workflow membangun satu set kernel dan modul yang konsisten, tetapi tidak membuat atau mem-flash boot.img ROM. Artifact **cupid-kernel-6.6** berisi `kernel-bundle.tar.gz` untuk integrasi ROM: Image mentah, modul, DTB/DTBO yang dihasilkan, dan metadata. **Image mentah bukan boot.img dan tidak boleh di-flash sebagai boot.img.**

## Kapasitas runner

Kedua job memakai runner terpisah. Pada runner GitHub sementara, workflow membersihkan SDK/cache bawaan yang tidak dipakai. Pengecekan awal meminta 48 GiB kosong untuk job kernel dan 55 GiB untuk job recovery. Ini batas awal untuk mendeteksi runner kecil, bukan jaminan ukuran akhir build. Kedua build menggunakan dua job kompilasi untuk membatasi penggunaan RAM.

Jika runner standar kehabisan ruang atau waktu, isi input `runner` dengan label runner Linux x64 Anda yang memiliki kapasitas lebih besar, misalnya minimal 120 GiB kosong dan 16 GiB RAM. Cleanup software bawaan hanya berjalan pada runner yang dikelola GitHub.

## Sumber dan revisi

Revisi sumber khusus perangkat dicatat di [config/sources.json](config/sources.json), dan project kernel di [manifests/kernel-local.xml](manifests/kernel-local.xml). Keduanya harus diperbarui bersama bila mengganti revisi kernel/platform.

| Komponen | Sumber |
| --- | --- |
| Kernel 6.6.163 | [Joshaby, branch lineage-24.0-6.6](https://github.com/Joshabys-Xiaomi-12-Org/android_kernel_xiaomi_sm8450/tree/lineage-24.0-6.6) |
| Build Kleaf, device tree, modul eksternal | [cupid-development](https://github.com/cupid-development) |
| Daftar modul recovery 6.6 | [Joshaby sm8450-common](https://github.com/Joshabys-Xiaomi-12-Org/android_device_xiaomi_sm8450-common/tree/lineage-24.0-6.6) |
| Device tree recovery dan blob | [yarpiin, ofrp-12.1](https://github.com/yarpiin/twrp_device_xiaomi_cupid/tree/ofrp-12.1) |
| Sinkronisasi dan recovery | [OrangeFox](https://gitlab.com/OrangeFox) |
| Toolchain | AOSP clang-r510928, revisi repo dipatok dalam manifest |

Basis kernel umum memakai `android15-6.6-2026-07`, mengikuti manifest platform upstream. Clang-r510928 mengikuti `build.config.constants` pada repo kernel dan platform Kleaf `main-kernel-build-2024`. Manifest hasil sinkronisasi dan revisi OrangeFox/vendor yang benar-benar terpakai ikut disimpan dalam artifact.

Patch di `patches/kernel` menormalkan urutan dan entri default `gki_defconfig` sesuai hasil `savedefconfig` kernel ini. Pemeriksaan `check_defconfig` tetap aktif. Diff sumber yang diterapkan dan checksum patch ikut dicatat dalam bundle agar kernel bisa direproduksi.

## Verifikasi dan pengujian perangkat

Pemeriksaan lokal: `python3 -m unittest discover -s tests -v`. Test memakai fixture ELF/boot image buatan untuk menguji penolakan modul salah, dependency, arsip, checksum, dan bentuk recovery. Test tersebut tidak melakukan kompilasi Android atau menguji perangkat.

Saat port diboot, periksa layar/sentuhan, `adb shell uname -r`, ADB, MTP, fastbootd, mounting partisi dinamis termasuk system_dlkm, dan dekripsi /data dengan PIN aktif. Blob keymint/dekripsi diwarisi dari device tree lama, sehingga dekripsi ROM Android baru belum bisa dinyatakan bekerja. Simpan recovery yang sudah terbukti bekerja sebagai jalur pemulihan.

Nama artifact menggunakan label Unofficial. Tidak ada klaim build resmi OrangeFox atau hasil pengujian perangkat. Copyright dan lisensi upstream pada file turunan tetap berlaku.
