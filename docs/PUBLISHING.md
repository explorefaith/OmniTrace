# Publishing OmniTrace Toolkit to PyPI

The project is a PEP 517/518 package built with `setuptools`. Distribution name: **`omnitrace-toolkit`**. Import package: **`omnitrace_toolkit`**. Console command: **`omnitrace-toolkit`**.

> `omnitrace` is already used by an unrelated project on PyPI, so this package must not be published under that name. Verify `omnitrace-toolkit` availability again right before the first upload.

## 1. Pre-release checks

```bash
cd OmniTrace
source .venv/bin/activate                  # Windows: .venv\Scripts\activate
python -m pip install -r requirements-dev.txt
python -m pytest
python -m compileall -q omnitrace_toolkit tests scripts main.py
```

Check version consistency:

- `omnitrace_toolkit/core/constants.py` → `VERSION`
- `pyproject.toml` → `project.version`
- `README.md` version references

For a new release, update all three and commit before tagging.

## 2. Build

```bash
rm -rf dist build *.egg-info
python -m build
python -m twine check dist/*
```

Expected artifacts:

```text
dist/omnitrace_toolkit-1.0.0-py3-none-any.whl
dist/omnitrace_toolkit-1.0.0.tar.gz
```

The wheel is pure Python (`py3-none-any`) and includes:

- `omnitrace_toolkit/` code (core, extractors, tools, reports, UI/CLI)
- `omnitrace_toolkit/config/settings.toml`
- `omnitrace_toolkit/themes/*.toml`
- `omnitrace_toolkit/plugins/sidecar_notes.py` and its README
- `omnitrace_toolkit/py.typed`
- `LICENSE`, `README.md` metadata, console entry point `omnitrace-toolkit`

## 3. Test the built wheel in a clean environment

```bash
python -m venv /tmp/omnitrace-wheel-test
source /tmp/omnitrace-wheel-test/bin/activate     # Windows: ...\Scripts\activate
python -m pip install --upgrade pip
python -m pip install dist/omnitrace_toolkit-1.0.0-py3-none-any.whl

omnitrace-toolkit --version
python -m omnitrace_toolkit --version
python -c "import omnitrace_toolkit as ot; print(ot.__version__, len(ot.list_workflows()), len(ot.list_themes()))"
omnitrace-toolkit --no-color plugins list
```

Run the API smoke test from a directory **outside** the repository so the installed wheel (not the source tree) is imported:

```bash
cd /tmp
python - <<'PY'
import omnitrace_toolkit as ot
print(ot.__file__)
r = ot.analyze("/path/to/example.txt", options={"ocr_enabled": False})
print(r.file_type.kind, r.hashes["sha256"])
print([p.name for p in ot.generate_report(r, "/tmp/ot-reports", "json,html")])
PY
```

Also confirm the source distribution rebuilds:

```bash
python -m pip wheel dist/omnitrace_toolkit-1.0.0.tar.gz --no-deps -w /tmp/ot-sdist-wheel
```

## 4. Publish to TestPyPI first (recommended)

Create a PyPI API token at <https://pypi.org/manage/account/token/> (and a TestPyPI token at <https://test.pypi.org/manage/account/token/>). Never commit tokens or put them in shell history if others can read it.

```bash
export TWINE_USERNAME=__token__
export TWINE_PASSWORD=pypi-...          # TestPyPI token
python -m twine upload --repository testpypi dist/*
```

Test installing from TestPyPI in a fresh venv:

```bash
python -m pip install --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ omnitrace-toolkit
```

## 5. Publish to PyPI

```bash
export TWINE_USERNAME=__token__
export TWINE_PASSWORD=pypi-...          # Production PyPI token
python -m twine upload dist/*
```

Verify the project page and installation:

```bash
python -m pip install --upgrade omnitrace-toolkit
omnitrace-toolkit --version
```

## 6. Tag the release on GitHub

```bash
git tag -a v1.0.0 -m "OmniTrace Toolkit 1.0.0"
git push origin v1.0.0
gh release create v1.0.0 dist/* --title "OmniTrace Toolkit 1.0.0" --notes "Initial release."
```

## Optional: GitHub Actions Trusted Publishing

Instead of storing a token, configure a PyPI Trusted Publisher for this GitHub repository and workflow, then add a release workflow using `pypa/gh-action-pypi-publish`. This avoids long-lived PyPI tokens. Only enable it when you are ready to publish.

## Checklist

- [ ] `python -m pytest` passes
- [ ] `VERSION` / `pyproject.toml` version updated
- [ ] `dist/` rebuilt cleanly and `twine check dist/*` passes
- [ ] clean-venv wheel install works (API + CLI + themes/plugins/config data)
- [ ] sdist rebuilds
- [ ] TestPyPI upload and install tested
- [ ] Production PyPI upload
- [ ] GitHub tag/release created
- [ ] `dist/` is git-ignored (do not commit build artifacts)
