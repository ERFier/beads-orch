# Static completion loader for orch (ADR-0077); do not edit by hand.
# Regenerate: orch completion fish (header lines start with '# Static' and '# Regenerate').

function __fish_orch_complete
    set -lx _ARGCOMPLETE 1
    set -lx _ARGCOMPLETE_DFS \t
    set -lx _ARGCOMPLETE_IFS \n
    set -lx _ARGCOMPLETE_SUPPRESS_SPACE 1
    set -lx _ARGCOMPLETE_SHELL fish
    set -lx COMP_LINE (commandline -p)
    set -lx COMP_POINT (string length (commandline -cp))
    set -lx COMP_TYPE
    if set -q _ARC_DEBUG
        orch 8>&1 9>&2 1>&9 2>&1
    else
        orch 8>&1 9>&2 1>/dev/null 2>&1
    end
end
complete --command orch -f -a '(__fish_orch_complete)'
