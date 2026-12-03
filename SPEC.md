# Hermes Infrastructure — Especificação técnica

**Projeto:** `hermes-infra`  
**Versão da especificação:** 2.0.0  
**Data:** 2026-12-03  
**Status:** aprovada para implementação quanto às decisões arquiteturais; validação operacional pendente.

## 1. Objetivo

Manter uma única instância pessoal do Hermes Agent em uma VPS descartável, independente de provedor, com configuração automatizada, acesso administrativo privado e recuperação do estado a partir de backups externos criptografados.

O operador trabalha e administra a infraestrutura no próprio Mac. A VPS é dedicada exclusivamente ao Hermes; não é um ambiente de desenvolvimento remoto.

O resultado esperado é que, após perder ou substituir a VPS, o operador consiga contratar uma nova máquina compatível e executar `make apply HOST=<ip> USER=<usuario> RESTORE=latest` no Mac. Ao término bem-sucedido, o mesmo agente deverá estar operacional, com seus dados, configurações, credenciais válidas e automações recuperados, um único nó Hermes na tailnet e backups periódicos restabelecidos.

A recuperação funcional integral é um critério de aceitação, não uma garantia de compatibilidade universal de formatos, disponibilidade de serviços externos ou validade de autenticações. Não é exigida reprodução byte a byte do sistema operacional.

## 2. Escopo e princípios

- **Independência de provedor:** contratação manual de uma VPS Debian; não utilizar APIs de hospedagem para o provisionamento inicial.
- **Host descartável:** configurações permanentes declaradas no Git; dados do Hermes preservados externamente.
- **Zero administração manual do servidor:** operações normais executadas do Mac via Make, Ansible e SSH. Um shell administrativo permanece disponível para exceções. A contratação, o acesso inicial, a verificação da identidade SSH e eventuais autorizações externas continuam sendo responsabilidades do operador.
- **Private by default:** não expor o SSH ou interfaces do Hermes publicamente após o bootstrap; utilizar Tailscale.
- **Separação de responsabilidades:** infraestrutura administra o ambiente; o Hermes administra sua configuração, credenciais e estado; seu backup nativo preserva o que é suportado.
- **Menor privilégio:** credenciais administrativas não são entregues ao agente. Chaves privadas de recuperação nunca são copiadas para a VPS.
- **Minimalismo:** não criar componentes genéricos, abstrações especulativas ou comandos públicos para cada etapa interna.
- **Falha segura:** uma operação incompleta não pode ser reportada como sucesso, ativar um agente vazio durante recuperação, nem provocar execução duplicada de automações.

### Fora do escopo inicial

Terraform, OpenTofu, NixOS, Packer, Restic, SOPS, Kubernetes, CLI própria, adaptadores de provedores, container de desenvolvimento, gerenciamento de projetos/skills do Codex, configuração do VS Code, proxy reverso público, banco de dados externo, alta disponibilidade, CI/CD de deploy, observabilidade dedicada e automação administrativa do bucket ou da política global do Tailscale. Não se prevê Dockerfile próprio, salvo necessidade concreta de dependência indispensável do Hermes.

## 3. Arquitetura

```text
Mac (control plane)
  Git + Make + Python/Ansible + Ansible Vault
  OpenSSH + Tailscale + age + AWS CLI
  Chaves privadas SSH e age; senha do Vault
      |
      | SSH inicial; depois OpenSSH sobre Tailscale
      v
VPS (Debian 13 Trixie, amd64)
  Python 3 + OpenSSH + UFW + Tailscale
  Docker Engine + Compose + age + AWS CLI + systemd
      |
      +-- Hermes Agent (um único container permanente)
      |     imagem oficial :latest (canal estável)
      |     /srv/hermes/data -> /opt/data
      |
      +-- hermes-backup.timer -> hermes-backup.service
            Hermes Backup -> ZIP -> age -> ZIP.AGE
                      |
                      v
           Cloudflare R2 (bucket privado, API S3)
                      |
                      +--> recuperação pelo Mac -> SSH -> Hermes Import
```

| Camada | Implementação |
|---|---|
| Provisionamento | Manual, qualquer provedor compatível |
| Control plane | Mac |
| Orquestração | GNU Make |
| Configuração remota | Ansible |
| Segredos de infraestrutura | Ansible Vault |
| Administração privada | Tailscale + OpenSSH |
| Firewall local | UFW |
| Runtime da aplicação | Docker Engine + Compose |
| Aplicação | Hermes Agent, imagem oficial estável mais recente |
| Backup da aplicação | `hermes backup` |
| Criptografia de arquivos | age, assimétrica |
| Transferência | AWS CLI, API compatível com S3 |
| Armazenamento | Cloudflare R2 Standard |
| Agendamento | systemd |
| Recuperação | `hermes import` |

O Mac não precisa permanecer ligado para que o Hermes ou o backup periódico funcionem. Containers temporários de administração podem existir somente durante operações controladas; não são serviços permanentes.

## 4. Fontes da verdade e limites de confiança

| Fonte | Conteúdo |
|---|---|
| Repositório privado no GitHub | Makefile, playbooks, inventário, Compose, scripts, unidades systemd, chave pública age e credenciais de infraestrutura criptografadas |
| Diretório persistente do Hermes | Configuração interna, credenciais nativas, dados, skills, memória, sessões e automações atuais |
| Cloudflare R2 | Backups criptografados do estado recuperável do Hermes |
| Gerenciador de senhas / cópia segura externa | Senha do Vault, chave privada age, chave SSH/passphrase, acesso às contas externas e credenciais de recuperação |

O root da VPS tem controle sobre o host e seus containers. Docker não equivale a uma VM como fronteira de isolamento. O objetivo é que o agente não receba credenciais ou acesso administrativo ao host, não prometer isolamento absoluto contra comprometimento do kernel ou do root.

A recuperação não deverá depender do disco da VPS antiga ou do Mac original. O operador deve manter acesso ao GitHub, Cloudflare e Tailscale, inclusive mecanismos de recuperação de conta e MFA, independentemente do Hermes.

## 5. Estrutura definitiva do repositório

```text
hermes-infra/
├── SPEC.md
├── README.md
├── Makefile
├── requirements.txt
├── ansible.cfg
├── .gitignore
│
├── host/
│   ├── inventory.yml
│   ├── secrets.yml
│   ├── bootstrap.yml
│   ├── configure.yml
│   └── tasks/
│       ├── base.yml
│       ├── ssh.yml
│       ├── firewall.yml
│       ├── tailscale.yml
│       ├── docker.yml
│       └── backup.yml
│
├── hermes/
│   ├── compose.yml
│   └── deploy.yml
│
└── backup/
    ├── recipient.pub
    ├── backup.sh
    ├── restore.sh
    ├── hermes-backup.service
    └── hermes-backup.timer
```

São 23 arquivos planejados, distribuídos em três diretórios principais. Não criar diretórios `inventory/`, `network/`, `secrets/`, `roles/`, `scripts/` ou `providers/` na raiz.

