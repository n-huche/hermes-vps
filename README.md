# Hermes VPS

O Mac administra uma VPS Debian 13 amd64 dedicada ao Hermes Agent. O gateway usa a imagem oficial `nousresearch/hermes-agent:latest`. Os dados ficam em `/srv/hermes/data`. O acesso administrativo usa OpenSSH por Tailscale. O host faz backups completos para o R2 mesmo quando o Mac está desligado.

## Operação diária

| Comando no Mac | Efeito |
|---|---|
| `make setup` | Prepara a venv e verifica as ferramentas e o login Tailscale. |
| `make apply` | Converge o host, busca a imagem estável e verifica o gateway ativo. Uma mudança de imagem requer backup confirmado com a imagem antiga e outro após ativação. |
| `make secrets` | Cria ou edita o Vault localmente. Execute `make apply` para distribuir o writer atualizado. |
| `make backup` | Aguarda o serviço do host e informa o objeto confirmado no R2. |
| `make restore BACKUP=latest` | Baixa, descriptografa no Mac, importa e verifica a recuperação. Uma instalação já preenchida exige autorização pelo ID do destino. |
| `make hermes ARGS="status"` | Executa a CLI nativa. Use `ARGS="setup"` em uma instalação nova e `ARGS="-p NOME status"` para um perfil. |
| `make status` | Mostra identidade, versão, saúde do gateway, timer, último backup, idade e disco. Ausência de backup ou idade superior a 12 h gera falha. |
| `make logs` | Mostra as últimas 60 linhas do container. Use `FOLLOW=1` para acompanhar ou `SERVICE=backup` para o journal de backup. Trate logs nativos como dados privados. |
| `make ssh` | Abre uma sessão administrativa privada. |
| `make desktop` | Instala ou verifica o túnel do Hermes Desktop neste Mac, usando a chave SSH do nó de produção. |

O timer dispara às 00h, 06h, 12h e 18h UTC. `Persistent=true` recupera um disparo perdido. Para guardar mudanças importantes antes da próxima janela, execute `make backup`.

## Preparar o Mac e as contas

1. Instale Homebrew e o Tailscale no Mac, autentique a máquina na tailnet e execute `make setup`. O projeto usa Python 3.15 e versões fixadas em `requirements.txt`. Os testes usaram Ansible 15, OpenSSH da Apple, AWS CLI v2 e age 1.4 com suporte a chaves pós-quânticas.
2. Guarde fora do Mac a identidade age, a senha do Vault e a chave SSH com a sua passphrase. Mantenha também a recuperação de conta e MFA de GitHub, Cloudflare e Tailscale. Coloque a identidade age em `~/.config/hermes-vps/backup.key` com modo 0600 e o diretório com modo 0700. Compare `age-keygen -y ~/.config/hermes-vps/backup.key` com `backup/recipient.pub`.
3. Carregue a chave administrativa no ssh-agent. Nesta implantação ela é `~/.ssh/hermes-vps-control`. O auxiliar procura também `~/.ssh/hermes-vps` e `~/.ssh/hermes-infra`. Para outro caminho, use `SSH_KEY=/caminho/chave`. `AGE_KEY` seleciona outra identidade de recuperação.
4. No Mac utilizado na implantação, o Chaves contém os itens `hermes-vps-vault`, `hermes-vps-ssh-control` e `hermes-vps-root-console`. Consulte-os pelo app Acesso às Chaves. Em outro Mac, o Make solicita a senha do Vault. Também aceita `ANSIBLE_VAULT_PASSWORD_FILE` apontando para uma fonte protegida do operador.
5. No Tailscale, habilite MagicDNS, defina `tag:hermes` e crie o OAuth client associado à tag com escrita em `auth_keys` e `devices:core`. Conceda ao operador SSH para a tag. Revise grants amplos existentes. A política global permanece sob administração do operador. A VPS também filtra conexões novas iniciadas por ela para a tailnet.
6. No painel do R2, confira bucket privado Standard, domínios públicos desativados, expiração em 30 dias e Bucket Lock por 30 dias sobre `backups/hermes/`. O writer usa Object Read & Write e o reader usa Object Read Only, ambos restritos ao bucket. O inventário contém apenas endpoint da conta, região, bucket e prefixo. Os seis valores de credenciais estão no Vault.
7. Na contratação da VPS, cadastre a chave SSH pública. Confira a ED25519 pelo console do provedor e registre essa mesma chave em known_hosts antes do bootstrap. Ao reutilizar um IP, substitua apenas o vínculo antigo cuja troca você acabou de verificar. A chave de host do candidato é reaproveitada para validar a sessão privada; o nome DNS sozinho não autoriza a troca.

