"""Reading the folders this machine mounted a disk under."""

from __future__ import annotations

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
