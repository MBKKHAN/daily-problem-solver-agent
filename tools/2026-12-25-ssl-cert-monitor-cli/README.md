# SSL Certificate Expiry & Cipher Auditor CLI

A robust, standard-library-only Python CLI tool to audit SSL/TLS certificates across multiple endpoints for expiration windows and protocol metadata.

## Features
- Batch check multiple domains via CLI arguments or text files.
- Warns when certificates are nearing expiration based on custom day thresholds.
- Outputs plain text tables or machine-readable JSON.

## Installation & Setup
No external packages required. Uses Python 3.8+ standard library (`ssl`, `socket`, `argparse`).

## Usage Examples

### Audit specific hosts
```bash
python main.py --hosts example.com api.example.com:8443
```

### Audit from file and output JSON
```bash
python main.py --file domains.txt --format json --warn-days 45
```