| Arquivo | Responsabilidade |
|---|---|
| `SPEC.md` | Contratos, arquitetura, decisões e critérios de aceitação. |
| `README.md` | Manual operacional curto, preparação das contas, uso do Make, recuperação e diagnóstico. |
| `Makefile` | Interface pública fina; coordena operações sequenciais e repassa parâmetros. |
| `requirements.txt` | Versões das dependências Python do Ansible no Mac; incluir as coleções necessárias via pacote `ansible` fixado, se adequado. |
| `ansible.cfg` | Inventário padrão, opções SSH seguras e configuração do Ansible compartilhada pelos playbooks. |
| `.gitignore` | Excluir `.venv`, material privado, arquivos temporários e backups; não excluir o Vault criptografado. |
| `host/inventory.yml` | Identificação dos alvos e configurações não sensíveis, inclusive R2. |
| `host/secrets.yml` | Arquivo integralmente criptografado pelo Ansible Vault; seis valores de credenciais. |
| `host/bootstrap.yml` | Acesso inicial, Python, usuário administrativo, registro Tailscale e transição segura para SSH privado. |
| `host/configure.yml` | Aplicar o estado desejado do host a partir das tasks. |
| `host/tasks/base.yml` | Pacotes básicos, certificados CA, utilitários e horário. |
| `host/tasks/ssh.yml` | Usuário, chaves autorizadas e configuração do OpenSSH. |
| `host/tasks/firewall.yml` | Instalar e configurar UFW. Não utilizar `security.yml`. |
| `host/tasks/tailscale.yml` | Instalação, autenticação e operações de ciclo de vida do nó, com chamadas administrativas executadas no Mac. |
| `host/tasks/docker.yml` | Docker Engine e Compose, serviço ativo e habilitado. |
| `host/tasks/backup.yml` | Instalar age, AWS CLI e artefatos de backup; distribuir credencial writer; configurar unidades e permissões. |
| `hermes/compose.yml` | Definição do runtime do Hermes. Nenhum segredo ou configuração interna do agente. |
| `hermes/deploy.yml` | Preparar diretórios, transferir Compose, baixar imagem, coordenar deploy e ativação. |
| `backup/recipient.pub` | Chave pública age, versionável e utilizada pelo host. |
| `backup/backup.sh` | Pipeline de backup executado na VPS. |
| `backup/restore.sh` | Pipeline de restauração coordenado no Mac, com operações remotas via SSH. |
| `backup/hermes-backup.service` | Unidade systemd que executa o script. |
| `backup/hermes-backup.timer` | Agendamento periódico do serviço. |

Não há arquivo `backup/config.yml`: o inventário contém os valores não sensíveis e o Ansible materializa a configuração de runtime. Não há `hermes/config.yaml` ou `hermes/.env` no repositório: esses arquivos são responsabilidade do Hermes.

## 6. Control plane (Mac)

### 6.1 Dependências

`make setup` deverá instalar ou verificar Git, Make, Python, Ansible em `.venv`, age, AWS CLI, OpenSSH e Tailscale. Ferramentas disponíveis pelo Homebrew podem ser instaladas por ele; componentes que exijam aprovação ou login deverão ter instruções claras. A instalação local não altera a VPS.

As dependências Python devem ter versões fixadas no `requirements.txt`; documentar a versão de Python e as versões suportadas das ferramentas externas. Não instalar Ansible, Make, Git ou ferramentas de desenvolvimento no host por conveniência.

### 6.2 Material local já preparado pelo operador

| Material | Caminho / armazenamento |
|---|---|
| Chave SSH privada | `~/.ssh/hermes-infra` (ou chave existente selecionada) |
| Chave SSH pública | `~/.ssh/hermes-infra.pub` (ou correspondente) |
| Identidade age privada | `~/.config/hermes-infra/backup.key` |
| Chave age pública | `backup/recipient.pub` |
| Senha do Vault | Gerenciador de senhas; prompt seguro ou Keychain local |

Caminhos podem ser parametrizados. A identidade age deve ter permissão `0600`, diretório privado `0700` e cópia segura externa. Usar agente SSH e passphrase/Keychain conforme configuração local. Não incluir chaves privadas nem senha do Vault no Git. O `setup` não deve sobrescrever uma chave já existente nem gerar uma nova identidade age automaticamente, pois isso pode tornar backups anteriores inacessíveis.

Acesso SSH inicial à VPS: a chave pública escolhida deve ser cadastrada na contratação ou por mecanismo seguro do provedor. O Mac deve estar autenticado na tailnet.

## 7. Configurações e credenciais

### 7.1 Inventário

Exemplo de estrutura, sem valores reais:

```yaml
all:
  vars:
    tailscale_tailnet: "-"
    tailscale_tag: "tag:hermes"
    tailscale_hostname: "hermes"
    r2_endpoint: "https://ACCOUNT_ID.r2.cloudflarestorage.com"
    r2_bucket: "hermes-backups"
    r2_region: "auto"
    r2_prefix: "backups/hermes/"
    hermes_data_dir: "/srv/hermes/data"
  hosts:
    primary:
      ansible_host: hermes
      ansible_user: admin
```

`-` pode representar a tailnet inferida pelas credenciais, quando suportado pela API utilizada; caso contrário, usar seu identificador real. O inventário pode representar temporariamente um alvo candidato, com nome e identidade distintos. O hostname lógico final é `hermes` (MagicDNS ou FQDN equivalente); o IP do Tailscale não precisa ser constante. A seleção do alvo nunca poderá implicitamente executar ações destrutivas em todos os hosts.

Os parâmetros R2 são não secretos, embora possam ser considerados metadados privados. O endpoint é da conta/jurisdição, o nome do bucket é específico do bucket. A região é `auto`. O timer versionado é a fonte do agendamento de seis horas; não duplicar o intervalo em outro arquivo. A retenção e o lock são configurados no R2 e documentados no README.

### 7.2 Vault

`host/secrets.yml` é o único arquivo de segredos de infraestrutura versionado. Esquema em claro (somente para referência):

```yaml
TS_OAUTH_CLIENT_ID: ""
TS_OAUTH_CLIENT_SECRET: ""
R2_WRITER_ACCESS_KEY_ID: ""
R2_WRITER_SECRET_ACCESS_KEY: ""
R2_READER_ACCESS_KEY_ID: ""
R2_READER_SECRET_ACCESS_KEY: ""
```

O arquivo real deverá estar integralmente criptografado com `ansible-vault create` ou `ansible-vault encrypt`, antes de ser versionado. `make secrets` cria o Vault se ausente ou abre `ansible-vault edit` se existir; não envia dados ao servidor. `make apply` distribui alterações necessárias.

A senha do Vault é solicitada de maneira segura no Mac, uma vez por operação se possível; integração com Keychain pode ser usada sem adicionar um novo gerenciador. Não armazenar a senha no repositório, não passá-la como argumento em texto puro, não imprimir credenciais nem usar `eval` sobre o YAML descriptografado. Utilizar `no_log: true` e `diff: false` nas tasks sensíveis. Evitar persistir dados descriptografados; se inevitável, usar temporários protegidos e limpeza garantida. A mesma regra se aplica ao script de restauração, que deverá receber as credenciais reader através de ambiente/processo protegido, não por argumentos da CLI nem arquivos Git.

### 7.3 Distribuição

