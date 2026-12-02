# Bakasu Built-in untuk fogos — Build via GitHub Actions

## Status jujur

Saya **belum menjalankan build ini**. Saya tidak punya akses ke akun GitHub-mu,
dan mesin ini bukan Linux (tidak ada git/gh/python/make/clang). Yang sudah
dikerjakan:

- ✅ Semua input terverifikasi (source tree, manifest, config kernel)
- ✅ Workflow ditulis dan **diperbaiki dari bug** yang saya temukan sendiri
- ✅ Skrip repack `boot.img` **diuji nyata** — round-trip byte-identical
- ✅ `boot.img` stock sudah disiapkan (SHA256 `FCA57BC7…`)
- ✅ Jalur SUSFS diverifikasi statis: patch 6.1 ada, 15 simbol yang dibutuhkan
  patch semuanya ada di BakaSU, dan `init.c` memanggil `susfs_init()`
- ❌ Build kernel end-to-end **belum dijalankan**

Menjalankan build-nya butuh akun GitHub-mu — itu langkah yang hanya bisa kamu
lakukan, dan memang sebaiknya begitu (ini kernel perangkatmu).

## Temuan yang diverifikasi

| Item | Status |
|---|---|
| Source kernel 6.1 | `Motorola-Sedona61/kernel_motorola_sm6375-6.1` branch `lineage-24.0` — `VERSION=6 PATCHLEVEL=1 SUBLEVEL=145` |
| Basis | Motorola `MMI-W1UOS36H.35-39-7` Linux 6.1.145 |
| Manifest | `kernel_manifest/main/default.xml` — 25 proyek, semua commit ter-pin |
| Defconfig | **merge chain**: `gki_defconfig` → `vendor/blair_GKI.config` → `vendor/ext_config/moto-blair.config` → `vendor/ext_config/moto-blair-fogos.config` |
| Config kernel asli | `../kernel-fogos-config.txt` (8.226 baris, dari IKCONFIG) |
| Prasyarat hook | `CONFIG_KRETPROBES=y`, `CONFIG_HAVE_SYSCALL_TRACEPOINTS=y` |
| Signing | `CONFIG_MODULE_SIG_FORCE` tidak diset |

> **Jangan pakai** `Motorola-SM6375-Devs/android_kernel_motorola_sm6375`
> (branch `fourteen`/`fifteen`/`sixteen`) — itu **Linux 5.4.x**, bukan kernel
> device ini.

## Bug yang saya temukan dan perbaiki

Versi pertama workflow saya menebak defconfig dengan grep lalu menyuntik
`CONFIG_KSU=y` ke **semua** file config. Itu salah, karena
`build_kernel.py` memakai `merge_config.sh` dengan urutan tetap dan
**fragment terakhir menang**. Menyuntik ke file yang salah = `CONFIG_KSU`
hilang ditelan fragment berikutnya.

Versi sekarang:

1. Menyuntik hanya ke `vendor/ext_config/moto-blair-fogos.config` (fragment terakhir)
2. Membaca `out/kernel/.config` hasil build dan **gagal keras** jika `CONFIG_KSU=y` tidak ada
3. Memverifikasi vermagic `6.1.145-android14-0-sedona` dan gagal jika tidak cocok

## Cara pakai

### Prasyarat di repo

`boot.img` stock sudah ada di folder ini. Struktur yang di-push:

```
boot.img                                 # 100.663.296 B, SHA256 FCA57BC7…
repack_boot.py
README.md
.github/workflows/build-bakasu.yml
```

### Push ke GitHub

```bash
git init
git add -A
git commit -m "Bakasu built-in build pipeline for fogos"
git remote add origin https://github.com/<kamu>/fogos-bakasu.git
git push -u origin main
```

Repo publik = Actions gratis. 100 MB `boot.img` masih di bawah batas 100 MB
per file, tapi kalau Git menolak, pakai Git LFS:

```bash
git lfs install
git lfs track "boot.img"
git add .gitattributes
```

### Jalankan

GitHub → **Actions** → *Build fogos kernel with Bakasu built-in* → **Run workflow**.

