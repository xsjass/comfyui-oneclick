"""Minimal ComfyUI local server client: HTTP API, websocket progress, server lifecycle."""

from __future__ import annotations

import base64
import json
import os
import queue
import random
import socket
import struct
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import config


def _url(path):
    return f"http://127.0.0.1:{config.COMFY_PORT}{path}"


def get_json(path, timeout=3.0):
    with urllib.request.urlopen(_url(path), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post_json(path, body, timeout=15.0):
    req = urllib.request.Request(
        _url(path), data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post_empty(path, timeout=5.0):
    req = urllib.request.Request(_url(path), data=b"", method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        r.read()


def fetch_bytes(path, timeout=60.0):
    with urllib.request.urlopen(_url(path), timeout=timeout) as r:
        return r.read()


def system_stats(timeout=2.0):
    try:
        return get_json("/system_stats", timeout=timeout)
    except Exception:
        return None


def queue_prompt(graph, client_id):
    res = post_json("/prompt", {"prompt": graph, "client_id": client_id})
    errors = res.get("node_errors") or {}
    if errors:
        raise RuntimeError(f"workflow rejected by ComfyUI: {errors}")
    return res["prompt_id"]


def interrupt():
    try:
        post_empty("/interrupt")
    except Exception:
        pass


def list_checkpoints():
    info = get_json("/object_info/CheckpointLoaderSimple", timeout=5.0)
    node = info.get("CheckpointLoaderSimple", {})
    names = node.get("input", {}).get("required", {}).get("ckpt_name", [[]])
    return list(names[0]) if names and names[0] else []


def history_outputs(prompt_id):
    hist = get_json(f"/history?prompt_id={urllib.parse.quote(prompt_id)}", timeout=10.0)
    entry = hist.get(prompt_id, {})
    outputs = []
    for node in entry.get("outputs", {}).values():
        for key in ("images", "gifs"):
            for item in node.get(key, []):
                outputs.append(item)
    return outputs


def view_path(item):
    query = urllib.parse.urlencode(
        {"filename": item.get("filename", ""), "subfolder": item.get("subfolder", ""), "type": item.get("type", "output")}
    )
    return f"/view?{query}"


def upload_image(path, timeout=120.0):
    path = Path(path)
    boundary = "----OneClickBoundary" + format(random.getrandbits(48), "x")
    body = b""
    body += f"--{boundary}\r\n".encode("utf-8")
    body += f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n'.encode("utf-8")
    body += b"Content-Type: application/octet-stream\r\n\r\n"
    body += path.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        _url("/upload/image"), data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        res = json.loads(r.read().decode("utf-8"))
    name = res.get("name", path.name)
    sub = res.get("subfolder", "")
    return f"{sub}/{name}" if sub else name


class ComfyServer:
    def __init__(self, install_dir):
        self.install_dir = Path(install_dir)
        self.proc = None
        self.log_path = self.install_dir / "comfyui-server.log"

    def _resolve(self):
        info_file = self.install_dir / "install_info.json"
        if not info_file.is_file():
            return None, None, None
        try:
            info = json.loads(info_file.read_text(encoding="utf-8"))
        except Exception:
            return None, None, None
        comfyui = Path(info.get("comfyui_dir", self.install_dir / "ComfyUI"))
        python = Path(info["python"])
        git = info.get("git")
        git = Path(git) if git else None
        if python.is_file() and (comfyui / "main.py").is_file():
            return python, comfyui, git
        return None, None, None

    def comfyui_dir(self):
        return self._resolve()[1]

    def is_installed(self):
        return self._resolve()[0] is not None

    def git_exe(self):
        return self._resolve()[2]

    def running(self):
        return system_stats() is not None

    def start(self):
        if self.running():
            return True
        python, comfyui, git = self._resolve()
        if python is None:
            return False
        env = dict(os.environ)
        if git is not None and git.is_file():
            env["GIT_PYTHON_GIT_EXECUTABLE"] = str(git)
            env["PATH"] = str(git.parent) + os.pathsep + env.get("PATH", "")
        flags = 0
        if os.name == "nt":
            flags = 0x08000000 | 0x00000200
        try:
            log = open(self.log_path, "ab")
            self.proc = subprocess.Popen(
                [str(python), "main.py", "--port", str(config.COMFY_PORT)],
                cwd=str(comfyui), stdout=log, stderr=log, creationflags=flags, env=env,
            )
        except Exception:
            return False
        return True

    def wait_ready(self, timeout=240.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.running():
                return True
            if self.proc is not None and self.proc.poll() is not None:
                return False
            time.sleep(1.0)
        return self.running()

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None


class WsEvents:
    def __init__(self, client_id):
        self.client_id = client_id
        self.q = queue.Queue()
        self._sock = None
        self._alive = False

    def start(self):
        host, port = "127.0.0.1", config.COMFY_PORT
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock = socket.create_connection((host, port), timeout=10.0)
        req = (
            f"GET /ws?clientId={self.client_id} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("websocket handshake failed")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b"101" not in head.split(b"\r\n", 1)[0]:
            raise RuntimeError("websocket upgrade rejected")
        sock.settimeout(None)
        self._sock = sock
        self._alive = True
        threading.Thread(target=self._run, args=(rest,), daemon=True).start()

    def close(self):
        self._alive = False
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass

    def _run(self, pending):
        frag = b""
        frag_text = False
        try:
            while self._alive:
                head, pending = self._need(pending, 2)
                fin = bool(head[0] & 0x80)
                opcode = head[0] & 0x0F
                masked = bool(head[1] & 0x80)
                length = head[1] & 0x7F
                if length == 126:
                    ext, pending = self._need(pending, 2)
                    length = struct.unpack(">H", ext)[0]
                elif length == 127:
                    ext, pending = self._need(pending, 8)
                    length = struct.unpack(">Q", ext)[0]
                mask = b""
                if masked:
                    mask, pending = self._need(pending, 4)
                data, pending = self._need(pending, length)
                if masked:
                    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if opcode == 0x9:
                    self._send(0x8A, data)
                    continue
                if opcode == 0x8:
                    break
                if opcode == 0x1:
                    if fin:
                        self._emit(data)
                    else:
                        frag, frag_text = data, True
                elif opcode == 0x2:
                    if not fin:
                        frag, frag_text = data, False
                elif opcode == 0x0:
                    frag += data
                    if fin:
                        if frag_text:
                            self._emit(frag)
                        frag = b""
        except Exception:
            pass
        self.q.put({"type": "_ws_closed"})

    def _emit(self, payload):
        try:
            self.q.put(json.loads(payload.decode("utf-8")))
        except Exception:
            pass

    def _need(self, pending, n):
        while len(pending) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise RuntimeError("connection closed")
            pending += chunk
        return pending[:n], pending[n:]

    def _send(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self._sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