| Informação | Mac | Host | Hermes |
|---|---|---|---|
| OAuth Client ID e Secret | Vault | Não | Não |
| Tailscale Auth Key de uso único | Temporária | Temporária, só registro | Não |
| Identidade Tailscale do dispositivo | Identidade própria do Mac | Identidade própria do host | Não |
| R2 Writer | Vault | Sim, arquivo root-only | Não |
| R2 Reader | Vault | Não | Não |
| Chave pública age | Sim | Sim | Não necessária |
| Chave privada age | Sim | Não | Não |
| Chave privada SSH / senha do Vault | Sim | Não | Não |
| Segredos próprios do Hermes | Não gerenciados pela infra | Dados persistentes | Sim |

A credencial writer será materializada pelo Ansible em `/etc/hermes-infra/r2.env`, proprietário root e modo `0600`; o serviço de backup a consome. Não enviar o Vault inteiro, credenciais reader ou OAuth para a VPS. O root pode ler os arquivos do container; a separação é contra exposição desnecessária ao agente, não contra o administrador do host.

Não armazenar `TS_AUTHKEY`, `TS_API_TOKEN`, Cloudflare Token Value, credenciais administrativas Cloudflare, credenciais do provedor ou token do GitHub na VPS. Se o Hermes precisar de GitHub para automações, o token será dele, não da infraestrutura.

## 8. Host Debian

### 8.1 Plataforma

- Debian 13 (Trixie), amd64, instalação minimalista com systemd.
- Acesso SSH inicial com chave pública, usuário root ou usuário com sudo.
- Conectividade de saída para repositórios de pacotes, Docker registry, Tailscale, R2 e APIs requeridas pelo Hermes.
- Dimensionamento inicial sugerido: 2 vCPU, 4 GB RAM e 40 GB de disco; 1 vCPU, 2 GB e 20 GB somente se os testes de carga e espaço permitirem. São sugestões, não requisitos já medidos.
- Espaço livre suficiente para imagem nova, dados atuais, staging de restauração, ZIP e ZIP criptografado. Verificar antes das operações; não depender apenas dos mínimos sugeridos.

Não trocar automaticamente a versão principal do Debian. Instalar pacotes pelos repositórios oficiais apropriados e controlar versões suportadas; aplicar correções de segurança de forma deliberada ou por política documentada. Reprodutibilidade funcional, não congelamento inseguro de todos os pacotes.

### 8.2 Bootstrap e configuração

1. Validar alvo e credenciais no Mac. Conferir a host key inicial por fonte confiável do provedor. Não usar `StrictHostKeyChecking=no` ou remover entradas de `known_hosts` indiscriminadamente.
2. Conectar pelo IP inicial. Se Python não estiver presente, instalar com operação Ansible `raw` antes de coletar facts.
3. Verificar Debian/arquitetura; criar usuário administrativo e sudo necessário, instalar sua chave pública.
4. Instalar e registrar Tailscale quando necessário; verificar nova sessão SSH independente pelo endereço privado, com a mesma host key já validada.
5. Aplicar hardening SSH e UFW em ordem que preserve acesso. Só após verificar acesso privado, fechar SSH público e desabilitar login direto root por SSH.
6. Instalar Docker Engine, Compose plugin, age, AWS CLI e utilitários de backup; criar caminhos e permissões; instalar scripts e unidades systemd.
7. Preparar Hermes e ativar somente na fase autorizada do fluxo.

As tasks devem ser idempotentes: não gerar novo nó, trocar credenciais, reiniciar serviços ou recriar containers sem necessidade. O bootstrap é uma etapa interna de `apply`, não um comando público. O Ansible deve manter validação de identidade SSH também quando a chave do hostname lógico mudar durante migração. O novo vínculo só é atualizado após verificar a nova máquina, sem confiar cegamente na resolução DNS.

### 8.3 SSH e firewall

`ssh.yml` configura usuário e autenticação por chave pública, desativa senha e login root após bootstrap; valida `sshd` antes de recarregar e evita bloqueio do operador. O transporte será OpenSSH convencional pela tailnet, não Tailscale SSH.

`firewall.yml` instala UFW, aplica política de entrada negada e saída permitida, permite SSH pela interface `tailscale0` e mantém tráfego necessário ao funcionamento do Tailscale. Durante bootstrap, preservar a conexão inicial até validação da rede privada. Tratar IPv4 e IPv6. Nenhuma porta do Hermes será publicada por padrão. Regras externas do provedor são opcionais como defesa adicional; o host não depende delas, exceto pela necessidade de acesso inicial e conectividade adequada.

Docker e Tailscale podem instalar regras próprias de rede; não presumir que UFW por si só controla todos os pacotes. Testar o resultado efetivo de fora e dentro da tailnet. Portas Docker publicadas podem contornar UFW; se forem necessárias no futuro, revisar o modelo de filtragem. Não desabilitar as regras Docker/Tailscale sem motivo. Não instalar Fail2ban inicialmente.

O console do provedor é contingência se o SSH/Tailscale falhar, não parte do fluxo normal.

## 9. Tailscale

### 9.1 Configuração externa

Criar tag exclusiva `tag:hermes` e credencial OAuth Client com permissões de escrita `auth_keys` e `devices:core`, associadas à tag. O primeiro escopo cria chaves de registro; o segundo permite listar, excluir e renomear nós. Não solicitar escopos administrativos adicionais. A política global da tailnet permanece administrada pelo operador e documentada no README; não há arquivo `network/` nem deploy automático de ACLs/grants globais.

Permitir acesso SSH do operador autorizado à VPS, preferencialmente limitado aos dispositivos/identidades que ele utiliza; negar novas conexões iniciadas pela VPS rumo ao Mac e outros dispositivos, salvo requisito explícito. Verificar regras globais preexistentes, pois permissões mais amplas podem invalidar a restrição. MagicDNS deverá estar disponível para o nome lógico. Não configurar exit node, subnet router ou Tailscale dentro do container.

### 9.2 Autenticação e identificação

O Mac troca Client ID/Secret por access token de curta duração, solicita Auth Key de uso único, não efêmera, com prazo curto, tag exclusiva e autorização apropriada à tailnet. Somente a Auth Key temporária chega à VPS (preferir método de entrada por arquivo protegido, se suportado, e remover após uso). O host gera sua própria identidade local; não copiar a identidade anterior. A API deve ser chamada no control plane (por exemplo, `delegate_to: localhost` com `no_log`), inclusive exclusão e renomeação.

Identificar o dispositivo pela identidade única retornada por Tailscale e cruzar com a API. Não usar nome ou IP isoladamente como autorização para excluir. Registrar a relação com o alvo validado durante a execução. Se a identidade não puder ser confirmada, houver vários nós candidatos ambíguos ou o nome final colidir com dispositivo não gerenciado, parar e pedir resolução explícita. Nunca excluir o Mac ou outros dispositivos.

### 9.3 Ciclo de vida e substituição

Estado final obrigatório após uma implantação/migração bem-sucedida: exatamente um nó gerenciado `tag:hermes`, com nome lógico `hermes`. Dois nós podem coexistir durante uma migração em andamento; apenas um agente de produção pode estar ativo.

