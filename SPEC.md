# Hermes VPS — Especificação técnica

**Projeto:** `hermes-vps`  
**Versão da especificação:** 3.0.0  
**Data:** 2026-12-11  
**Status:** implementada. Testes e limites em [`.agents/validacao.md`](.agents/validacao.md).

Este documento registra decisões e invariantes. O README descreve a operação diária. A base de manutenção (`.agents/operacao.md`) guarda falhas reproduzidas e detalhes de implementação.

## 1. Objetivo

Manter uma única instância pessoal do Hermes Agent em uma VPS descartável e independente de provedor. O operador administra tudo pelo Mac. A VPS executa somente o Hermes e faz backups criptografados para o Cloudflare R2, inclusive com o Mac desligado.

Depois de perder ou substituir a VPS, o operador contrata uma máquina compatível e recupera o mesmo agente pelo Mac a partir do R2: dados, configurações, credenciais nativas e automações, um único nó Hermes na tailnet e backups periódicos restabelecidos. A recuperação funcional é critério de aceitação. Ela não garante compatibilidade de formatos com qualquer versão futura, validade de logins OAuth ou disponibilidade de serviços externos.

## 2. Princípios

- **Host descartável:** a configuração permanente fica no Git. O estado do agente fica no R2.
- **Privado por padrão:** depois do bootstrap, SSH somente pela interface Tailscale. Nenhuma porta do Hermes é publicada fora do loopback.
- **Menor privilégio:** o agente não recebe credenciais de infraestrutura, socket Docker nem acesso ao host. A chave privada age e a credencial reader do R2 nunca saem do Mac.
- **Mudanças explícitas:** a imagem só muda por `make update`. Só `ACTIVATE=ID` ativa um nó, e só `REPLACE_DATA=ID` substitui dados existentes.
- **Falha segura:** uma operação incompleta não é reportada como sucesso, não publica um volume parcial e não inicia um agente vazio nem um segundo agente com os mesmos dados.
- **Minimalismo:** nenhum serviço permanente além do Hermes, nenhuma automação para eventos que não foram ensaiados e nenhuma abstração sem uso.

**Fora do escopo:** Terraform, Packer, NixOS, Restic, SOPS, Kubernetes, CLI própria, APIs de provedores, proxy reverso público, alta disponibilidade, CI/CD de deploy, observabilidade dedicada e administração automática do bucket ou da política global do Tailscale.

## 3. Arquitetura

```text
Mac (control plane)
  Git + Make + Python/Ansible + Ansible Vault + age + AWS CLI
  Chave SSH, identidade age, credencial reader, senha do Vault (Chaves)
  LaunchAgents: túnel do Desktop, workspace SFTP, verificação horária
      |
      | SSH inicial por IP público; depois somente OpenSSH sobre Tailscale
      v
VPS Debian 13 amd64
  nftables (tabela inet hermes) + Tailscale + Docker Engine/Compose + systemd
      |
      +-- Hermes Agent: único container permanente
      |     imagem nousresearch/hermes-agent@sha256:<digest fixado no inventário>
      |     /srv/hermes/data -> /opt/data, UID 10000
      |
      +-- hermes-backup.timer -> hermes-backup@periodic.service
            hermes backup -> ZIP -> age -> PUT condicional -> HEAD
                                   |
                                   v
                     Cloudflare R2 (bucket privado, Bucket Lock 30 dias)
                                   |
                                   +--> Mac: download, age -d, SSH -> hermes import
```

| Camada | Implementação |
|---|---|
| Orquestração | GNU Make chamando `host/control.py` |
| Configuração do host | Ansible pela conexão Tailscale verificada |
| Segredos de infraestrutura | Ansible Vault (`host/secrets.yml`) |
| Transações no host | `host/runtime.sh` sob `flock` |
| Firewall | Uma tabela nftables própria |
| Aplicação | Hermes Agent, imagem oficial fixada por digest |
| Backup e restore | `hermes backup` e `hermes import` nativos |
| Criptografia | age assimétrico, destinatário pós-quântico |
| Armazenamento | Cloudflare R2 Standard pela API S3 |
| Agendamento | systemd timer |