| Input | Default | Keterangan |
|---|---|---|
| `bakasu_ref` | `main` | Branch/tag BakaSU. Ganti jika fork-mu beda |
| `enable_susfs` | `yes` | `no` = kembali ke manual hook + `apply_ksu_hooks.py` |
| `susfs_ref` | commit ter-pin | Branch/tag/commit `susfs4ksu`. Pin commit agar reproducible |

Perkiraan: `repo sync` ~10 GB, build ~1.5–3 jam. Timeout diset 355 menit
(batas job GitHub adalah 6 jam).

### Kenapa build tidak lagi menunggu 45 menit untuk error sepele

Dulu urutannya: `repo sync` → compile penuh → baru ketahuan ada yang salah.
Sekarang ada dua gerbang murah sebelum compile:

1. **Gerbang 0 (detik pertama).** Semua URL sumber SUSFS di-`curl` lebih dulu.
   `susfs_ref` salah ketik atau patch tidak ada → gagal sebelum checkout.
2. **Gerbang 1 (setelah sync, sebelum compile).** Patch SUSFS di-`patch
   --dry-run --fuzz=3` ke kernel tree. Kalau ada hunk yang tidak kena, kamu
   dapat nama file dan nomor hunk-nya dalam hitungan detik — bukan setelah
   satu jam kompilasi.

   Satu hunk diizinkan gagal: `fs/namespace.c` #1 memakai baris GKI
   `#include <trace/hooks/blk.h>` sebagai *context*, dan tree Motorola tidak
   punya include itu — `--fuzz` hanya memangkas context di tepi hunk, tidak di
   tengah. `susfs_fixup.py` mengambil blok `+` dari patch itu sendiri lalu
   menyisipkannya di dua anchor yang dituju hunk tersebut, jadi teksnya tidak
   di-hard-code dan `susfs_ref` lain tetap jalan. Hunk lain yang gagal tetap
   menghentikan run.

Selain itu `ccache` sekarang benar-benar dipakai (sebelumnya terpasang tapi
tidak pernah dikonfigurasi, jadi setiap run mulai dari nol). Builder memanggil
clang lewat path absolut, jadi workflow membuat direktori shim berisi
`clang`/`clang++` yang meneruskan ke `ccache` dan symlink untuk tool LLVM
lainnya. Cache-nya disimpan dengan `actions/cache`, jadi build kedua dan
seterusnya jauh lebih cepat.


### Ambil hasil

Artifact `fogos-bakasu` → `boot-bakasu.img`, `Image`, `build.log`.

## Sebelum flash

```bash
fastboot boot boot-bakasu.img
```

Boot dari RAM tanpa menyentuh `boot_a`. Kalau berhasil dan Manager mendeteksi
root, baru:

```bash
fastboot flash boot_a boot-bakasu.img
```

Rollback (simpan dulu):

```bash
fastboot flash boot_a boot-folkpatch.img
```

## Padding kernel (anti `Preflash validation failed`)

MBM-3.0 menolak image yang `kernel_size` di header boot-nya **lebih kecil**
dari kernel OEM. Yang dibandingkan ukuran kernel di header, bukan ukuran file
image, bukan AVB, bukan slot:

```
Sending 'boot_a' (98304 KB)  OKAY
Writing 'boot_a'             (bootloader) Preflash validation failed
FAILED (remote: '')
```

Ambangnya di fogos: kernel OEM `boot.img` = **34.777.600 byte**.

| `kernel_size` di image | Hasil di XT2363-9 |
|---|---|
| 34.580.992 (build kita, tanpa padding) | ❌ `Preflash validation failed` |
| 34.777.600 (= kernel OEM) | ✅ flash OK, boot normal |
| 35.210.080 (= kernel `boot-folkpatch.img`) | ✅ flash OK, boot normal |

Workflow sekarang mem-pad otomatis di step **"Pad kernel Image to the OEM
kernel size"**, sebelum repack: kalau `prebuilt/FOGOS/6.1/Image` lebih kecil
dari `kernel_size` stock `boot.img`, Image diisi byte nol sampai ukurannya
sama, lalu step itu gagal keras kalau hasilnya masih di bawah ambang.
Artifact `fogos-bakasu` yang dihasilkan jadi langsung bisa di-flash lewat
`fastboot flash boot`.