- **Reaplicação na mesma VPS:** preservar ID, registro e nome. Não gerar Auth Key nem excluir nó.
- **Nova VPS:** criar com nome temporário único, confirmar conectividade e identidade, preparar host e importar estado sem ativar gateway/cron. Manter nó antigo acessível até o novo estar preparado.
- **Cutover:** confirmar que o agente antigo não pode executar automações (ver seção 15). Excluir o nó antigo pelo ID verificado, renomear o novo para `hermes`, verificar MagicDNS e nova sessão SSH. Ativar somente após validação e autorização de cutover.
- **Falha antes de excluir o antigo:** preservar o nó antigo; descartar candidato inativo somente se identificado sem ambiguidade ou permitir retry seguro. Se o antigo já foi pausado, não reativá-lo automaticamente sem confirmar que o novo não está ativo.
- **Falha depois de excluir o antigo:** manter o novo acessível pelo endereço privado temporário validado; registrar estado e permitir repetir a etapa pendente. Não presumir rollback da exclusão da API.

Excluir um nó não desliga a VPS antiga. É necessário parar o Hermes antigo e impedir reinício automático ou confirmar desligamento/destruição da máquina pelo provedor. Nó offline, isoladamente, não demonstra que o Hermes está parado.

## 10. Hermes Agent

### 10.1 Imagem e Compose

Utilizar `nousresearch/hermes-agent:latest`, canal estável oficial; não utilizar `main`. Buscar a imagem estável mais recente a cada `make apply` (instalação, recuperação ou manutenção), sem atualização automática em segundo plano. Não fixar o Compose em um digest permanente: essa foi uma decisão explicitamente revista pelo operador.

```yaml
services:
  hermes:
    image: nousresearch/hermes-agent:latest
    container_name: hermes
    command: ["gateway", "run"]
    restart: unless-stopped
    volumes:
      - /srv/hermes/data:/opt/data
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

Exemplo de contrato, não implementação testada. Manter o entrypoint oficial e sua supervisão; não forçar execução do gateway como root. O entrypoint pode precisar de root para inicialização e reduzir privilégios depois, conforme a imagem. As permissões do volume devem seguir a imagem efetivamente utilizada. Nenhuma porta pública, nenhum `privileged`, nenhum `network_mode: host`, nenhum socket Docker, nenhum bind mount de diretórios administrativos do host ou chaves privadas.

A imagem resolvida para uma operação deverá ser identificada pelo digest/ID efetivamente baixado. Evitar que a tag mude no meio da sequência: usar a mesma imagem resolvida para preparar, importar e ativar, sem novos pulls intermediários. Registrar versão/digest em logs e metadados do backup. O objetivo é usar a versão estável mais recente com operações coerentes, não fixar permanentemente uma release.

### 10.2 Estado e configuração

O bind mount `/srv/hermes/data:/opt/data` contém o estado persistente suportado. O agente pode alterar suas configurações, memória, skills e automações sem commits no repositório. O Ansible não substitui `.env`, `auth.json`, `config.yaml` ou demais arquivos de estado.

Primeira instalação sem backup: `make hermes ARGS="setup"` abre o assistente nativo remotamente no Mac, com terminal interativo quando necessário. O primeiro `apply` poderá deixar o runtime preparado, sem gateway de produção, até concluir essa configuração; um novo `make apply` valida e ativa. A primeira configuração do agente é intencional e não será repetida numa recuperação normal.

Gerenciamento posterior de credenciais: utilizar os mecanismos nativos do Hermes (CLI, configuração ou interface privada quando disponível). API keys, tokens, logins e configurações persistentes serão preservados pelo backup suportado, sem duplicação no Vault. Realizar `make backup` logo após alterações importantes. Se utilizar o cofre de credenciais nativo, manter a chave no armazenamento em arquivo suportado e coberto pelo backup, não em keychain externo ao container.

### 10.3 Portabilidade funcional

| Estado | Tratamento |
|---|---|
| Memória, personalidade, skills, conversas, perfis, tarefas agendadas, configurações | Backup nativo completo |
| `.env`, `auth.json` e credenciais nativas abrangidas | Backup completo; validar vigência e autenticação na recuperação |
| Banco SQLite interno | Backup nativo consistente por banco |
| Ferramentas e runtimes reconstruíveis, caches | Recriar ou baixar de novo |
| Arquivos externos, symlinks, perfis de navegador, instalações locais excluídas | Não presumir preservação; identificar e adaptar antes de depender deles |
| Serviços externos e tokens expirados/revogados | Dependem do serviço; reautorização pode ser necessária |

Todo artefato indispensável às automações deve estar dentro de caminhos efetivamente contemplados pelo backup ou ser reconstruível por uma definição conhecida. Estar em `/opt/data` é necessário para muitos arquivos, mas não suficiente: o Hermes tem exclusões deliberadas. Ferramentas instaladas manualmente apenas na camada descartável do container não são portáveis. Preferir mecanismos nativos e ferramentas sob demanda; só criar imagem derivada se uma necessidade real impedir recuperação funcional com a imagem oficial.

Alguns logins OAuth utilizam refresh tokens de uso único: um backup antigo pode conter credencial já invalidada por refresh posterior. Um backup final após parar o antigo reduz esse risco em migração planejada, mas não elimina a possibilidade de reautenticação após desastre. Não utilizar credenciais copiadas em dois gateways simultaneamente.

## 11. Layout do host

```text
/srv/hermes/
├── compose.yml
└── data/                         # único bind mount permanente de dados

/etc/hermes-infra/
├── backup.conf                   # gerado pelo Ansible, não secreto
├── recipient.pub                 # chave pública age
└── r2.env                        # writer, root:root 0600

/usr/local/bin/hermes-backup
/etc/systemd/system/hermes-backup.service
/etc/systemd/system/hermes-backup.timer
/var/lib/hermes-infra/             # status, marcadores de operação não sensíveis
/var/tmp/hermes-infra/             # staging administrativo protegido
/run/lock/                        # lock de operações concorrentes
```

Os caminhos são convenções de implementação. O script de backup é instalado pelo Ansible; `restore.sh` permanece no Mac. O Ansible pode gerar `backup.conf` diretamente com variáveis do inventário e formato simples seguro para consumo pelo script, sem duplicar arquivo YAML de configuração. Não interpretar valores arbitrários como shell. O diretório de staging não deve ser montado permanentemente no Hermes; montagem temporária com escopo mínimo para export/import é aceitável.

## 12. Cloudflare R2

### 12.1 Configuração administrativa (manual, uma vez)

| Parâmetro | Valor |
|---|---|
| Bucket dedicado | `hermes-backups` (ou nome real escolhido) |
| Storage class | Standard |
| Acesso público | Desativado, inclusive domínio público |
| Prefixo | `backups/hermes/` |
| Lifecycle | Expirar objetos após 30 dias |
| Bucket Lock | Proteger contra exclusão/sobrescrita por 30 dias |
| Credencial writer | Object Read & Write, apenas bucket selecionado |
| Credencial reader | Object Read only, apenas bucket selecionado |
| Endpoint | `https://ACCOUNT_ID.r2.cloudflarestorage.com` (ou endpoint da jurisdição) |
| Região | `auto` |