## 4. Fontes da verdade e limites de confiança

| Fonte | Conteúdo |
|---|---|
| Repositório Git | Makefile, playbooks, inventário com o digest da imagem, Compose, scripts, units, chave pública age e Vault |
| `/srv/hermes/data` | Configuração, credenciais nativas, memória, sessões, skills e automações do Hermes |
| Cloudflare R2 | Backups criptografados do estado portável |
| Cópia externa do operador | Senha do Vault, identidade age, chave SSH e passphrase, recuperação e MFA de GitHub, Cloudflare e Tailscale |

O root da VPS controla o host e os containers. Docker não é uma fronteira equivalente a uma VM. Um host comprometido pode publicar um backup malicioso com a chave pública; o Bucket Lock impede apenas que ele apague ou sobrescreva os anteriores. O hash nos metadados não autentica a origem.

## 5. Estrutura do repositório

```text
Makefile                     interface pública
SPEC.md  README.md           decisões e operação
.agents/operacao.md          falhas reproduzidas e invariantes de implementação
.agents/validacao.md         testes reais e limites
ansible.cfg  requirements.txt
backup/backup.sh             pipeline do host (/usr/local/bin/hermes-backup)
backup/store.py              ZIP, age e R2; comum ao Mac e ao host
backup/verify.py             comparação do ZIP com o volume importado
backup/restore.sh            download e descriptografia no Mac
backup/hermes-backup@.service, backup/hermes-backup.timer, backup/recipient.pub
host/control.py              operações do Mac
host/runtime.sh              transações do host
host/workspace.py, host/workspace.sb   workspace SFTP e skill do agente
host/inventory.yml, host/secrets.yml
host/bootstrap.yml, host/configure.yml, host/tasks/*.yml
hermes/compose.yml           template; recebe o digest do inventário
hermes/desktop.yml           backend do Desktop no loopback
hermes/deploy.yml
hermes/access/SKILL.md       skill do agente: workspace, carga e disco
```

## 6. Mac (control plane)

Dependências: Homebrew, Python 3.15 com as versões de `requirements.txt`, Ansible, OpenSSH da Apple, AWS CLI v2, age ≥ 1.4 e cliente Tailscale autenticado.

Material local: identidade age em `~/.config/hermes-vps/backup.key` (0600), chave SSH `~/.ssh/hermes-vps-control` (ou `SSH_KEY`), senha do Vault no item `hermes-vps-vault` do Chaves (ou `ANSIBLE_VAULT_PASSWORD_FILE`). `~/.config/hermes-vps/` guarda `known_hosts` por ID Tailscale, vínculos `node-<ID>.json`, `operation.lock` e o estado do workspace.

**Concorrência:** um administrador por vez. Operações que alteram estado tomam `operation.lock` no Mac. No host, `/run/lock/hermes-infra.lock` serializa cada transação e o serviço de backup. Administrar a mesma VPS de dois Macs ao mesmo tempo está fora do suportado.

**LaunchAgents:**

| Label | Função |
|---|---|
| `ai.hermes.vps-desktop` | Túnel SSH `127.0.0.1:19119 → VPS:127.0.0.1:9119` para o Hermes Desktop |
| `ai.hermes.workspace` | rclone SFTP em sandbox, servindo `~/hermes-workspace/` no IP Tailscale do Mac, porta 19222 |
| `ai.hermes.vps-health` | A cada hora executa o status remoto. Se ele falhar, mostra uma notificação. Fica em silêncio quando o Mac está fora da tailnet |

## 7. Configuração e credenciais

**Inventário** (`host/inventory.yml`): tailnet, tag `tag:hermes`, hostname `hermes`, endpoint da conta R2, região `auto`, bucket, prefixo `backups/hermes/`, `hermes_data_dir` e `hermes_image` no formato `nousresearch/hermes-agent@sha256:<64 hex>`.

