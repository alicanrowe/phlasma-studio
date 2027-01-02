"""Runs made by tests never land in the real run store of whoever runs them."""
import os
import tempfile

os.environ.setdefault("PHLASMA_APP_HOME", tempfile.mkdtemp(prefix="phlasma_test_home_"))
