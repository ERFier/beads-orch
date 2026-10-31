# orch's completion in zsh, sourced at the end of ~/.zshrc (after oh-my-zsh's compinit).
# Uses orch's native zsh loader (`orch completion zsh`, ADR-0077), which shows ticket titles.
# It loads on the first Tab, so a new shell does not start orch's Python.
if (( $+commands[orch] && $+functions[compdef] )); then
    _orch_lazy() {
        # The loader's eval branch registers _python_argcomplete_orch with compdef.
        source <(command orch completion zsh 2>/dev/null)
        (( $+functions[_python_argcomplete_orch] )) && _python_argcomplete_orch "$@"
    }
    compdef _orch_lazy orch
fi