Kalau repack dilakukan manual di luar workflow, pad dulu sebelum
`repack_boot.py`:

```bash
OEM_KSZ=$(python3 -c 'import struct;print(struct.unpack("<I",open("boot.img","rb").read(16)[8:12])[0])')
BUILT_KSZ=$(stat -c%s Image)
[ "$BUILT_KSZ" -lt "$OEM_KSZ" ] && python3 -c 'import sys;p,n=sys.argv[1],int(sys.argv[2]);d=open(p,"rb").read();open(p,"wb").write(d+b"\0"*(n-len(d)))' Image "$OEM_KSZ"
python3 repack_boot.py --orig boot.img --kernel Image --out boot-bakasu.img
```

Padding nol di belakang kernel tidak memengaruhi boot: header, ramdisk, vbmeta,
dan footer AVB tetap byte-per-byte milik stock, hanya payload kernel yang
diganti. Uji tanpa menulis apa pun: `fastboot boot boot-bakasu.img`, lalu
`adb shell uname -v`.

## Jebakan

1. **Vermagic wajib identik.** Kalau berbeda, 309 modul `vendor_dlkm` + 69 modul
   `vendor_boot` gagal dimuat → kamera, Wi-Fi, audio, sensor mati. Workflow
   sudah menolak build dengan vermagic salah.

2. **AVB footer disalin apa adanya.** `repack_boot.py` mempertahankan region
   footer asli. `vbmeta` ROM ini sudah `flags=0x3` (verification + hashtree
   disabled), jadi jangan aktifkan verifikasi.

3. **Ramdisk tidak disentuh.** Bakasu built-in hidup di kernel; ramdisk stock
   (`07C2DF07…`, 1.442.001 B) dipakai ulang byte-per-byte dan diverifikasi
   round-trip oleh skrip.

4. **Toolchain.** Builder memakai `/usr/lib/llvm-18/bin` + pahole. Runner
   `ubuntu-latest` punya LLVM 18 (default saat ini) — workflow memeriksanya
   lebih dulu dan gagal cepat kalau tidak ada.

5. **SUSFS didukung, tapi lewat jalur berbeda.** BakaSU punya
   `CONFIG_KSU_SUSFS` sendiri di `drivers/kernelsu/Kconfig`, dan opsi itu
   berada di dalam blok `choice` yang sama dengan `CONFIG_KSU_MANUAL_HOOK`.
   Artinya keduanya **saling eksklusif** — memilih SUSFS otomatis mematikan
   manual hook. Patch kernel-side dari `susfs4ksu` branch
   `gki-android14-6.1` yang mengisi hook sucompat-nya. Jangan pakai
   `10_enable_susfs_for_ksu.patch`: itu untuk KernelSU upstream dan akan
   mencabut `syscall_hook_manager.o` / `lsm_hook.o` milik BakaSU.

   Konsekuensinya: saat SUSFS aktif, `apply_ksu_hooks.py` **tidak dijalankan**
   (workflow melewatinya), dan fragmen config tidak boleh memuat
   `CONFIG_KSU_MANUAL_HOOK*` sama sekali.

6. **Ukuran.** Kernel stock 34,7 MB dari partisi 100 MB — ruang lega. Skrip
   tetap memperingatkan bila kernel baru melampaui batas.

## Ukuran keberhasilan

- `/proc/ksu` ada
- `ksud` berjalan
- Manager Bakasu: "terpasang"
- `su` via Manager berfungsi

Bootloop → pulihkan dengan `boot-folkpatch.img`.
Modul vendor mati → vermagic, cek `build.log`.

## Catatan terbuka

Apakah fork **Bakasu Nova v3.0.0** yang kamu pakai masih menyertakan jalur
built-in non-GKI belum saya verifikasi — saya tidak punya akses ke repo itu.
Dokumentasi resmi BakaSU menyatakan non-GKI didukung untuk built-in, tetapi
fork bisa berbeda. Ganti input `bakasu_ref` sesuai branch fork-mu.
