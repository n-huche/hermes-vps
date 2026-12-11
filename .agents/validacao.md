# Aceitação operacional em 3 de dezembro de 2026

## Produção e recuperação

- Debian 13 amd64, 2 vCPUs e 3.921 MiB de RAM. A identidade SSH registrada no Mac coincidiu nos dois endereços apresentados pelo painel autenticado do provedor. O operador aprovou essa conferência cruzada. O host retornou a mesma ED25519 no primeiro login. A chave administrativa nova tem passphrase no Chaves. O SSH por chave funcionou também sem o ssh-agent.
- O corte passou de Hermes nativo 0.23.3 no Mac para a imagem estável 0.23.6. O digest usado foi `sha256:0baca7f8fc79c3cac0b06d3537e8d2e98b5ee1283f2d7d73a763d42cabfa579b`. O serviço local foi parado após verificar ausência de atividade. O launchd foi desabilitado, o plist foi preservado e os processos locais do gateway e do bridge terminaram antes do backup final.
- O restore final usou o ID exato do objeto produzido após a parada. Foram encontrados 4.218 arquivos portáveis e 65 exclusões nativas. As comparações incluíram 5 personalidades, 17 arquivos de memória, 1.681 de skills, 5 configurações, 5 arquivos de ambiente, 1 de autenticação, 20 arquivos de cron e 861 de WhatsApp. As tabelas de sessões somaram 3 sessões e 558 mensagens. As configurações incluem o perfil padrão e quatro perfis adicionais.
- O catálogo autenticado do provedor respondeu HTTP 200 e incluiu o modelo configurado. O gateway respondeu a uma mensagem interna pelo modelo em 5,74 s. Os endpoints de modelos e ferramentas retornaram HTTP 200. O WhatsApp e a API local reportaram conexão ativa. Os testes não acionaram tarefas de produção nem enviaram mensagens de prova a contatos.
- O MCP do Canva conectou no perfil principal. No segundo perfil que o declara, o teste nativo retornou código 1 por faltar OAuth em cache. A comparação com a origem confirmou que o token desse perfil já estava ausente no Mac. A autenticação do perfil principal permanece separada.
- Container reiniciado e reconectado em 38,82 s. VPS reiniciada e gateway, WhatsApp e dados disponíveis pelo acesso privado em 212,16 s. O teste comparou a personalidade e a contagem de mensagens. Uma janela adicional temporária do timer produziu um backup periódico durante o teste de reboot. O agendamento original foi restabelecido. O journal também registrou sucesso no horário ordinário das 18h UTC.
- Um novo download e importação nativa do objeto periódico em volume temporário isolado recuperou 4.559 arquivos, 4 sessões e 561 mensagens. A instalação de origem no Mac não participou dessa recuperação. O manifesto nativo classifica quais entradas são deliberadamente descartadas.

## Segurança e operação

- SSH público testado em IPv4 e IPv6. SSH privado funcional, root e senha desabilitados no sshd, UFW ativo nos dois protocolos. O container de produção tem somente o bind mount de dados, sem publicação de portas. O writer foi instalado com proprietário root e modo 0600.
- Tailscale OAuth emitiu chave de uso único. O cadastro, a renomeação e a remoção por ID foram exercitados com nó temporário dedicado. O conjunto dos demais dispositivos foi comparado antes e depois. Em produção há um único nó do projeto, com tag e MagicDNS verificados.
- A VPS alcançava um listener privado de prova no Mac antes da correção de saída. Depois, IPv4 falhou no host e no container. O host também rejeitou IPv6. O container não tinha rota IPv6. A regra nftables cobre as duas famílias e o SSH administrativo seguiu operacional.
- Upload condicional, HEAD, download, SHA-256 do ciphertext, descriptografia age e CRC do ZIP passaram. Uma identidade age incorreta e um ZIP com CRC inválido foram rejeitados. Com o lock ocupado, o backup retornou erro e preservou o marcador anterior. O serviço seguinte concluiu com sucesso.
- O reader recebeu AccessDenied ao criar um objeto de teste. O writer recebeu ObjectLockedByBucketPolicy ao tentar sobrescrever e excluir outro objeto de prova. O operador confirmou no painel lock e lifecycle de 30 dias para o prefixo. O writer não tem acesso administrativo para ler o lifecycle.
- Os nove comandos Make foram exercitados pelo Mac. O teste de secrets abriu o Vault com editor sem alterações e comparou seus bytes. A reaplicação convergida preservou o ID Tailscale e o container. As unidades systemd passaram no verificador do Debian.

