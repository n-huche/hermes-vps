# Notas de manutenção

O endpoint entregue pelo painel do R2 pode incluir o bucket no caminho. O AWS CLI recebe a origem HTTPS da conta em `--endpoint-url` e o bucket como parâmetro separado. O writer recebe AccessDenied ao consultar o lifecycle; confira o prazo no painel da Cloudflare.

A identidade age é pós-quântica (destinatário `age1pq1`), e o host precisa de age ≥ 1.4. O backup nativo exclui a instalação do agente, caches, dependências e perfis Chromium, e ignora symlinks. Estados de máquinas e PIDs não servem como prova de saúde depois de uma importação.

A imagem usa supervisão s6. Para importar e validar em isolamento, troque o entrypoint explicitamente, rode como UID 10000 e use rede Docker `none`. Com o entrypoint padrão, trocar só o comando pode iniciar serviços auxiliares.

Com o containerd image store do Docker 29, o ID da imagem coincide com o digest do manifesto publicado. `hermes_image` no inventário, `/var/lib/hermes-infra/image` e o metadado `image-digest` dos backups mostram o mesmo `sha256`.

No Debian 13 minimal, `apt_repository` falhou por falta de `apt-key` e `gpg`. Os repositórios usam arquivos deb822 `.sources` com `Signed-By` dedicado.

Na inscrição, a API de dispositivos expõe `nodeId` e `id` em formatos distintos. Cruze `Self.ID` com `nodeId` e confirme tag e endereço. A sessão admin privada e o sudo são verificados antes de restringir o SSH. O alias de chave de host por ID, no diretório do operador, permite abortar e retomar mesmo depois de renomear o nó.

## Falhas reproduzidas e correções

- **Firewall.** Docker e Tailscale aceitam tráfego antes das cadeias de filtro do UFW. A tabela `inet hermes` tem entrada com política drop na prioridade filter e ganchos de saída e encaminhamento na prioridade -5, depois do conntrack. Um listener temporário no IP privado do Mac aceitava conexões iniciadas pela VPS antes do filtro de saída. A unidade substitui só a tabela do projeto, inclusive a antiga `hermes_egress`, numa única transação. Nunca recarregue um ruleset com `flush ruleset`. O UFW foi removido: a regra com interface e direção era rejeitada pela coleção, e a ordem das regras dependia de `insert`.
- **Staging do backup.** `PrivateTmp` na unidade de backup escondia o staging que o daemon Docker precisa montar. O serviço e o daemon veem o mesmo caminho; as permissões do diretório e o umask 077 protegem o conteúdo.
- **Saída de comandos.** Um `docker inspect` sem objeto pode escrever uma linha vazia antes de falhar; capture o fallback da imagem em outra atribuição. Consumir a saída inteira de `hermes --version` antes de extrair a versão evita SIGPIPE com pipefail.
- **Módulos internos.** A imagem usa UID 10000, `/opt/hermes/.venv/bin/python` e ruamel.yaml. `verify.py` e a verificação de saúde importam módulos internos do Hermes (`hermes_cli.backup`, `gateway.status`). O Hermes 1.0.1 acrescentou `hermes_root` a `_import_member_rel`, e um restore pela versão anterior de `verify.py` falhava antes da troca do volume. `verify.py` passa `/opt/data` quando a função pede esse argumento. Revalide a cada `make update` restaurando o backup `post-update` numa candidata isolada.
- **Lock e descritores.** Uma sessão SSH longa usada como lock remoto mudava os flags de um descritor compartilhado com o Ansible. O lock remoto do controlador foi removido; a máquina do operador usa `operation.lock`, e o host, `flock` por transação.
- **Concorrência no host.** As transações do runtime usam `flock -n`. O serviço de backup espera até 30 minutos pelo mesmo lock, e a rotina interna de backup de uma transação o reutiliza com `--under-lock`. Uma sessão da CLI com o agente ativo, `make logs` e a consulta do Desktop não tomam o lock, para não bloquear backups.
- **Troca do volume.** `mv --exchange` (coreutils ≥ 9.5) troca os dois diretórios com `renameat2(RENAME_EXCHANGE)` no mesmo filesystem. O diretório anterior fica em `/srv/hermes/previous-*`, recebe a data da troca e é removido pelo backup depois de 30 dias. Um restore interrompido deixa a produção inibida até recuperação explícita.
- **Imagem em restore recusado.** `prepare restore` registra a imagem fixada sem trocar o container. Antes da correção, um restore recusado por falta de `REPLACE_DATA` deixava a imagem registrada diferente da imagem em execução. Agora `prepare restore` recebe a autorização e recusa um volume com dados antes de registrar a imagem. `make status` acusa divergência entre as duas.
- **Serviço de aprovações (removido).** Ele não tratava `RuntimeError` do lock remoto ocupado, e o pedido ficava "under review" sem resposta. O serviço, o snapshot de status e a fila do agente foram removidos em 11/12/2026: nunca foram usados para as ações que restaram, e o container vê a carga e o disco do host diretamente.
- **Medição de recursos.** O journal contabiliza CPU e RAM do serviço de backup. O trabalho dos containers temporários pertence a outros cgroups; não leia essa medição como o consumo total.
- **Segredos sem Mac.** O Ansible Vault e a passphrase da chave SSH dependiam do Chaves do macOS. Em 11/12/2026 os seis valores foram cifrados com age para `backup/recipient.pub` (`host/secrets.age`), com conteúdo idêntico ao do Vault, e uma chave SSH nova de administração, sem passphrase, foi cifrada em `host/admin_ssh.age`. Nenhum valor passou pelo disco em claro. `UseKeychain` saiu das opções SSH porque o OpenSSH do Linux a recusa.
