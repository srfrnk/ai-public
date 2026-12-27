#compdef strata

_strata() {
    local -a commands
    commands=(
        'up:Start Strata service container in background'
        'down:Stop Strata service container'
        'restart:Restart Strata service container'
        'status:Check status of container and service API'
        'build:Build or rebuild Strata Docker image'
        'open:Open Strata Admin Web UI in default browser'
        'monitor:Open the chat page Monitor tab (#monitor)'
        'api-monitor:Open the standalone Strata API Monitor page (/api-monitor)'
        'models:List configured model profiles in config/strata.yaml'
        'patch-sampling:Write sampling and thinking-budget defaults into the run config'
        'completion:Generate or install shell completion (bash/zsh)'
    )

    _arguments -C \
        '1: :->command' \
        '*:: :->args'

    case $state in
        command)
            _describe -t commands 'strata commands' commands
            ;;
        args)
            case $line[1] in
                up|start|restart)
                    local -a model_profiles
                    model_profiles=(${(f)"$(strata models 2>/dev/null | awk '{print ($1 == "*" ? $2 : $1)}')"})
                    _describe -t model_profiles 'model profile' model_profiles
                    ;;
                completion)
                    local -a shells
                    shells=('bash:Generate Bash completion script' 'zsh:Generate Zsh completion script' 'install:Install completions to ~/.bashrc and ~/.zshrc')
                    _describe -t shells 'shell' shells
                    ;;
                monitor|api-monitor)
                    local -a monitor_opts
                    monitor_opts=('--enable:Turn the API request monitor on before opening it')
                    _describe -t monitor_opts 'monitor options' monitor_opts
                    ;;
            esac
            ;;
    esac
}

alias str='strata'
compdef _strata strata str 2>/dev/null || true
