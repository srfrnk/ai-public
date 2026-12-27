# Bash completion for strata CLI

_strata_completion() {
    local cur prev words cword
    _init_completion || return

    local commands="up down restart status build open monitor api-monitor models patch-sampling completion"

    if [[ ${cword} -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "${commands}" -- "${cur}") )
        return 0
    fi

    case "${words[1]}" in
        up|start|restart)
            if [[ ${cword} -eq 2 ]]; then
                local models
                models=$(strata models 2>/dev/null | awk '{print ($1 == "*" ? $2 : $1)}')
                COMPREPLY=( $(compgen -W "${models}" -- "${cur}") )
            fi
            ;;
        completion)
            if [[ ${cword} -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "bash zsh install" -- "${cur}") )
            fi
            ;;
        monitor|api-monitor)
            if [[ ${cur} == -* ]]; then
                COMPREPLY=( $(compgen -W "--enable" -- "${cur}") )
            fi
            ;;
        *)
            ;;
    esac
}

alias str='strata'
complete -F _strata_completion strata str