**Vault:** `TS_OAUTH_CLIENT_ID`, `TS_OAUTH_CLIENT_SECRET`, `R2_WRITER_ACCESS_KEY_ID`, `R2_WRITER_SECRET_ACCESS_KEY`, `R2_READER_ACCESS_KEY_ID`, `R2_READER_SECRET_ACCESS_KEY`.

**Distribuição:** o writer e o destino do R2 vão para `/etc/hermes-infra/r2.env` (root, 0600), lido como valores literais, nunca avaliado como shell. O reader e o OAuth do Tailscale ficam no Mac. O agente não recebe nenhum desses valores.

## 8. Host Debian

- **Plataforma:** Debian 13 trixie, amd64, systemd. O bootstrap recusa outra plataforma.
- **Bootstrap** (`USER=root` ou usuário com sudo, pelo IP público): Python, utilitários, usuário `admin` com a chave do operador e sudo, Tailscale inscrito com auth key de uso único e tag, sem Tailscale SSH. O sshd ainda aceita a sessão inicial.
- **Configure** (somente se a sessão chegou pelo IP Tailscale): sshd com `PermitRootLogin no`, sem senha nem keyboard-interactive, `AllowUsers admin`, firewall, Docker de repositório deb822 assinado, age 1.4 com checksum e artefatos de backup.
- **Firewall:** tabela `inet hermes`, carregada por `hermes-firewall.service` antes de `network-pre.target`, do Tailscale e do Docker.
  - Entrada com política drop. Aceita conexões estabelecidas, loopback, ICMP/ICMPv6, respostas DHCP/DHCPv6, TCP 22 somente pela `tailscale0` e UDP 41641.
  - Saída e encaminhamento para a `tailscale0`: conexões novas rejeitadas, exceto DNS do MagicDNS e, se configurado, o SFTP do workspace a partir das bridges Docker.
  - Docker e Tailscale mantêm suas próprias cadeias, e um pacote precisa passar por todas. A unidade substitui apenas a tabela do projeto; nunca usar `flush ruleset`.

## 9. Tailscale

Configuração externa do operador: MagicDNS, `tag:hermes`, OAuth client da tag com escrita em `auth_keys` e `devices:core`, SSH do operador para a tag e política global.

Identidade: o controlador cruza `Self.ID` da máquina com o `nodeId` da API, confere tag e endereço e fixa a chave ED25519 do host em `known_hosts` com o alias do ID. Uma candidata entra como `hermes-<machine-id>`. A ativação compara tag e ID, recusa colisões e outros candidatos com a tag, remove o nó antigo somente com `REPLACE_ID=ID FENCED=ID`, renomeia para `hermes`, espera o MagicDNS e confirma a chave SSH pelo novo nome.

## 10. Hermes Agent

- **Imagem:** `hermes/compose.yml` é um template que recebe `hermes_image`. O runtime lê a referência com `docker compose config --images` e recusa outro formato.
- **Atualização:** `make apply` converge o host e garante a imagem fixada, sem buscar outra versão. `make update` executa `docker pull` do canal `latest` na VPS, grava o digest atual no inventário e roda o apply. O operador faz commit do inventário depois de verificar.
- **Troca de imagem:** quando a imagem fixada difere da que está em execução, a sequência é backup `pre-update` com a imagem antiga, parada, ativação da nova e backup `post-update`. Se o backup pré falhar, a troca não acontece.
- **Container:** `gateway run`, `restart: unless-stopped`, logs json-file com 3×10 MB e somente o bind mount de dados. O backend do Desktop entra em `127.0.0.1:9119` quando `HERMES_DASHBOARD=1` está no `.env` do agente.
- **Saúde:** PID vivo do gateway, `gateway_state == running` e nenhuma plataforma em `connecting`, `failed`, `disconnected` ou `error`. Se o gateway não ficar saudável em 120 s, o reinício automático e o timer são suspensos (`inhibit`).
- **CLI** (`make hermes ARGS=…`): com o agente ativo, executa `docker exec` no container sem tomar o lock do host. Em uma candidata, roda em container temporário sem rede e só para comandos de consulta. `setup` tem rede apenas em instalação nova. `backup`, `import`, `update`, `gateway`, `service`, `dashboard`, `web` e `uninstall` passam pelos fluxos administrados.
- **Isolamento administrativo:** containers temporários com `--network none`, UID 10000 e entrypoint explícito (a imagem usa s6; trocar só o comando iniciaria serviços auxiliares).

