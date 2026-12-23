# Contributing to repodoctor

Thanks for helping! Small, focused pull requests are the easiest to merge.

## Before you start

- Search existing issues first; open an issue for anything non-trivial.
- One change per pull request, with a clear title.

## Making a change

1. Fork the repo and create a branch.
2. Make your change and add or update tests.
3. Run the test suite locally and make sure it passes.
4. Open a pull request describing what changed and why.

## Reporting bugs

Use the bug report template and include steps to reproduce, expected vs
actual behavior, and your environment.

## Dev setup

```bash
git clone https://github.com/MOULAYID/repodoctor
cd repodoctor
python -m unittest discover -s tests
python -m repodoctor check --local .
```

Python 3.11+, standard library only - no dependencies to install. Keep it that way: new checks must be pure functions over fixture data with tests, and console output must stay ASCII-safe (Windows CP1252).
