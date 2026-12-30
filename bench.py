#!/usr/bin/env python3
"""local-ai-bench: what can an AI model really do on this computer?

    python bench.py speed                      # speed when the context grows
    python bench.py vision                     # reading documents (images)
    python bench.py office                     # office tasks through an agent tool, in a sandbox
    python bench.py fidelity --beta            # beta: how far a compressed file is from a more faithful one
    python bench.py report                     # one page to publish, from your results
    python bench.py machine                    # what the bench reads on this computer
    python bench.py speed --url http://127.0.0.1:8080 --engine "llama.cpp b6123, context 65536"

Standard library only: nothing to install. It talks only to the server you name. Documentation: README.md.
"""
import sys

if sys.version_info < (3, 11):
    sys.exit("local-ai-bench needs Python 3.11 or later; this is Python " + sys.version.split()[0])

from localbench.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