Não restringir credencial writer a IP fixo, dada a troca de provedor. O token writer não é upload-only; a proteção contra exclusão/sobrescrita depende do Bucket Lock. A política de lifecycle não substitui o lock e deve ser compatível com ele. Credenciais de administração da conta/bucket não são utilizadas pela automação. Documentar o procedimento de configuração e verificação dessas políticas no README.

### 12.2 Armazenamento e custo

Quatro backups completos por dia, durante 30 dias, resultam em aproximadamente 120 objetos periódicos. Backups manuais, pré/pós-update, de migração e atrasos de lifecycle podem aumentar a quantidade. A franquia de 10 GB-mês Standard é compartilhada pelo uso elegível da conta, não reservada ao bucket.

| ZIP médio (aprox.) | Total de 120 objetos | Custo estimado de armazenamento excedente/mês |
|---|---:|---:|
| 50 MB | 6 GB | US$ 0 |
| 83 MB | 9,96 GB | US$ 0 |
| 100 MB | 12 GB | US$ 0,03 |
| 250 MB | 30 GB | US$ 0,30 |

Hipótese de planejamento: 50 MB por ZIP, não média comprovada do Hermes. O limite teórico é cerca de 83,33 MB por objeto com 120 objetos, desconsiderando overhead, extras e outros buckets. Estimativas em regime estável, US$ 0,015/GB-mês excedente conforme tabela de preços consultada; não constituem teto de cobrança. Medir o tamanho real e monitorar utilização do R2. Não introduzir Restic nem apagar backups protegidos para forçar gratuidade.

## 13. Backup

### 13.1 Política

- Backup completo nativo do Hermes (não usar `--quick` como substituto).
- A cada seis horas, 00h/06h/12h/18h UTC.
- Retenção e proteção de 30 dias no R2.
- Backup manual sob demanda, final de migração, antes de atualização e depois de atualização bem-sucedida.
- Meta RPO nominal de seis horas para backups periódicos bem-sucedidos; falhas, credenciais expiradas ou dados excluídos podem ampliar a perda.
- Teste de recuperação mensal sugerido. Medir RTO real; não prometer prazo de recuperação sem teste.

### 13.2 Pipeline no host

`backup.sh` deverá implementar as etapas abaixo, retornando erro não zero quando uma etapa obrigatória falhar:

1. Obter lock exclusivo compartilhado com operações de restore/update/cutover. Evitar deadlock quando uma operação que detém lock necessita de backup: definir proprietário e passagem de lock, ou executar subrotina sob o lock existente.
2. Verificar dependências, configuração, espaço livre e estado do container; criar staging privado (`umask 077`, `mktemp`, tratamento de sinais/cleanup).
3. Executar `hermes backup --output <caminho.zip>` na imagem efetivamente em execução, com acesso ao diretório de dados. Usar usuário/permissões suportados pela imagem. A CLI retorna erro para backup parcial ou concorrente; nenhum desses resultados deve ser enviado como backup válido.
4. Validar existência, tamanho e integridade ZIP (por exemplo `unzip -t`). Transferir o ZIP para staging administrativo protegido, sem expor credenciais R2 ao container.
5. Criptografar com `age -R <recipient.pub> -o <arquivo.zip.age> <arquivo.zip>`. Remover o ZIP em claro assim que não for mais necessário. Calcular SHA-256 do arquivo criptografado.
6. Enviar via AWS CLI usando endpoint, região, bucket e prefixo configurados. Utilizar nome único, não sobrescrever objeto existente; quando suportado, aplicar escrita condicional além do nome único. Armazenar metadados não sensíveis.
7. Confirmar resultado, existência e tamanho remoto via API S3; verificar metadados esperados. ETag não é garantia de hash do conteúdo, especialmente com multipart. O teste de download/descriptografia/importação continua obrigatório.
8. Somente após sucesso, registrar timestamp/objeto/tamanho/versão do último backup bem-sucedido; limpar temporários e liberar lock. Não exibir dados privados no journal.

O backup periódico pode ocorrer com o agente em execução: o mecanismo nativo usa a API de backup do SQLite. Isso não implica snapshot transacional global de todos os arquivos e serviços externos. Para backup final de migração, parar/drain o agente e executar o mesmo comando em ambiente temporário com a imagem de origem, sem iniciar gateway ou automações. Validar esse modo offline na implementação.

### 13.3 Objeto e metadados

```text
backups/hermes/2026-12-03T06-00-00Z-<id-unico>.zip.age
```

Metadados: `created-at` (UTC), `hermes-version` quando disponível, `image-digest` (ou identificação imutável equivalente), `sha256` do ciphertext, identificador da instância e finalidade (periodic/manual/pre-update/post-update/migration). Não incluir tokens, dados pessoais nem conteúdo do backup em metadados. A criptografia age detecta alterações no ciphertext ao descriptografar, mas não autentica o host de origem; um host comprometido pode publicar um novo backup malicioso com a chave pública. Hash armazenado junto ao objeto também não constitui prova independente de autenticidade.

### 13.4 Agendamento systemd

`hermes-backup.service`: `Type=oneshot`, `UMask=0077`, dependência/ordenação apropriada de Docker e rede, `EnvironmentFile=/etc/hermes-infra/r2.env`, `ExecStart=/usr/local/bin/hermes-backup`. Usar privilégios necessários à operação Docker; não disponibilizar credenciais ao agente. Limitar tempo de execução e tratar falhas sem limpar backups válidos do R2.

`hermes-backup.timer`: `OnCalendar=*-*-* 00,06,12,18:00:00 UTC`, `Persistent=true`, `Unit=hermes-backup.service`, habilitado em `timers.target`. Validar expressão no Debian real. Habilitar timer somente após o agente estar configurado/restaurado e ativo; mantê-lo desabilitado na candidata até cutover. `make backup` dispara o mesmo serviço, aguarda conclusão e propaga o resultado real.

Falhas de rede, espaço, ZIP, age ou upload devem preservar backups remotos anteriores, não atualizar último sucesso e gerar erro observável. Limpar temporários abandonados de forma restrita, sem interferir com operações ativas. Não depender de cron do próprio Hermes.

## 14. Restauração

### 14.1 Princípio

O Mac coordena toda a recuperação. A VPS tem somente a chave pública age; a chave privada e as credenciais reader nunca são transferidas. O backup nativo completo restaura o estado e os segredos da aplicação; não há etapa de merge, injeção SOPS ou reconfiguração obrigatória do Hermes quando o backup é suficiente.

### 14.2 Seleção e preparação

`make restore` em uma VPS existente deverá permitir selecionar um objeto ou `BACKUP=latest`. `make apply RESTORE=latest` em nova máquina usa o mesmo pipeline. Selecionar apenas objetos completos do prefixo esperado; ordenar pelos timestamps válidos e confirmar chave, data, versão/digest e tamanho. Se nenhum backup válido existir, abortar. Não selecionar silenciosamente outro backup nem iniciar um agente vazio.

