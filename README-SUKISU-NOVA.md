# SukiSU-Nova root-only untuk fogos — catatan build

Workflow baru: `.github/workflows/build-sukisu-nova.yml`
Workflow lama `build-bakasu.yml` **tidak diubah** dan tetap bisa dipakai.

## Varian ini

- Sumber root: **SukiSU-Nova `v3.0.0`**, commit pin
  `c60f21b9e00e35e898f8d21e0612465b76b9beec`
- Config: `CONFIG_KSU=y`, `CONFIG_KSU_MANUAL_SU=y`
- `CONFIG_KPM` **off**, tanpa SUSFS, tanpa `CONFIG_KSU_MANUAL_HOOK`
- Hook memakai kprobes/LSM bawaan Nova (`CONFIG_KPROBES`, `CONFIG_EXT4_FS`)
- Output: `boot-sukisu-nova.img` (artifact `fogos-sukisu-nova`)

## Kenapa tidak sekadar ganti ref di workflow lama

| Workflow lama (BakaSU) | Workflow Nova ini |
|---|---|
| `setup.sh` dari `Baka-SU/BakaSU` | source GitHub `SukiSU-Nova` di-pin by SHA |
| `apply_ksu_hooks.py` + `CONFIG_KSU_MANUAL_HOOK` | **tidak dipakai** (Nova pakai kprobes/LSM) |
| Patch SUSFS + `susfs_fixup.py` + 15 symbol check | **dihapus** (Nova tidak punya `CONFIG_KSU_SUSFS`) |
| cek `config KSU_SUSFS` di Kconfig | cek `config KSU` + `config KSU_MANUAL_SU` + `config KPM` |

Jebakan yang tetap dipertahankan: vermagic `6.1.145-android14-0-sedona`,
`MODULE_SIG_PROTECT` off, demote `-Werror`, patch `build/prebuilt.py`,
collector error, ccache, dan ramdisk stock byte-per-byte lewat `repack_boot.py`.

## Gerbang murah (biar tidak nunggu 45 menit hanya untuk error sepele)

- **Gerbang 0** (detik): ref → SHA diverifikasi, 6 file sumber di-`curl`,
  simbol `KSU`/`KSU_MANUAL_SU`/`KPM` dicek di Kconfig.
- **Gerbang 1** (setelah sync, sebelum compile): `KPROBES`/`EXT4_FS` ada di
  config chain, tidak ada sisa `CONFIG_KSU_MANUAL_HOOK`/`CONFIG_KSU_SUSFS`,
  fragmen config ditulis terakhir.
- **Gerbang 2** (setelah compile): error di `build.log` dikumpulkan semua,
  `.config` final diverifikasi, `kernelsu.o` harus ada, vermagic dicek.

## Cara pakai setelah build sukses

```sh
fastboot boot boot-sukisu-nova.img     # uji dari RAM dulu
# kalau Manager Nova terdeteksi dan su berfungsi:
fastboot flash boot_a boot-sukisu-nova.img
```

Rollback: `fastboot flash boot_a boot-folkpatch.img` (simpan dulu file Anda).

## Input workflow

| Input | Default | Keterangan |
|---|---|---|
| `nova_ref` | `v3.0.0` | tag/branch SukiSU-Nova |
| `nova_sha` | `c60f21…` | pin commit; mismatch = gagal dalam hitungan detik |

Perkiraan: repo sync ~10 GB, compile ~1,5–3 jam. Timeout 355 menit.
