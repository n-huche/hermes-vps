# Hermes VPS

O Mac administra uma VPS Debian 13 amd64 dedicada ao Hermes Agent. O gateway usa a imagem oficial `nousresearch/hermes-agent`, fixada por digest em `host/inventory.yml`. Os dados ficam em `/srv/hermes/data`. A administração usa OpenSSH pela Tailscale. O host faz backups completos e criptografados para o R2 mesmo com o Mac desligado.

## Operação diária

| Comando no Mac | Efeito |
|---|---|
| `make setup` | Prepara a venv e verifica as ferramentas e o login Tailscale. |
| `make apply` | Converge o host e garante a imagem fixada no inventário. Não busca versão nova. |
| `make update` | Grava no inventário o digest atual do canal estável e executa o apply. A troca faz backup com a imagem antiga, ativa a nova e faz outro backup. Faça commit do inventário depois de verificar. |
| `make secrets` | Cria ou edita o Vault. Execute `make apply` para distribuir o writer atualizado. |
| `make backup` | Dispara o serviço de backup do host, aguarda e informa o objeto confirmado no R2. |
| `make restore BACKUP=latest` | Baixa, descriptografa no Mac, importa e verifica. Uma instalação com dados exige `REPLACE_DATA=ID`. |
| `make hermes ARGS="status"` | Executa a CLI nativa. Use `ARGS="-p NOME status"` para um perfil. |
| `make status` | Mostra identidade, versão, saúde do gateway, timer, último backup e disco. Falha se algo estiver degradado ou se o último backup tiver mais de 12 h. |
| `make logs` | Últimas 60 linhas do container. `FOLLOW=1` acompanha; `SERVICE=backup` mostra o journal de backup. Trate logs como dados privados. |
| `make ssh` | Abre uma sessão administrativa privada. |
| `make desktop` | Instala ou verifica o túnel do Hermes Desktop neste Mac. |
| `make workspace` | Instala o workspace SFTP do Mac e a skill `access` do agente. |
| `make monitor` | Instala a verificação horária que notifica o Mac quando `make status` falha. |

O timer dispara às 00h, 06h, 12h e 18h UTC e recupera um disparo perdido. Se uma operação administrativa estiver em andamento, o backup periódico espera até 30 minutos. Para guardar mudanças importantes antes da próxima janela, execute `make backup`.

Administre a VPS de um Mac por vez. O Mac impede duas operações simultâneas dele mesmo, e o host serializa cada transação.

## Preparar o Mac e as contas

1. Instale Homebrew e o Tailscale, autentique o Mac na tailnet e execute `make setup`. O projeto usa Python 3.15 e as versões de `requirements.txt`. Os testes usaram Ansible 15, OpenSSH da Apple, AWS CLI v2 e age 1.4 com chaves pós-quânticas.
2. Guarde fora do Mac a identidade age, a senha do Vault e a chave SSH com a passphrase, além da recuperação de conta e MFA de GitHub, Cloudflare e Tailscale. Coloque a identidade age em `~/.config/hermes-vps/backup.key` (arquivo 0600, diretório 0700) e compare `age-keygen -y ~/.config/hermes-vps/backup.key` com `backup/recipient.pub`.
3. A chave administrativa é `~/.ssh/hermes-vps-control`. Para outra, use `SSH_KEY=/caminho/chave`. `AGE_KEY` seleciona outra identidade de recuperação.
4. O Chaves deste Mac contém `hermes-vps-vault`, `hermes-vps-ssh-control`, `hermes-vps-root-console` e `hermes-vps-desktop`. Em outro Mac, o Make pede a senha do Vault ou usa `ANSIBLE_VAULT_PASSWORD_FILE`.
5. No Tailscale, habilite MagicDNS, defina `tag:hermes` e crie o OAuth client da tag com escrita em `auth_keys` e `devices:core`. Conceda ao operador SSH para a tag. A política global fica sob a administração do operador.
6. No R2, confira bucket privado Standard, sem domínio público, expiração em 30 dias e Bucket Lock de 30 dias em `backups/hermes/`. O lock observado em 11/12/2026 também protegeu objetos de outro prefixo do bucket. O writer usa Object Read & Write e o reader, Object Read Only, ambos restritos ao bucket. O inventário tem só endpoint, região, bucket e prefixo; as seis credenciais ficam no Vault.
7. Ao contratar a VPS, cadastre a chave SSH pública. Confira a chave ED25519 do host pelo console do provedor e registre-a em `~/.ssh/known_hosts` antes do bootstrap. Ao reutilizar um IP, substitua só o vínculo antigo cuja troca você acabou de verificar.

## Instalação nova

```sh
make apply HOST=IP USER=root
make hermes ARGS="setup"
make apply TARGET=ID ACTIVATE=ID
```

O primeiro comando imprime o ID Tailscale verificado e deixa a máquina pronta, sem iniciar o gateway. A ativação também é explícita na instalação nova.

## Reconstruir após perder a VPS

```sh
make setup
make apply HOST=IP_NOVO USER=root RESTORE=latest
make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO
make status TARGET=ID_NOVO
```

