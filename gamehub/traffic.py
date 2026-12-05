"""Every download reaches the internet through its own small door on this computer.
That is how GameHub knows the exact speed of each game, limits it, and shares the line between games.
The content stays encrypted between the store and its download tool; only the amount is counted."""
import socket
import threading
import time

PIECE = 1 << 18


class Lane:
    """One download: its share of the line, its speed and how much it received."""

    def __init__(self, weight):
        self.weight, self.cap, self.next = weight, 0.0, 0.0  # cap 0 = as fast as possible
        self.got, self.speed = 0, 0.0
        self.lock, self.open, self.socks = threading.Lock(), True, set()
        self.server = socket.create_server(("127.0.0.1", 0), backlog=128)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def env(self, socks):
        if socks:
            return {"ALL_PROXY": f"socks5://127.0.0.1:{self.port}"}
        return {"HTTPS_PROXY": f"http://127.0.0.1:{self.port}"}

    def pay(self, n):
        """Waits until `n` more bytes fit in the allowed speed."""
        with self.lock:
            self.got += n
            cap, now = self.cap, time.perf_counter()
            if not cap:
                return
            self.next = max(self.next, now - 0.1) + n / cap
            rest = self.next - now
        if rest > 0:
            time.sleep(min(rest, 5))

    def _keep(self, s):
        with self.lock:
            if self.open:
                self.socks.add(s)
                return s
        s.close()
        raise OSError("closed")

    def _drop(self, *socks):
        for s in socks:
            with self.lock:
                self.socks.discard(s)
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()

    def close(self):
        with self.lock:
            self.open, socks = False, list(self.socks)
        self.server.close()
        self._drop(*socks)

    # ---- the door itself: SOCKS5 for Steam's tool, HTTP CONNECT for the others
    def _accept(self):
        while True:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    @staticmethod
    def _exact(c, n):
        b = b""
        while len(b) < n:
            more = c.recv(n - len(b))
            if not more:
                raise OSError("closed")
            b += more
        return b

    def _serve(self, c):
        mine = [c]
        try:
            self._keep(c)
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            c.settimeout(20)
            take = lambda n: self._exact(c, n)   # noqa: E731
            first = take(1)
            if first == b"\x05":
                take(take(1)[0])
                c.sendall(b"\x05\x00")
                kind = take(4)[3]
                host = socket.inet_ntoa(take(4)) if kind == 1 else socket.inet_ntop(socket.AF_INET6, take(16)) if kind == 4 \
                    else take(take(1)[0]).decode("ascii")
                port, yes = int.from_bytes(take(2), "big"), b"\x05\x00\x00\x01" + bytes(6)
            else:
                head = first
                while not head.endswith(b"\r\n\r\n") and len(head) < 8192:
                    head += take(1)
                method, target = head.split(None, 2)[:2]
                if method != b"CONNECT":
                    c.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
                    return
                host, _, port = target.decode("ascii").rpartition(":")
                host, port, yes = host.strip("[]"), int(port), b"HTTP/1.1 200 OK\r\n\r\n"
            up = socket.create_connection((host, port), timeout=10)
            mine.append(self._keep(up))
            up.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            up.settimeout(None)
            c.settimeout(None)
            c.sendall(yes)
            threading.Thread(target=self._ask, args=(c, up), daemon=True).start()
            buf = memoryview(bytearray(PIECE))
            while True:
                cap = self.cap
                n = up.recv_into(buf[:max(8192, min(PIECE, int(cap / 16)))] if cap else buf)
                if not n:
                    break
                self.pay(n)
                c.sendall(buf[:n])
        except (OSError, ValueError, IndexError):
            pass
        finally:
            self._drop(*mine)

    def _ask(self, c, up):
        """What the tool sends to the store: small requests, never limited."""
        try:
            while b := c.recv(1 << 14):
                up.sendall(b)
            up.shutdown(socket.SHUT_WR)
        except OSError:
            self._drop(c, up)


def shares(lanes, limit, peak):
    """Bytes per second for every lane. A lane that does not use its part leaves it to the others."""
    if not limit and len(lanes) < 2:
        return [0.0] * len(lanes)
    left, rest, out = limit or max(peak * 1.2, 3e7), list(range(len(lanes))), [0.0] * len(lanes)
    while rest:
        total = sum(lanes[i].weight for i in rest)
        idle = [i for i in rest if lanes[i].speed * 1.3 + 5e5 < left * lanes[i].weight / total]
        if not idle or len(idle) == len(rest):
            for i in rest:
                out[i] = left * lanes[i].weight / total
            break
        for i in idle:                           # enough room to speed up again
            out[i] = lanes[i].speed * 1.3 + 5e5
            left -= out[i]
            rest.remove(i)
    return out


class Traffic:
    def __init__(self, limit=0):
        self.limit, self.lanes, self.running = limit, {}, False
        self.lock = threading.Lock()

    def open(self, uid, weight=1.0):
        lane = Lane(weight)
        with self.lock:
            first, self.running = not self.running, True
            self.lanes[uid] = lane
        if first:
            threading.Thread(target=self._share, daemon=True).start()
        return lane

    def close(self, uid):
        with self.lock:
            lane = self.lanes.pop(uid, None)
        if lane:
            lane.close()

    def _share(self):
        """Four times a second: measure every lane and divide the line again."""
        last, recent, t0 = {}, [0.0], time.perf_counter()
        while True:
            time.sleep(0.25)
            with self.lock:
                lanes = list(self.lanes.items())
                if not lanes:
                    self.running = False
                    return
            t1 = time.perf_counter()
            for uid, x in lanes:
                x.speed += ((x.got - last.get(x, x.got)) / (t1 - t0) - x.speed) * 0.3
            last, t0 = {x: x.got for _, x in lanes}, t1
            recent = recent[-240:] + [sum(x.speed for _, x in lanes)]
            for (_, x), cap in zip(lanes, shares([x for _, x in lanes], self.limit, max(recent))):
                x.cap = cap
