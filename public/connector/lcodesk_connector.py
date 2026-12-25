#!/usr/bin/env python3
"""
LCO Desk network connector: runs at the operator's office and tells LCO Desk which customers' modems are online.

It reads the operator's own PPPoE server (MikroTik RouterOS API) every few minutes and sends ONLY:
PPPoE user name, online yes/no, MAC, IP, uptime, disabled yes/no. The router password never leaves this machine,
and nothing connects INTO the operator's network: this program only sends data OUT to LCO Desk (HTTPS).

Setup (any always-on PC / Raspberry Pi / server at the office, Python 3.9+):
    pip install requests librouteros
    copy config.example.ini to config.ini and fill it in
    python lcodesk_connector.py --once      # one test run, prints what it sent
    python lcodesk_connector.py             # keeps running (every INTERVAL seconds)

On the MikroTik: make a READ-ONLY user for this program (System > Users, group "read"), and allow the API
service (IP > Services > api, port 8728; or api-ssl 8729) only from this PC's IP address.
"""
import argparse
import configparser
import json
import logging
import re
import ssl
import sys
import time
from pathlib import Path

VERSION = "1.0"
log = logging.getLogger("lcodesk-connector")

UPTIME_PART = re.compile(r"(\d+)([wdhms])")
UNIT_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def uptime_seconds(text):
    """RouterOS uptime '1w2d03:04:05' or '2d3h4m5s' → seconds (None if unknown)."""
    if not text:
        return None
    text = str(text).strip()
    total, rest = 0, text
    clock = re.search(r"(\d+):(\d{2}):(\d{2})$", text)
    if clock:
        h, m, s = (int(x) for x in clock.groups())
        total += h * 3600 + m * 60 + s
        rest = text[:clock.start()]
    parts = UPTIME_PART.findall(rest)
    if not parts and not clock:
        return None
    return total + sum(int(n) * UNIT_SECONDS[u] for n, u in parts)


def to_bool(value):
    return str(value).strip().lower() in ("true", "yes", "1")


def mikrotik_devices(secrets, active):
    """Every PPPoE secret is a subscriber; the ones in /ppp/active are online right now."""
    online = {}
    for a in active:
        name = str(a.get("name", "")).strip()
        if name:
            online[name] = a
    devices = []
    names = set()
    for s in secrets:
        name = str(s.get("name", "")).strip()
        if not name or name in names:
            continue
        names.add(name)
        a = online.get(name)
        devices.append({
            "key": name, "online": a is not None, "disabled": to_bool(s.get("disabled", False)),
            "mac": (a or {}).get("caller-id", "") or "", "ip": (a or {}).get("address", "") or "",
            "uptime": uptime_seconds((a or {}).get("uptime")) if a else None,
        })
    for name, a in online.items():   # online but no secret here (RADIUS users): still report them
        if name not in names:
            devices.append({"key": name, "online": True, "disabled": False, "mac": a.get("caller-id", "") or "",
                            "ip": a.get("address", "") or "", "uptime": uptime_seconds(a.get("uptime"))})
    return devices


def read_mikrotik(cfg):
    from librouteros import connect

    kwargs = dict(host=cfg["host"], username=cfg["user"], password=cfg["password"], port=int(cfg.get("port", 8728)),
                  timeout=20)
    if to_bool(cfg.get("ssl", "no")):
        ctx = ssl.create_default_context()
        if not to_bool(cfg.get("verify_certificate", "yes")):
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl_wrapper"] = ctx.wrap_socket
    api = connect(**kwargs)
    try:
        secrets = list(api.path("ppp", "secret").select("name", "disabled"))
        active = list(api.path("ppp", "active").select("name", "address", "caller-id", "uptime"))
    finally:
        api.close()
    return mikrotik_devices(secrets, active)


def send(cfg, devices, source):
    import requests

    r = requests.post(cfg["url"].rstrip("/") + "/api/network/report", timeout=60,
                      headers={"Authorization": f"Connector {cfg['token']}", "Content-Type": "application/json",
                               "User-Agent": f"lcodesk-connector/{VERSION}"},
                      data=json.dumps({"source": source, "complete": True, "devices": devices}))
    if r.status_code != 200:
        raise RuntimeError(f"LCO Desk answered {r.status_code}: {r.text[:200]}")
    return r.json()


def run_once(config):
    lc, mt = config["lcodesk"], config["mikrotik"]
    devices = read_mikrotik(mt)
    result = send(lc, devices, "mikrotik")
    online = sum(1 for d in devices if d["online"])
    log.info("sent %d devices (%d online): %s", len(devices), online, result)
    return result


def main():
    ap = argparse.ArgumentParser(description="LCO Desk network connector")
    ap.add_argument("--config", default=str(Path(__file__).with_name("config.ini")))
    ap.add_argument("--once", action="store_true", help="run one time and stop")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = configparser.ConfigParser()
    if not config.read(args.config):
        sys.exit(f"Config not found: {args.config} (copy config.example.ini to config.ini)")
    interval = max(60, int(config["lcodesk"].get("interval", 300)))
    while True:
        try:
            run_once(config)
        except Exception as e:  # keep running: the router or internet may be down for a while
            log.error("report failed: %s", e)
            if args.once:
                sys.exit(1)
        if args.once:
            return
        time.sleep(interval)


if __name__ == "__main__":
    main()
