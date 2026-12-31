# Contributing to Tabular Doctor

Thanks for your interest. Bug reports with a small reproducible example are
the most useful contribution.

## Development

Requires the Python version stated in the README. There are no runtime
dependencies.

```bash
git clone https://github.com/yipingzhang169-sudo/tabular-doctor.git
cd tabular-doctor
python -m pip install -e .
python -m unittest discover -s tests -v
```

## Guidelines

- Keep the zero-runtime-dependency rule; use only the standard library.
- Add or update a test for every behavior change, and make sure the full
  suite passes before opening a pull request.
- Do not include personal files or proprietary data in issues, tests or
  fixtures — use small synthetic examples.
- Document user-visible changes in `CHANGELOG.md` under an "Unreleased"
  heading.

## Reporting bugs

Open a GitHub issue with: what you ran, what you expected, what happened,
your OS and Python version, and a minimal synthetic input that reproduces it.