O restore usa o objeto criptografado no R2; o disco antigo é dispensável. Para escolher um backup, passe a chave completa, com `backups/hermes/` e `.zip.age`. Se ainda existir um nó `hermes` antigo, a ativação exige também `REPLACE_ID=ID_ANTIGO FENCED=ID_ANTIGO`. Isso autoriza a remoção do dispositivo e declara que a máquina antiga está desligada ou impedida de reiniciar o agente. Confirme essa condição no provedor: uma falha de SSH ou um dispositivo offline não comprovam o fencing.

## Substituir a VPS de forma planejada

```sh
make backup STOP=ID_ATUAL
make apply HOST=IP_NOVO USER=root RESTORE=CHAVE_IMPRESSA
make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO REPLACE_ID=ID_ATUAL FENCED=ID_ATUAL
```

`STOP` para o gateway atual, desabilita o reinício e o timer e imprime o objeto do backup final. A máquina antiga só volta a executar com um `make apply ACTIVATE` explícito. A ativação compara tag e ID, renomeia no Tailscale, confirma MagicDNS e a chave SSH, inicia o gateway, habilita o timer, faz backup e atualiza o túnel do Desktop. Cancele a VPS antiga manualmente.

## Restaurar ou atualizar em produção

- `make restore BACKUP=CHAVE REPLACE_DATA=ID ACTIVATE=ID` guarda o estado atual em backup, importa em diretório limpo e sem rede e ativa só depois da validação. Sem `ACTIVATE`, o destino fica suspenso. Os dados deslocados ficam em `/srv/hermes/previous-*` por 30 dias.
- `make update` troca a imagem com backups antes e depois. Se o backup prévio falhar, o container antigo continua. Se a nova imagem falhar depois de migrar os dados, o reinício e o timer ficam suspensos; recupere com o último objeto confirmado. Para voltar à imagem anterior, restaure o digest anterior no inventário e restaure um backup feito com ela.

## Hermes Desktop

O app fica em `/Applications/Hermes Desktop.app` e guarda as preferências em `~/.hermes`. A conexão **Hermes VPS** usa `http://127.0.0.1:19119`. O launchd mantém um túnel SSH até o nome de produção no MagicDNS. O Docker publica o backend só no loopback da VPS. A senha do usuário `admin` está no item `hermes-vps-desktop` do Chaves.

O backend é habilitado na ativação quando o `.env` do agente contém `HERMES_DASHBOARD=1`. O backup nativo inclui esse arquivo com os parâmetros do login `basic`, o hash da senha e o segredo de assinatura. Ao substituir a VPS, a ativação atualiza o túnel com o ID da máquina nova, e a URL salva continua válida. Em outro Mac, execute `make desktop` depois de verificar o vínculo da VPS nesse Mac.

Para um cliente novo: execute `make desktop`, escolha **Remote gateway**, informe a URL acima e faça login. Use a mesma conexão remota para o perfil padrão nas preferências de gateway por perfil; assim esta versão não tenta instalar um agente local. [Documentação do Hermes Desktop](https://hermes-agent.nousresearch.com/docs/user-guide/desktop)

## Workspace do Mac

O Hermes lê e escreve em `~/hermes-workspace/` no Mac. A raiz `/` do SFTP é esse diretório. As mudanças valem no Mac, e exclusões pelo SFTP são definitivas. O Mac precisa estar acordado, com sessão aberta e na Tailscale.

A skill `access` usa `/opt/data/scripts/mac-workspace`. O LaunchAgent `ai.hermes.workspace` executa o rclone em sandbox do macOS, escutando no IP Tailscale do Mac, porta TCP 19222. A VPS só permite esse tráfego a partir da bridge Docker para esse endereço e porta. Para reinstalar, instale o rclone pelo Homebrew e execute `make workspace`. A chave ED25519 do agente fica em `/opt/data/credentials/mac-neo/` e entra no backup. A chave privada do servidor SFTP fica em `~/.config/hermes-vps/workspace`. Faça backup dos documentos do workspace no próprio Mac.

## Limites do agente

O Hermes roda como UID 10000 em um container sem privilégios, sem socket Docker e sem acesso ao filesystem do host. A única escrita no host é o bind mount de `/srv/hermes/data` em `/opt/data`. Carga e espaço livre aparecem dentro do container (`/proc/loadavg` e `df /opt/data`). Backups e reinícios são tarefas do operador.

## Diagnóstico e manutenção

O readback do R2 confere tamanho, metadados, SHA-256 do ciphertext, autenticação age e CRC do ZIP. O import e a comparação com o ZIP rodam sem rede antes da troca atômica do volume. Uma vez por mês, restaure numa candidata isolada e compare perfis, memórias, sessões e integrações; logins OAuth antigos podem exigir nova autenticação.

As decisões estão na [especificação](SPEC.md). Falhas reproduzidas e invariantes estão em [`.agents/operacao.md`](.agents/operacao.md); testes reais e limites, em [`.agents/validacao.md`](.agents/validacao.md).

No segundo perfil que declara o MCP do Canva, o cache OAuth já faltava na origem. Para usar a integração nesse perfil: `make hermes ARGS="-p NOME mcp login canva"`, `make hermes ARGS="-p NOME mcp test canva"` e `make backup`.
