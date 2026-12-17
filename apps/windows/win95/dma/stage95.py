"""Build a fresh, versioned Windows 95 factory copy with first-boot IDE DMA.

Run on Linux with GNU cp, mtools and libfaketime. Keep the source for rollback.
An installed system can change DMA in Device Manager, Disk drives, Settings.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


# (config.json digest, disk.img digest, output ID). The Base ID must remain
# in hostd's WIN95_NETWORK_FIRST to preserve the factory PCI enumeration.
FACTORY = {
    "win-95-base-v3": (
        "a81206b2f3235aa5972b6eb6bcd7539c63e306b943bbe1dbce15af51c4ee0236",
        "deff9f1d469255536d1a5c2e540cb6eb59718fc69cb1360a962e925c535a045e",
        "win-95-base-v4",
    ),
    "win-95-deluxe-v4": (
        "390e383e387801c9e4f7cc8241cc24bcf069c8e1a0468277130f07ff69a1f93f",
        "da70805536e31071312a8582f8d824724ecbd69304c55fbc1d6decaecc412991",
        "win-95-deluxe-v5",
    ),
}
AUTOEXEC_SHA = "4f2da3d214693449f23274262dfff793b21c0d29256e81049a9fe18f85f22d70"

# Both 95 factories enumerate the PIIX3 primary channel at 0003. Windows
# sets DMACurrentlyUsed itself after ESDI_506.pdr negotiates the transfer.
POLICY = (
    b"REGEDIT4\r\n\r\n"
    br"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\hdc\0003]"
    b'\r\n"IDEDMADRIVE0"=hex:01\r\n\r\n'
)


def startup(original):
    if hashlib.sha256(original).hexdigest() != AUTOEXEC_SHA:
        raise ValueError("Unexpected Windows 95 AUTOEXEC.BAT")
    first, rest = original.split(b"\r\n", 1)
    # Run the stock BLASTER and DOSIDLE lines even on this first boot. MOVE is
    # last so COMMAND.COM never needs another command from the replaced file.
    return b"\r\n".join((
        first,
        br"IF EXIST C:\RB95DMA.REG C:\WINDOWS\REGEDIT.EXE "
        br"/L:C:\WINDOWS\SYSTEM.DAT /R:C:\WINDOWS\USER.DAT C:\RB95DMA.REG",
        br"IF EXIST C:\RB95DMA.REG DEL C:\RB95DMA.REG",
        rest.rstrip(b"\r\n"),
        br"IF EXIST C:\RB95DMA.SAV C:\WINDOWS\COMMAND\MOVE.EXE "
        br"/Y C:\RB95DMA.SAV C:\AUTOEXEC.BAT > NUL",
        b"",
    ))


def stage(source, output, faketime):
    source = source.resolve(strict=True)
    if output.resolve().is_relative_to(source):
        raise ValueError("Use an output directory outside the factory source")
    raw = (source / "config.json").read_bytes()
    config = json.loads(raw)
    pins = FACTORY.get(config.get("id"))
    if not pins or hashlib.sha256(raw).hexdigest() != pins[0]:
        raise ValueError("Unknown Windows 95 factory configuration")
    config["id"] = pins[2]
    if config["id"] == "win-95-base-v4":
        config["minimumAppVersion"] = "7.5.0"
    env = dict(os.environ, LD_PRELOAD=str(faketime.resolve(strict=True)),
               LC_ALL="C", TZ="UTC", FAKETIME="1999-12-01 12:00:00", MTOOLSRC="/dev/null")
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        disk = Path(tmp) / "disk.img"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--",
                        source / "disk.img", disk], check=True)
        disk.chmod(0o600)
        digest = hashlib.sha256()
        with disk.open("rb") as stream:
            for block in iter(lambda: stream.read(4 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != pins[1]:
            raise ValueError("Expected the matching unbooted Windows 95 factory disk")

        def fat(command, *args, data=None):
            return subprocess.check_output(
                [command, "-i", str(disk) + "@@1048576", *args], env=env, input=data)

        original = fat("mtype", "::/AUTOEXEC.BAT")
        once = startup(original)
        for name, data in (("RB95DMA.SAV", original), ("RB95DMA.REG", POLICY),
                           ("AUTOEXEC.BAT", once)):
            path = "::/" + name
            flags = ("-o",) if name == "AUTOEXEC.BAT" else ("-D", "s")
            fat("mcopy", *flags, "-", path, data=data)
            if fat("mtype", path) != data:
                raise ValueError(f"Failed Windows 95 readback of {name}")
        (output / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        os.link(disk, output / "disk.img")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "output", "faketime"):
        parser.add_argument(arg, type=Path)
    stage(**vars(parser.parse_args()))
