"""On The Money: personal finance and bookkeeping on PostgreSQL.

Subpackages:
    otm.config     environment and start-up configuration sets (JSON, including bank accounts); default data only seeds missing rows
    otm.importing  importing bank files (OFX and ANZ Excel) from an environment's incoming folders
    otm.web        the Flask application (pages, JSON API, templates and static files)

Run ``python -m otm --help`` for the command-line interface.
"""
