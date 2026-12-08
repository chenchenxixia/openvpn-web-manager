#!/usr/bin/env python3
"""通过本机 docker.sock 操作群晖 NAS 上的容器（无 docker CLI 场景）。

用法：
  dds.py ps [name]              列出容器
  dds.py mounts name            查看容器挂载
  dds.py exec name cmd...      在容器内执行命令
  dds.py cpout name path        从容器拷出文件到 stdout
  dds.py cpin name path data    从 stdin 写入容器文件（原子替换）
"""
import http.client, socket, json, sys, shlex
from urllib.parse import quote


class U(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect("/var/run/docker.sock")


def req(method, url, data=None, headers=None):
    c = U("docker")
    if isinstance(data, str):
        data = data.encode()
    c.request(method, url, body=data, headers=headers or {})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, body


def cid(name):
    _, b = req("GET", "/containers/json?all=true")
    for x in json.loads(b):
        if x["Names"][0] == "/" + name:
            return x["Id"]
    sys.exit("容器不存在: " + name)


def cmd(a):
    if a[0] == "ps":
        _, b = req("GET", "/containers/json?all=true")
        for x in json.loads(b):
            print("%-20s %-9s %s" % (x["Names"][0][1:], x["State"], x.get("Image")))
    elif a[0] == "mounts":
        i = cid(a[1])
        _, b = req("GET", "/containers/%s/json" % i)
        for m in json.loads(b)["Mounts"]:
            print("%-55s -> %s" % (m["Source"], m["Destination"]))
    elif a[0] == "exec":
        i = cid(a[1])
        sh = " ".join(a[2:])
        _, b = req("POST", "/containers/%s/exec" % i,
                   json.dumps({"Cmd": ["sh", "-lc", sh], "AttachStdout": True,
                               "AttachStderr": True}),
                   {"Content-Type": "application/json"})
        eid = json.loads(b)["Id"]
        st, b = req("POST", "/exec/%s/start" % eid,
                    json.dumps({"Detach": False, "Tty": False}),
                    {"Content-Type": "application/json"})
        # multiplexed stream：剥掉 8 字节帧头
        out = b""
        p = 0
        while p + 8 <= len(b):
            n = int.from_bytes(b[p + 4:p + 8], "big")
            p += 8
            out += b[p:p + n]
            p += n
        sys.stdout.buffer.write(out)
        _, b2 = req("GET", "/exec/%s/json" % eid)
        return json.loads(b2).get("ExitCode", st)
    elif a[0] == "cpout":
        i = cid(a[1])
        _, b = req("GET", "/containers/%s/archive?path=%s" % (i, quote(a[2], safe="/")))
        import tarfile, io
        tf = tarfile.open(fileobj=io.BytesIO(b), mode="r|")
        for m in tf:
            if m.isfile():
                sys.stdout.buffer.write(tf.extractfile(m).read())
    elif a[0] == "cpin":
        i = cid(a[1])
        data = sys.stdin.buffer.read()
        import tarfile, io, os
        base = os.path.basename(a[2])
        buf = io.BytesIO()
        tf = tarfile.open(fileobj=buf, mode="w")
        info = tarfile.TarInfo(base)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
        tf.close()
        payload = buf.getvalue()
        d = a[2].rsplit("/", 1)[0] or "/"
        from urllib.parse import quote
        d = quote(d, safe="/")
        st, b = req("PUT", "/containers/%s/archive?path=%s" % (i, d), payload,
                    {"Content-Type": "application/x-tar"})
        print("PUT", st, b[:200].decode("utf-8", "ignore"))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    cmd(sys.argv[1:])