Baixar no Mac com a credencial reader. Verificar hash, quando disponível, descriptografar com `age -d -i ~/.config/hermes-infra/backup.key -o <arquivo.zip> <arquivo.zip.age>`, validar ZIP e transferir por SSH autenticado para staging privado na VPS. Remover os arquivos em claro no Mac e no host após o uso. A recuperação deve funcionar sem acesso à antiga VPS, desde que se comprove sua inatividade para a ativação de produção.

### 14.3 Importação e validação

1. Impedir execução concorrente de backup, atualização e restore; pausar timer e parar o container/gateway e todos os processos que utilizem os dados de destino. Preservar estado anterior antes de sobrescrever instalação existente, com backup confirmado.
2. Preparar um diretório de dados limpo, com permissões corretas, preferencialmente staging separado do volume ativo. Não importar por cima de um diretório sujo e presumir que arquivos ausentes no ZIP serão removidos.
3. Executar `hermes import <arquivo.zip>` na imagem oficial estável mais recente resolvida para a operação. A execução temporária não deve iniciar gateway, cron, dashboard ativo, bots ou outras automações. Validar o modo real da imagem, inclusive sua supervisão; se necessário, usar execução administrativa controlada, sem rede e com usuário correto. Não depender apenas de `--messaging-off`, que não desativa todos os efeitos e está ligado a `--keep-host`. Não utilizar `--keep-host` para a recuperação integral desta VPS.
4. Exigir código de saída de sucesso. `--force` somente se a confirmação de sobrescrita já ocorreu. Se a importação falhar parcialmente, não publicar o volume parcial como produção.
5. Permitir as migrações nativas do Hermes na versão de destino e validar configurações, bancos, permissões, presença de estado esperado e dependências sem causar efeitos externos. Confirmar que o agente antigo está inativo antes de liberar execução. Se necessário, manter candidato isolado de rede durante validação de estado.
6. Promover os dados restaurados, ativar o container somente na etapa autorizada, confirmar gateway, autenticação e integrações configuradas (testes sem duplicar automações), habilitar timer e fazer backup pós-recuperação. Informar falhas específicas, inclusive credenciais que exigem reautenticação.

O restore não é operação de merge e pode sobrescrever dados. Em instalação existente, exigir autorização explícita de substituição e backup anterior. Uma falha após ativação requer diagnóstico e interrupção segura se houver efeitos indevidos; não apagar o ponto de recuperação anterior.

### 14.4 Compatibilidade de versões

O caminho normal é restaurar diretamente na versão estável mais recente, utilizando migrações nativas. Não criar sistema próprio de migração nem prometer que qualquer arquivo antigo será aceito por qualquer release futura. Se o import ou a migração falhar, preservar o backup e parar com diagnóstico claro. Os metadados de versão/digest permitem eventual recuperação intermediária com a imagem que produziu o backup, seguida de atualização para frente, caso ainda esteja disponível. Esse procedimento excepcional não é downgrade como fluxo normal e não é exigido como automação da primeira versão.

## 15. Fluxos operacionais

### 15.1 Primeira instalação

1. Operador já possui credenciais Tailscale OAuth, R2 writer/reader, endpoint/bucket, chave SSH, identidade age e senha do Vault. Verificar políticas externas, cópia segura e chave pública age correspondente à privada.
2. `make setup`, preencher `host/inventory.yml` e `backup/recipient.pub`, criar Vault com `make secrets`.
3. Contratar VPS Debian 13 e cadastrar chave SSH pública; verificar IP, usuário inicial e host key.
4. `make apply HOST=<ip> USER=<usuario>` prepara host, registra Tailscale, aplica firewall, instala runtime e prepara Hermes. Não tratar ausência de backup como autorização para substituir agente existente.
5. `make hermes ARGS="setup"` realiza configuração inicial nativa. `make apply` ativa após verificar configuração mínima; `make backup` cria primeiro ponto válido. Testar integração e recuperação.

### 15.2 Reaplicar / atualizar

`make apply` resolve um alvo existente pelo inventário e converge para o estado desejado. Detecta se imagem `latest` resolveu para um ID/digest diferente da imagem ativa. Se não mudou, não recriar desnecessariamente o container. Se mudou:

- Preparar nova imagem e verificar espaço sem perder a atual.
- Obter backup completo pré-update usando a imagem antiga e confirmar upload antes de qualquer migração/recriação. Se falhar, manter agente anterior e abortar atualização.
- Parar gateway/container conforme necessário; preservar volume, recriar com nova imagem e permitir migrações nativas.
- Verificar gateway e funcionalidades relevantes; realizar backup pós-update, reportando falha se não for possível confirmá-lo.

Não executar `hermes update` dentro do container para atualizar seu código. Não usar Watchtower, cron de atualização, downgrade rotineiro ou troca silenciosa do estado persistente. Se atualização falhar, preservar os backups; não executar automaticamente imagem antiga sobre dados migrados. O operador pode escolher estratégia excepcional de recuperação.

### 15.3 Migração planejada

```bash
make apply HOST=203.0.113.10 USER=root RESTORE=latest
```

1. Resolver explicitamente a VPS nova, manter o nó e agente antigos identificados. Preparar candidata, imagem e host via Tailscale temporário; nenhum gateway ou timer de produção ativo nela.
2. Parar/drain o agente anterior, impedir reinício automático (por exemplo, parar serviço/container e remover/alterar política de reinício conforme necessário) e pausar o timer de backup. Confirmar estado. Gerar o backup final offline da origem e confirmar upload; usar o ID desse objeto, não um `latest` ambíguo.
3. Restaurar o backup final na nova VPS e validar em isolamento. Não executar autenticações que possam renovar tokens/causar efeitos externos enquanto o antigo ainda puder operar.
4. Confirmar cutover, excluir nó antigo pelo ID autorizado, renomear novo para `hermes` e validar nova conectividade/host key. Ativar agente, validar integrações, habilitar timer e confirmar novo backup.
5. O operador desativa/cancela manualmente a VPS antiga no painel do provedor. A infraestrutura não possui credenciais para isso. Não reativar o agente antigo automaticamente em caso de falha tardia.

Antes do cutover, o operador deve poder abortar sem apagar o nó antigo. Se for necessário voltar a operar na origem após falha, primeiro confirmar que a candidata não está ativa. Dois nós podem coexistir durante a transação; ao final, apenas o nó `hermes` permanece.

### 15.4 Recuperação após perda da VPS

O mesmo comando com `RESTORE=latest` prepara uma máquina vazia e seleciona o último backup válido no R2. Se a origem estiver inacessível, o operador deve confirmar que ela foi destruída/desligada ou de outra forma impedida de executar (fencing manual no provedor quando necessário). Ausência na tailnet ou falha de SSH não é prova de inatividade. Sem essa confirmação, preparar/restaurar candidato é permitido, ativar produção não. Após confirmação, limpar nó antigo, renomear o novo e concluir a recuperação.

Nenhuma etapa normal exige shell administrativo aberto manualmente. Confirmações, senha Vault e eventuais autenticações nativas são realizadas no Mac. É aceitável exigir autorização explícita para operações irreversíveis; não há requisito de operação totalmente não interativa.

## 16. Interface pública do Makefile

