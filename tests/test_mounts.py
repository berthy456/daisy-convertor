"""Reading the folders this machine mounted a disk under, and mounting one it left out."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from daisy2telmi import mounts


def _table(tmp_path: Path, *lines: str) -> Path:
    table = tmp_path / "mounts"
    table.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return table


def test_a_disk_mounted_two_deep_is_a_mount_root(tmp_path: Path, monkeypatch) -> None:
    """Debian mounts a removable disk at `/media/<user>/<label>`. Walking one folder
    down from `/media` finds the user's own name, so the disk is never looked at."""
    monkeypatch.setattr(
        mounts,
        "MOUNT_TABLE",
        _table(
            tmp_path,
            "tmpfs /run tmpfs rw,nosuid 0 0",
            "/dev/sda1 / ext4 rw,relatime 0 0",
            "/dev/sr0 /cdrom iso9660 ro 0 0",
            "/dev/sdc1 /media/fred/FLAM vfat rw,relatime,fmask=0022 0 0",
        ),
    )
    assert mounts.table_roots() == [Path("/cdrom"), Path("/media/fred/FLAM")]


def test_a_space_in_a_mount_point_is_read_back(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mounts, "MOUNT_TABLE", _table(tmp_path, r"/dev/sdb1 /media/fred/My\040Flam vfat rw 0 0"))
    assert mounts.table_roots() == [Path("/media/fred/My Flam")]


def test_a_machine_with_no_mount_table_gives_no_roots(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(mounts, "MOUNT_TABLE", tmp_path / "absent")
    assert mounts.table_roots() == []


def _done(stdout: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["fake"], code, stdout, "")


def test_lsblk_rows_are_read_for_unmounted_fat_partitions(monkeypatch) -> None:
    """A mounted partition, an internal disk and an ext4 stick all stand out."""
    monkeypatch.setattr(
        mounts,
        "_run",
        lambda *argv: _done(
            "sda part 0 ext4 \n"
            "sda1 part 0 ext4 /\n"
            "sdb disk 1  \n"
            "sdb1 part 1 vfat \n"
            "sdb2 part 1 ext4 \n"
            "sdc1 part 1 vfat /media/fred/FLAM\n"
            "loop0 loop 0 squashfs /tmp/.mount_daisy\n"
        ),
    )
    assert mounts.unmounted_removables() == ["/dev/sdb1"]


def test_a_mounted_point_with_a_space_stands_as_one_field(monkeypatch) -> None:
    monkeypatch.setattr(mounts, "_run", lambda *argv: _done("sdb1 part 1 vfat /media/fred/My Flam\n"))
    assert mounts.unmounted_removables() == []


def test_auto_mount_asks_udisks_for_each_card(monkeypatch) -> None:
    monkeypatch.setattr(mounts.sys, "platform", "linux")
    monkeypatch.setattr(mounts, "unmounted_removables", lambda: ["/dev/sdb1", "/dev/sdc1"])

    def fake_run(*argv: str) -> subprocess.CompletedProcess[str]:
        if argv[1] == "mount" and argv[-1] == "/dev/sdc1":
            return _done("", 1)
        return _done("Mounted /dev/sdb1 at /media/fred/FLAM.\n")

    monkeypatch.setattr(mounts, "_run", fake_run)
    unmounted: list[str] = []
    monkeypatch.setattr(mounts, "auto_unmount", lambda device: unmounted.append(device))
    assert mounts.auto_mount() == [("/dev/sdb1", Path("/media/fred/FLAM"))]


def test_auto_mount_leaves_other_machines_alone(monkeypatch) -> None:
    monkeypatch.setattr(mounts.sys, "platform", "darwin")
    monkeypatch.setattr(mounts, "unmounted_removables", lambda: ["/dev/disk2"])
    assert mounts.auto_mount() == []


def test_a_missing_udisksctl_is_said_and_not_retried(monkeypatch) -> None:
    monkeypatch.setattr(mounts.sys, "platform", "linux")
    monkeypatch.setattr(mounts, "unmounted_removables", lambda: ["/dev/sdb1", "/dev/sdc1"])
    monkeypatch.setattr(mounts, "_run", lambda *argv: None)
    assert mounts.auto_mount() == []


def test_the_machine_s_helper_is_started_without_our_own_libraries(monkeypatch) -> None:
    """The AppImage carries ffmpeg's whole closure - `libglib-2.0.so.0.5600.0` among
    its 396 libraries - and its runtime puts that folder on `LD_LIBRARY_PATH` for the
    whole process. Debian 13's `udisksctl` then resolves `libudisks2`'s glib against
    our 2.56 copy and answers `undefined symbol: g_once_init_leave_pointer`, a symbol
    its own glib has, so no card mounts."""
    seen: dict[str, object] = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        seen["env"] = kwargs["env"]
        return _done("Mounted /dev/sdb1 at /media/fred/FLAM.\n")

    monkeypatch.setattr(mounts.subprocess, "run", fake_run)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_daisyXXXX/usr/lib")
    monkeypatch.setenv("LD_PRELOAD", "/tmp/.mount_daisyXXXX/usr/lib/libfuse.so.2")
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/tmp/daisy/dist")
    assert mounts._run(mounts.UDISKS, "mount", "-b", "/dev/sdb1") is not None
    assert seen["argv"] == ["udisksctl", "mount", "-b", "/dev/sdb1"]
    env = seen["env"]
    assert isinstance(env, dict)
    for name in ("LD_LIBRARY_PATH", "LD_PRELOAD", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH"):
        assert name not in env, f"{name} was handed to a helper of the machine's own"
    assert env["PATH"] == os.environ["PATH"], "the helper still needs the machine's PATH"


def test_the_flam_keeps_its_card_and_puts_the_other_back(monkeypatch, tmp_path: Path) -> None:
    from daisy2telmi import flam_device

    flam, other = tmp_path / "flam", tmp_path / "other"
    flam.mkdir()
    other.mkdir()
    (flam / flam_device.MDF_FILE).write_bytes(b"\x01\x00")
    monkeypatch.setattr(flam_device.mounts, "auto_mount", lambda: [("/dev/sdb1", flam), ("/dev/sdc1", other)])
    unmounted: list[str] = []
    monkeypatch.setattr(flam_device.mounts, "auto_unmount", lambda device: unmounted.append(device))
    assert flam_device.auto_mount() == [flam]
    assert unmounted == ["/dev/sdc1"]
