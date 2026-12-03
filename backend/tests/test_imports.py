# test_imports.py
#
# Imports every module, so a syntax or import error fails the tests
# instead of only showing up when the container starts.
##

import importlib
import pkgutil

import app


def test_every_module_imports():
    for module in pkgutil.walk_packages(app.__path__, prefix="app."):
        importlib.import_module(module.name)

### EOF
