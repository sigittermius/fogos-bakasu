#!/usr/bin/env python3
"""Re-apply the one SUSFS hunk that `patch` cannot land on this vendor tree.

Why this exists
---------------
simonpunk's `50_add_susfs_in_gki-android14-6.1.patch` uses the GKI line

    #include <trace/hooks/blk.h>

as *context* inside fs/namespace.c hunk #1. The Motorola fogos tree
(6.1.145-android14-0-sedona) does not carry that include, and `patch --fuzz=3`
only drops context at the edges of a hunk - never a line in the middle - so
hunk #1 fails while hunks #2-#10 apply cleanly.

Hard-coding the replacement text would rot as soon as `susfs_ref` changes, so
this script reads the block straight out of the patch and inserts it at the two
anchors the hunk targets:

    after   #include <linux/mnt_idmapping.h>
                #ifdef CONFIG_KSU_SUSFS
                #include <linux/susfs_def.h>
                #endif

    before  /* Maximum number of mounts in a mount namespace */
                #ifdef CONFIG_KSU_SUSFS_SUS_MOUNT
                ... CL_COPY_MNT_NS ...

Finally it deletes the .rej file `patch` left behind, so the workflow's
"no reject files" gate stays meaningful for every other file.

Idempotent: if the blocks are already present nothing is inserted.
Any anchor that is missing or ambiguous is a hard error.
"""
import argparse
import sys
from pathlib import Path


class FixupError(RuntimeError):
    pass


def hunk_blocks(patch_text: str, target: str, index: int):
    """Return the runs of added lines of one hunk of one file, in order."""
    inside = False
    hunks = []
    current = None
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            inside = f"a/{target} b/{target}" in line
            current = None
            continue
        if not inside:
            continue
        if line.startswith("@@"):
            current = []
            hunks.append(current)
            continue
        if current is not None and line[:1] in ("+", "-", " ", "\\", ""):
            current.append(line)

    if len(hunks) < index:
        raise FixupError(f"{target}: patch has {len(hunks)} hunk(s), wanted #{index}")

    blocks, run = [], []
    for line in hunks[index - 1]:
        if line.startswith("+") and not line.startswith("+++"):
            run.append(line[1:])
        elif run:
            blocks.append(run)
            run = []
    if run:
        blocks.append(run)
    return blocks


def insert_once(lines, anchor: str, block, where: str, label: str):
    hits = [i for i, line in enumerate(lines) if line.strip() == anchor.strip()]
    if len(hits) != 1:
        raise FixupError(
            f"{label}: anchor {anchor!r} found {len(hits)} time(s), expected exactly 1"
        )
    at = hits[0] + (1 if where == "after" else 0)
    lines[at:at] = block
    print(f"ok: {label}: inserted {len(block)} line(s) {where} {anchor!r}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True, help="kernel tree root")
    ap.add_argument("--patch", required=True, help="SUSFS patch file")
    ap.add_argument("--target", default="fs/namespace.c")
    ap.add_argument("--hunk", type=int, default=1)
    args = ap.parse_args()

    kernel = Path(args.kernel)
    src = kernel / args.target
    if not src.is_file():
        raise FixupError(f"{src} not found")

    patch_text = Path(args.patch).read_text(encoding="utf-8", errors="replace")
    blocks = hunk_blocks(patch_text, args.target, args.hunk)
    if len(blocks) != 2:
        raise FixupError(
            f"{args.target} hunk #{args.hunk}: expected 2 added blocks, found {len(blocks)}"
        )

    text = src.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines(keepends=True)
    # Each block is guarded by a signature that only this hunk introduces.
    # "#ifdef CONFIG_KSU_SUSFS" alone is not one: hunks #2-#10 add plenty of
    # those to the same file, so a plain grep would call a repaired file
    # "already applied" and silently leave block 1 out.
    plan = [
        ("#include <linux/susfs_def.h>", blocks[0],
         "#include <linux/mnt_idmapping.h>", "after"),
        ("#define CL_COPY_MNT_NS BIT(25)", blocks[1],
         "/* Maximum number of mounts in a mount namespace */", "before"),
    ]
    inserted = 0
    for signature, block, anchor, where in plan:
        if signature in text:
            print(f"ok: {args.target} already has {signature!r}, skipping")
            continue
        insert_once(
            lines,
            anchor,
            [line + "\n" for line in block],
            where,
            f"{args.target} hunk #{args.hunk} block {inserted + 1}",
        )
        inserted += 1
    if inserted:
        src.write_text("".join(lines), encoding="utf-8")
        print(f"wrote {src}")

    # Verify the repair really landed rather than trusting the writes.
    final = src.read_text(encoding="utf-8", errors="replace")
    for needle in ("susfs_def.h", "susfs_is_current_ksu_domain", "CL_COPY_MNT_NS"):
        if needle not in final:
            raise FixupError(f"{args.target}: {needle} still missing after repair")
        print(f"ok: {args.target} contains {needle}")

    rej = src.with_suffix(src.suffix + ".rej")
    if rej.exists():
        rej.unlink()
        print(f"removed {rej}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FixupError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        sys.exit(1)