Exatamente nove targets públicos de operação. Targets internos auxiliares não constituem interface adicional. O Make sem argumentos pode apresentar os comandos (ajuda como comportamento padrão, não necessidade de novo comando operacional).

| Target | Contrato |
|---|---|
| `setup` | Preparar/verificar ferramentas no Mac, sem alterar VPS. |
| `apply` | Convergir host e Hermes; detectar bootstrap, atualizar imagem, aplicar Vault, recuperar se solicitado e validar. |
| `secrets` | Criar/editar `host/secrets.yml` com Ansible Vault; nenhuma distribuição remota. |
| `backup` | Executar e aguardar o serviço de backup na VPS. |
| `restore` | Selecionar e restaurar backup em VPS preparada, com proteção de sobrescrita e ativação controlada. |
| `hermes` | Executar CLI nativa remotamente, em contexto correto, com TTY quando necessário. |
| `status` | Consultar estado real do host, gateway, versão e último backup. |
| `logs` | Consultar logs do Hermes, podendo seguir saída; diagnóstico de backup acessível via status/implementação do mesmo target quando útil. |
| `ssh` | Acesso administrativo excepcional, nunca obrigatório no fluxo normal. |

Exemplos:

```bash
make setup
make secrets
make apply HOST=203.0.113.10 USER=root
make apply
make apply HOST=203.0.113.20 USER=root RESTORE=latest
make backup
make restore BACKUP=latest
make hermes ARGS="setup"
make hermes ARGS="status"
make status
make logs
make ssh
```

`HOST` e `USER` são endereço/usuário iniciais opcionais para bootstrap; sem `HOST`, usar alvo primário validado no inventário. `TARGET` pode indicar candidato explicitamente, `RESTORE` solicita recuperação no apply, `BACKUP` seleciona objeto para restore, `ARGS` encaminha argumentos à CLI. Parâmetros são dados: escapar/validar corretamente, não executar `eval`, evitar interpolação de shell insegura. A interface `hermes` deve respeitar os locks e proteções em comandos que alterem estado, façam import ou atualizem a imagem; o caminho de backup, restore e update administrado é o definido aqui. Não enviar segredos como argumentos Make.

As operações devem falhar com código não zero, identificar o alvo antes de ações sensíveis, solicitar confirmação quando necessário e não aceitar concorrência destrutiva via `make -j` ou execuções paralelas. `apply` não inicia um agente vazio quando foi solicitada recuperação. A lógica detalhada pertence aos playbooks e scripts, não a longas receitas Make. Não adicionar targets públicos separados de bootstrap/configure/deploy/update/recover/verify/restart/backup-list.

## 17. Observabilidade e falhas

Usar Docker logs, logs nativos do Hermes e systemd journal. `make status` deve apresentar conectividade, Docker, Tailscale (identidade e hostname), imagem/versão, estado do gateway, estado do timer, último backup confirmado, idade do backup e espaço livre. Container em execução não basta para provar que o gateway está funcional. Usar checks nativos da versão selecionada (por exemplo `hermes status` ou `doctor`, conforme aplicável) sem expor segredos.

Reportar como degradado/falha quando o último backup exceder 12 horas (duas janelas), após primeira inicialização; ausência de backup válido também deve aparecer. Logs devem permitir diagnóstico de falhas sem imprimir credenciais. Não introduzir plataforma externa de monitoramento inicialmente: a perda total da VPS não será detectada autonomamente por ela mesma. O operador deve verificar status/R2 periodicamente; alerta externo é possível em evolução futura.

| Falha/ameaça | Resposta esperada |
|---|---|
| VPS perdida | Reconstruir pelo Git e restaurar R2 |
| Tailscale indisponível | Abortar operações dependentes; console do provedor como contingência |
| R2 indisponível / upload falha | Reportar erro; manter backups anteriores, não atualizar último sucesso |
| R2 writer comprometido | Revogar/rotacionar; Bucket Lock protege objetos abrangidos, não evita upload de lixo |
| Host comprometido | Recriar; dados atuais podem ter sido lidos/modificados, rotacionar credenciais afetadas |
| Chave age perdida | Backups tornam-se inacessíveis; manter cópia externa segura |
| Vault indisponível | Recuperar senha/credenciais pelo gerenciador externo |
| Import incompleto | Não ativar volume incompleto; preservar backup original |
| OAuth de aplicação expirado | Reportar integração afetada; reautenticar pela interface remota nativa |
| Imagem nova incompatível | Parar operação com diagnóstico e ponto de recuperação preservado |
| Nó antigo ambíguo ou ainda ativo | Não excluir dispositivo não confirmado nem ativar segundo agente |

A perda da conta R2 ou comprometimento administrativo pode afetar todos os backups. Uma cópia criptografada ocasional em outro armazenamento pode ser realizada pelo operador, mas replicação automática externa não integra o escopo inicial.

## 18. Requisitos de aceitação

A implementação somente pode ser considerada concluída após testes reais. Testar em VPS descartável, com ambiente e credenciais de teste ou operações sem efeitos externos indevidos; não executar testes de produção que dupliquem mensagens, pagamentos, tarefas ou automações.

### Host e acesso

- [ ] `make setup` prepara um Mac compatível sem sobrescrever chaves existentes.
- [ ] VPS Debian 13 vazia é configurada pelo Mac sem shell manual no servidor.
- [ ] Segunda aplicação não registra novo nó, não recria o container sem necessidade e não altera recursos já convergidos, salvo atualização deliberada de imagem/pacotes.
- [ ] SSH por Tailscale funciona; SSH público bloqueado após validação privada, IPv4/IPv6 conforme disponíveis.
- [ ] Após reboot, Docker/Tailscale e Hermes ativo voltam a funcionar; candidata não ativada permanece inativa.
- [ ] Firewall local é efetivo; não há portas Docker publicadas nem acesso administrativo indevido do Hermes.

### Segredos

- [ ] Vault integralmente criptografado; seis credenciais válidas, escopos corretos, nenhuma chave privada no Git/host.
- [ ] R2 writer instalado apenas no host, reader e OAuth permanecem no Mac; arquivos protegidos e logs sem segredos.
- [ ] Rotação pelo `make secrets` + `make apply` funciona sem entrar na VPS.
- [ ] Hermes administra suas credenciais nativamente e a restauração recupera as credenciais válidas cobertas pelo backup, inclusive cofre em arquivo se usado.

### Hermes, backup e recuperação

- [ ] Imagem usada é a estável oficial mais recente resolvida na operação e seu digest/ID é registrado.
- [ ] O gateway real funciona e dados sobrevivem à recriação do container.
- [ ] Backup completo em execução é válido, criptografado antes do upload e restaurável.
- [ ] Backup offline após parar gateway funciona sem iniciar automações.
- [ ] Timer funciona sem o Mac, inclusive recuperação de execução perdida após reboot; não roda na candidata inativa.
- [ ] Arquivos temporários são protegidos e limpos; falha, espaço insuficiente ou backup parcial não são reportados como sucesso.
- [ ] Bucket Lock impede exclusão/sobrescrita de objeto protegido pelo writer; políticas administrativas não podem ser alteradas por ele.
- [ ] Reader baixa mas não modifica backups. ZIP corrompido, identidade age incorreta e import parcial são rejeitados.
- [ ] Recuperação em VPS vazia importa o backup e preserva memórias, personalidade, skills, sessões, perfis, configurações, credenciais suportadas e automações necessárias.
- [ ] Dependências excluídas do backup são identificadas; as essenciais são reconstruídas e suas integrações verificadas. Não declarar 100% de recuperação se alguma funcionalidade essencial não retornar.
- [ ] Versão nova restaura backup anterior selecionado e aplica migrações; incompatibilidade aborta de modo seguro.
- [ ] Atualização normal preserva volume e produz backup pré/pós; falha pré-update impede substituição.
- [ ] Operações concorrentes são impedidas; falha de restore não inicia agente vazio ou parcial.

