#!/usr/bin/env python3
"""Apply BakaSU manual hooks to the fogos 6.1.145 vendor kernel tree.

Reference: https://bakasu.org/guide/manual-integrate.html
Kernel: Motorola-Sedona61/kernel_motorola_sm6375-6.1 (commit ec9ae5e1...)

For kernel 6.1 the setuid / init_rc / input hooks are provided automatically
via LSM + input_handler (config options), so only four files need manual edits:
    fs/exec.c       -> ksu_handle_execveat / ksu_handle_post_execveat
    fs/open.c       -> ksu_handle_faccessat
    fs/stat.c       -> ksu_handle_stat / newfstat_ret / fstat64_ret
    kernel/reboot.c -> ksu_handle_sys_reboot
"""
import sys
from pathlib import Path


class PatchError(RuntimeError):
    pass


def edit(path: Path, old: str, new: str, label: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise PatchError(f"{label}: anchor not found in {path.name}")
    if new in text and new.strip():
        print(f"  [skip] {label} (already applied)")
        return
    text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print(f"  [ok]   {label}")


def patch_exec(root: Path) -> None:
    p = root / "fs/exec.c"

    edit(
        p,
        "\tproc_exec_connector(current);\n\treturn 0;\n}\n\n/*\n * sys_execve() executes a new program.\n */",
        "\tproc_exec_connector(current);\n\treturn 0;\n}\n\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "__attribute__((hot))\n"
        "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,\n"
        "\t\t\t\tvoid *argv, void *envp, int *flags);\n"
        "__attribute__((hot))\n"
        "extern int ksu_handle_post_execveat(int *fd, struct filename **filename_ptr,\n"
        "\t\t\t\tvoid *argv, void *envp, int *flags, int *retval);\n"
        "#endif\n\n/*\n * sys_execve() executes a new program.\n */",
        "exec.c: extern execveat hooks",
    )

    edit(
        p,
        "static int do_execveat_common(int fd, struct filename *filename,\n"
        "\t\t\t      struct user_arg_ptr argv,\n"
        "\t\t\t      struct user_arg_ptr envp,\n"
        "\t\t\t      int flags)\n"
        "{\n"
        "\tstruct linux_binprm *bprm;\n"
        "\tint retval;\n",
        "static int do_execveat_common(int fd, struct filename *filename,\n"
        "\t\t\t      struct user_arg_ptr argv,\n"
        "\t\t\t      struct user_arg_ptr envp,\n"
        "\t\t\t      int flags)\n"
        "{\n"
        "\tstruct linux_binprm *bprm;\n"
        "\tint retval;\n\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n"
        "#endif\n",
        "exec.c: call ksu_handle_execveat",
    )

    edit(
        p,
        "\tretval = bprm_execve(bprm, fd, filename, flags);\n"
        "out_free:\n"
        "\tfree_bprm(bprm);\n"
        "\n"
        "out_ret:\n",
        "\tretval = bprm_execve(bprm, fd, filename, flags);\n"
        "out_free:\n"
        "\tfree_bprm(bprm);\n"
        "\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval);\n"
        "#endif\n"
        "\n"
        "out_ret:\n",
        "exec.c: call ksu_handle_post_execveat",
    )


def patch_open(root: Path) -> None:
    p = root / "fs/open.c"

    edit(
        p,
        "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)\n"
        "{\n"
        "\treturn do_faccessat(dfd, filename, mode, 0);\n"
        "}",
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "__attribute__((hot))\n"
        "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,\n"
        "\t\t\t\tint *mode, int *flags);\n"
        "#endif\n\n"
        "SYSCALL_DEFINE3(faccessat, int, dfd, const char __user *, filename, int, mode)\n"
        "{\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n"
        "#endif\n"
        "\treturn do_faccessat(dfd, filename, mode, 0);\n"
        "}",
        "open.c: faccessat hook",
    )


def patch_reboot(root: Path) -> None:
    p = root / "kernel/reboot.c"

    edit(
        p,
        "SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,\n"
        "\t\tvoid __user *, arg)\n"
        "{\n"
        "\tstruct pid_namespace *pid_ns = task_active_pid_ns(current);\n"
        "\tchar buffer[256];\n"
        "\tint ret = 0;\n",
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd,\n"
        "\t\t\t\tvoid __user **arg);\n"
        "#endif\n\n"
        "SYSCALL_DEFINE4(reboot, int, magic1, int, magic2, unsigned int, cmd,\n"
        "\t\tvoid __user *, arg)\n"
        "{\n"
        "\tstruct pid_namespace *pid_ns = task_active_pid_ns(current);\n"
        "\tchar buffer[256];\n"
        "\tint ret = 0;\n\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n"
        "#endif\n",
        "reboot.c: sys_reboot hook",
    )


def patch_stat(root: Path) -> None:
    p = root / "fs/stat.c"

    # extern declarations right after newlstat
    edit(
        p,
        "SYSCALL_DEFINE2(newlstat, const char __user *, filename,\n"
        "\t\tstruct stat __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "\terror = vfs_lstat(filename, &stat);\n"
        "\tif (error)\n"
        "\t\treturn error;\n"
        "\n"
        "\treturn cp_new_stat(&stat, statbuf);\n"
        "}\n",
        "SYSCALL_DEFINE2(newlstat, const char __user *, filename,\n"
        "\t\tstruct stat __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "\terror = vfs_lstat(filename, &stat);\n"
        "\tif (error)\n"
        "\t\treturn error;\n"
        "\n"
        "\treturn cp_new_stat(&stat, statbuf);\n"
        "}\n\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "__attribute__((hot))\n"
        "extern int ksu_handle_stat(int *dfd, const char __user **filename_user,\n"
        "\t\t\t\tint *flags);\n"
        "extern void ksu_handle_newfstat_ret(unsigned int *fd,\n"
        "\t\t\t\tstruct stat __user **statbuf_ptr);\n"
        "extern void ksu_handle_fstat64_ret(unsigned long *fd,\n"
        "\t\t\t\tstruct stat64 __user **statbuf_ptr);\n"
        "#endif\n",
        "stat.c: extern stat hooks",
    )

    # newfstatat entry hook
    edit(
        p,
        "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,\n"
        "\t\tstruct stat __user *, statbuf, int, flag)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "\terror = vfs_fstatat(dfd, filename, &stat, flag);\n",
        "SYSCALL_DEFINE4(newfstatat, int, dfd, const char __user *, filename,\n"
        "\t\tstruct stat __user *, statbuf, int, flag)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_stat(&dfd, &filename, &flag);\n"
        "#endif\n"
        "\terror = vfs_fstatat(dfd, filename, &stat, flag);\n",
        "stat.c: ksu_handle_stat in newfstatat",
    )

    # fstatat64 entry hook
    edit(
        p,
        "SYSCALL_DEFINE4(fstatat64, int, dfd, const char __user *, filename,\n"
        "\t\tstruct stat64 __user *, statbuf, int, flag)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "\terror = vfs_fstatat(dfd, filename, &stat, flag);\n",
        "SYSCALL_DEFINE4(fstatat64, int, dfd, const char __user *, filename,\n"
        "\t\tstruct stat64 __user *, statbuf, int, flag)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error;\n"
        "\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_stat(&dfd, &filename, &flag);\n"
        "#endif\n"
        "\terror = vfs_fstatat(dfd, filename, &stat, flag);\n",
        "stat.c: ksu_handle_stat in fstatat64",
    )

    # newfstat return hook
    edit(
        p,
        "SYSCALL_DEFINE2(newfstat, unsigned int, fd, struct stat __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error = vfs_fstat(fd, &stat);\n"
        "\n"
        "\tif (!error)\n"
        "\t\terror = cp_new_stat(&stat, statbuf);\n"
        "\n"
        "\treturn error;\n"
        "}\n",
        "SYSCALL_DEFINE2(newfstat, unsigned int, fd, struct stat __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error = vfs_fstat(fd, &stat);\n"
        "\n"
        "\tif (!error)\n"
        "\t\terror = cp_new_stat(&stat, statbuf);\n"
        "\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_newfstat_ret(&fd, &statbuf);\n"
        "#endif\n"
        "\treturn error;\n"
        "}\n",
        "stat.c: ksu_handle_newfstat_ret in newfstat",
    )

    # fstat64 return hook
    edit(
        p,
        "SYSCALL_DEFINE2(fstat64, unsigned long, fd, struct stat64 __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error = vfs_fstat(fd, &stat);\n"
        "\n"
        "\tif (!error)\n"
        "\t\terror = cp_new_stat64(&stat, statbuf);\n"
        "\n"
        "\treturn error;\n"
        "}\n",
        "SYSCALL_DEFINE2(fstat64, unsigned long, fd, struct stat64 __user *, statbuf)\n"
        "{\n"
        "\tstruct kstat stat;\n"
        "\tint error = vfs_fstat(fd, &stat);\n"
        "\n"
        "\tif (!error)\n"
        "\t\terror = cp_new_stat64(&stat, statbuf);\n"
        "\n"
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_fstat64_ret(&fd, &statbuf);\n"
        "#endif\n"
        "\treturn error;\n"
        "}\n",
        "stat.c: ksu_handle_fstat64_ret in fstat64",
    )


def verify(root: Path) -> None:
    required = {
        "fs/exec.c": ["ksu_handle_execveat", "ksu_handle_post_execveat"],
        "fs/open.c": ["ksu_handle_faccessat"],
        "kernel/reboot.c": ["ksu_handle_sys_reboot"],
        "fs/stat.c": [
            "ksu_handle_stat",
            "ksu_handle_newfstat_ret",
            "ksu_handle_fstat64_ret",
        ],
    }
    missing = []
    for rel, needles in required.items():
        text = (root / rel).read_text(encoding="utf-8")
        for n in needles:
            if n not in text:
                missing.append(f"{rel}: {n}")
    if missing:
        print("MISSING HOOKS:")
        for m in missing:
            print("  " + m)
        raise PatchError("hook verification failed")


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    print(f"patching kernel tree at {root.resolve()}")
    patch_exec(root)
    patch_open(root)
    patch_reboot(root)
    patch_stat(root)
    verify(root)
    print("ALL BakaSU manual hooks applied and verified.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except PatchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