## 11. Layout do host

Os caminhos do host mantêm o nome histórico `hermes-infra`.

| Caminho | Conteúdo |
|---|---|
| `/srv/hermes/compose.yml`, `desktop.yml` | Compose renderizado |
| `/srv/hermes/data` | Volume do agente (UID 10000, 0700) |
| `/srv/hermes/previous-*` | Dados deslocados por restore, removidos pelo backup após 30 dias |
| `/etc/hermes-infra/r2.env`, `recipient.pub`, `firewall.nft` | Configuração |
| `/usr/local/bin/hermes-backup`, `/usr/local/lib/hermes-infra/` | Pipeline, runtime, `store.py`, `verify.py` |
| `/var/lib/hermes-infra/` | `image` (ID registrado), `last.json` (último backup confirmado), marcadores `active`, `inhibit`, `restored`, `restore-pending`, `update-pending` |
| `/var/tmp/hermes-infra/` | Staging privado do backup |

## 12. Cloudflare R2

Configuração manual e única: bucket privado Standard, sem domínio público, prefixo `backups/hermes/`, lifecycle de 30 dias, Bucket Lock de 30 dias no prefixo, writer com Object Read & Write e reader com Object Read Only, ambos restritos ao bucket. O writer não é upload-only; quem impede exclusão e sobrescrita é o lock. O lock em vigor também protege outros prefixos do bucket, então objetos de teste não podem ser apagados antes de 30 dias.

Custo: quatro backups por dia geram cerca de 120 objetos periódicos. Com 85 MB por objeto, o total fica perto da franquia de 10 GB-mês, e o excedente custa US$ 0,015/GB-mês. Não usar Restic nem apagar objetos protegidos para forçar gratuidade.

## 13. Backup

**Política:** backup nativo completo (sem `--quick`) às 00h, 06h, 12h e 18h UTC, sob demanda, antes e depois de troca de imagem, antes de restore, depois de ativação e como backup final de substituição. RPO nominal de 6 h. Retenção e proteção de 30 dias.

**Pipeline** (`backup.sh`):

1. Fora de uma transação, espera até 30 min pelo lock do host (código 75 se o tempo esgotar). Dentro de uma transação, roda com `--under-lock`.
2. Lê `r2.env` como valores literais, confere `config.yaml`, exige espaço livre maior que o dobro dos dados e cria o staging com umask 077. Limpa staging com mais de 24 h e `previous-*` com mais de 30 dias.
3. Executa `hermes backup --output` na imagem do container existente (ou na registrada), sem rede, como UID 10000.
4. Move o ZIP para a área de root e exige um arquivo regular, de um único link e sem symlink.
5. `store.py`: valida o ZIP (entradas únicas, caminhos relativos, `config.yaml`, CRC), criptografa com age, apaga o ZIP em claro e calcula o SHA-256 do ciphertext. Envia com `put-object --if-none-match '*'`, confere tamanho e metadados por HEAD e recusa objetos acima de 5 GB.
6. Só então substitui `/var/lib/hermes-infra/last.json` atomicamente.

**Objeto:** `backups/hermes/AAAA-MM-DDTHH-MM-SSZ-<uuid4 hex>.zip.age`, com metadados `created-at`, `hermes-version`, `image-digest`, `instance` (12 caracteres do machine-id), `purpose` e `sha256`. Nunca tokens nem conteúdo.

