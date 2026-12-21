"""Does a stream send audio? One short, polite look at each: a few kilobytes, then goodbye."""
import ipaddress
import socket
import ssl
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

USER_AGENT = "radio-playlists-builder/1.0"
ENOUGH_BYTES = 4096
MAX_REDIRECTS = 6
OK, DEAD, UNKNOWN = "ok", "dead", "unknown"
TLS = ssl.create_default_context()


def judge(code, content_type, body):
    """
    DEAD only for an answer that says so. Refusals (401, 403, 451), overload and silence are UNKNOWN:
    many stations refuse data centres or other countries and play well for their listeners.
    """
    if code in (404, 410):
        return DEAD
    if code != 200:
        return UNKNOWN
    start = body.lstrip()[:200].lower()
    if start.startswith(b"#extm3u"):
        return OK if b"#EXT-X-" in body else DEAD
    if start.startswith(b"[playlist]") or start.startswith((b"<!doctype", b"<html")) or "text/html" in content_type:
        return DEAD
    return OK if len(body) >= ENOUGH_BYTES else UNKNOWN


def _connect(host, port, timeout):
    # Only public addresses, whatever the name says: the list is written by strangers.
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    infos = [i for i in infos if ipaddress.ip_address(i[4][0].split("%")[0]).is_global]
    if not infos:
        raise socket.gaierror("no public address")
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    return socket.create_connection(infos[0][4][:2], timeout)


def _get(url, timeout):
    p = urlsplit(url)
    secure = p.scheme == "https"
    sock = _connect(p.hostname, p.port or (443 if secure else 80), timeout)
    try:
        sock.settimeout(timeout)
        if secure:
            sock = TLS.wrap_socket(sock, server_hostname=p.hostname)
        target = (p.path or "/") + (f"?{p.query}" if p.query else "")
        sock.sendall(f"GET {target} HTTP/1.1\r\nHost: {p.netloc}\r\nUser-Agent: {USER_AGENT}\r\n"
                     "Accept: */*\r\nConnection: close\r\n\r\n".encode("latin1", "replace"))
        data, end = b"", time.monotonic() + timeout * 1.5
        while time.monotonic() < end:
            head, split, body = data.partition(b"\r\n\r\n")
            if split and (len(body) >= ENOUGH_BYTES or head.split(b" ")[1:2] != [b"200"] or b"#EXT-X-" in body):
                break
            try:
                chunk = sock.recv(16384)
            except TimeoutError:
                break
            if not chunk or len(data) > 262144:
                break
            data += chunk
        lines = data.partition(b"\r\n\r\n")[0].decode("latin1").split("\r\n")
        status = lines[0].split()
        code = int(status[1]) if len(status) > 1 and status[1].isdigit() else 0
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        return code, headers, data.partition(b"\r\n\r\n")[2]
    finally:
        sock.close()


def probe(url, timeout):
    try:
        for _ in range(MAX_REDIRECTS):
            code, headers, body = _get(url, timeout)
            if code in (301, 302, 303, 307, 308) and headers.get("location"):
                url = urljoin(url, headers["location"])
                if urlsplit(url).scheme not in ("http", "https"):
                    return DEAD
                continue
            return judge(code, headers.get("content-type", "").lower(), body)
        return DEAD
    except (socket.gaierror, ssl.SSLCertVerificationError, ConnectionRefusedError):
        return DEAD
    except Exception:  # timeouts, resets, malformed answers: nothing learned about the station
        return UNKNOWN


def lanes(stations, per_host):
    """
    [stations] in lanes, each tested one after the other: at most [per_host] lanes for one host, so
    no host gets more visits than that at once, and no worker stands waiting for its turn at one.
    The longest lanes come first, as they take the longest.
    """
    by_host = defaultdict(list)
    for s in stations:
        by_host[urlsplit(s["url"]).hostname].append(s)
    split = [of_host[i::per_host] for of_host in by_host.values() for i in range(min(per_host, len(of_host)))]
    return sorted(split, key=len, reverse=True)


def _probe_all(stations, workers, per_host, timeout):
    def run(lane):
        return [(s["uuid"], probe(s["url"], timeout)) for s in lane]

    with ThreadPoolExecutor(workers) as pool:
        return {uuid: result for done in pool.map(run, lanes(stations, per_host)) for uuid, result in done}


def probe_all(stations, workers=200, per_host=12):
    """uuid -> OK, DEAD or UNKNOWN. What did not play gets a second, more patient try."""
    results = _probe_all(stations, workers, per_host, 6)
    again = [s for s in stations if results[s["uuid"]] != OK]
    results.update(_probe_all(again, max(1, workers // 2), per_host, 12))
    return results
