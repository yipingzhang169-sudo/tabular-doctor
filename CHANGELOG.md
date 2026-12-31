# Changelog

All notable changes to Tabular Doctor are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-31

First tagged release. The tool was developed and tested in the open before
this tag; 1.0.0 marks the CLI surface documented in the README as stable.

### Added

- CSV/TSV inspection (encoding/BOM/delimiter detection, structural issue reports) and safe UTF-8 normalization to a new file, with JSON output and documented exit codes.
- Bilingual (English/中文) README with install, usage and exit-code docs.
- Cross-platform CI (Ubuntu + Windows) running the unit test suite.
- `CONTRIBUTING.md` with development and reporting guidelines.