**systemd:** `hermes-backup@.service` (oneshot, UMask 0077, Docker obrigatório, 2 h) recebe a finalidade como instância. O timer (`Persistent=true`) chama `hermes-backup@periodic`, e `make backup` chama `hermes-backup@manual` e espera o resultado real. O timer só fica habilitado com o agente ativo.

## 14. Restauração

1. O Mac exige `REPLACE_DATA=ID` se o destino tiver dados, antes de preparar a imagem.
2. O Mac escolhe o objeto pela chave ou pelo maior timestamp válido do prefixo, confere metadados, baixa com o reader, verifica tamanho e SHA-256, descriptografa com age e valida o ZIP.
3. Envia por SSH com SHA-256 e tamanho esperados. O host confere ambos em staging privado no mesmo filesystem.
4. O host marca `restore-pending`, para o agente e o timer e faz backup `pre-restore` se houver configuração.
5. `hermes import --force` roda em diretório limpo, sem rede. Em seguida, `verify.py` compara cada arquivo portável byte a byte; os bancos SQLite passam por contagem de sessões e mensagens e por `quick_check`.
6. Roda a validação e a migração nativas da configuração.
7. `mv --exchange` troca o volume atomicamente, e os dados anteriores ficam em `previous-*`.
8. O destino fica suspenso até `ACTIVATE=ID`. A ativação inicia o gateway, confirma a saúde, habilita o timer e faz backup `post-restore`.

Um restore interrompido deixa `restore-pending` e o agente inibido até recuperação explícita. A restauração usa a imagem fixada e as migrações nativas. O digest gravado em cada backup permite uma recuperação excepcional com a versão de origem.

## 15. Fluxos operacionais

| Situação | Comandos |
|---|---|
| Instalação nova | `make apply HOST=IP USER=root` → `make hermes ARGS=setup` → `make apply TARGET=ID ACTIVATE=ID` |
| Converger | `make apply` |
| Atualizar o Hermes | `make update`, verificar, commit do inventário |
| Restaurar em produção | `make restore BACKUP=CHAVE REPLACE_DATA=ID ACTIVATE=ID` |
| Substituição planejada | `make backup STOP=ID_ANTIGO` → `make apply HOST=IP_NOVO USER=root RESTORE=CHAVE` → `make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO REPLACE_ID=ID_ANTIGO FENCED=ID_ANTIGO` |
| Perda da VPS | `make apply HOST=IP_NOVO USER=root RESTORE=latest` → confirmar o fencing no provedor → `make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO REPLACE_ID=… FENCED=…` |

`STOP=ID` para o gateway, desabilita seu reinício e o timer e faz o backup `migration`. Depois disso, a máquina antiga não volta a executar sem um `make apply ACTIVATE` explícito. Uma falha de SSH ou um nó offline não comprovam fencing.

## 16. Interface do Makefile

| Comando | Efeito |
|---|---|
| `setup` | Venv, ferramentas e login Tailscale do Mac |
| `apply` | Bootstrap (`HOST`), configure, deploy, imagem fixada; `RESTORE`, `ACTIVATE` opcionais |
| `update` | Fixa o digest atual do canal estável e executa `apply` |
| `secrets` | Cria ou edita o Vault |
| `backup` | Backup manual confirmado; `STOP=ID` para o backup final de substituição |
| `restore` | Restore pelo Mac (`BACKUP`, `REPLACE_DATA`, `ACTIVATE`) |
| `hermes` | CLI nativa (`ARGS`) |
| `status` | Identidade, versões, imagem, saúde, timer, disco, último backup; falha se degradado ou com backup mais velho que 12 h |
| `logs` | Container ou journal de backup (`SERVICE=backup`, `FOLLOW=1`) |
| `ssh` | Sessão administrativa privada |
| `desktop` | Instala ou verifica o túnel do Hermes Desktop |
| `workspace` | Instala o workspace SFTP do Mac e a skill `access` do agente |
| `monitor` | Instala a verificação horária com notificação |

