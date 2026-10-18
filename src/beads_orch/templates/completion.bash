# bash completion for orch, rendered by `orch completion bash`.
# Load it with `source <(orch completion bash)`.

# Offer the words of $1 that start with $cur (words are validated at render time).
_orch_words() {
    local w
    for w in $1; do
        [[ $cur != -* && $w == -* ]] && continue
        [[ $w == "$cur"* ]] && COMPREPLY+=("$w")
    done
}

# Offer the values `orch __complete $1` prints, each as one literal shell word.
_orch_values() {
    local line q
    while IFS= read -r line; do
        if [[ $line == "$cur"* ]]; then
            printf -v q '%q' "$line"
            COMPREPLY+=("$q")
        fi
    done < <(command orch __complete "$1" 2>/dev/null)
}

# $1: option and choice words, $2: `option=kind` pairs, $3: kind of the positional.
_orch_sub() {
    local spec prev=${COMP_WORDS[COMP_CWORD-1]}
    for spec in $2; do
        if [[ $prev == "${spec%%=*}" ]]; then
            [[ -n ${spec#*=} ]] && _orch_values "${spec#*=}"
            return 0
        fi
    done
    _orch_words "$1"
    if [[ $cur != -* && -n $3 ]]; then
        _orch_values "$3"
    fi
}

_orch() {
    local cur=${COMP_WORDS[COMP_CWORD]} i=1 w sub=
    COMPREPLY=()
    while (( i < COMP_CWORD )); do
        w=${COMP_WORDS[i]}
        case $w in
            --config) i=$((i + 2)); continue ;;
            -*) ;;
            *) sub=$w; break ;;
        esac
        i=$((i + 1))
    done
    if [[ -z $sub ]]; then
        if (( COMP_CWORD > 1 )) && [[ ${COMP_WORDS[COMP_CWORD-1]} == --config ]]; then
            return 0
        fi
        if [[ $cur == -* ]]; then
            _orch_words '@ORCH_TOP@'
        else
            _orch_words '@ORCH_COMMANDS@'
        fi
        return 0
    fi
    case $sub in
@ORCH_CASES@
    esac
}

complete -o default -F _orch orch