### Migração e operação

- [ ] `make apply` na origem preserva identidade Tailscale.
- [ ] Candidata é preparada sem ativar segundo gateway/cron.
- [ ] Backup final é usado no cutover planejado; agente antigo não reinicia.
- [ ] Ao fim existe exatamente um nó gerenciado `tag:hermes` com nome `hermes`; Mac e outros nós intactos.
- [ ] Falha antes de cutover mantém nó antigo; falha após exclusão pode ser retomada via identidade privada validada.
- [ ] Se a origem não puder ser confirmada inativa, automação impede ativação da candidata até confirmação adequada.
- [ ] `status`, `logs`, `hermes`, `backup`, `restore` e demais targets funcionam do Mac.
- [ ] Teste completo de recuperação mede tamanho do ZIP, duração do processo e perda observada; nenhum prazo é garantido antes da medição.

## 19. Sequência de implementação

| Etapa | Entrega |
|---|---|
| 1. Fundação | Repositório, Make, dependências locais, inventário, Vault e README inicial |
| 2. Host | Bootstrap, SSH, UFW, Tailscale OAuth, Docker, validação de acesso e idempotência |
| 3. Aplicação | Compose, preparação/ativação, CLI nativa remota e status |
| 4. Backup | Script, R2, age, metadados, systemd, validação de falhas |
| 5. Recuperação | Restore coordenado pelo Mac, lock, import isolado, proteção de sobrescrita |
| 6. Ciclo de vida | Apply unificado, atualização `latest`, migração e substituição do nó Tailscale |
| 7. Validação | Testes de aceitação e recuperação completa; README operacional final |

Não criar abstrações ou ferramentas adicionais durante a implementação sem uma necessidade demonstrada. Se a versão atual da imagem exigir uma adaptação (por exemplo, modo offline de importação ou dependências excluídas do backup), documentar e implementar a menor alteração necessária antes de declarar o projeto concluído.

## 20. Decisões e parâmetros consolidados

| Item | Decisão |
|---|---|
| VPS | Exclusiva do Hermes, contratação manual |
| Desenvolvimento | Mac local |
| SO | Debian 13 Trixie amd64 minimalista |
| Imagem | `nousresearch/hermes-agent:latest`, canal estável, pull no apply |
| Versões | Atualizar para frente, sem downgrade como operação normal; registrar versão/digest por backup |
| Hostname Tailscale | `hermes` |
| Tag Tailscale | `tag:hermes` |
| Autenticação Tailscale | OAuth Client ID/Secret; `auth_keys` e `devices:core` write; Auth Key temporária |
| Inventário | `host/inventory.yml` |
| Segredos infraestrutura | `host/secrets.yml` (Ansible Vault) |
| Segredos Hermes | Nativos do Hermes, preservados em backup suportado |
| Firewall | UFW em `host/tasks/firewall.yml` |
| Backup | Hermes ZIP completo + age + AWS CLI + R2 |
| Agendamento | 6h, systemd, independente do Mac |
| Retenção/proteção | 30 dias / 30 dias (R2) |
| Chave de backup | Um par age; privada Mac e cópia externa |
| Make | Nove targets públicos; `apply` como operação central |
| Administração | Nenhum acesso manual ao shell da VPS necessário em operação normal |

Valores concretos ainda não inseridos nesta spec: endpoint e bucket reais, credenciais do Vault, chave pública age, identidade SSH e usuário inicial, IP de cada VPS, versões das dependências de automação, recursos efetivos da VPS e integrações específicas do Hermes. O operador confirmou que preparou as credenciais/chaves; seus valores não foram solicitados ou verificados aqui. A implementação deve validar os pré-requisitos e não presumir que todos os serviços externos estão corretamente configurados.

## 21. Referências técnicas oficiais

Consultadas em 2026-12-03. As decisões deste documento são do projeto; as referências validam capacidades e limites dos componentes, não comprovam a execução da arquitetura.

- [Hermes Docker Setup — canais, volume, supervisão e upgrades](https://hermes-agent.nousresearch.com/docs/user-guide/docker)
- [Hermes CLI — backup/import, opções, códigos de saída e exclusões](https://hermes-agent.nousresearch.com/docs/reference/cli-commands)
- [Hermes Backup & Transfer](https://hermes-agent.nousresearch.com/docs/user-guide/backup-and-transfer)
- [Hermes Profiles — logins e estado não portátil](https://hermes-agent.nousresearch.com/docs/user-guide/profiles)
- [Hermes Credential Vault — chave em arquivo e keychain](https://hermes-agent.nousresearch.com/docs/user-guide/features/credential-vault)
- [Docker Engine no Debian](https://docs.docker.com/engine/install/debian/)
- [Docker firewall](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
- [Docker Compose](https://docs.docker.com/compose/)
- [Tailscale OAuth Clients](https://tailscale.com/docs/features/oauth-clients)
- [Tailscale Trust Credentials — escopos](https://tailscale.com/docs/reference/trust-credentials)
- [Tailscale Auth Keys](https://tailscale.com/docs/features/access-control/auth-keys)
- [Tailscale Remove Device](https://tailscale.com/docs/features/access-control/device-management/how-to/remove)
- [Tailscale API](https://tailscale.com/docs/reference/tailscale-api)
- [Ansible Vault](https://docs.ansible.com/ansible/latest/vault_guide/index.html)
- [GNU Make](https://www.gnu.org/software/make/manual/)
- [age](https://github.com/FiloSottile/age)
- [R2 Authentication](https://developers.cloudflare.com/r2/api/tokens/)
- [R2 CLI](https://developers.cloudflare.com/r2/get-started/cli/)
- [R2 Bucket Locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/)
- [R2 Object Lifecycles](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)
- [R2 Pricing](https://developers.cloudflare.com/r2/pricing/)
- [systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

## 22. Definition of Done

A partir de uma VPS vazia e sem depender da máquina antiga, o operador consegue reconstruir e recuperar o Hermes pelo Mac, validar seu comportamento, acessar o host apenas pela rede privada, confirmar que o único nó Hermes está correto no Tailscale e que novos backups criptografados chegam ao R2 automaticamente. Nenhuma configuração permanente necessária precisa ser feita manualmente dentro da VPS.

**O Mac administra. O Make orquestra. O Ansible reconstrói. O Tailscale conecta. O Docker executa. O Hermes gerencia seu estado. O age criptografa. O R2 preserva. A VPS é descartável; o estado recuperável do agente não é.**
