# orch's completion in zsh, sourced at the end of ~/.zshrc (after oh-my-zsh's compinit).
# orch ships only a bash completion so far; zsh runs it through its bash layer.
# The script indexes arrays from 0 like bash, so it runs under ksh emulation.
# It loads on the first Tab, so a new shell does not start orch's Python.
if (( $+commands[orch] )); then
    autoload -U +X bashcompinit && bashcompinit
    _orch_zsh() {
        emulate -L ksh
        typeset -f _orch >/dev/null || source <(command orch completion bash 2>/dev/null)
        typeset -f _orch >/dev/null && _orch "$@"
    }
    complete -o default -F _orch_zsh orch
fi
