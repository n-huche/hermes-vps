# Notas de manutenção

O endpoint entregue pelo painel de R2 pode incluir o bucket no caminho. O AWS CLI recebe a origem HTTPS da conta em `--endpoint-url` e o bucket como parâmetro separado. O reader conseguiu listar objetos. O writer recebeu AccessDenied ao consultar o lifecycle. Conferir o prazo no painel da Cloudflare.

A identidade age preparada no Mac é pós-quântica (destinatário age1pq1). O host precisa de age compatível com esse formato. O backup CLI do Hermes 0.23.3 produziu um ZIP íntegro incluindo dados de perfis. A árvore local ocupava 9,8 GiB, dos quais apenas uma fração pertence ao backup nativo. O backup exclui a instalação do agente, caches, dependências e perfis Chromium. Symlinks são ignorados. Os estados de máquinas e PIDs não devem ser usados como prova de saúde após importação.

A imagem estável usa supervisão s6. Para importação e validação isoladas, trocar o entrypoint explicitamente, executar como usuário hermes e usar rede Docker none. Com o entrypoint padrão, alterar apenas o comando pode iniciar serviços auxiliares.

No Debian 13 minimal, apt_repository falhou porque nem apt-key nem gpg estavam instalados. Distribuímos arquivos deb822 .sources com Signed-By dedicado. A segunda execução do bootstrap preservou o ID Tailscale e reportou changed=0.

Para a inscrição, a API de dispositivos expõe nodeId e id em formatos distintos. Cruzar Self.ID com nodeId e confirmar tag/endereço. A sessão admin privada e sudo são verificados antes de trocar o SSH. Guardar o alias de host key por ID no diretório do operador permite abortar e retomar mesmo após renomeação.

## Falhas reproduzidas e correções

- A coleção community.general rejeita direction com interface_in numa única regra UFW. A interface já determina o sentido. No host, `ufw status numbered` deve mostrar a permissão SSH da tailscale0 antes da negação geral nas duas famílias.
- Um listener temporário no IP privado do Mac aceitou conexão iniciada pela VPS com a política externa preexistente. O hook nftables de saída cobre o host e o de encaminhamento cobre o bridge Docker. A tabela inet tem prioridade -5, após conntrack e antes das cadeias de filtro. Respostas do SSH e DNS do próprio Tailscale continuam funcionando. A unidade substitui somente a tabela do projeto. Nunca recarregar um ruleset que contenha `flush ruleset` para fazer essa mudança.
- PrivateTmp na unidade de backup oculta o staging que o Docker daemon precisa montar. A primeira tentativa falhou antes do upload. O serviço e o daemon agora veem o mesmo caminho; as permissões do diretório e umask 077 protegem o conteúdo.
- Um `docker inspect` sem objeto pode escrever uma linha vazia antes de retornar erro. Capturar o fallback da imagem em outra atribuição. Consumir a saída inteira de `hermes --version` antes de selecionar a versão evita SIGPIPE com pipefail. O mesmo backup funcionou com gateway parado e em produção.
- A imagem testada utiliza o UID 10000, o interpretador em /opt/hermes/.venv/bin/python e ruamel.yaml. Os módulos internos usados para confirmar PID vivo e classificar exclusões nativas podem mudar. Revalidar com a próxima imagem.
- No Mac, uma sessão SSH de longa duração usada para o lock pode mudar os flags de um descritor compartilhado com o Ansible. Separar os streams da sessão de lock. O Ansible rejeita stdout/stderr não bloqueantes.
- No mesmo host, flock protege a operação remota e o serviço do timer. A rotina interna de backup reutiliza o lock do update ou restore. Um segundo lock, mantido por SSH durante a transação do controlador, serializa administradores. A morte do processo libera os descritores.
- A promoção de dados usa renameat2 com RENAME_EXCHANGE no mesmo filesystem. O diretório anterior permanece em /srv/hermes/previous-*. O staging de importação é privado. Um restore interrompido deixa a produção inibida até recuperação explícita.
- O journal do systemd contabiliza CPU e RAM do serviço de backup. O trabalho dos containers temporários pertence a outros cgroups. Não interpretar essa medição como consumo total da operação.
