"""The trials. One file each; the file name is the word typed after `python bench.py`.

A trial module exposes:
    DEFAULTS                    its settings, overridden by the [<trial>] table of the configuration
    arguments(parser)           its own command-line options
    settings_from(options)      the settings given on the command line
    run(candidate, settings, words, say) -> {"results": [...], "complete": bool, ...}
    lines(document, words)      the few lines to share, from a saved result
    table(document, reference, words)   the same result as Markdown, for the report

A trial whose method is not settled also says BETA = True: it runs only when the person asks for the beta
trials (--beta, or beta = true in the settings), and its results say that it is one.
"""
import pkgutil


def beta(module) -> bool:
    """A trial still in beta: off unless the person asks for it."""
    return bool(getattr(module, "BETA", False))


def names() -> list[str]:
    """The trials that exist: the files of this folder."""
    return sorted(module.name for module in pkgutil.iter_modules(__path__))
