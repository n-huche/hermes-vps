# Hermes VPS

Qualquer máquina com este repositório, a identidade age e login na Tailscale administra uma VPS Debian 13 amd64 dedicada ao Hermes Agent. O gateway usa a imagem oficial `nousresearch/hermes-agent`, fixada por digest em `host/inventory.yml`. Os dados ficam em `/srv/hermes/data`. A administração usa OpenSSH pela Tailscale. O host faz backups completos e criptografados para o R2 sozinho.

## Recuperar de qualquer máquina

```sh
git clone https://github.com/n-huche/hermes-vps.git && cd hermes-vps
# identidade age em ~/.config/hermes-vps/backup.key (0600) e login na Tailscale
make setup
make recover IP_DA_VPS_NOVA FENCED=ID_ANTIGO
```

Crie a VPS com Debian 13 e `host/admin_ssh.pub` cadastrada como chave do root. Os detalhes estão em [Reconstruir após perder a VPS](#reconstruir-após-perder-a-vps).

## Operação diária

| Comando | Efeito |
|---|---|
| `make setup` | Prepara a venv e verifica as ferramentas, a identidade age, o login Tailscale e os segredos. |
| `make apply` | Converge o host e garante a imagem fixada no inventário. Não busca versão nova. |
| `make update` | Grava no inventário o digest atual do canal estável e executa o apply. A troca faz backup com a imagem antiga, ativa a nova, faz outro backup e apaga a imagem antiga. Faça commit do inventário depois de verificar. |
| `make secrets` | Edita `host/secrets.age` com `$EDITOR` e cifra de novo para `backup/recipient.pub`. Faça commit e execute `make apply` para distribuir o writer. |
| `make backup` | Dispara o serviço de backup do host, aguarda e informa o objeto confirmado no R2. |
| `make restore BACKUP=latest` | Baixa, descriptografa na máquina do operador, importa e verifica. Uma instalação com dados exige `REPLACE_DATA=ID`. |
| `make recover IP FENCED=ID_ANTIGO` | Reconstrói a produção numa VPS nova a partir do R2, num único comando. |
| `make hermes ARGS="status"` | Executa a CLI nativa. Use `ARGS="-p NOME status"` para um perfil. |
| `make status` | Mostra identidade, versão, saúde do gateway, timer, último backup e disco. Falha se a produção estiver suspensa, se algo estiver degradado ou se o último backup tiver mais de 12 h. |
| `make logs` | Últimas 60 linhas do container. `FOLLOW=1` acompanha; `SERVICE=backup` mostra o journal dos backups periódicos e manuais. Trate logs como dados privados. |
| `make ssh` | Abre uma sessão administrativa privada. |
| `make desktop` | Instala ou verifica o túnel do Hermes Desktop (só macOS). |
| `make workspace` | Ativa ou verifica o acesso do Hermes a `~/hermes-workspace/` neste Mac. |
| `make workspace-off` | Desliga o serviço neste Mac e retira a exceção da VPS. Preserva a pasta e os arquivos. |
| `make monitor` | Instala a verificação horária que notifica quando `make status` falha (só macOS). |

O timer dispara às 00h, 06h, 12h e 18h UTC e recupera um disparo perdido. Se uma operação administrativa estiver em andamento, o backup periódico espera até 30 minutos. Para guardar mudanças importantes antes da próxima janela, execute `make backup`.

O Debian e o Tailscale se atualizam sozinhos todo dia por volta das 06h UTC. Quando uma atualização pede reinício (em geral, um kernel novo), a VPS reinicia às 07h30 UTC e o gateway volta sozinho; `make status` avisa enquanto o reinício estiver pendente. O Docker só muda quando o operador decide.

Administre a VPS de uma máquina por vez. Cada máquina impede duas operações simultâneas dela mesma, e o host serializa cada transação.

## Preparar a máquina e as contas

1. Instale git, OpenSSH, Python 3.12+, age 1.4+ (identidade pós-quântica), AWS CLI v2 e Tailscale, e faça login na tailnet. No macOS, `make setup` instala pelo Homebrew o que faltar. Os testes usaram Ansible 15, OpenSSH, AWS CLI v2 e age 1.4.
2. Coloque a identidade age em `~/.config/hermes-vps/backup.key` (ou indique `AGE_KEY`) e execute `make setup`. Ele confere a identidade com `backup/recipient.pub`, decifra os segredos e materializa a chave SSH de administração em `~/.config/hermes-vps/admin_ssh`.
3. A identidade age é o único segredo da operação. O repositório é público e guarda, cifrados para ela, as seis credenciais (`host/secrets.age`) e a chave SSH de administração (`host/admin_ssh.age`, pública em `host/admin_ssh.pub`). Quem tiver a identidade tem acesso total: guarde cópias fora da máquina, junto com a recuperação de conta e o MFA de GitHub, Cloudflare e Tailscale.
4. No Tailscale, habilite MagicDNS, defina `tag:hermes` e crie o OAuth client da tag com escrita em `auth_keys` e `devices:core`. Conceda ao operador SSH para a tag. A política global fica sob a administração do operador.
5. No R2, confira bucket privado Standard, sem domínio público, expiração em 30 dias e Bucket Lock de 30 dias em `backups/hermes/`. O lock observado em 11/12/2026 também protegeu objetos de outro prefixo do bucket. O writer usa Object Read & Write e o reader, Object Read Only, ambos restritos ao bucket. O inventário tem só endpoint, região, bucket e prefixo; as seis credenciais ficam em `host/secrets.age`.
6. Ao contratar a VPS, cadastre `host/admin_ssh.pub` como chave do root. É a única chave aceita no bootstrap. Uma máquina nova reconhece a produção pela API da Tailscale e lê a chave SSH dela pela tailnet.

## Instalação nova

```sh
make apply HOST=IP
make hermes ARGS="setup"
make apply TARGET=ID ACTIVATE=ID
```

O primeiro comando imprime o ID Tailscale verificado e deixa a máquina pronta, sem iniciar o gateway. A ativação também é explícita na instalação nova.

## Reconstruir após perder a VPS

```sh
make recover IP_NOVO FENCED=ID_ANTIGO
```

Numa máquina nova, rode `make setup` antes. O comando não faz perguntas e só usa a chave do repositório: aceita a chave do host no primeiro contato, faz bootstrap, configure e deploy, restaura o último backup do R2, ativa e termina com `make status`. No macOS, também refaz o túnel do Desktop e instala a verificação horária. O disco antigo é dispensável.

- Antes de confirmar, desligue ou exclua a VPS antiga no provedor ou conclua a parada planejada descrita abaixo. Uma falha de SSH ou de conexão com a Tailscale não garante que o agente parou.
- `FENCED=ID_ANTIGO` confirma que a máquina anterior não pode mais executar o Hermes. Para consultar o ID, rode `make recover IP_NOVO` sem `FENCED`. O comando informa o valor esperado e para antes do bootstrap. Se o nó já saiu da Tailscale, confirme a parada da mesma forma e use `FENCED=ausente`.
- O controlador confere o ID novamente antes da ativação. Se o nó mudar, desaparecer ou deixar de constar como offline depois de ter sido visto offline, a operação para. Verifique a origem antes de retomar.
- A chave do host é aceita no primeiro contato e impressa. Para exigir uma impressão digital conferida no console do provedor (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`), passe `HOSTKEY=SHA256:…`.
- Se a VPS não aceitar `host/admin_ssh.pub`, o comando para antes do bootstrap. Recrie a VPS com essa chave cadastrada para o root.
- `BACKUP=CHAVE` escolhe outro backup (chave completa, com `backups/hermes/` e `.zip.age`). `USER` muda o usuário do bootstrap (padrão `root`).
- Se o comando parar depois do restore, confira a origem e o estado da Tailscale antes de retomar com `make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO FENCED=ID_ANTIGO`.

## Substituir a VPS de forma planejada

```sh
make backup STOP=ID_ATUAL
make recover IP_NOVO BACKUP=CHAVE_IMPRESSA FENCED=ID_ATUAL
```

`STOP` para o gateway atual, desabilita o reinício e o timer e imprime o objeto do backup final. A máquina antiga só volta a executar com um `make apply ACTIVATE` explícito. A ativação compara tag e ID, renomeia no Tailscale, confirma MagicDNS e a chave SSH, inicia o gateway, habilita o timer, faz backup e, no macOS, atualiza o túnel do Desktop. Cancele a VPS antiga manualmente.

Após `STOP` ou um restore sem ativação, `make status` retorna erro e o monitor horário pode avisar até a produção voltar. Para consultar uma candidata isolada, use `make status TARGET=ID_CANDIDATA`. A inatividade esperada da candidata não causa erro por si só. A verificação do último backup continua valendo.

Para ensaiar o restore numa candidata isolada, sem ativar, execute `make apply HOST=IP` e depois `make restore TARGET=ID_CANDIDATA`.

## Restaurar ou atualizar em produção

- `make restore BACKUP=CHAVE REPLACE_DATA=ID ACTIVATE=ID` guarda o estado atual em backup, importa em diretório limpo e sem rede e ativa só depois da validação. Sem `ACTIVATE`, o destino fica suspenso. Os dados deslocados ficam em `/srv/hermes/previous-*` por 30 dias.
- `make update` troca a imagem com backups antes e depois. Se o backup prévio falhar, o container antigo continua. Se a nova imagem falhar depois de migrar os dados, o reinício e o timer ficam suspensos; recupere com o último objeto confirmado. Para voltar à imagem anterior, restaure o digest anterior no inventário e restaure um backup feito com ela.

## Hermes Desktop

O app fica em `/Applications/Hermes Desktop.app` e guarda as preferências em `~/.hermes`. A conexão **Hermes VPS** usa `http://127.0.0.1:19119`. O launchd mantém um túnel SSH até o nome de produção no MagicDNS. O Docker publica o backend só no loopback da VPS. A senha do usuário `admin` está no item `hermes-vps-desktop` do Chaves.

O backend é habilitado na ativação quando o `.env` do agente contém `HERMES_DASHBOARD=1`. O backup nativo inclui esse arquivo com os parâmetros do login `basic`, o hash da senha e o segredo de assinatura. Ao substituir a VPS, a ativação atualiza o túnel com o ID da máquina nova, e a URL salva continua válida. Em outro Mac, execute `make desktop` depois de verificar o vínculo da VPS nesse Mac.

Para um cliente novo: execute `make desktop`, escolha **Remote gateway**, informe a URL acima e faça login. Use a mesma conexão remota para o perfil padrão nas preferências de gateway por perfil; assim esta versão não tenta instalar um agente local. [Documentação do Hermes Desktop](https://hermes-agent.nousresearch.com/docs/user-guide/desktop)

## Workspace do Mac

No Mac, execute `make workspace` com o Hermes ativo. Se o rclone ainda não estiver instalado, o comando usa o Homebrew para instalá-lo. Sem Homebrew, instale o rclone antes de executar o comando. No Finder, abra `~/hermes-workspace/` e coloque ali arquivos que o Hermes possa consultar ou alterar. Para receber um arquivo, peça ao Hermes que o envie ao workspace do Mac.

O agente pode ler, criar, editar, renomear e excluir arquivos e pastas ali. **Exclusões pelo Hermes não passam pela Lixeira.** Mantenha uma cópia independente dos documentos importantes. O backup da VPS inclui a chave do cliente, mas não inclui os arquivos do Mac.

O acesso é direto por SFTP. O Mac precisa estar acordado, com sessão aberta e conectado à Tailscale. Se o Mac estiver offline, peça ao Hermes para repetir o envio quando ele voltar. A pasta não é sincronizada automaticamente.

Use um Mac por vez. Execute `make workspace-off` no Mac atual antes de trocar. Se a VPS estiver inacessível, o serviço local é desligado primeiro. Repita o comando quando a VPS voltar para remover a regra remota. Após substituir a VPS, restaurar os dados ou mudar o IP Tailscale do Mac, execute `make workspace` novamente.

## Limites do agente

O Hermes roda como UID 10000 em um container sem privilégios, sem socket Docker e sem acesso geral ao sistema de arquivos do host. No Mac, o acesso opcional se limita ao workspace. A única escrita no host é o bind mount de `/srv/hermes/data` em `/opt/data`. Carga e espaço livre aparecem dentro do container (`/proc/loadavg` e `df /opt/data`). Backups e reinícios são tarefas do operador.

## Diagnóstico e manutenção

O readback do R2 confere tamanho, metadados, SHA-256 do ciphertext, autenticação age e CRC do ZIP. O import e a comparação com o ZIP rodam sem rede antes da troca atômica do volume. Uma vez por mês, restaure numa candidata isolada e compare perfis, memórias, sessões e integrações; logins OAuth antigos podem exigir nova autenticação.

As decisões estão na [especificação](SPEC.md). Falhas reproduzidas e invariantes estão em [`.agents/operacao.md`](.agents/operacao.md); testes reais e limites, em [`.agents/validacao.md`](.agents/validacao.md).

No segundo perfil que declara o MCP do Canva, o cache OAuth já faltava na origem. Para usar a integração nesse perfil: `make hermes ARGS="-p NOME mcp login canva"`, `make hermes ARGS="-p NOME mcp test canva"` e `make backup`.
