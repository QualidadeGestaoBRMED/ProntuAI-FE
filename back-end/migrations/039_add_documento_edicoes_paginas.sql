-- Log da edição de páginas na Checagem (STC-1411, 29/12/2026): quem mudou a ordem ou excluiu páginas do PDF, quando, o
-- que mudou e o que a análise passou a dizer. Uma linha por edição salva; `versao` numera as edições do documento.
-- Guarda só números de página, tipo da página e nome de exame: nada do conteúdo.
--
-- O PDF guardado não muda: continua o reordenado no envio, completo.
--
-- `Base.metadata.create_all()` roda antes do auto_migrate(); este arquivo é para bases já de pé (IF NOT EXISTS).

BEGIN;

CREATE TABLE IF NOT EXISTS documento_edicoes_paginas (
    document_id       VARCHAR NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    versao            INTEGER NOT NULL,
    paginas_antes     INTEGER NOT NULL,
    ordem             JSONB NOT NULL,
    excluidas         JSONB NOT NULL,
    exames_sem_laudo  JSONB NOT NULL,
    status_antes      VARCHAR,
    status_depois     VARCHAR,
    editado_por_id    VARCHAR,
    editado_por_email VARCHAR,
    editado_em        TIMESTAMP NOT NULL DEFAULT NOW(),
    PRIMARY KEY (document_id, versao)
);

COMMENT ON TABLE documento_edicoes_paginas IS 'Log da edição de páginas do PDF na Checagem (STC-1411)';
COMMENT ON COLUMN documento_edicoes_paginas.ordem IS 'Número que cada página tinha antes da edição, na ordem nova';
COMMENT ON COLUMN documento_edicoes_paginas.excluidas IS '[{pagina, tipo}] com o número de antes da edição';

COMMIT;
