'Configure UTF-8 output for command-line tools whose output is captured on Windows.'
import sys


def enable_utf8(line_buffering=None):
    """Reconfigure stdout and stderr to utf-8. Safe to call more than once.

    `errors="backslashreplace"`, not "strict" and not "replace". Strict would
    reintroduce the abort this exists to prevent. "replace" was the first
    choice and it was wrong: utf-8 can already encode every marker these
    tools print, so the handler NEVER fires on them. The only text it ever
    acts on is genuinely malformed - a lone surrogate out of a subprocess,
    say - and turning that into "?" destroys the evidence of a real bug.
    backslashreplace keeps the report running AND keeps the bytes legible.

    Returns the list of streams it actually changed, so a caller - or a test -
    can tell the difference between "reconfigured" and "silently did nothing",
    which is the distinction this whole module exists to preserve.
    """
    changed = []
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            if line_buffering is None:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            else:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace",
                                   line_buffering=line_buffering)
        except (AttributeError, ValueError, OSError):
            # Under pytest, a subprocess pipe wrapper, or an already-detached
            # stream there may be no reconfigure at all. That is not an error
            # worth failing a measurement over - but it is NOT reported as a
            # success either, which is what the return value is for.
            continue
        changed.append(name)
    return changed
