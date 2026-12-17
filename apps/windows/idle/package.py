"""Package the Windows 3.11 driver for individual transfer or a second IDE disk."""

import hashlib
import os
from pathlib import Path
import struct
import subprocess
import zipfile

from stage import verified_driver


def package():
    driver = Path("RBIDLE.386")
    contents = verified_driver(driver)
    instructions = Path("README.TXT")
    text = Path(__file__).with_name("install.txt").read_text("ascii")
    instructions.write_bytes(text.replace("\n", "\r\n").encode("ascii"))
    disk = Path("RBIDLE.img")
    # 32 cylinders, 16 heads, 63 sectors. Same geometry as the wheel transfer disk.
    with disk.open("xb") as f:
        f.truncate(32 * 16 * 63 * 512)
        f.seek(446)
        f.write(struct.pack("<8BII", 0, 1, 1, 0, 6, 15, 63, 31, 63, 32193))
        f.seek(510)
        f.write(b"\x55\xaa")
    drive = f"{disk}@@32256"
    env = dict(os.environ, TZ="UTC", MTOOLSRC="/dev/null", LD_PRELOAD=os.environ["FAKETIME_LIB"],
               FAKETIME="2026-12-16 00:00:00")
    subprocess.run(["mformat", "-i", drive, "-T", "32193", "-h", "16", "-s", "63",
                    "-H", "63", "-c", "2", "-N", "732", "-v", "RBIDLE", "::"], check=True, env=env)
    subprocess.run(["mcopy", "-i", drive, driver, instructions, "::"], check=True, env=env)
    if subprocess.check_output(["mtype", "-i", drive, "::RBIDLE.386"], env=env) != contents:
        raise ValueError("Transfer disk verification failed")
    files = [driver, instructions, disk]
    sums = Path("SHA256SUMS")
    sums.write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p}\n" for p in files))
    with zipfile.ZipFile("RetroBoot-Idle.zip", "x") as archive:
        for path in [*files, sums]:
            info = zipfile.ZipInfo(path.name, date_time=(2026, 12, 16, 0, 0, 0))
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    package()
