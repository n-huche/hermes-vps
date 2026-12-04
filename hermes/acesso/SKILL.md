---
name: acesso-operador
description: Consultar o Mac e a VPS e solicitar operações administrativas com aprovação no Mac.
---

Use `python /opt/data/scripts/acesso-operador.py estado` para consultar nome, carga, disco e horário da última leitura das máquinas. Confira o horário antes de informar o estado. O Mac precisa estar ligado, com sessão iniciada e conectado ao Tailscale.

Para executar uma ação, use `python /opt/data/scripts/acesso-operador.py solicitar ACAO`. As ações disponíveis são `backup-vps`, `reiniciar-gateway-vps`, `abrir-desktop-mac` e `reiniciar-tunel-mac`. Explique o efeito ao operador e consulte o resultado com `python /opt/data/scripts/acesso-operador.py resultado ID`. Um pedido pendente, recusado, expirado ou de resultado indeterminado exige comunicação ao operador. Só confirme execução após o resultado concluído. Para outras operações ou mudanças irreversíveis, descreva a mudança e peça autorização e execução ao operador. A aprovação ocorre no Mac para cada pedido individual.

Conserve o material privado nos arquivos protegidos do Hermes. O recurso usa a conexão iniciada pelo Mac. O login SSH administrativo e as credenciais de recuperação pertencem ao operador.
