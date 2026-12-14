"""Guest-isolated SMB1/CIFS server sharing RetroBoot's Shared Folder with Windows guests.

Only binds on loopback (``127.0.0.1``) on an ephemeral or configured high port
forwarded exclusively to the running QEMU user-mode SLIRP instance via
``guestfwd=tcp:10.0.2.4:445-tcp:127.0.0.1:<port>`` (and port 139 for NetBIOS
over TCP in Windows 3.11 / 95).  Matching ``guestnet`` isolation, no LAN or
external interface is ever bound, and path resolution prevents directory
traversal, symlink escapes, and NTFS stream tricks.
"""
from __future__ import annotations

import asyncio
import fnmatch
import ipaddress
import logging
import os
import shutil
import stat
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("retroboot.win_share")

SMB_MAGIC = b"\xffSMB"
DEFAULT_SHARE_NAME = "RETROBOOT"
MAX_FRAME_BYTES = 2 * 1024 * 1024

# SMB1 commands
CMD_CREATE_DIRECTORY = 0x00
CMD_DELETE_DIRECTORY = 0x01
CMD_OPEN = 0x02
CMD_CLOSE = 0x04
CMD_FLUSH = 0x05
CMD_DELETE = 0x06
CMD_RENAME = 0x07
CMD_QUERY_INFORMATION = 0x08
CMD_SET_INFORMATION = 0x09
CMD_READ = 0x0A
CMD_WRITE = 0x0B
CMD_CHECK_DIRECTORY = 0x10
CMD_QUERY_INFORMATION2 = 0x23
CMD_TRANSACTION = 0x25
CMD_ECHO = 0x2B
CMD_OPEN_ANDX = 0x2D
CMD_READ_ANDX = 0x2E
CMD_WRITE_ANDX = 0x2F
CMD_TRANSACTION2 = 0x32
CMD_FIND_CLOSE2 = 0x34
CMD_TREE_CONNECT = 0x70
CMD_TREE_DISCONNECT = 0x71
CMD_NEGOTIATE = 0x72
CMD_SESSION_SETUP_ANDX = 0x73
CMD_LOGOFF_ANDX = 0x74
CMD_TREE_CONNECT_ANDX = 0x75
CMD_SEARCH = 0x81
CMD_NT_CREATE_ANDX = 0xA2

# TRANS2 subcommands
T2_FIND_FIRST2 = 0x0001
T2_FIND_NEXT2 = 0x0002
T2_QUERY_FS_INFO = 0x0003
T2_QUERY_PATH_INFO = 0x0005
T2_SET_PATH_INFO = 0x0006
T2_QUERY_FILE_INFO = 0x0007
T2_SET_FILE_INFO = 0x0008

# NTSTATUS codes (when FLAGS2_NT_STATUS set or standard 32-bit status)
STATUS_SUCCESS = 0x00000000
STATUS_NO_MORE_FILES = 0x80000006
STATUS_NOT_IMPLEMENTED = 0xC0000002
STATUS_INVALID_HANDLE = 0xC0000008
STATUS_INVALID_PARAMETER = 0xC000000D
STATUS_NO_SUCH_FILE = 0xC000000F
DOS_ERR_NO_FILES = 0x00120001  # ERRDOS/ERRnofiles (<BBH: class=1, res=0, err=18)
STATUS_ACCESS_DENIED = 0xC0000022
STATUS_OBJECT_NAME_INVALID = 0xC0000033
STATUS_OBJECT_NAME_NOT_FOUND = 0xC0000034
STATUS_OBJECT_NAME_COLLISION = 0xC0000035
STATUS_OBJECT_PATH_NOT_FOUND = 0xC000003A
STATUS_BAD_NETWORK_NAME = 0xC00000CC
STATUS_NOT_A_DIRECTORY = 0xC0000103
STATUS_DIRECTORY_NOT_EMPTY = 0xC0000101

FLAGS_REPLY = 0x80
FLAGS2_LONG_NAMES = 0x0001
FLAGS2_NT_STATUS = 0x4000
FLAGS2_UNICODE = 0x8000

ATTR_READONLY = 0x01
ATTR_DIRECTORY = 0x10
ATTR_ARCHIVE = 0x20
ATTR_NORMAL = 0x80

FILETIME_EPOCH_DIFF = 116444736000000000


def _to_filetime(ts: float) -> int:
    return max(0, int(ts * 10_000_000) + FILETIME_EPOCH_DIFF)


