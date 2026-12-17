# Cloud Cost Anomaly Detector

A lightweight Python CLI tool that parses cloud billing CSV exports and highlights unexpected day-over-day cost spikes per service SKU.

## Features
- **Zero External Dependencies**: Built entirely with Python's standard library.
- **Customizable Sensitivity**: Set your own percentage increase threshold.
- **Actionable Output**: Clean tabular overview showing exactly when and where costs escalated.

## Requirements
- Python 3.8+
- pytest (for running tests)

## Usage

Run the script against a CSV export containing `date`, `service`, and `cost` columns:

```bash
python main.py sample_billings.csv --threshold 40
```

### Sample CSV Format (`sample_billings.csv`):
```csv
date,service,cost
2026-12-01,AmazonEC2,100.00
2026-12-02,AmazonEC2,105.00
2026-12-03,AmazonEC2,200.00
```

## Testing
Run pytest to execute the test suite:
```bash
pytest test_main.py
```
