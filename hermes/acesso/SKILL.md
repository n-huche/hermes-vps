---
name: acesso-operador
description: Consultar o Mac e a VPS e solicitar operações administrativas com aprovação no Mac.
---

Use `python /opt/data/scripts/acesso-operador.py estado` para consultar nome, carga, disco e horário da última leitura das máquinas. Confira o horário antes de informar o estado. O Mac precisa estar ligado, com sessão iniciada e conectado ao Tailscale.

Para executar uma ação, use `python /opt/data/scripts/acesso-operador.py solicitar ACAO`. As ações disponíveis são `backup-vps`, `reiniciar-gateway-vps`, `abrir-desktop-mac` e `reiniciar-tunel-mac`. Explique o efeito ao operador e consulte o resultado com `python /opt/data/scripts/acesso-operador.py resultado ID`. Um pedido pendente, recusado, expirado ou de resultado indeterminado exige comunicação ao operador. Só confirme execução após o resultado concluído. Para outras operações ou mudanças irreversíveis, descreva a mudança e peça autorização e execução ao operador. A aprovação ocorre no Mac para cada pedido individual.

Conserve o material privado nos arquivos protegidos do Hermes. O recurso usa a conexão iniciada pelo Mac. O login SSH administrativo e as credenciais de recuperação pertencem ao operador.

## Arquivos do Mac

Use `python /opt/data/scripts/acesso-operador.py` com os argumentos abaixo. Cada operação retorna um ID. Consulte `resultado ID` até receber o resultado. Explique ao operador qual arquivo escolher ou onde salvar a proposta.

- `ler-arquivo-mac "Nome sugerido"` pede ao operador que escolha e autorize o envio. O resultado contém o caminho da cópia na VPS em `arquivo`. Leia esse caminho com as ferramentas de arquivo.
- `editar-arquivo-mac ID_DA_LEITURA CAMINHO_DA_PROPOSTA_NA_VPS` oferece a versão completa revisada para substituir o arquivo que o operador enviou. Uma mudança no original exige nova leitura.
- `criar-arquivo-mac "Nome sugerido" CAMINHO_DA_PROPOSTA_NA_VPS` permite ao operador escolher um destino novo.
- `lixeira-mac "Nome sugerido"` pede ao operador que escolha e confirme o arquivo a mover para a Lixeira.

As transferências usam arquivos temporários privados no container. As cópias de trabalho expiram após 24 horas com o Mac conectado. Salve deliberadamente os documentos que o operador pedir para guardar. Para edições de texto pequenas, o Mac exibe a diferença. Para outros formatos, exibe uma prévia da proposta.
