"""Day-1 READ-ONLY probe of a FANUC robot controller (R-30iB Plus).

Finds which interfaces answer and downloads diagnostic files, so we know the installed options and
the channels to use. It never writes to the controller: only TCP connects, HTTP GET and FTP download/list.

Usage:
    python tools/probe_controller.py <controller-ip> [--ftp-user USER] [--ftp-password PW] [--timeout 3]

Report: data/probe/<ip>_<timestamp>/report.md plus every downloaded file next to it.
Standard library only (works on an offline PC).
"""
import argparse
import datetime as dt
import ftplib
import io
import json
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Ports to check. Meaning per docs/01_FANUC_DATA_INVENTORY.md; port numbers marked [A] there are assumptions.
TCP_PORTS = {
    21: 'FTP (MD: files, backups)',
    23: 'Telnet KCL (legacy)',
    80: 'HTTP web server / CGTP',
    4840: 'OPC UA server (option)',
    16001: 'RMI (option R912, NOT used: it takes control)',
    18245: 'SNPX / SRTP (option R553/R651)',
}
# Diagnostic files on the MD: device. Missing ones are reported, not an error.
MD_FILES = ['summary.dg', 'curpos.dg', 'iostate.dg', 'sftysig.dg', 'errall.ls', 'errhist.ls', 'version.dg']
HTTP_PATHS = ['/', '/MD/SUMMARY.DG', '/MD/CURPOS.DG']


def check_port(ip, port, timeout):
    t0 = time.perf_counter()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True, round((time.perf_counter() - t0) * 1000, 1)
    except OSError as error:
        return False, type(error).__name__


def http_get(ip, path, timeout):
    try:
        with urllib.request.urlopen(f'http://{ip}{path}', timeout=timeout) as response:
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as error:
        return error.code, b''
    except (OSError, ValueError) as error:
        return type(error).__name__, b''


def ftp_probe(ip, user, password, timeout, out_dir):
    result = {'login': None, 'listing': [], 'files': {}}
    try:
        ftp = ftplib.FTP()
        ftp.connect(ip, 21, timeout=timeout)
        result['banner'] = ftp.getwelcome()
        ftp.login(user, password)
        result['login'] = 'ok'
    except (OSError, ftplib.Error) as error:
        result['login'] = f'failed: {error}'
        return result
    try:
        for device in ('/md:', 'md:'):
            try:
                ftp.cwd(device)
                break
            except ftplib.Error:
                continue
        try:
            result['listing'] = ftp.nlst()[:500]
        except ftplib.Error as error:
            result['listing'] = [f'listing failed: {error}']
        for name in MD_FILES:
            buffer = io.BytesIO()
            t0 = time.perf_counter()
            try:
                ftp.retrbinary(f'RETR {name}', buffer.write)
                (out_dir / name).write_bytes(buffer.getvalue())
                result['files'][name] = f'{len(buffer.getvalue())} bytes in {round((time.perf_counter() - t0) * 1000)} ms'
            except (OSError, ftplib.Error) as error:
                result['files'][name] = f'not read: {error}'
    finally:
        try:
            ftp.quit()
        except (OSError, ftplib.Error):
            ftp.close()
    return result


def feature_lines(out_dir):
    """Lines of summary.dg that look like installed options / software version."""
    path = out_dir / 'summary.dg'
    if not path.exists():
        return []
    text = path.read_text(errors='replace')
    keys = ('option', 'software', 'version', 'robot', 'f number', 'serial', 'r553', 'r651', 'j519', 'r912', 'opc', 'snpx')
    return [line.rstrip() for line in text.splitlines() if any(k in line.lower() for k in keys)][:80]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('ip')
    parser.add_argument('--ftp-user', default='anonymous')
    parser.add_argument('--ftp-password', default='')
    parser.add_argument('--timeout', type=float, default=3.0)
    args = parser.parse_args()

    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    out_dir = Path(__file__).resolve().parent.parent / 'data' / 'probe' / f"{args.ip.replace(':', '_')}_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {'controller': args.ip, 'time': dt.datetime.now().isoformat(timespec='seconds'), 'ports': {}, 'http': {}}

    print(f'Probing {args.ip} (read-only) ...')
    for port, meaning in TCP_PORTS.items():
        is_open, detail = check_port(args.ip, port, args.timeout)
        report['ports'][port] = {'open': is_open, 'detail': detail, 'meaning': meaning}
        print(f"  TCP {port:<5} {'OPEN  ' if is_open else 'closed'} {detail!s:>8}  {meaning}")

    if report['ports'][80]['open']:
        for path in HTTP_PATHS:
            status, body = http_get(args.ip, path, args.timeout)
            report['http'][path] = {'status': status, 'bytes': len(body)}
            if body:
                (out_dir / ('http_' + (path.strip('/').replace('/', '_') or 'index.html'))).write_bytes(body)
            print(f'  HTTP GET {path:<16} -> {status} ({len(body)} bytes)')

    if report['ports'][21]['open']:
        report['ftp'] = ftp_probe(args.ip, args.ftp_user, args.ftp_password, args.timeout, out_dir)
        print(f"  FTP login: {report['ftp']['login']}")
        for name, state in report['ftp'].get('files', {}).items():
            print(f'    {name:<12} {state}')

    report['summary_feature_lines'] = feature_lines(out_dir)
    (out_dir / 'report.json').write_text(json.dumps(report, indent=2, default=str))
    lines = [f"# Controller probe {args.ip} · {report['time']}", '', '| Port | Open | Detail | Meaning |', '|---|---|---|---|']
    lines += [f"| {p} | {'yes' if v['open'] else 'no'} | {v['detail']} | {v['meaning']} |" for p, v in report['ports'].items()]
    if report['http']:
        lines += ['', '## HTTP', *[f'- `{p}` → {v["status"]} ({v["bytes"]} bytes)' for p, v in report['http'].items()]]
    if 'ftp' in report:
        lines += ['', '## FTP', f"- login: {report['ftp']['login']}", *[f'- `{n}`: {s}' for n, s in report['ftp'].get('files', {}).items()]]
        lines += ['', f"MD: listing ({len(report['ftp'].get('listing', []))} entries): " + ', '.join(report['ftp'].get('listing', [])[:100])]
    if report['summary_feature_lines']:
        lines += ['', '## summary.dg lines about options / version', '```', *report['summary_feature_lines'], '```']
    (out_dir / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'\nReport: {out_dir / "report.md"}')
    return 0 if any(v['open'] for v in report['ports'].values()) else 1


if __name__ == '__main__':
    sys.exit(main())
