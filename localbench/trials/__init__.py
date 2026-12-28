"""The trials. One file each; the file name is the word typed after `python bench.py`.

A trial module exposes:
    DEFAULTS                    its settings, overridden by the [<trial>] table of the configuration
    arguments(parser)           its own command-line options
    settings_from(options)      the settings given on the command line
    run(candidate, settings, words, say) -> {"results": [...], "complete": bool, ...}
    lines(document, words)      the few lines to share, from a saved result
    table(document, reference, words)   the same result as Markdown, for the report
"""
