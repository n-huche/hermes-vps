---
name: acesso-operador
description: Manipular diretamente os arquivos de ~/hermes-workspace no Mac e consultar ou administrar a VPS.
---

## Arquivos do Mac

O operador concedeu acesso integral a `~/hermes-workspace/`. A raiz SFTP `/` corresponde a essa pasta. Use a ferramenta de terminal no perfil principal com `/opt/data/scripts/mac-workspace` e envie os comandos SFTP pela entrada padrão. Por exemplo:

```sh
/opt/data/scripts/mac-workspace <<'SFTP'
ls -la /
SFTP
```

Use `mkdir`, `put`, `get`, `rename`, `rm` e `rmdir` diretamente. Para editar, baixe o arquivo para um temporário privado na VPS, edite e envie a nova versão. Para apagar, siga o pedido do operador. Trate cada nome de arquivo como dado. Acesso a outras pastas e comandos administrativos no Mac estão fora da concessão.

## Operações da VPS

Use `python /opt/data/scripts/acesso-operador.py estado` para consultar a carga e o disco da VPS. As operações `solicitar backup-vps` e `solicitar reiniciar-gateway-vps` exigem aprovação administrativa. Consulte `resultado ID` para saber o desfecho.