Parâmetros: `HOST USER TARGET RESTORE BACKUP ARGS ACTIVATE FENCED REPLACE_ID REPLACE_DATA STOP FOLLOW SERVICE SSH_KEY AGE_KEY`, exportados como valores literais.

## 17. Observabilidade e falhas

`make status` retorna erro quando o gateway está degradado, o timer está inativo, a imagem em execução difere da registrada, não há backup confirmado ou o último tem mais de 12 h. O LaunchAgent `ai.hermes.vps-health` executa esse status a cada hora e notifica o Mac quando ele falha. Logs nativos e o journal são dados privados.

Falhas de rede, espaço, ZIP, age ou upload preservam os backups remotos e o marcador anterior e encerram com erro observável no journal.

## 18. Invariantes

- Nunca dois gateways com os mesmos dados: ativação somente por ID, com fencing declarado do nó anterior.
- A imagem nunca muda sem backup confirmado antes e depois.
- Dados existentes nunca são substituídos sem `REPLACE_DATA=ID` e backup `pre-restore`.
- O volume restaurado só é promovido após import, comparação, validação e migração sem rede.
- `last.json` só muda após confirmação HEAD no R2.
- O SSH só escuta pela `tailscale0`. A VPS não abre conexões novas para a tailnet, exceto o DNS e o workspace.
- O agente não tem acesso ao host, ao Docker nem às credenciais de infraestrutura.

## 19. Decisões consolidadas

| Item | Decisão |
|---|---|
| SO | Debian 13 trixie amd64 |
| Imagem | Oficial, fixada por digest no inventário; `make update` explícito |
| Firewall | Uma tabela nftables própria, sem UFW |
| Backup | ZIP nativo completo + age + AWS CLI + R2 |
| Agendamento | systemd, a cada 6 h, independente do Mac |
| Retenção | 30 dias no R2; `previous-*` locais por 30 dias |
| Alerta | Verificação horária no Mac com notificação |
| Concorrência | Um operador por vez no Mac; lock de kernel por transação no host |
| Pedidos do agente | Nenhum canal do agente para operações de root |
| Substituição planejada | Backup final com `STOP=ID` e o mesmo caminho da recuperação |

## 20. Referências

- [Hermes Docker](https://hermes-agent.nousresearch.com/docs/user-guide/docker) · [CLI](https://hermes-agent.nousresearch.com/docs/reference/cli-commands) · [Backup & Transfer](https://hermes-agent.nousresearch.com/docs/user-guide/backup-and-transfer) · [Desktop](https://hermes-agent.nousresearch.com/docs/user-guide/desktop)
- [Docker no Debian](https://docs.docker.com/engine/install/debian/) · [Docker e firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/) · [Compose](https://docs.docker.com/compose/)
- [nftables](https://wiki.nftables.org/) · [systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)
- [Tailscale OAuth clients](https://tailscale.com/docs/features/oauth-clients) · [Auth keys](https://tailscale.com/docs/features/access-control/auth-keys) · [API](https://tailscale.com/docs/reference/tailscale-api)
- [R2 tokens](https://developers.cloudflare.com/r2/api/tokens/) · [Bucket Locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/) · [Lifecycles](https://developers.cloudflare.com/r2/buckets/object-lifecycles/) · [Preços](https://developers.cloudflare.com/r2/pricing/)
- [age](https://github.com/FiloSottile/age) · [Ansible Vault](https://docs.ansible.com/ansible/latest/vault_guide/index.html)

## 21. Definition of Done

A partir de uma VPS vazia e sem depender da máquina antiga, o operador reconstrói e recupera o Hermes pelo Mac. O host aceita administração somente pela rede privada, há um único nó Hermes correto no Tailscale, e novos backups criptografados chegam ao R2 sozinhos. Se isso deixar de acontecer, o Mac avisa.

**O Mac administra. O Make orquestra. O Ansible reconstrói. O Tailscale conecta. O Docker executa. O Hermes gerencia seu estado. O age criptografa. O R2 preserva. A VPS é descartável; o estado do agente não é.**
