# Contributing to California Climate Model

Thank you for your interest in contributing to the California Climate Model!

## Development Setup

```bash
git clone https://github.com/cole-dexter/california-climate-model.git
cd california-climate-model
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

## Running Tests & Quality Checks

```bash
# Run the full test suite with coverage
pytest tests/ -v --cov=src --cov-report=term-missing

# Lint with ruff
ruff check src/ tests/
```

## Pull Request Guidelines

1. Fork the repository and create a descriptive feature branch (`git checkout -b feat/your-feature`).
2. Keep scientific equations documented with peer-reviewed citations and unit-tested against known reference values.
3. Ensure all existing and new tests pass (`pytest tests/ -v`).
4. Never commit `.env` files, API keys, or real credentials.
5. Submit a Pull Request with a clear summary of your changes.
