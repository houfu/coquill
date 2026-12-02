"""One module per CLI command. Each exposes ``run(args, ctx) -> Response``.

Commands never print and never call ``sys.exit``; they return a Response (or
raise a CoquillError). ``cli`` imports them lazily, so a broken command module
cannot stop the others from running.
"""
