"""Build the optional Win98 MiniGL driver for Quake III Local Play."""
from pathlib import Path
import re
import subprocess
import tempfile


CC = "i686-w64-mingw32-gcc"
DLL = "RBQ3GL.DLL"
# Standalone drivers expose the pixel format functions with a wgl prefix.
GDI = {"wglChoosePixelFormat", "wglDescribePixelFormat", "wglGetPixelFormat",
       "wglSetPixelFormat"}
WRAPPED = {"glViewport", "glScissor", "glOrtho", "glVertexPointer", "glDrawElements", "wglSwapBuffers"}


def exports(symbols):
    """Map the MinGW OpenGL 1.1 import library to undecorated Win32 exports."""
    names = {}
    for line in symbols.splitlines():
        match = re.fullmatch(r"[0-9a-fA-F]+ T _(w?gl[A-Z]\w*)@(\d+)", line)
        if not match:
            continue
        name, size = match.groups()
        if name in {"glDebugEntry", "wglGetDefaultProcAddress", "wglSwapMultipleBuffers",
                    "wglUseFontOutlinesW", "wglUseFontBitmapsW"}:
            continue
        target = name
        if name in GDI:
            target = name[3:]
        elif name in WRAPPED:
            target = "rb" + name.split("gl", 1)[1]
        names[name] = f"{target}@{size}"
    gl_count = sum(name.startswith("gl") for name in names)
    if gl_count != 336 or len(names) - gl_count != 21 or not (WRAPPED | GDI) <= names.keys():
        raise ValueError("Expected 336 OpenGL and 21 WGL exports from MinGW")
    return "EXPORTS\n" + "".join(f"{name}={names[name]}\n" for name in sorted(names))


def build():
    lib = subprocess.check_output([CC, "-print-file-name=libopengl32.a"], text=True).strip()
    symbols = subprocess.check_output(["i686-w64-mingw32-nm", lib], text=True)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / DLL
        definition = out.with_suffix(".def")
        definition.write_text(exports(symbols), encoding="ascii")
        subprocess.run([
            CC, "-march=i586", "-Os", "-Wall", "-Wextra", "-Werror", "-nostdlib", "-mwindows",
            "-shared", "-s", "-Wl,--entry,_start@12,--major-subsystem-version,4,"
            "--minor-subsystem-version,0,--no-insert-timestamp", "-o", DLL,
            Path(__file__).resolve().with_name("rbq3gl.c"), definition.name,
            "-lopengl32", "-lgdi32", "-luser32", "-lkernel32", "-lgcc",
        ], cwd=tmp, check=True)
        return out.read_bytes()
