"""phlasma.router: one prompt box, many models. Routes each prompt to the cheapest backend that can do it.

Run:  python -m phlasma.router  [--port 8787] [--host 127.0.0.1] [--data DIR]
See router/README.md. Standard library only, plus `anthropic` for the Claude backends.
"""
