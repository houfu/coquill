"""Lint: the code registry (frozen), the runner and the naming lint.

Nothing is imported here: ``template.compiler`` imports ``lint.naming`` and
``lint.runner`` imports the compiler, so importing the runner from the package
init would make an import cycle. Import the submodules directly.
"""
