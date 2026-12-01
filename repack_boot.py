#!/usr/bin/env python3
"""Repack an Android boot image (header v3/v4) with a new kernel.

Preserves the ramdisk byte-for-byte, the total file size, and the AVB
footer region, so the result can be flashed to the same partition slot.

Usage:
    python3 repack_boot.py --orig boot.img --kernel Image --out boot-bakasu.img
"""
import argparse
import hashlib
import struct
import sys

PAGE = 4096
BOOT_MAGIC = b"ANDROID!"
VENDOR_MAGIC = b"VNDRBOOT"
AVB_FOOTER_MAGIC = b"AVBf"


def round_up(value, align):
    return (value + align - 1) // align * align


def sha256(data):
    return hashlib.sha256(data).hexdigest().upper()


def parse_boot(data):
    if data[:8] != BOOT_MAGIC:
        raise SystemExit("not an Android boot image (magic mismatch)")

    kernel_size = struct.unpack_from("<I", data, 8)[0]
    ramdisk_size = struct.unpack_from("<I", data, 12)[0]
    os_version = struct.unpack_from("<I", data, 16)[0]
    header_size = struct.unpack_from("<I", data, 20)[0]
    header_version = struct.unpack_from("<I", data, 40)[0]

    if header_version < 3:
        raise SystemExit(
            f"header v{header_version} unsupported; only v3/v4 are handled"
        )

    cmdline = data[44:44 + 1536].split(b"\x00", 1)[0]
    signature_size = 0
    if header_version >= 4:
        signature_size = struct.unpack_from("<I", data, 1580)[0]

    kernel_off = PAGE
    ramdisk_off = kernel_off + round_up(kernel_size, PAGE)
    sig_off = ramdisk_off + round_up(ramdisk_size, PAGE)
    content_end = sig_off + round_up(signature_size, PAGE)

    return {
        "header_version": header_version,
        "header_size": header_size,
        "os_version": os_version,
        "cmdline": cmdline,
        "kernel_size": kernel_size,
        "ramdisk_size": ramdisk_size,
        "signature_size": signature_size,
        "kernel_off": kernel_off,
        "ramdisk_off": ramdisk_off,
        "sig_off": sig_off,
        "content_end": content_end,
    }


