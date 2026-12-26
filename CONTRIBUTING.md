# Contributing to oss-3do-bios

Thank you for your interest in contributing.

## Before you start

- Read [README.md](README.md) and [docs/STATUS.md](docs/STATUS.md) for current
  scope and limitations.
- This project is an independent, MIT-licensed boot ROM. Do not copy
  proprietary BIOS/OS code or game data into this repository.
- Keep changes focused and evidence-based.

## Ways to contribute

- Bug reports with reproducible steps and logs
- Documentation improvements
- Build/test/tooling improvements (when clearly scoped)
- Compatibility investigation notes (with anonymized evidence)
- Code changes that improve correctness, safety, or compatibility

## Development basics

### Build

```sh
make
```

### Tests

```sh
make test
```

Run the checks relevant to your change before opening a PR.

## Pull requests

- Keep PRs small and focused.
- Explain the problem, the change, and how it was verified.
- Do not claim verification you did not perform.
- Do not include unrelated refactors.
- Do not weaken safety gates or CI checks.

## Privacy and publication rules

Public contributions must not include:

- Personal information or secrets
- Local filesystem paths from private machines
- Commercial game titles or product names used as verification media
- Verification media file names or hashes
- Commercial game screenshots or copyrighted game assets
- Non-public/confidential information

Use anonymized identifiers only where necessary in technical evidence, following
[docs/PRIVACY.md](docs/PRIVACY.md).

## License

By contributing, you agree that your contributions are provided under the
repository's [MIT License](LICENSE), unless a file states otherwise.