## Reconstruir após perder uma VPS

No Mac com Git, as chaves de recuperação e o Vault, execute os comandos abaixo substituindo os campos em maiúsculas. A recuperação usa o objeto criptografado no R2. O diretório do agente no Mac e o disco antigo são dispensáveis.

```sh
make setup
make apply HOST=IP_NOVO USER=root RESTORE=latest
make status TARGET=ID_NOVO
```

A primeira operação imprime o ID Tailscale verificado e prepara a máquina sem iniciar o gateway. Para selecionar um backup específico, passe sua chave completa, incluindo `backups/hermes/` e `.zip.age`. Nenhum backup válido resulta em erro. Quando a origem estiver impedida de executar, ative a candidata.

```sh
make apply TARGET=ID_NOVO ACTIVATE=ID_NOVO
```

Se ainda existir um nó antigo chamado `hermes`, o corte requer também `REPLACE_ID=ID_ANTIGO FENCED=ID_ANTIGO`. Isso autoriza a remoção desse dispositivo e declara que sua máquina está desligada ou impedida de reiniciar o agente. Confirme essa condição no provedor quando a origem estiver inacessível. Uma falha de SSH ou um dispositivo offline não comprovam o fencing.

Para uma migração planejada entre duas VPS conhecidas pelo Mac, prepare a nova com `make apply HOST=IP_NOVO USER=root`. Então execute:

```sh
make apply TARGET=ID_NOVO RESTORE=latest DRAIN_ID=ID_ANTIGO REPLACE_ID=ID_ANTIGO ACTIVATE=ID_NOVO
```

Esse caminho para o gateway antigo, desabilita seu reinício e timer, confirma o backup final e restaura aquele objeto. Se a candidata já contiver dados, acrescente `REPLACE_DATA=ID_NOVO` para autorizar backup prévio e substituição. O corte compara tag e ID, renomeia no Tailscale, verifica MagicDNS e a chave SSH, inicia o gateway, habilita o timer e faz backup. O IP privado vinculado permite retomar uma falha de DNS. O cancelamento da VPS anterior é manual.

## Restaurar, atualizar ou iniciar do zero

- Em produção, `make restore BACKUP=CHAVE REPLACE_DATA=ID ACTIVATE=ID` preserva o estado anterior em backup, importa em diretório limpo sem rede e ativa somente após a validação. Omita `ACTIVATE` para manter o destino suspenso. Os dados deslocados ficam em `/srv/hermes/previous-*` para recuperação local adicional.
- Na atualização normal, execute `make apply` e `make status`. Uma falha no backup pré-update impede a troca de container. Se a nova imagem falhar após migrar os dados, use o último objeto confirmado para recuperação controlada. O projeto mantém o bind mount e o operador decide uma eventual recuperação com versão intermediária.
- Para começar sem backup, use `make apply HOST=IP USER=root`, `make hermes ARGS="setup"` e `make apply`. A conclusão do assistente autoriza a primeira ativação em uma tailnet sem outro nó do projeto.
- Para migrar uma instalação nativa Git no Mac, `make backup SOURCE=mac` usa o exportador oficial e o mesmo código de publicação do host. Para o corte definitivo, pare o gateway de origem, impeça o reinício automático, confirme a parada de seus processos e faça um último backup. Passe a chave exata desse objeto ao restore.
- O agente, os comandos locais e o serviço de gateway deste Mac foram movidos para a Lixeira após o corte. O aplicativo Hermes Desktop fica em `/Applications/Hermes Desktop.app`. Ele usa `~/.hermes` para suas preferências, registros de conexão e logs.

## Hermes Desktop

Abra o Tailscale e o Hermes Desktop no Mac. A conexão principal **Hermes VPS** usa `http://127.0.0.1:19119`. O launchd abre um túnel SSH até o nome de produção no MagicDNS e o restabelece após desconexões. O Docker publica o backend apenas no loopback da VPS. A senha de login do usuário `admin` fica no Chaves do Mac, no item `hermes-vps-desktop`.