## Medições

| Amostra | ZIP (bytes) | Objeto age (bytes) | Geração do ZIP | Upload |
|---|---:|---:|---:|---:|
| Primeiro backup do Mac | 81.454.802 | 81.476.333 | 5,66 s | 9,29 s |
| Mac após fencing | 81.565.358 | 81.586.921 | 5,14 s | 10,30 s |
| Primeiro manual da VPS isolada | 72.402.957 | 72.422.280 | 11 s | 7,49 s |
| Periódico recuperado após reboot | 90.365.075 | 90.388.782 | — | 7,08 s |

O download do objeto do corte levou 4,72 s. A operação de restore, ativação e backup posterior levou 102,37 s. O download da prova periódica levou 4,79 s. O tempo total de configuração da máquina não foi cronometrado continuamente.

A VPS tinha cerca de 68 GiB livres após a implantação. Em uma amostra posterior o volume ocupava 294 MiB. O container de produção utilizou 772 MiB e 121% de um núcleo em uma medição instantânea. O serviço do backup das 18h registrou 3,58 s de CPU e pico de 162,2 MiB em seu próprio cgroup.

A amostra periódica projetada para 120 objetos soma 10,85 GB decimais. Com toda a franquia Standard de 10 GB-mês disponível e os arredondamentos da tabela, a estimativa de armazenamento é cerca de US$ 0,02/mês. Backups extras, outros buckets e crescimento dos dados alteram o resultado. [Preços do R2](https://developers.cloudflare.com/r2/pricing/)

## Limites e decisões

A migração entre versões e a restauração em produção foram reais. Uma atualização posterior para um novo digest do canal estável e uma troca entre duas VPS de produção completas continuam sem ensaio de ponta a ponta. O nó de teste validou as operações da API de dispositivos. A cópia independente das chaves de recuperação fora do Mac depende do operador.

O controlador Python mantém senha, seleção de ID, confirmação, lock e SSH no Mac. O script remoto concentra as operações que precisam de exclusão mútua. O código de armazenamento é comum ao Mac e ao Debian. O verificador compara o ZIP nativo dentro da imagem selecionada. O filtro adicional do host atende ao resultado do teste de acesso reverso. O único container permanente é o Hermes.

No ensaio de falha pré-update, uma cópia do script rodou em Debian isolado com respostas controladas de Docker e systemd. A falha do backup preservou a imagem original e impediu a parada. O caminho de sucesso exigiu a sequência backup, parada, ativação e backup posterior. A última reaplicação real do host e do Compose reportou changed=0 em ambos os playbooks.

O índice de publicação foi comparado com as credenciais reais de infraestrutura e da aplicação, a senha inicial e o material privado do operador. O Gitleaks examinou uma cópia exata do índice. A verificação do Vault incluiu cabeçalho, corpo cifrado e conferência dos seis valores após decifrar em memória no controlador.

## Hermes Desktop remoto

O cliente em Aplicativos autenticou no backend de produção pelo túnel SSH. Após remover o runtime, os comandos e o LaunchAgent do gateway local, a primeira reabertura tentou instalar um runtime ao consultar o perfil padrão do dispositivo. Direcionar esse perfil explicitamente ao backend remoto corrigiu o comportamento. A abertura seguinte carregou o chat e manteve somente os dados do cliente no Mac.

O túnel voltou após reinício pelo launchd. A porta 9119 da VPS só respondeu por loopback no teste a partir do Mac. Um backup posterior à habilitação foi baixado do R2 e descriptografado para conferir os parâmetros de autenticação persistentes. Em simulação com dois IDs de nó, o controlador recarregou o túnel com a nova chave de host fixada pelo ID e preservou a URL do Desktop. A reaplicação para o mesmo ID manteve o túnel ativo. A substituição por uma segunda VPS real continua sem ensaio de ponta a ponta.

## Integração de acesso (4 de dezembro de 2026)

A identidade ED25519 do agente coincidiu com a chave registrada no Mac. O firewall da VPS bloqueou conexões iniciadas pelo container para a tailnet.

O workspace SFTP substituiu o seletor de arquivos do Mac. Rodando como usuário do Hermes, o cliente leu, criou, editou, renomeou e removeu arquivos e diretórios de teste em `~/hermes-workspace/`. O serviço recusou ler, escrever ou apagar um arquivo externo por symlink e recusou conexão sem a chave autorizada.

O container em execução tinha um único bind mount gravável do host (`/srv/hermes/data` em `/opt/data`), namespace de PID próprio e nenhum socket Docker. O gateway rodava como UID 10000.

O serviço de aprovações no Mac, com pedidos de backup e reinício do gateway e o snapshot de carga e disco, também foi testado nessa data. Ele foi removido em 11 de dezembro de 2026: a auditoria registrava apenas os dois pedidos de teste de ações já removidas.

# Simplificação e atualização em 11 de dezembro de 2026

## Ensaio em VPS de teste

Uma VPS Debian 13 amd64 descartável (2 vCPUs, 3,9 GiB) recebeu primeiro o código anterior, com UFW, `hermes_egress`, `hermes-backup.service` e Compose em `:latest`, reproduzindo a produção. A versão nova foi aplicada por cima. Os backups do teste foram para `backups/test/`, fora do `latest` da produção. O Bucket Lock também cobre esse prefixo: ao final, o writer recebeu `ObjectLockedByBucketPolicy` ao apagar os 11 objetos (320 MB), que ficam protegidos até cerca de 10/01/2027. Se o lifecycle não cobrir o prefixo, apague-os pelo painel depois dessa data. A VPS de teste teve dados e writer apagados, saiu da tailnet e deve ser destruída no provedor. A chave de host foi lida pela rede com autorização do operador. O nó nunca foi ativado: o código recusou renomeá-lo com a produção presente.

- **Migração do firewall**, repetida três vezes a partir do estado antigo. As duas primeiras rodadas revelaram duas falhas, corrigidas antes da produção: o purge do UFW mantinha as regras carregadas, e a tabela antiga sobrevivia quando o arquivo nft não mudava. Na rodada final: tabela `inet hermes` ativa, `hermes_egress` ausente, UFW removido sem regras ativas, unidade antiga removida. SSH público fechado em IPv4 e IPv6 pelo Mac. O host recusou conexão nova para o IP Tailscale do Mac.
- **Units:** `hermes-backup@.service` instalada, timer apontando para `@periodic`, `r2.env` com os seis valores e `backup.conf` removido. Uma reaplicação seguinte reportou `changed=0` nos dois playbooks.
- **Gateway mínimo:** uma configuração sem plataformas, criada pela CLI da candidata, sem rede. `chat` e `-p x gateway run` foram recusados. Ativado diretamente pelo runtime, o gateway ficou saudável em 37 s, com timer habilitado e backup `post-restore`.
- **Backups:** manual, periódico (`hermes-backup@periodic`) e journal por instância. Com o lock ocupado por 40 s, o backup manual esperou e concluiu em 48 s. A CLI com o agente ativo respondeu em 3 s durante a mesma transação.
- **Alerta:** o status saiu com 1 com o timer parado e com 0 depois de reativá-lo. `control.py check` notificou no caso degradado e ficou em silêncio no saudável.
- **Reboot:** SSH privado de volta em cerca de 134 s. O firewall entrou em 11,5 s, antes de `network-pre.target` (18,2 s), Tailscale (21,0 s) e Docker (28,3 s). Gateway operacional, cadeias residuais do UFW ausentes e SSH público fechado.
- **`make update`** de 0.23.6 (`sha256:0baca7f8…`) para 1.0.0 (`sha256:0e964bd7…`) em 2 min 32 s: backup `pre-update` na imagem antiga, troca, gateway saudável e backup `post-update` na nova. É a primeira troca de digest ensaiada de ponta a ponta.
- **Restore do backup de produção** (objeto manual de 10/12, 0.23.6) na 1.0.0, sem ativação, em 69 s. `verify.py` comparou 3.066 arquivos idênticos byte a byte, 15 bancos SQLite, 19 exclusões nativas, 4 sessões e 697 mensagens. A migração e a validação nativas passaram. `mv --exchange` trocou o volume e o diretório anterior recebeu a data da troca. O destino ficou com `inhibit` e `restored`, sem `active`.
- **Boot sem rede:** o gateway 1.0.0, iniciado com `--network none` sobre os dados restaurados, ficou com PID vivo e `gateway_state: running`, API local conectada e WhatsApp em `retrying`. O log só tinha erros de conexão. O container foi removido em seguida.

## Produção

- **Corte do serviço de aprovações.** O LaunchAgent foi descarregado, e o plist e os bancos de auditoria foram para a Lixeira do Mac. Do volume do agente saíram `scripts/access.py`, `access/` e `acesso-operador/`. Uma frase da memória do agente que mandava usar `access.py` foi ajustada para a nova orientação. A seção que o próprio agente tinha acrescentado à skill `access`, sobre guardar arquivos em `/opt/data/arquivos/`, foi incorporada ao repositório antes de reinstalar a skill.
- **`make apply` com a 0.23.6 fixada:** 1 min 53 s. Firewall, units e Compose migrados com todas as verificações do ensaio. SSH público fechado em IPv4 e IPv6. O container foi recriado uma vez, pela mudança da referência de `:latest` para digest, sem troca de versão.
- **`make workspace`:** SFTP do container até o Mac funcionando pela regra do firewall, que reaplicou com `changed=0`. **`make monitor`:** primeira execução sem falha.
- **`make update` em 3 min 35 s.** O canal estável tinha avançado para 1.0.1 (`sha256:46cb0bc7…`) depois do ensaio na 1.0.0. Backup `pre-update` na 0.23.6, troca, gateway saudável e backup `post-update` na 1.0.1 (86.942.378 bytes). Em seguida: WhatsApp e API local conectados, nenhuma exceção nos logs recentes, túnel do Desktop com login por senha disponível.
- **Restore na 1.0.1.** O backup `post-update` foi restaurado na candidata de teste. A primeira tentativa falhou na comparação por causa da assinatura alterada de `_import_member_rel`; o volume da candidata ficou preservado com `restore-pending`. Com `verify.py` corrigido, o mesmo restore passou a partir desse estado interrompido: 3.212 arquivos idênticos, 13 bancos, 24 exclusões nativas, 4 sessões e 780 mensagens, com `ready` aceito. A correção foi instalada na produção, sem recriar o container.

## Limites

A substituição planejada (`make backup STOP=ID`) e a ativação de uma VPS nova numa tailnet com a produção presente não foram ensaiadas de ponta a ponta. A VPS de teste nunca foi ativada pelo Tailscale. O gateway de teste com plataformas reais não foi iniciado, para não duplicar WhatsApp nem automações. As cadeias vazias do UFW permanecem na produção até o próximo reboot, sem efeito.

# Atualizações automáticas e limpeza em 11 de dezembro de 2026

## Ensaio em VPS de teste

Uma VPS Debian 13 descartável recebeu primeiro o código anterior, com a imagem 0.23.6 e backups em `backups/test/`. Uma configuração mínima, sem plataformas nem credenciais, foi criada pela CLI da candidata. O gateway foi ativado direto pelo runtime, sem renomear o nó no Tailscale. Nesse estado, `make logs SERVICE=backup` falhou com "No data available".

- **Código novo por cima, mesma imagem:** quatro tarefas mudaram (pacotes, `52hermes-upgrades`, artefatos e timer) sem recriar o container. A reaplicação reportou `changed=0`, e `make logs SERVICE=backup` respondeu `-- No entries --`.
- **Troca de 0.23.6 para 1.0.1 em 2 min 51 s:** backup `pre-update` na imagem antiga, troca, backup `post-update` na nova e imagem antiga apagada (4,67 GB). A referência por digest continuou resolvendo, e a reaplicação seguinte não baixou a imagem de novo.
- **`unattended-upgrade` real:** instalou os mesmos 19 pacotes de segurança pendentes na produção, incluindo kernel 6.12.121, libc e OpenSSL. O Docker não mudou e o Tailscale já estava na versão atual. O gateway seguiu rodando, e o reinício ficou agendado para 07:30 UTC. `make status` mostrou o aviso e saiu com 0.
- **Reinício antecipado:** SSH privado de volta em cerca de 88 s e gateway em `running` logo depois. O firewall entrou em 4,3 s, antes do Tailscale (8,1 s) e do Docker (11,0 s), e o SSH público continuou fechado. Um `make status` segundos após a subida acusou gateway degradado porque a API local ainda conectava; o seguinte passou. A verificação horária pode notificar se cair nessa janela.
- O backup manual e o journal da instância funcionaram. Ao final, o nó teve gateway, dados e writer apagados e saiu da tailnet. Os 5 objetos de teste ficam presos pelo Bucket Lock até cerca de 10/01/2027.

## Produção

`make apply` mudou as mesmas quatro tarefas, sem reiniciar o container. A chave antiga `hermes-vps` saiu do `authorized_keys` do root. As 19 atualizações pendentes ficaram para o timer do apt (06:55 UTC), com reinício às 07:30 UTC.