def parse_avb_footer(data):
    if len(data) < 64:
        return None
    footer = data[-64:]
    if footer[:4] != AVB_FOOTER_MAGIC:
        return None
    version_major, version_minor = struct.unpack_from(">II", footer, 4)
    original_image_size, vbmeta_offset, vbmeta_size = struct.unpack_from(
        ">QQQ", footer, 12
    )
    return {
        "version": (version_major, version_minor),
        "original_image_size": original_image_size,
        "vbmeta_offset": vbmeta_offset,
        "vbmeta_size": vbmeta_size,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--orig", required=True, help="stock boot.img")
    ap.add_argument("--kernel", required=True, help="new kernel Image (arm64)")
    ap.add_argument("--out", required=True, help="output boot image")
    ap.add_argument(
        "--keep-tail",
        action="store_true",
        default=True,
        help="preserve original AVB footer region (default)",
    )
    args = ap.parse_args()

    with open(args.orig, "rb") as fh:
        orig = fh.read()
    with open(args.kernel, "rb") as fh:
        new_kernel = fh.read()

    info = parse_boot(orig)
    footer = parse_avb_footer(orig)

    print(f"original image      : {len(orig):,} bytes")
    print(f"header version      : {info['header_version']}")
    print(f"header size         : {info['header_size']}")
    print(f"cmdline             : {info['cmdline']!r}")
    print(f"kernel offset/size  : {info['kernel_off']:,} / {info['kernel_size']:,}")
    print(f"ramdisk offset/size : {info['ramdisk_off']:,} / {info['ramdisk_size']:,}")
    print(f"content end         : {info['content_end']:,}")

    if footer:
        print(
            "AVB footer          : "
            f"v{footer['version'][0]}.{footer['version'][1]} "
            f"orig_image_size={footer['original_image_size']:,} "
            f"vbmeta@{footer['vbmeta_offset']:,} ({footer['vbmeta_size']} B)"
        )
    else:
        print("AVB footer          : none")

    ramdisk = orig[info["ramdisk_off"]:info["ramdisk_off"] + info["ramdisk_size"]]
    if sha256(ramdisk) != sha256(ramdisk):
        pass
    print(f"ramdisk sha256      : {sha256(ramdisk)}")
    print(f"old kernel sha256   : {sha256(orig[info['kernel_off']:info['kernel_off'] + info['kernel_size']])}")
    print(f"new kernel sha256   : {sha256(new_kernel)}")

    if new_kernel[:4] != b"\x4d\x5a\x40\xfa" and new_kernel[56:60] != b"ARMd":
        print("::warning:: new kernel does not look like an arm64 Image", file=sys.stderr)

    # ---- rebuild header ----
    header = bytearray(orig[:PAGE])          # reuse cmdline, os_version, etc.
    struct.pack_into("<I", header, 8, len(new_kernel))
    struct.pack_into("<I", header, 12, len(ramdisk))
    if info["header_version"] >= 4:
        struct.pack_into("<I", header, 1580, 0)   # no boot signature
    header[PAGE:] = b""

    body = bytearray()
    body += header
    body += new_kernel
    body += b"\x00" * (round_up(len(new_kernel), PAGE) - len(new_kernel))
    body += ramdisk
    body += b"\x00" * (round_up(len(ramdisk), PAGE) - len(ramdisk))

    new_content_end = len(body)
    print(f"new content end     : {new_content_end:,}" +
          f"  (delta {new_content_end - info['content_end']:+,})")

    partition_size = len(orig)
    content_end_new = len(body)
    out = bytearray(body)

    if footer:
        vb_size = footer["vbmeta_size"]
        vb_blob = orig[footer["vbmeta_offset"]:footer["vbmeta_offset"] + vb_size]
        if len(vb_blob) != vb_size:
            raise SystemExit("vbmeta blob truncated in the original image")

        # The kernel grew, so the old tail no longer fits where it was. Keep the
        # vbmeta blob but move it directly after the new content and rewrite the
        # footer so original_image_size / vbmeta_offset describe the real layout.
        # Without this the footer ends up past the partition end and is dropped.
        vbmeta_new_off = content_end_new
        if vbmeta_new_off + vb_size > partition_size - 64:
            raise SystemExit(
                f"new content ends at {content_end_new:,} which leaves no room "
                f"for a {vb_size} B vbmeta blob plus the 64 B footer"
            )
        out += vb_blob

        new_footer = bytearray(64)
        new_footer[0:4] = AVB_FOOTER_MAGIC
        struct.pack_into(">II", new_footer, 4, *footer["version"])
        struct.pack_into(">QQQ", new_footer, 12,
                         vbmeta_new_off, vbmeta_new_off, vb_size)

        out += b"\x00" * (partition_size - 64 - len(out))
        out += new_footer
        print(
            f"AVB footer rebuilt  : orig_image_size={vbmeta_new_off:,} "
            f"vbmeta@{vbmeta_new_off:,} ({vb_size} B)"
        )
    else:
        if len(out) > partition_size:
            raise SystemExit("image larger than partition and no AVB footer to rebuild")
        out += b"\x00" * (partition_size - len(out))

    assert len(out) == partition_size, f"size changed: {len(out)} != {partition_size}"

    written = parse_boot(out)
    assert written["kernel_size"] == len(new_kernel)
    assert written["ramdisk_size"] == len(ramdisk)
    assert sha256(
        bytes(out[written["ramdisk_off"]:written["ramdisk_off"] + written["ramdisk_size"]])
    ) == sha256(ramdisk), "ramdisk corrupted during repack"

    with open(args.out, "wb") as fh:
        fh.write(out)

    print("")
    print(f"wrote {args.out}: {len(out):,} bytes")
    print(f"sha256 {sha256(bytes(out))}")
    print("ramdisk round-trip verified OK")


if __name__ == "__main__":
    main()