Ao substituir a VPS, restaure um backup feito com o Desktop habilitado e conclua a ativação pelo Make neste Mac. O corte verifica a identidade SSH da candidata e a resolução do nome de produção. Depois de ativar e confirmar o backup, ele atualiza o túnel já instalado com o ID da nova máquina. A URL salva no Desktop continua válida. Em outro Mac que também use o Desktop, execute `make desktop` após verificar o vínculo da nova VPS nesse Mac.

Para preparar um cliente novo, execute `make desktop`, selecione **Remote gateway**, informe a URL acima e faça login. Use a mesma conexão remota para o perfil padrão nas preferências de gateway por perfil. Isso também direciona as consultas do Desktop ao perfil padrão para a VPS e impede que esta versão tente instalar um agente ao consultar o dispositivo local.

O backend é habilitado na ativação quando a linha `HERMES_DASHBOARD=1` está no arquivo `.env` do agente. O backup nativo inclui esse arquivo com os parâmetros do provedor de login `basic`, o hash da senha e o segredo de assinatura persistente. Em uma instalação nova, configure esses valores antes de aplicar. [Documentação do Hermes Desktop](https://hermes-agent.nousresearch.com/docs/user-guide/desktop)


## Pedidos do Hermes ao operador

O agente pode consultar carga e disco do Mac e da VPS com a skill `acesso-operador`. O estado inclui a hora da leitura. Com a sessão do Mac aberta e o Tailscale conectado, um LaunchAgent consulta a fila a cada 30 segundos usando o SSH privado do operador.

| Pedido do Hermes | Ação após clicar em Autorizar no Mac |
|---|---|
| `backup-vps` | Executa o backup nativo criptografado para o R2. |
| `reiniciar-gateway-vps` | Reinicia o container de produção e verifica o gateway. |
| `abrir-desktop-mac` | Abre o Hermes Desktop. |
| `reiniciar-tunel-mac` | Reconecta o túnel e verifica o backend. |

No Hermes, use `python /opt/data/scripts/acesso-operador.py estado`, `solicitar ACAO` ou `resultado ID`. O diálogo identifica a ação, a VPS e o pedido. Fechá-lo ou deixá-lo expirar por 60 segundos recusa o pedido. A fila expira pedidos pendentes após cinco minutos. O Mac registra cada ID em `~/.config/hermes-vps/aprovacoes.sqlite` antes de mostrar o diálogo. Uma repetição exige um novo pedido. Se o resultado for indeterminado, confira o estado da máquina antes de pedir de novo.

Para arquivos, peça ao Hermes para ler, editar, criar ou mover um documento para a Lixeira. O seletor nativo permite escolher arquivos regulares em qualquer pasta que o macOS autorize. A edição parte do ID de uma leitura e requer que o original permaneça na mesma versão. O Mac apresenta a diferença para texto UTF-8 até 1 MiB ou uma prévia da proposta para outros arquivos. A criação exige um destino livre. A remoção usa a Lixeira do macOS. As cópias transferidas ficam em armazenamento temporário do container e expiram após 24 horas de sua criação na próxima consulta do Mac. Os pedidos e resultados permanecem na fila por sete dias.

Após preparar um novo Mac e verificar o acesso à produção, execute `make acesso` para instalar o LaunchAgent, a skill e o cliente no Hermes. Na troca de VPS, o LaunchAgent acompanha o vínculo de produção administrado pelo projeto. O agente mantém suas instruções no backup nativo. A autorização de operações e o histórico de aprovações ficam no Mac. Outras ações administrativas requerem execução pelo operador.

## Diagnóstico e manutenção

O readback do R2 verifica tamanho, metadados, SHA-256 do ciphertext, autenticação age e CRC do ZIP. O importador nativo e a verificação de dados portáveis rodam sem rede antes da promoção atômica. Em testes mensais, restaure em uma candidata isolada. Compare perfis, memórias, sessões e integrações; logins OAuth antigos podem exigir reautenticação.

As decisões e critérios de aceitação estão na [especificação](SPEC.md). Falhas reproduzidas, invariantes, testes reais e limites da validação estão na [base de manutenção](.agents/operacao.md) e no [registro de validação](.agents/validacao.md).

O teste nativo do Canva passou no perfil principal. No perfil secundário que também declara essa integração, o cache OAuth já estava ausente na origem. Se desejar usá-la nesse perfil, execute `make hermes ARGS="-p NOME_DO_PERFIL mcp login canva"`, autorize a conta, valide com `make hermes ARGS="-p NOME_DO_PERFIL mcp test canva"` e faça `make backup`.
