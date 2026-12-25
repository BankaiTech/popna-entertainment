# LCO Desk network connector

Shows in LCO Desk which broadband customers are online, offline or switched off, from the operator's own
MikroTik PPPoE server. Runs on any always-on machine at the office. It only sends data out to LCO Desk; nothing
connects into the office network, and the router password stays in `config.ini` on that machine.

## Install (Windows or Linux)

1. Install Python 3.9 or newer.
2. In this folder: `pip install requests librouteros`
3. LCO Desk → Stock → Network → **Add connector** → copy the token (shown once).
   Download `lcodesk_connector.py` and `config.example.ini` from https://lcodesk.in/connector/
4. On the MikroTik:
   - System → Users → add user `lcodesk`, group **read**.
   - IP → Services → `api` (8728): set **Available From** to this PC's IP only.
5. Copy `config.example.ini` to `config.ini`, fill in the token and the router details.
6. Test: `python lcodesk_connector.py --once` → it prints how many devices it sent.
7. Keep it running:
   - **Windows:** Task Scheduler → new task "At startup" → `python C:\lcodesk\lcodesk_connector.py`.
   - **Linux / Raspberry Pi:** the systemd unit below.

```ini
# /etc/systemd/system/lcodesk-connector.service
[Unit]
Description=LCO Desk network connector
After=network-online.target

[Service]
WorkingDirectory=/opt/lcodesk-connector
ExecStart=/usr/bin/python3 /opt/lcodesk-connector/lcodesk_connector.py
Restart=always
User=nobody

[Install]
WantedBy=multi-user.target
```
`sudo systemctl enable --now lcodesk-connector`

## How customers are matched

A PPPoE user name (or the MAC) is matched to the customer whose box / ONU number, customer ID or mobile is the
same, or to the customer the modem with that serial / MAC was given to in Stock. Anything not matched shows in
LCO Desk under **Not matched**, where the owner links it by hand once.

## Other equipment

OLTs (Huawei, ZTE, V-Sol, Syrotech...) for ONU signal levels are not supported yet: tell LCO Desk the brand and
model. The report format (`POST /api/network/report`) is the same for every source.
