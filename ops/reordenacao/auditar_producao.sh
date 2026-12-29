#!/usr/bin/env bash
# Puxa da produção a auditoria da reordenação de páginas
# (back-end/scripts/auditar_reordenacao.py): resumo, documentos, casos com
# sinal e títulos que o classificador não reconheceu.
#
# Uso:
#   DEPLOY_HOST=x.x.x.x ./ops/reordenacao/auditar_producao.sh --desde 2026-12-28
#   DEPLOY_HOST=x.x.x.x ./ops/reordenacao/auditar_producao.sh --desde 2026-12-01 --ate 2026-12-27 --simular
#
# Os argumentos vão direto para o script (ver o cabeçalho dele). Só leitura:
# roda dentro do contêiner do back-end, que já traz o script e o DATABASE_URL,
# numa transação READ ONLY e sem DDL — pode rodar durante o pg_dump.
# Os arquivos chegam em ~/Downloads/auditoria_reordenacao/<data_hora>/
# (DESTINO=... muda). Nome de paciente não sai; ids de documento e clínica, sim.
# Outra máquina: DEPLOY_USER, CONTAINER e SSH_KEY (ex.: staging na Oracle,
# DEPLOY_USER=ubuntu CONTAINER=prontuai-backend-stg SSH_KEY=~/.ssh/observability-instance).
set -euo pipefail

: "${DEPLOY_HOST:?defina DEPLOY_HOST com o IP da EC2 de produção}"
DEPLOY_USER="${DEPLOY_USER:-ec2-user}"
CONTAINER="${CONTAINER:-prontuai-backend}"
DESTINO="${DESTINO:-$HOME/Downloads/auditoria_reordenacao/$(date +%Y%m%d_%H%M)}"
REMOTO="/tmp/auditoria_reordenacao_$(date +%s)"
ALVO="$DEPLOY_USER@$DEPLOY_HOST"
ARGS=$(printf '%q ' "$@")
SSH=(ssh ${SSH_KEY:+-i "$SSH_KEY"})
SCP=(scp -q ${SSH_KEY:+-i "$SSH_KEY"})

"${SSH[@]}" "$ALVO" "set -e
  docker exec $CONTAINER python scripts/auditar_reordenacao.py --saida $REMOTO $ARGS
  docker cp $CONTAINER:$REMOTO $REMOTO >/dev/null
  docker exec $CONTAINER rm -rf $REMOTO"
mkdir -p "$DESTINO"
"${SCP[@]}" "$ALVO:$REMOTO/*" "$DESTINO/"
"${SSH[@]}" "$ALVO" "rm -rf $REMOTO"
echo
echo "arquivos em $DESTINO"
