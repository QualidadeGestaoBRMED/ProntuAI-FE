import type { DocumentApi } from "@/types/document"

/** Uma edição das páginas do PDF no log (STC-1411). Os números de página são os de antes da edição. */
export type EdicaoRegistrada = {
  versao: number
  paginas_antes: number
  /** Número que cada página tinha antes, na ordem nova. */
  ordem: number[]
  excluidas: { pagina: number; tipo: string }[]
  exames_sem_laudo: string[]
  editado_por_email?: string | null
  editado_em: string
}

/** `GET /documents/{id}/paginas`. */
export type PaginasDocumento = {
  /** Por que o documento não pode ser editado; null = pode. */
  bloqueio: string | null
  versao: number
  /** Tipo de cada página, na ordem atual. */
  tipos: string[]
  /** Exames encontrados cujo laudo começa em cada página. */
  exames_por_pagina: Record<string, string[]>
  /** Da mais nova para a mais antiga. */
  historico: EdicaoRegistrada[]
}

/** `PUT /documents/{id}/paginas`. */
export type EdicaoSalva = {
  documento: DocumentApi
  exames_sem_laudo: string[]
  /** Veredito da IA antes e depois: excluir página refaz a análise e pode mudá-lo. */
  status_antes: string | null
  status_depois: string | null
}
