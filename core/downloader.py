"""HTTP downloads with resume, retry, cancel and parallel streams, plus zip extraction helpers."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import config


class Cancelled(Exception):
    pass


_PARALLEL_MIN = 16 * 1024 * 1024
_MAX_WORKERS = 8
_SIDE_INTERVAL = 2.0


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def _backoff(attempt, cancel):
    for _ in range(2 * attempt):
        _check_cancel(cancel)
        time.sleep(0.5)


def _open(url, headers, method="GET"):
    req = urllib.request.Request(url, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=30)


def _probe(url):
    with _open(url, {"User-Agent": config.USER_AGENT}, method="HEAD") as resp:
        length = resp.headers.get("Content-Length")
        ranges = (resp.headers.get("Accept-Ranges") or "").lower() == "bytes"
        return (int(length) if length else 0), ranges


def _save_side(side, url, total, state):
    try:
        with state["lock"]:
            done = list(state["done"])
        tmp = side.with_name(side.name + ".tmp")
        tmp.write_text(json.dumps({"url": url, "total": total, "done": done}), encoding="utf-8")
        tmp.replace(side)
    except Exception:
        pass


def _worker(url, part, index, start, end, state, cancel):
    pos = start + state["done"][index]
    while pos < end:
        _check_cancel(cancel)
        if state["error"] is not None or state["no_range"]:
            return
        try:
            req_headers = {"User-Agent": config.USER_AGENT, "Range": f"bytes={pos}-{end - 1}"}
            with _open(url, req_headers) as resp:
                if resp.status != 206:
                    state["no_range"] = True
                    return
                with open(part, "r+b") as fh:
                    fh.seek(pos)
                    while pos < end:
                        _check_cancel(cancel)
                        if state["error"] is not None or state["no_range"]:
                            return
                        chunk = resp.read(config.DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        fh.write(chunk)
                        pos += len(chunk)
                        with state["lock"]:
                            state["done"][index] = pos - start
            if pos < end:
                raise IOError("range stream ended early")
        except Cancelled:
            return
        except Exception as err:
            with state["lock"]:
                if state["error"] is None:
                    state["error"] = err
            return


def _download_parallel(url, dest, total, progress=None, cancel=None, log=None, workers=None):
    part = dest.with_name(dest.name + ".part")
    side = dest.with_name(dest.name + ".part.json")
    n = workers or (8 if total >= 64 * 1024 * 1024 else 4)
    n = max(1, min(int(n), _MAX_WORKERS))
    bounds = [((i * total) // n, ((i + 1) * total) // n) for i in range(n)]
    state = {"done": [0] * n, "error": None, "no_range": False, "lock": threading.Lock()}
    if side.exists():
        try:
            data = json.loads(side.read_text(encoding="utf-8"))
            if data.get("url") == url and data.get("total") == total and len(data.get("done", ())) == n:
                state["done"] = [
                    max(0, min(int(x), bounds[i][1] - bounds[i][0])) for i, x in enumerate(data["done"])
                ]
        except Exception:
            pass
    if not part.exists():
        part.touch()
    with open(part, "ab") as fh:
        fh.truncate(total)
    for attempt in range(1, config.DOWNLOAD_RETRIES + 1):
        _check_cancel(cancel)
        state["error"] = None
        state["no_range"] = False
        threads = []
        for i in range(n):
            lo, hi = bounds[i]
            if lo + state["done"][i] < hi:
                t = threading.Thread(target=_worker, args=(url, part, i, lo, hi, state, cancel), daemon=True)
                t.start()
                threads.append(t)
        if not threads:
            break
        window = []
        last_emit = 0.0
        last_side = 0.0
        try:
            while any(t.is_alive() for t in threads):
                time.sleep(0.1)
                _check_cancel(cancel)
                now = time.time()
                with state["lock"]:
                    done = sum(state["done"])
                    bad = state["error"] is not None or state["no_range"]
                if bad:
                    break
                window.append((now, done))
                while window and now - window[0][0] > 2.0:
                    window.pop(0)
                speed = (done - window[0][1]) / max(now - window[0][0], 1e-6) if len(window) > 1 else 0.0
                if progress is not None and now - last_emit >= 0.1:
                    progress(done, total, speed)
                    last_emit = now
                if now - last_side >= _SIDE_INTERVAL:
                    _save_side(side, url, total, state)
                    last_side = now
        finally:
            for t in threads:
                t.join(timeout=10)
            _save_side(side, url, total, state)
        _check_cancel(cancel)
        with state["lock"]:
            no_range = state["no_range"]
            err = state["error"]
        if no_range:
            return False
        if err is None:
            break
        if attempt >= config.DOWNLOAD_RETRIES:
            raise IOError(f"download failed after {config.DOWNLOAD_RETRIES} attempts: {url}")
        if log is not None:
            log(f"Download interrupted ({err}); retrying attempt {attempt + 1}/{config.DOWNLOAD_RETRIES}...")
        _backoff(attempt, cancel)
    with state["lock"]:
        done = sum(state["done"])
    if done < total:
        raise IOError(f"download incomplete ({done}/{total} bytes)")
    if progress is not None:
        progress(total, total, 0.0)
    part.replace(dest)
    side.unlink(missing_ok=True)
    return True


def _download_single(url, dest, progress=None, cancel=None, log=None):
    part = dest.with_name(dest.name + ".part")
    headers = {"User-Agent": config.USER_AGENT}

    for attempt in range(1, config.DOWNLOAD_RETRIES + 1):
        _check_cancel(cancel)
        try:
            start = part.stat().st_size if part.exists() else 0
            req_headers = dict(headers)
            if start > 0:
                req_headers["Range"] = f"bytes={start}-"
            with _open(url, req_headers) as resp:
                resumed = start > 0 and resp.status == 206
                if not resumed:
                    start = 0
                length = resp.headers.get("Content-Length")
                total = start + int(length) if length else 0
                downloaded = start
                opened_at = time.time()
                last_emit = 0.0
                with open(part, "ab" if resumed else "wb") as fh:
                    while True:
                        _check_cancel(cancel)
                        chunk = resp.read(config.DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded += len(chunk)
                        now = time.time()
                        if progress is not None and now - last_emit >= 0.1:
                            speed = (downloaded - start) / max(now - opened_at, 1e-6)
                            progress(downloaded, total, speed)
                            last_emit = now
            if total and downloaded < total:
                raise IOError(f"connection closed early ({downloaded}/{total} bytes)")
            if progress is not None:
                progress(downloaded, total or downloaded, 0.0)
            part.replace(dest)
            return dest
        except Cancelled:
            raise
        except Exception as err:
            if attempt >= config.DOWNLOAD_RETRIES:
                raise
            if log is not None:
                log(f"Download interrupted ({err}); retrying attempt {attempt + 1}/{config.DOWNLOAD_RETRIES}...")
            _backoff(attempt, cancel)
    raise IOError(f"download failed after {config.DOWNLOAD_RETRIES} attempts: {url}")


def download(url, dest, progress=None, cancel=None, log=None, workers=None):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        total, ranges = _probe(url)
    except Exception:
        total, ranges = 0, False
    _check_cancel(cancel)
    if total >= _PARALLEL_MIN and ranges:
        part = dest.with_name(dest.name + ".part")
        side = dest.with_name(dest.name + ".part.json")
        ok = _download_parallel(url, dest, total, progress=progress, cancel=cancel, log=log, workers=workers)
        if not ok:
            part.unlink(missing_ok=True)
            side.unlink(missing_ok=True)
            return _download_single(url, dest, progress=progress, cancel=cancel, log=log)
        return dest
    return _download_single(url, dest, progress=progress, cancel=cancel, log=log)


def _merge_tree(src: Path, dst: Path):
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            _merge_tree(item, target)
        else:
            if target.exists():
                target.unlink()
            shutil.move(str(item), str(target))


def extract_zip(zip_path, target_dir, strip_top_level=True):
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(tmp_path)
        entries = list(tmp_path.iterdir())
        src = tmp_path
        if strip_top_level and len(entries) == 1 and entries[0].is_dir():
            src = entries[0]
        _merge_tree(src, target_dir)
    return target_dir


def download_and_extract_zip(url, target_dir, progress=None, cancel=None, log=None, workdir=None):
    target_dir = Path(target_dir)
    zip_path = Path(workdir or target_dir.parent) / (target_dir.name + ".zip")
    download(url, zip_path, progress=progress, cancel=cancel, log=log)
    extract_zip(zip_path, target_dir, strip_top_level=True)
    zip_path.unlink(missing_ok=True)
    return target_dir
