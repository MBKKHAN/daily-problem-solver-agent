"""
SSL Certificate Expiry & Cipher Auditor CLI
Audits SSL/TLS certificates across domains for upcoming expiration and weak security properties.
"""

import sys
import argparse
import ssl
import socket
import json
from datetime import datetime, timezone


def check_endpoint(host, port=443, timeout=5):
    context = ssl.create_default_context()
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED

    result = {
        "host": host,
        "port": port,
        "status": "error",
        "error_message": None,
        "expires_at": None,
        "days_remaining": None,
        "issuer": None,
        "subject": None,
        "cipher": None,
        "version": None
    }

    try:
        start_time = datetime.now(timezone.utc)
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                cipher = ssock.cipher()
                version = ssock.version()

                not_after_str = cert.get('notAfter')
                # Format: 'May 15 12:00:00 2027 GMT'
                not_after = datetime.strptime(not_after_str, '%b %d %H:%M:%S %Y %Z').replace(tzinfo=timezone.utc)
                now = datetime.now(timezone.utc)
                days_remaining = (not_after - now).days

                issuer = dict(x[0] for x in cert.get('issuer', []))
                subject = dict(x[0] for x in cert.get('subject', []))

                result.update({
                    "status": "success",
                    "expires_at": not_after.isoformat(),
                    "days_remaining": days_remaining,
                    "issuer": issuer.get('commonName') or issuer.get('organizationName'),
                    "subject": subject.get('commonName'),
                    "cipher": cipher[0] if cipher else None,
                    "version": version
                })
    except Exception as e:
        result["error_message"] = str(e)

    return result


def main():
    parser = argparse.ArgumentParser(description="Audit SSL/TLS certificates for endpoints.")
    parser.add_argument("--hosts", nargs="+", help="List of hostnames to check")
    parser.add_argument("--file", help="File containing hostnames, one per line")
    parser.add_argument("--warn-days", type=int, default=30, help="Days remaining threshold for warnings")
    parser.add_argument("--format", choices=["json", "text"], default="text", help="Output format")

    args = parser.parse_args()

    hosts = []
    if args.hosts:
        hosts.extend(args.hosts)
    if args.file:
        try:
            with open(args.file, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#'):
                        hosts.append(line)
        except Exception as e:
            print(f"Error reading file: {e}", file=sys.stderr)
            sys.exit(1)

    if not hosts:
        print("Error: No hosts provided via --hosts or --file.", file=sys.stderr)
        sys.exit(1)

    results = []
    has_warnings = False

    for host_entry in hosts:
        if ":" in host_entry:
            h, p = host_entry.rsplit(":", 1)
            port = int(p)
        else:
            h, port = host_entry, 443

        res = check_endpoint(h, port)
        results.append(res)

        if res["status"] == "success":
            if res["days_remaining"] <= args.warn_days:
                has_warnings = True
        else:
            has_warnings = True

    if args.format == "json":
        print(json.dumps(results, indent=2))
    else:
        print(f"{"HOST":<30} {"VERSION":<10} {"DAYS LEFT":<12} {"ISSUER":<25} {"STATUS":<10}")
        print("-" * 90)
        for r in results:
            if r["status"] == "success":
                status_str = "OK"
                if r["days_remaining"] <= args.warn_days:
                    status_str = "WARNING"
                print(f"{r['host']:<30} {r['version']:<10} {r['days_remaining']:<12} {str(r['issuer']):<25} {status_str:<10}")
            else:
                print(f"{r['host']:<30} {"N/A":<10} {"N/A":<12} {"N/A":<25} {"ERROR":<10}")
                print(f"  -> Error: {r['error_message']}")

    if has_warnings:
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
