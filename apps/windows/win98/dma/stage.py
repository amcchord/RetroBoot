"""Stage first-boot IDE DMA on a fresh copy of a known Windows 98 SE factory disk."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


# config.json, disk.img. Only unbooted, matching pairs can use the unattended
# path. Existing installations must go through Device Manager or RBDMA.EXE.
FACTORY = {
    "win-98-base-v3": (
        "1676d3bc608f691d0dd11fd56cf288913284d1cd22728ab6776a4a1340ec4787",
        "544f3c162609921cf8c75cba77ab2373c9e2f96318e2f60b9fb0dd0e17034d9a"),
    "win-98-deluxe-v6": (
        "46150de3d0e6d06648796d67b7bc6f53fbcbafeff277153fa54a0dad4b6a78a0",
        "3df8885d02803623872b9acefd08bab9bebf8dcf24c708daf5e9200cb8f45257"),
    "win-98-mega-deluxe-v2": (
        "ac47f263a589c8650fc6fc17caa3a764f7e6b43ba7ffd5719f02c9c5ccc4b08e",
        "6da3530f13be0b924344ea8adfb7b4eb7fb9ae336d28e24db755602bf7639ed2"),
    "win-98-deluxe-v7": (
        "5817ef51ddb6efa6a88f2aa8f077d7cd23aa5cb0c2bc5f49c6c662aeaad3b792",
        "9ee3455eccad25285502de0b21188f35ae8ee53c8a64e07b3cf431605c7578d8"),
    "win-98-mega-deluxe-v3": (
        "6a4ae1aa6e5e74dbff3c7ff0f60ed3d104bbc4b8a3cb08c520708fae29224dce",
        "89455f1d76f5c983d71435344971d3cb138ffb02cade79c9120ef4f446e987ba"),
    "win-98-deluxe-v8": (
        "c95414cff4dadfebd3969499de505195b15faf162a16485a9fd1e0dcf3dcc121",
        "88299ec7078f1460578c4b08d6972860f03ca1ca72acb3fbacde8f9150cdcf7f"),
    "win-98-mega-deluxe-v4": (
        "6f05346898e59f8cf314f42864f54c9e0c51157604ac5de9f41c69b8075fc0a9",
        "20dbc633b762453a8e6ae5dd517aad22030a64b6e360bdc76c67f851dee031a1"),
}

# All pinned factories have the same AUTOEXEC_BASE_TEXT, in DOS format.
# Its one-shot REGEDIT /L /R import runs before Windows loads ESDI_506.
AUTOEXEC_SHA = "cbf551f7186edea5be3548226166279072faa000692d9c1ef8ce4871f8bfa7df"
PRE_REG = (b"REGEDIT4\r\n\r\n"
           br"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\hdc\0001]"
           b'\r\n"IDEDMADRIVE0"=hex:01\r\n\r\n')


def first_boot(new_id):
    # The stock GTA2 release treats even a zero skip_audio DWORD as
    # enabled. Remove only that debug flag on the known game editions.
    if new_id.startswith(("win-98-deluxe-v", "win-98-mega-deluxe-v")):
        return (PRE_REG + br"[HKEY_LOCAL_MACHINE\SOFTWARE\DMA Design Ltd\GTA2\Debug]"
                b'\r\n"skip_audio"=-\r\n\r\n')
    return PRE_REG


def prepare_config(raw, new_id):
    config = json.loads(raw)
    parent = config.get("id") if isinstance(config, dict) else None
    if not isinstance(parent, str) or parent not in FACTORY or \
            hashlib.sha256(raw).hexdigest() != FACTORY[parent][0]:
        raise ValueError("Unknown Windows 98 SE factory configuration")
    family, version = parent.rsplit("-v", 1)
    match = re.fullmatch(re.escape(family) + r"-v([1-9][0-9]*)", new_id)
    if not match or int(match[1]) <= int(version) or new_id in FACTORY:
        raise ValueError("Supply a new version of the same edition")
    config["id"] = new_id
    return (json.dumps(config, indent=2) + "\n").encode(), FACTORY[parent][1]


def stage(source, output, faketime, new_id):
    config, expected_disk = prepare_config((source / "config.json").read_bytes(), new_id)
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Output must be outside the source directory")
    env = dict(os.environ, LD_PRELOAD=str(faketime.resolve(strict=True)), LC_ALL="C",
               TZ="UTC", FAKETIME="1999-12-01 12:00:00")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        disk = Path(temp) / "disk.img"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                        source / "disk.img", disk], check=True)
        disk.chmod(0o600)
        # Verify the copy before handing it to mtools.
        digest = hashlib.sha256()
        with disk.open("rb") as stream:
            for block in iter(lambda: stream.read(4 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != expected_disk:
            raise ValueError("Expected the unbooted factory disk matching config.json")

        def fat(command, *args, data=None):
            return subprocess.check_output([command, "-i", str(disk) + "@@1048576", *args],
                                           env=env, input=data)

        if hashlib.sha256(fat("mtype", "::/AUTOEXEC.BAT")).hexdigest() != AUTOEXEC_SHA:
            raise ValueError("Expected the Windows 98 one-shot registry import")
        fat("mmd", "::/RBQA")
        target = "::/RBQA/PRE.REG"
        registry = first_boot(new_id)
        fat("mcopy", "-D", "s", "-", target, data=registry)
        if fat("mtype", target) != registry:
            raise ValueError("Registry import failed readback")
        output.mkdir(mode=0o700)
        (output / "config.json").write_bytes(config)
        os.link(disk, output / "disk.img")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "faketime"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--id", required=True, dest="new_id")
    stage(**vars(parser.parse_args()))
