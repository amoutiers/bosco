"""Bosco v2. The caller chooses the private directory. No artifact is executable."""
from contextlib import ExitStack
from hashlib import sha256
import documents
import json
import os
from pathlib import Path
import re
import stat
import tempfile

META = 8 << 20
LIMIT = 256 << 20
MAX_TOTAL = 512 << 20


def require(ok, code="invalid_receipt"):
    if not ok:
        raise ValueError(code)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def decode(raw):
    # Round-trip also rejects duplicate keys, alternate encodings and nonfinite numbers.
    obj = json.loads(raw.decode("utf-8"))
    require(encode(obj) == raw, "noncanonical_json")
    return obj


def digest(raw):
    return sha256(raw).hexdigest()


def read(root, name, limit=LIMIT):
    """Traverse by directory descriptor. Never follow links or open a FIFO for blocking IO."""
    require(isinstance(name, str) and 0 < len(name) <= 512 and "\\" not in name)
    parts = name.split("/")
    require(all(p not in ("", ".", "..") and re.fullmatch(r"[a-zA-Z0-9._-]+", p) for p in parts))
    with ExitStack() as stack:
        def opened(path, flags, parent=None):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd
        folder = opened(root, os.O_DIRECTORY)
        for part in parts[:-1]:
            folder = opened(part, os.O_DIRECTORY, folder)
        fd = opened(parts[-1], os.O_NONBLOCK, folder)
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit)
        with os.fdopen(fd, "rb", closefd=False) as src:
            raw = src.read(info.st_size + 1)
        require(len(raw) == info.st_size and os.fstat(fd).st_mtime_ns == info.st_mtime_ns)
        return raw


def atomic(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink()
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(folder, request, rows, links, commands):
    """Trusted producer helper. Return exactly the committed wrapper bytes."""
    artifacts = []
    for path in sorted(set(p for link in links for p in link)):
        data = read(folder, path)
        command = commands.get(path)
        artifacts.append(dict(path=path, size=len(data), sha256=digest(data),
                              role="log" if command else "data",
                              argv=command[0] if command else [], exit=command[1] if command else None))
    require(set(commands) <= {a["path"] for a in artifacts})
    tag = digest(encode(request))
    manifest = encode(dict(request=tag, inputs=request["dependencies"], rows=rows,
                           links=links, artifacts=artifacts))
    atomic(folder/"manifest.json", manifest)
    wrapper = encode(dict(version=2, request=tag, rows=rows, manifest="manifest.json",
                          sha256=digest(manifest)))
    atomic(folder/"receipt.json", wrapper)
    return wrapper


def verify(folder, request, raw, metadata=None):
    require(len(raw) <= META)
    result = decode(raw)
    require(isinstance(result, dict) and set(result) == {"version","request","rows","manifest","sha256"})
    tag = digest(encode(request))
    require(type(result["version"]) is int and result["version"] == request["version"] == 2
            and result["request"] == tag and result["manifest"] == "manifest.json")
    data = read(folder, "manifest.json", META)
    require(digest(data) == result["sha256"])
    manifest = decode(data)
    require(isinstance(manifest, dict) and set(manifest) == {"request","rows","inputs","links","artifacts"})
    rows = result["rows"]
    require(manifest["request"] == tag and encode(manifest["rows"]) == encode(rows)
            and manifest["inputs"] == request["dependencies"])
    require(isinstance(rows, list) and rows and isinstance(manifest["links"], list))
    require(isinstance(manifest["artifacts"], list) and len(manifest["artifacts"]) <= 4096)
    files = {}
    remaining = MAX_TOTAL
    for a in manifest["artifacts"]:
        require(isinstance(a, dict) and set(a) == {"path","size","sha256","role","argv","exit"})
        path = a["path"]
        require(isinstance(path, str) and path.casefold() not in files and path.isascii()
                and path.casefold() not in {"request.json","manifest.json","receipt.json"})
        payload = read(folder, path, min(remaining, LIMIT))
        remaining -= len(payload)
        require(type(a["size"]) is int and len(payload) == a["size"] and digest(payload) == a["sha256"])
        if a["role"] == "log":
            require(type(a["exit"]) is int and isinstance(a["argv"], list) and a["argv"]
                    and all(isinstance(s, str) and s for s in a["argv"]))
        else:
            require(a["role"] == "data" and a["argv"] == [] and a["exit"] is None)
        files[path.casefold()] = a

    used = set()
    for ref, row, links in zip(request["checks"], rows, manifest["links"], strict=True):
        fields = {"ref","resolved","outcome","reason","discrepancies"}
        require(isinstance(row, dict) and set(row) in (fields, fields | {"observations"}))
        require(encode(row["ref"]) == encode(ref) and type(row["resolved"]) is bool)
        documents.check_row(row, request.get("scope", {}))
        require(row["outcome"] in ("PASS","FAIL","BLOCKED","SKIPPED","DISABLED","NOT_RUN"))
        require(isinstance(row["reason"], str) and re.fullmatch("[a-z][a-z0-9_]{0,63}", row["reason"]))
        require(isinstance(row["discrepancies"], list)
                and all(isinstance(d,str) and re.fullmatch("[a-z][a-z0-9_]{0,63}",d)
                        for d in row["discrepancies"]))
        require(not row["discrepancies"] or (ref["kind"] == "contract" and row["outcome"] == "FAIL"))
        require(isinstance(links, list) and links and len(set(links)) == len(links))
        for path in links:
            require(isinstance(path, str) and path.casefold() in files)
            a = files[path.casefold()]
            require(a["path"] == path and (row["outcome"] != "PASS" or a["exit"] in (None, 0)))
            used.add(path.casefold())
    require(used == set(files))
    if metadata is not None:
        metadata.update(manifest)
    return rows