def _to_dos_datetime(ts: float) -> tuple[int, int]:
    tm = time.localtime(ts)
    yr = max(1980, min(2107, tm.tm_year))
    dtime = ((tm.tm_hour & 0x1F) << 11) | ((tm.tm_min & 0x3F) << 5) | ((tm.tm_sec // 2) & 0x1F)
    ddate = (((yr - 1980) & 0x7F) << 9) | ((tm.tm_mon & 0x0F) << 5) | (tm.tm_mday & 0x1F)
    return dtime, ddate


def _dos_8_3(name: str) -> bytes:
    """Best-effort uppercase 8.3 ASCII name (11 space-padded bytes for SMB_COM_SEARCH)."""
    base, dot, ext = name.upper().partition(".")
    b = "".join(c for c in base if c.isalnum() or c in "_-$~")[:8] or "FILE"
    e = "".join(c for c in ext if c.isalnum() or c in "_-$~")[:3]
    return (b.ljust(8) + e.ljust(3)).encode("ascii", "replace")[:11]


def _encode_str(text: str, unicode_flag: bool) -> bytes:
    if unicode_flag:
        return (text + "\x00").encode("utf-16-le")
    return (text + "\x00").encode("latin-1", "replace")


def _read_smb_str(buf: bytes, offset: int, unicode_flag: bool) -> tuple[str, int]:
    if unicode_flag:
        end = offset
        while end + 1 < len(buf):
            if buf[end] == 0 and buf[end + 1] == 0:
                val = buf[offset:end].decode("utf-16-le", "replace")
                return val, end + 2
            end += 2
        return buf[offset:].decode("utf-16-le", "replace"), len(buf)
    nul = buf.find(b"\x00", offset)
    if nul == -1:
        return buf[offset:].decode("latin-1", "replace"), len(buf)
    return buf[offset:nul].decode("latin-1", "replace"), nul + 1


_DOS_WILDCARDS = str.maketrans({">": "?", "<": "*", '"': "."})


def _match_pattern(name: str, pattern: str) -> bool:
    pat = (pattern or "*").translate(_DOS_WILDCARDS)
    if pat in ("*", "*.*", "????????.???"):
        return True
    nl, pl = name.lower(), pat.lower()
    if pl.endswith(".") and "." not in nl:
        return fnmatch.fnmatchcase(nl, pl[:-1])
    return fnmatch.fnmatchcase(nl, pl)


def _safe_volume_name(name: str | None) -> str:
    clean = "".join(c for c in str(name or DEFAULT_SHARE_NAME) if c.isalnum() or c in " _-")[:16].strip()
    return clean or DEFAULT_SHARE_NAME


class SharePathError(Exception):
    def __init__(self, status: int, message: str = ""):
        super().__init__(message)
        self.status = status


@dataclass
class OpenFile:
    fid: int
    path: Path
    is_dir: bool
    fd: int | None = None
    delete_on_close: bool = False


@dataclass
class SearchHandle:
    sid: int
    entries: list[Path]
    index: int = 0


@dataclass
class SessionState:
    uid: int = 1
    next_fid: int = 1
    next_sid: int = 1
    tids: dict[int, str] = field(default_factory=dict)  # tid -> "share" | "ipc"
    files: dict[int, OpenFile] = field(default_factory=dict)
    searches: dict[int, SearchHandle] = field(default_factory=dict)

    def close_all(self) -> None:
        for of in self.files.values():
            if of.fd is not None:
                try:
                    os.close(of.fd)
                except OSError:
                    pass
        self.files.clear()
        self.searches.clear()


class WinShareServer:
    """Pure-Python SMB1 file server sharing a single root directory strictly on loopback."""

    def __init__(self, share_dir: Path | str, *, share_name: str = DEFAULT_SHARE_NAME,
                 bind_host: str = "127.0.0.1", port: int = 0, read_only: bool = False):
        try:
            addr = ipaddress.ip_address(bind_host)
        except ValueError as exc:
            raise ValueError(f"Invalid loopback bind address {bind_host!r}") from exc
        if not addr.is_loopback:
            raise ValueError(f"win_share must bind strictly to loopback, got {bind_host!r}")
        self.bind_host = str(addr)
        self.requested_port = int(port)
        self.share_dir = Path(share_dir)
        self.share_name = _safe_volume_name(share_name)
        self.read_only = bool(read_only)
        self._server: asyncio.AbstractServer | None = None
        self._clients: set[asyncio.Task] = set()

    @property
    def running(self) -> bool:
        return self._server is not None and self._server.is_serving()

    @property
    def port(self) -> int | None:
        if self._server is None or not self._server.sockets:
            return None
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self) -> int:
        if self.running and self.port is not None:
            return self.port
        self.share_dir.mkdir(parents=True, exist_ok=True)
        self._server = await asyncio.start_server(
            self._accept_client,
            host=self.bind_host,
            port=self.requested_port,
        )
        p = self.port
        log.info("win_share listening on %s:%s for %s (\\\\%s\\%s)",
                 self.bind_host, p, self.share_dir, "10.0.2.4", self.share_name)
        assert p is not None
        return p

    async def stop(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            srv.close()
        for t in list(self._clients):
            t.cancel()
        if self._clients:
            await asyncio.gather(*self._clients, return_exceptions=True)
        self._clients.clear()
        if srv is not None:
            try:
                await asyncio.wait_for(srv.wait_closed(), timeout=2.0)
            except Exception:
                pass

    def _root_real(self) -> Path:
        return self.share_dir.resolve()

    def resolve_path(self, smb_path: str, *, allow_nonexistent: bool = False) -> Path:
        """Resolve an SMB path safely inside ``self.share_dir`` (no traversal or symlinks)."""
        raw = str(smb_path or "").replace("\\", "/")
        if "\x00" in raw or ":" in raw:
            raise SharePathError(STATUS_OBJECT_NAME_INVALID, "Invalid path characters")
        parts = [p for p in raw.split("/") if p and p != "."]
        for p in parts:
            if p == ".." or p.startswith("._") or p == ".DS_Store":
                raise SharePathError(STATUS_OBJECT_NAME_INVALID, "Disallowed path component")
        root = self._root_real()
        cur = root
        for idx, p in enumerate(parts):
            # Windows opens a user-typed name with arbitrary casing. Prefer an
            # exact match and refuse ambiguous aliases on case-sensitive hosts.
            if not (cur / p).exists() and cur.is_dir():
                matches = [entry.name for entry in cur.iterdir()
                           if entry.name.casefold() == p.casefold()]
                if len(matches) > 1:
                    raise SharePathError(STATUS_OBJECT_NAME_COLLISION)
                if matches:
                    p = matches[0]
                    if p == ".DS_Store":
                        raise SharePathError(STATUS_OBJECT_NAME_INVALID)
            cur = cur / p
            if cur.is_symlink():
                raise SharePathError(STATUS_ACCESS_DENIED, "Symlinks are not exposed")
            if idx < len(parts) - 1 and not cur.exists():
                raise SharePathError(STATUS_OBJECT_PATH_NOT_FOUND, "Parent directory missing")
            if cur.exists():
                real_cur = cur.resolve()
                if real_cur != root and not real_cur.is_relative_to(root):
                    raise SharePathError(STATUS_ACCESS_DENIED, "Path escapes share root")
        if not allow_nonexistent and not cur.exists():
            raise SharePathError(STATUS_OBJECT_NAME_NOT_FOUND, "Object not found")
        return cur

    def _attrs(self, p: Path, st_res: os.stat_result | None = None) -> int:
        sr = st_res or p.stat()
        if stat.S_ISDIR(sr.st_mode):
            return ATTR_DIRECTORY
        a = ATTR_ARCHIVE
        if self.read_only or not (sr.st_mode & stat.S_IWUSR):
            a |= ATTR_READONLY
        return a

    def _list_dir(self, directory: Path, pattern: str) -> list[Path]:
        if not directory.is_dir():
            return []
        out: list[Path] = []
        root = self._root_real()
        try:
            items = sorted(directory.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            return []
        for child in items:
            if child.name.startswith("._") or child.name == ".DS_Store" or child.is_symlink():
                continue
            try:
                rc = child.resolve()
            except OSError:
                continue
            if rc != root and not rc.is_relative_to(root):
                continue
            if _match_pattern(child.name, pattern):
                out.append(child)
        return out

    async def _accept_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._clients.add(task)
        state = SessionState()
        try:
            while True:
                hdr4 = await reader.readexactly(4)
                msg_type = hdr4[0]
                length = ((hdr4[1] & 0x01 if msg_type != 0 else hdr4[1]) << 16) | (hdr4[2] << 8) | hdr4[3]
                if msg_type == 0x81:
                    # NetBIOS Session Request: consume body, reply Positive Session Response
                    if length > 0:
                        if length > MAX_FRAME_BYTES:
                            break
                        await reader.readexactly(length)
                    writer.write(b"\x82\x00\x00\x00")
                    await writer.drain()
                    continue
                if msg_type == 0x85:
                    # NetBIOS Session Keepalive
                    continue
                if msg_type != 0x00 or length < 32 or length > MAX_FRAME_BYTES:
                    break
                pkt = await reader.readexactly(length)
                if pkt[:4] != SMB_MAGIC:
                    break
                resp = await asyncio.to_thread(self._handle_packet, state, pkt)
                if resp is not None:
                    frame = struct.pack(">I", len(resp) & 0xFFFFFF) + resp
                    writer.write(frame)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError, OSError):
            pass
        finally:
            state.close_all()
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            if task is not None:
                self._clients.discard(task)

    def _build_reply(self, req_hdr: tuple, status: int, params: bytes = b"",
                     data: bytes = b"", *, flags2_override: int | None = None,
                     tid_override: int | None = None, uid_override: int | None = None) -> bytes:
        _, cmd, _, _, flags2, pid_high, sig, _, tid, pid, uid, mid = req_hdr
        word_count = len(params) // 2
        if len(params) % 2:
            params += b"\x00"
            word_count = len(params) // 2
        f2 = flags2 if flags2_override is None else flags2_override
        header = struct.pack(
            "<4sBIBHH8sHHHHH",
            SMB_MAGIC,
            cmd,
            status,
            FLAGS_REPLY | 0x08,  # caseless pathnames
            f2,
            pid_high,
            b"\x00" * 8,
            0,
            tid if tid_override is None else tid_override,
            pid,
            uid if uid_override is None else uid_override,
            mid,
        )
        return header + struct.pack("<B", word_count) + params + struct.pack("<H", len(data)) + data

    def _handle_packet(self, state: SessionState, pkt: bytes) -> bytes:
        hdr = struct.unpack("<4sBIBHH8sHHHHH", pkt[:32])
        _, cmd, _, flags, flags2, pid_high, sig, _, tid, pid, uid, mid = hdr
        wc = pkt[32]
        words_end = 33 + wc * 2
        if words_end + 2 > len(pkt):
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        words = pkt[33:words_end]
        bc = struct.unpack_from("<H", pkt, words_end)[0]
        data = pkt[words_end + 2:words_end + 2 + bc]
        ucode = bool(flags2 & FLAGS2_UNICODE)

        try:
            if cmd == CMD_NEGOTIATE:
                return self._on_negotiate(hdr, data)
            if cmd == CMD_SESSION_SETUP_ANDX:
                return self._on_session_setup(state, hdr, words, data, ucode)
            if cmd in (CMD_TREE_CONNECT_ANDX, CMD_TREE_CONNECT):
                return self._on_tree_connect(state, hdr, words, data, cmd == CMD_TREE_CONNECT_ANDX, ucode)
            if cmd == CMD_TREE_DISCONNECT:
                state.tids.pop(tid, None)
                return self._build_reply(hdr, STATUS_SUCCESS)
            if cmd == CMD_LOGOFF_ANDX:
                state.close_all()
                return self._build_reply(hdr, STATUS_SUCCESS, struct.pack("<BBH", 0xFF, 0, 0))
            if cmd == CMD_ECHO:
                seq = struct.unpack_from("<H", words, 0)[0] if len(words) >= 2 else 1
                return self._build_reply(hdr, STATUS_SUCCESS, struct.pack("<H", seq), data)
            if cmd == CMD_TRANSACTION:
                return self._on_transaction(state, hdr, words, data, ucode)
            if cmd == CMD_TRANSACTION2:
                return self._on_transaction2(state, hdr, words, data, ucode)
            if cmd == CMD_FIND_CLOSE2:
                if len(words) >= 2:
                    sid = struct.unpack_from("<H", words, 0)[0]
                    state.searches.pop(sid, None)
                return self._build_reply(hdr, STATUS_SUCCESS)
            if cmd == CMD_NT_CREATE_ANDX:
                return self._on_nt_create_andx(state, hdr, words, data, ucode)
            if cmd in (CMD_OPEN_ANDX, CMD_OPEN):
                return self._on_open(state, hdr, words, data, cmd == CMD_OPEN_ANDX, ucode)
            if cmd in (CMD_READ_ANDX, CMD_READ):
                return self._on_read(state, hdr, words, cmd == CMD_READ_ANDX)
            if cmd in (CMD_WRITE_ANDX, CMD_WRITE):
                return self._on_write(state, hdr, words, data, cmd == CMD_WRITE_ANDX)
            if cmd == CMD_CLOSE:
                return self._on_close(state, hdr, words)
            if cmd == CMD_FLUSH:
                return self._build_reply(hdr, STATUS_SUCCESS)
            if cmd == CMD_CREATE_DIRECTORY:
                return self._on_mkdir(hdr, data, ucode)
            if cmd == CMD_DELETE_DIRECTORY:
                return self._on_rmdir(hdr, data, ucode)
            if cmd == CMD_DELETE:
                return self._on_delete(hdr, data, ucode)
            if cmd == CMD_RENAME:
                return self._on_rename(hdr, data, ucode)
            if cmd == CMD_CHECK_DIRECTORY:
                return self._on_check_dir(hdr, data, ucode)
            if cmd == CMD_QUERY_INFORMATION:
                return self._on_query_info(hdr, data, ucode)
            if cmd == CMD_QUERY_INFORMATION2:
                return self._on_query_info2(state, hdr, words)
            if cmd == CMD_SET_INFORMATION:
                return self._build_reply(hdr, STATUS_SUCCESS)
            if cmd == CMD_SEARCH:
                return self._on_search(state, hdr, words, data, ucode)
            return self._build_reply(hdr, STATUS_NOT_IMPLEMENTED)
        except SharePathError as exc:
            return self._build_reply(hdr, exc.status)
        except PermissionError:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        except FileNotFoundError:
            return self._build_reply(hdr, STATUS_OBJECT_NAME_NOT_FOUND)
        except NotADirectoryError:
            return self._build_reply(hdr, STATUS_NOT_A_DIRECTORY)
        except FileExistsError:
            return self._build_reply(hdr, STATUS_OBJECT_NAME_COLLISION)
        except OSError:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)

    def _on_negotiate(self, hdr: tuple, data: bytes) -> bytes:
        dialects: list[str] = []
        pos = 0
        while pos < len(data):
            if data[pos] == 0x02:
                pos += 1
                nul = data.find(b"\x00", pos)
                if nul == -1:
                    break
                dialects.append(data[pos:nul].decode("ascii", "replace"))
                pos = nul + 1
            else:
                break
        if "NT LM 0.12" in dialects:
            idx = dialects.index("NT LM 0.12")
            caps = 0x00000004 | 0x00000010 | 0x00000040 | 0x00000200  # UNICODE|NT_SMBS|STATUS|NT_FIND
            params = struct.pack(
                "<HBHHIIIIQHB",
                idx,
                0x00,   # SecurityMode: share-level / guest-allowed
                16,     # MaxMpxCount
                1,      # MaxNumberVcs
                16644,  # MaxBufferSize
                0,      # MaxRawSize (CAP_RAW_MODE not implemented)
                0x12345678,
                caps,
                _to_filetime(time.time()),
                0,      # ServerTimeZone
                0,      # ChallengeLength
            )
            return self._build_reply(hdr, STATUS_SUCCESS, params, "RETROBOOT\x00".encode("utf-16-le"))
        # Fallback for Windows 3.11 WFWG / older LANMAN dialects
        idx = 0
        for pref in ("LANMAN2.1", "LM1.2X002", "LANMAN1.0", "PC NETWORK PROGRAM 1.0"):
            if pref in dialects:
                idx = dialects.index(pref)
                break
        params = struct.pack("<H", idx)
        return self._build_reply(hdr, STATUS_SUCCESS, params)

    def _on_session_setup(self, state: SessionState, hdr: tuple, words: bytes,
                          data: bytes, ucode: bool) -> bytes:
        params = struct.pack("<BBHH", 0xFF, 0, 0, 1)  # Action=1 (guest)
        tail = b"Unix\x00RetroBoot\x00WORKGROUP\x00"
        if ucode:
            tail = "Unix\x00RetroBoot\x00WORKGROUP\x00".encode("utf-16-le")
        return self._build_reply(hdr, STATUS_SUCCESS, params, tail, uid_override=state.uid)

    def _on_tree_connect(self, state: SessionState, hdr: tuple, words: bytes,
                         data: bytes, andx: bool, ucode: bool) -> bytes:
        if andx and len(words) >= 8:
            pw_len = struct.unpack_from("<H", words, 6)[0]
            path_off = pw_len
            if ucode and path_off % 2:
                path_off += 1
            path, _ = _read_smb_str(data, path_off, ucode)
        else:
            start = 1 if data[:1] in (b"\x04", b"\x00") else 0
            path, _ = _read_smb_str(data, start, False)
        target = path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1].upper()
        if target == "IPC$":
            tid, svc, fs = 2, b"IPC\x00", b"\x00"
            state.tids[tid] = "ipc"
        elif target in (self.share_name.upper(), "SHARE", "RETROBOOT"):
            tid, svc, fs = 1, b"A:\x00", ("FAT32\x00".encode("utf-16-le") if ucode else b"FAT32\x00")
            state.tids[tid] = "share"
        else:
            return self._build_reply(hdr, STATUS_BAD_NETWORK_NAME)
        if andx:
            params = struct.pack("<BBHH", 0xFF, 0, 0, 0x0001)  # OptionalSupport: search bits
            return self._build_reply(hdr, STATUS_SUCCESS, params, svc + fs, tid_override=tid)
        params = struct.pack("<HHH", 16644, tid, 0)
        return self._build_reply(hdr, STATUS_SUCCESS, params, tid_override=tid)

    def _on_transaction(self, state: SessionState, hdr: tuple, words: bytes,
                        data: bytes, ucode: bool) -> bytes:
        # Handle LANMAN NetShareEnum on IPC$ so Network Neighborhood lists RETROBOOT
        if len(words) < 28:
            return self._build_reply(hdr, STATUS_NOT_IMPLEMENTED)
        tparam = struct.unpack_from("<H", words, 0)[0]
        poff = struct.unpack_from("<H", words, 20)[0]
        body_start = 32 + 1 + len(words) + 2
        rel = max(0, poff - body_start)
        pbytes = data[rel:rel + tparam] if rel < len(data) else b""
        # RAP NetShareEnum is func=0
        func = struct.unpack_from("<H", pbytes, 0)[0] if len(pbytes) >= 2 else -1
        if func != 0:
            return self._build_reply(hdr, STATUS_NOT_IMPLEMENTED)
        # Level 1 ShareInfo: 13-byte name + pad + type(H)=0 + comment offset(I)
        cname = self.share_name[:12].encode("ascii", "replace").ljust(13, b"\x00")
        comment = b"RetroBoot Shared Folder\x00"
        entry = cname + b"\x00" + struct.pack("<HI", 0, 20)
        rap_data = entry + comment
        rap_params = struct.pack("<HHHH", 0, 0, 1, 1)  # status=0, convert=0, entries=1, avail=1
        tparams = struct.pack(
            "<HHHHHHHHHH",
            len(rap_params), len(rap_data), 0,
            len(rap_params), 56, 0,
            len(rap_data), 56 + len(rap_params), 0,
            0,
        )
        # WordCount = 10 -> header(32)+wc(1)+params(20)+bc(2)=55, pad 1 byte to 56
        return self._build_reply(hdr, STATUS_SUCCESS, tparams, b"\x00" + rap_params + rap_data)

    def _on_transaction2(self, state: SessionState, hdr: tuple, words: bytes,
                         data: bytes, ucode: bool) -> bytes:
        if len(words) < 28:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        tparam = struct.unpack_from("<H", words, 0)[0]
        tdata = struct.unpack_from("<H", words, 2)[0]
        poff = struct.unpack_from("<H", words, 20)[0]
        doff = struct.unpack_from("<H", words, 24)[0]
        setup_cnt = words[26] if len(words) > 26 else 0
        subcmd = struct.unpack_from("<H", words, 28)[0] if setup_cnt >= 1 and len(words) >= 30 else 0
        body_start = 32 + 1 + len(words) + 2
        prel = max(0, poff - body_start)
        drel = max(0, doff - body_start)
        pbytes = data[prel:prel + tparam]
        dbytes = data[drel:drel + tdata]

        if subcmd == T2_QUERY_FS_INFO:
            level = struct.unpack_from("<H", pbytes, 0)[0] if len(pbytes) >= 2 else 0
            out_data = self._t2_query_fs_info(level, ucode)
            return self._t2_reply(hdr, b"", out_data)
        if subcmd == T2_FIND_FIRST2:
            if len(pbytes) < 12:
                return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
            max_cnt = struct.unpack_from("<H", pbytes, 2)[0]
            level = struct.unpack_from("<H", pbytes, 6)[0]
            pattern_str, _ = _read_smb_str(pbytes, 12, ucode)
            pat_dir, _, pat_name = pattern_str.replace("/", "\\").rpartition("\\")
            dir_path = self.resolve_path(pat_dir or "")
            entries = self._list_dir(dir_path, pat_name or "*")
            sid = state.next_sid
            state.next_sid += 1
            sh = SearchHandle(sid=sid, entries=entries, index=0)
            state.searches[sid] = sh
            return self._t2_find_reply(hdr, sh, max_cnt, level, ucode)
        if subcmd == T2_FIND_NEXT2:
            if len(pbytes) < 12:
                return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
            sid = struct.unpack_from("<H", pbytes, 0)[0]
            max_cnt = struct.unpack_from("<H", pbytes, 2)[0]
            level = struct.unpack_from("<H", pbytes, 4)[0]
            sh = state.searches.get(sid)
            if sh is None:
                return self._build_reply(hdr, STATUS_INVALID_HANDLE)
            return self._t2_find_reply(hdr, sh, max_cnt, level, ucode, is_first=False)
        if subcmd == T2_QUERY_PATH_INFO:
            if len(pbytes) < 6:
                return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
            level = struct.unpack_from("<H", pbytes, 0)[0]
            path_str, _ = _read_smb_str(pbytes, 6, ucode)
            p = self.resolve_path(path_str)
            out_data = self._t2_path_info(p, level, ucode)
            return self._t2_reply(hdr, struct.pack("<H", 0), out_data)
        if subcmd == T2_QUERY_FILE_INFO:
            if len(pbytes) < 4:
                return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
            fid, level = struct.unpack_from("<HH", pbytes, 0)
            of = state.files.get(fid)
            if of is None:
                return self._build_reply(hdr, STATUS_INVALID_HANDLE)
            out_data = self._t2_path_info(of.path, level, ucode)
            return self._t2_reply(hdr, struct.pack("<H", 0), out_data)
        if subcmd == T2_SET_FILE_INFO:
            if len(pbytes) < 4:
                return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
            fid, level = struct.unpack_from("<HH", pbytes, 0)
            of = state.files.get(fid)
            if of is None:
                return self._build_reply(hdr, STATUS_INVALID_HANDLE)
            if self.read_only:
                return self._build_reply(hdr, STATUS_ACCESS_DENIED)
            if level in (0x0102, 0x03F5) and len(dbytes) >= 1:
                of.delete_on_close = bool(dbytes[0])
            elif level in (0x0104, 0x03FC) and len(dbytes) >= 8 and not of.is_dir and of.fd is not None:
                new_size = struct.unpack_from("<Q", dbytes, 0)[0]
                os.ftruncate(of.fd, new_size)
            return self._t2_reply(hdr, struct.pack("<H", 0), b"")
        return self._build_reply(hdr, STATUS_NOT_IMPLEMENTED)

    def _t2_reply(self, hdr: tuple, out_params: bytes, out_data: bytes) -> bytes:
        param_off = 56
        pad1 = (4 - (len(out_params) % 4)) % 4 if out_data else 0
        data_off = param_off + len(out_params) + pad1
        tparams = struct.pack(
            "<HHHHHHHHHH",
            len(out_params),
            len(out_data),
            0,
            len(out_params),
            param_off if out_params else 0,
            0,
            len(out_data),
            data_off if out_data else 0,
            0,
            0,  # SetupCount=0 (plus Reserved2 byte in header=0) -> Wait WordCount=10 is 20 bytes
        )
        # WordCount = 10 -> offset before Data block is 32 + 1 + 20 + 2 = 55; +1 pad byte aligns params to 56
        payload = b"\x00" + out_params + (b"\x00" * pad1) + out_data
        return self._build_reply(hdr, STATUS_SUCCESS, tparams, payload)

    def _t2_query_fs_info(self, level: int, ucode: bool) -> bytes:
        usage = shutil.disk_usage(self._root_real())
        unit = 4096
        total_units = max(1, usage.total // unit)
        free_units = max(0, usage.free // unit)
        if level in (0x0001, 0x0103):  # ALLOCATION / FS_SIZE_INFO
            return struct.pack("<QQII", total_units, free_units, 8, 512) if level == 0x0103 else \
                struct.pack("<IIIIH", 0, 8, min(0xFFFFFFFF, total_units), min(0xFFFFFFFF, free_units), 512)
        if level in (0x0002, 0x0102):  # VOLUME / FS_VOLUME_INFO
            lbl = self.share_name.encode("utf-16-le") if ucode else self.share_name.encode("latin-1")
            if level == 0x0102:
                return struct.pack("<QIIBB", _to_filetime(time.time()), 0x19980625, len(lbl), 0, 0) + lbl
            return struct.pack("<IB", 0x19980625, len(lbl)) + lbl
        if level == 0x0105:  # FS_ATTRIBUTE_INFO
            fs_name = "FAT32".encode("utf-16-le") if ucode else b"FAT32"
            return struct.pack("<III", 0x00000006, 255, len(fs_name)) + fs_name
        return struct.pack("<QQII", total_units, free_units, 8, 512)

    def _t2_find_reply(self, hdr: tuple, sh: SearchHandle, max_cnt: int, level: int,
                       ucode: bool, *, is_first: bool = True) -> bytes:
        slice_entries = sh.entries[sh.index:sh.index + max(1, min(max_cnt, 128))]
        if not slice_entries:
            if is_first:
                return self._build_reply(hdr, STATUS_NO_MORE_FILES)
            params = struct.pack("<HHHH", 0, 1, 0, 0)
            return self._t2_reply(hdr, params, b"")
        records: list[bytes] = []
        last_off = 0
        for p in slice_entries:
            sr = p.stat()
            size = 0 if stat.S_ISDIR(sr.st_mode) else sr.st_size
            alloc = ((size + 4095) // 4096) * 4096
            attrs = self._attrs(p, sr)
            raw_name = p.name.encode("utf-16-le") if ucode else p.name.encode("latin-1", "replace")
            if level == 0x0101:  # FILE_DIRECTORY_INFO
                rec = struct.pack("<IIQQQQQQII", 0, 0, _to_filetime(sr.st_ctime), _to_filetime(sr.st_atime),
                                  _to_filetime(sr.st_mtime), _to_filetime(sr.st_ctime),
                                  size, alloc, attrs, len(raw_name)) + raw_name
            elif level == 0x0104:  # FILE_BOTH_DIRECTORY_INFO
                # EA size, short-name length and reserved byte precede the
                # 24-byte alias field. The long name starts at byte 94.
                rec = struct.pack("<IIQQQQQQIIIBB24s", 0, 0, _to_filetime(sr.st_ctime), _to_filetime(sr.st_atime),
                                  _to_filetime(sr.st_mtime), _to_filetime(sr.st_ctime),
                                  size, alloc, attrs, len(raw_name), 0, 0, 0, b"") + raw_name
            else:
                dtime, ddate = _to_dos_datetime(sr.st_mtime)
                nb = p.name.encode("latin-1", "replace")[:255]
                rec = struct.pack("<HHHHHHIIHB", ddate, dtime, ddate, dtime, ddate, dtime,
                                  size, alloc, attrs, len(nb)) + nb + b"\x00"
            pad = (8 - (len(rec) % 8)) % 8
            rec += b"\x00" * pad
            records.append(rec)
        # Patch NextEntryOffset for all but last entry
        buf = bytearray()
        for idx, rec in enumerate(records):
            if idx < len(records) - 1 and level in (0x0101, 0x0102, 0x0104):
                struct.pack_into("<I", rec := bytearray(rec), 0, len(rec))
            last_off = len(buf)
            buf += rec
        sh.index += len(slice_entries)
        eos = 1 if sh.index >= len(sh.entries) else 0
        if is_first:
            params = struct.pack("<HHHHH", sh.sid, len(slice_entries), eos, 0, last_off)
        else:
            params = struct.pack("<HHHH", len(slice_entries), eos, 0, last_off)
        return self._t2_reply(hdr, params, bytes(buf))

    def _t2_path_info(self, p: Path, level: int, ucode: bool) -> bytes:
        sr = p.stat()
        attrs = self._attrs(p, sr)
        size = 0 if stat.S_ISDIR(sr.st_mode) else sr.st_size
        alloc = ((size + 4095) // 4096) * 4096
        if level == 0x0101:  # BASIC_INFO
            return struct.pack("<QQQQII", _to_filetime(sr.st_ctime), _to_filetime(sr.st_atime),
                               _to_filetime(sr.st_mtime), _to_filetime(sr.st_ctime), attrs, 0)
        if level == 0x0102:  # STANDARD_INFO
            return struct.pack("<QQIBB2s", alloc, size, 1, 0, 1 if stat.S_ISDIR(sr.st_mode) else 0, b"\x00\x00")
        dtime, ddate = _to_dos_datetime(sr.st_mtime)
        return struct.pack("<HHHHHHIIH", ddate, dtime, ddate, dtime, ddate, dtime, size, alloc, attrs)

    def _on_nt_create_andx(self, state: SessionState, hdr: tuple, words: bytes,
                           data: bytes, ucode: bool) -> bytes:
        if len(words) < 48:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        name_len = struct.unpack_from("<H", words, 5)[0]
        disp = struct.unpack_from("<I", words, 36)[0]  # CreateDisposition
        opts = struct.unpack_from("<I", words, 40)[0]  # CreateOptions
        off = 1 if (ucode and len(data) > name_len and data[0:1] == b"\x00") else 0
        raw_name = data[off:off + name_len]
        path_str = raw_name.decode("utf-16-le" if ucode else "latin-1", "replace").rstrip("\x00")
        is_dir_opt = bool(opts & 0x00000001)
        delete_on_close = bool(opts & 0x00001000)

        p = self.resolve_path(path_str, allow_nonexistent=True)
        exists = p.exists()
        # disp: 1=OPEN, 2=CREATE, 3=OPEN_IF, 4=OVERWRITE, 5=OVERWRITE_IF
        if disp in (2, 3, 5) and not exists:
            if self.read_only:
                return self._build_reply(hdr, STATUS_ACCESS_DENIED)
            if is_dir_opt:
                p.mkdir(parents=False, exist_ok=False)
                action = 2
            else:
                fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o660)
                os.close(fd)
                action = 2
        elif disp == 2 and exists:
            return self._build_reply(hdr, STATUS_OBJECT_NAME_COLLISION)
        elif not exists:
            return self._build_reply(hdr, STATUS_OBJECT_NAME_NOT_FOUND)
        else:
            action = 1
            if disp in (4, 5) and not p.is_dir():
                if self.read_only:
                    return self._build_reply(hdr, STATUS_ACCESS_DENIED)
                fd = os.open(p, os.O_RDWR | os.O_TRUNC, 0o660)
                os.close(fd)
                action = 3

        is_dir = p.is_dir()
        fd = None
        if not is_dir:
            flags = os.O_RDONLY if self.read_only else os.O_RDWR
            try:
                fd = os.open(p, flags)
            except OSError:
                fd = os.open(p, os.O_RDONLY)
        fid = state.next_fid
        state.next_fid += 1
        state.files[fid] = OpenFile(fid=fid, path=p, is_dir=is_dir, fd=fd, delete_on_close=delete_on_close)

        sr = p.stat()
        size = 0 if is_dir else sr.st_size
        alloc = ((size + 4095) // 4096) * 4096
        attrs = self._attrs(p, sr)
        params = struct.pack(
            "<BBHBHIQQQQIQQHHB",
            0xFF, 0, 0,
            0,
            fid,
            action,
            _to_filetime(sr.st_ctime),
            _to_filetime(sr.st_atime),
            _to_filetime(sr.st_mtime),
            _to_filetime(sr.st_ctime),
            attrs,
            alloc,
            size,
            0, 0,
            1 if is_dir else 0,
        )
        return self._build_reply(hdr, STATUS_SUCCESS, params)

    def _on_open(self, state: SessionState, hdr: tuple, words: bytes,
                 data: bytes, andx: bool, ucode: bool) -> bytes:
        # WordCount=15 puts OPEN_ANDX payload at odd byte 65; Unicode clients emit 1 pad byte.
        off = (1 if (ucode and data[:1] == b"\x00") else 0) if andx else 1
        path_str, _ = _read_smb_str(data, off, ucode)
        p = self.resolve_path(path_str, allow_nonexistent=True)
        if not p.exists():
            if self.read_only:
                return self._build_reply(hdr, STATUS_OBJECT_NAME_NOT_FOUND)
            open_fn = words[16:18] if andx and len(words) >= 18 else b"\x01\x00"
            fn = struct.unpack("<H", open_fn)[0]
            if not (fn & 0x0010):
                return self._build_reply(hdr, STATUS_OBJECT_NAME_NOT_FOUND)
            fd_tmp = os.open(p, os.O_RDWR | os.O_CREAT, 0o660)
            os.close(fd_tmp)
        is_dir = p.is_dir()
        fd = None if is_dir else os.open(p, os.O_RDONLY if self.read_only else os.O_RDWR)
        fid = state.next_fid
        state.next_fid += 1
        state.files[fid] = OpenFile(fid=fid, path=p, is_dir=is_dir, fd=fd)
        sr = p.stat()
        size = 0 if is_dir else sr.st_size
        attrs = self._attrs(p, sr)
        if andx:
            params = struct.pack("<BBHHHIIHHHHHH", 0xFF, 0, 0, fid, attrs, int(sr.st_mtime),
                                 min(0xFFFFFFFF, size), 0x0002, 0, 0, 1, 0, 0)
            return self._build_reply(hdr, STATUS_SUCCESS, params)
        params = struct.pack("<HHIIHH", fid, attrs, int(sr.st_mtime), min(0xFFFFFFFF, size), 0x0002, 0)
        return self._build_reply(hdr, STATUS_SUCCESS, params)

    def _on_read(self, state: SessionState, hdr: tuple, words: bytes, andx: bool) -> bytes:
        if andx and len(words) >= 20:
            fid = struct.unpack_from("<H", words, 4)[0]
            off_lo = struct.unpack_from("<I", words, 6)[0]
            max_cnt = struct.unpack_from("<H", words, 10)[0]
            off_hi = struct.unpack_from("<I", words, 20)[0] if len(words) >= 24 else 0
            offset = (off_hi << 32) | off_lo
        elif not andx and len(words) >= 10:
            fid, max_cnt, offset = struct.unpack_from("<HHI", words, 0)
        else:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        of = state.files.get(fid)
        if of is None or of.fd is None:
            return self._build_reply(hdr, STATUS_INVALID_HANDLE)
        chunk = os.pread(of.fd, min(max_cnt, 65536), offset)
        if andx:
            data_off = 32 + 1 + 24 + 2 + 1  # 60 (1 pad byte before chunk)
            params = struct.pack("<BBHHHHHHI6s", 0xFF, 0, 0, 0xFFFF, 0, 0,
                                 len(chunk) & 0xFFFF, data_off, len(chunk) >> 16, b"\x00" * 6)
            return self._build_reply(hdr, STATUS_SUCCESS, params, b"\x00" + chunk)
        params = struct.pack("<H8s", len(chunk), b"\x00" * 8)
        payload = struct.pack("<BH", 0x01, len(chunk)) + chunk
        return self._build_reply(hdr, STATUS_SUCCESS, params, payload)

    def _on_write(self, state: SessionState, hdr: tuple, words: bytes,
                  data: bytes, andx: bool) -> bytes:
        if self.read_only:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        if andx and len(words) >= 24:
            fid = struct.unpack_from("<H", words, 4)[0]
            off_lo = struct.unpack_from("<I", words, 6)[0]
            dlen = struct.unpack_from("<H", words, 20)[0]
            doff = struct.unpack_from("<H", words, 22)[0]
            off_hi = struct.unpack_from("<I", words, 24)[0] if len(words) >= 28 else 0
            offset = (off_hi << 32) | off_lo
            body_start = 32 + 1 + len(words) + 2
            rel = max(0, doff - body_start)
            payload = data[rel:rel + dlen]
        elif not andx and len(words) >= 10:
            fid, dlen, offset = struct.unpack_from("<HHI", words, 0)
            payload = data[3:3 + dlen] if data[:1] == b"\x01" else data[:dlen]
        else:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        of = state.files.get(fid)
        if of is None or of.fd is None:
            return self._build_reply(hdr, STATUS_INVALID_HANDLE)
        written = os.pwrite(of.fd, payload, offset)
        if andx:
            params = struct.pack("<BBHHHHH", 0xFF, 0, 0, written & 0xFFFF, 0, (written >> 16) & 0xFFFF, 0)
            return self._build_reply(hdr, STATUS_SUCCESS, params)
        return self._build_reply(hdr, STATUS_SUCCESS, struct.pack("<H", written))

    def _on_close(self, state: SessionState, hdr: tuple, words: bytes) -> bytes:
        if len(words) < 2:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        fid = struct.unpack_from("<H", words, 0)[0]
        of = state.files.pop(fid, None)
        if of is None:
            return self._build_reply(hdr, STATUS_INVALID_HANDLE)
        if of.fd is not None:
            os.close(of.fd)
        if of.delete_on_close and not self.read_only:
            try:
                if of.is_dir:
                    of.path.rmdir()
                else:
                    of.path.unlink(missing_ok=True)
            except OSError:
                pass
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_mkdir(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        if self.read_only:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        path_str, _ = _read_smb_str(data, 1 if data[:1] == b"\x04" else 0, ucode)
        p = self.resolve_path(path_str, allow_nonexistent=True)
        p.mkdir(parents=False, exist_ok=False)
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_rmdir(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        if self.read_only:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        path_str, _ = _read_smb_str(data, 1 if data[:1] == b"\x04" else 0, ucode)
        p = self.resolve_path(path_str)
        if p == self._root_real():
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        if not p.is_dir():
            return self._build_reply(hdr, STATUS_NOT_A_DIRECTORY)
        try:
            p.rmdir()
        except OSError:
            return self._build_reply(hdr, STATUS_DIRECTORY_NOT_EMPTY)
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_delete(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        if self.read_only:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        path_str, _ = _read_smb_str(data, 1 if data[:1] == b"\x04" else 0, ucode)
        p = self.resolve_path(path_str)
        if p.is_dir():
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        p.unlink()
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_rename(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        if self.read_only:
            return self._build_reply(hdr, STATUS_ACCESS_DENIED)
        pos = 1 if data[:1] == b"\x04" else 0
        old_s, pos = _read_smb_str(data, pos, ucode)
        if pos < len(data) and data[pos] == 0x04:
            pos += 1
        if ucode and pos % 2:
            pos += 1
        new_s, _ = _read_smb_str(data, pos, ucode)
        src = self.resolve_path(old_s)
        dst = self.resolve_path(new_s, allow_nonexistent=True)
        if dst.exists():
            return self._build_reply(hdr, STATUS_OBJECT_NAME_COLLISION)
        src.rename(dst)
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_check_dir(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        path_str, _ = _read_smb_str(data, 1 if data[:1] == b"\x04" else 0, ucode)
        p = self.resolve_path(path_str)
        if not p.is_dir():
            return self._build_reply(hdr, STATUS_NOT_A_DIRECTORY)
        return self._build_reply(hdr, STATUS_SUCCESS)

    def _on_query_info(self, hdr: tuple, data: bytes, ucode: bool) -> bytes:
        path_str, _ = _read_smb_str(data, 1 if data[:1] == b"\x04" else 0, ucode)
        p = self.resolve_path(path_str)
        sr = p.stat()
        size = 0 if stat.S_ISDIR(sr.st_mode) else sr.st_size
        params = struct.pack("<HI10s", self._attrs(p, sr), int(sr.st_mtime), b"\x00" * 10)
        return self._build_reply(hdr, STATUS_SUCCESS, params, struct.pack("<I", min(0xFFFFFFFF, size)))

    def _on_query_info2(self, state: SessionState, hdr: tuple, words: bytes) -> bytes:
        if len(words) < 2:
            return self._build_reply(hdr, STATUS_INVALID_PARAMETER)
        fid = struct.unpack_from("<H", words, 0)[0]
        of = state.files.get(fid)
        if of is None:
            return self._build_reply(hdr, STATUS_INVALID_HANDLE)
        sr = of.path.stat()
        size = 0 if of.is_dir else sr.st_size
        alloc = ((size + 4095) // 4096) * 4096
        dtime, ddate = _to_dos_datetime(sr.st_mtime)
        params = struct.pack("<HHHHHHIIHH", ddate, dtime, ddate, dtime, ddate, dtime,
                             min(0xFFFFFFFF, size), min(0xFFFFFFFF, alloc), self._attrs(of.path, sr), 0)
        return self._build_reply(hdr, STATUS_SUCCESS, params)

    def _on_search(self, state: SessionState, hdr: tuple, words: bytes,
                   data: bytes, ucode: bool) -> bytes:
        max_cnt = struct.unpack_from("<H", words, 0)[0] if len(words) >= 2 else 64
        sattr = struct.unpack_from("<H", words, 2)[0] if len(words) >= 4 else 0
        nt_status = bool(hdr[4] & FLAGS2_NT_STATUS)
        eof_status = STATUS_NO_MORE_FILES if nt_status else DOS_ERR_NO_FILES

        # Volume-label search (ATTR_VOLUME == 0x0008): no label entry -> EOF/nofiles.
        if sattr == 0x0008:
            return self._build_reply(hdr, eof_status)

        pos = 1 if data[:1] == b"\x04" else (1 if (ucode and data[:1] == b"\x00") else 0)
        pattern_str, pos2 = _read_smb_str(data, pos, ucode)
        rk_bytes = b""
        if pos2 + 3 <= len(data) and data[pos2] == 0x05:
            rk_len = struct.unpack_from("<H", data, pos2 + 1)[0]
            if pos2 + 3 + rk_len <= len(data):
                rk_bytes = data[pos2 + 3:pos2 + 3 + rk_len]

        if len(rk_bytes) == 21:
            sid = struct.unpack_from("<H", rk_bytes, 12)[0]
            start_idx = int.from_bytes(rk_bytes[14:17], "little")
            sh = state.searches.get(sid)
            if sh is None or start_idx >= len(sh.entries):
                state.searches.pop(sid, None)
                return self._build_reply(hdr, eof_status)
        else:
            pat_dir, _, pat_name = pattern_str.replace("/", "\\").rpartition("\\")
            dir_path = self.resolve_path(pat_dir or "")
            entries = self._list_dir(dir_path, pat_name or "*")
            if not entries:
                return self._build_reply(hdr, eof_status)
            sid = state.next_sid
            state.next_sid += 1
            sh = SearchHandle(sid=sid, entries=entries, index=0)
            state.searches[sid] = sh
            start_idx = 0

        limit = max(1, min(max_cnt, 128))
        batch = sh.entries[start_idx:start_idx + limit]
        if not batch:
            state.searches.pop(sid, None)
            return self._build_reply(hdr, eof_status)

        out = bytearray()
        for off_idx, p in enumerate(batch):
            sr = p.stat()
            size = 0 if stat.S_ISDIR(sr.st_mode) else sr.st_size
            dtime, ddate = _to_dos_datetime(sr.st_mtime)
            name13 = p.name.encode("ascii", "replace")[:12].ljust(13, b"\x00")
            next_idx = start_idx + off_idx + 1
            key = (b"\x00" + _dos_8_3(p.name)
                   + struct.pack("<H", sid & 0xFFFF)
                   + next_idx.to_bytes(3, "little")
                   + b"\x00\x00\x00\x00")
            out += struct.pack("<21sBHHI13s", key, self._attrs(p, sr), dtime, ddate,
                               min(0xFFFFFFFF, size), name13)
        sh.index = start_idx + len(batch)
        payload = struct.pack("<BH", 0x05, len(out)) + bytes(out)
        return self._build_reply(hdr, STATUS_SUCCESS, struct.pack("<H", len(batch)), payload)
