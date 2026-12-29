"use client"

import { Fragment } from "react"

import { Badge } from "@/components/ui/badge"
import type { DivergenciaPagina } from "@/types/localizacao"

/**
 * Em que página o CPF ou o nome do paciente não bate (11/12/2026). Na Checklist
 * de Campos da Checagem e do Histórico/Pendentes, é um selo vermelho no campo,
 * com as páginas (`SeloDivergencia`). Desde 29/12/2026 todo alerta desse tipo
 * tem o mesmo visual: CPF ou nome de outra pessoa e laudo sem nome. É aviso: não
 * muda status nem decisão.
 */
export type GrupoDivergencia = { frase: string; paginas: DivergenciaPagina[] }

const FRASE_DO_CAMPO: Record<DivergenciaPagina["campo"], Record<DivergenciaPagina["tipo"], string>> = {
  cpf: { diferente: "CPF de outra pessoa", ausente: "Laudo sem nome e sem CPF" },
  nome_paciente: { diferente: "Nome de outra pessoa", ausente: "Laudo sem o nome" },
}

function agrupar(lista: DivergenciaPagina[], frase: (d: DivergenciaPagina) => string): GrupoDivergencia[] {
  const grupos = new Map<string, DivergenciaPagina[]>()
  for (const d of lista) {
    const chave = frase(d)
    const paginas = grupos.get(chave) ?? []
    if (!paginas.some((p) => p.pagina === d.pagina)) paginas.push(d)
    grupos.set(chave, paginas)
  }
  return Array.from(grupos, ([texto, paginas]) => ({
    frase: texto,
    paginas: paginas.sort((a, b) => a.pagina - b.pagina),
  }))
}

/** Os avisos de um campo da Checklist de Campos (cpf ou nome_paciente). */
export function divergenciasDoCampo(lista: DivergenciaPagina[], campo: string): GrupoDivergencia[] {
  return agrupar(
    lista.filter((d) => d.campo === campo),
    (d) => FRASE_DO_CAMPO[d.campo][d.tipo],
  )
}

/**
 * As páginas com CPF ou nome de outra pessoa (21/12/2026). São as que a Checagem
 * pede para conferir antes de aprovar, e o único alerta de outra pessoa da
 * Checklist fica no campo "Nome do paciente". Uma por página: com o CPF da outra
 * pessoa na página, vale o CPF (a prova mais forte); o nome vem de qualquer uma.
 * O laudo sem nome (ausente) fica de fora: é selo no próprio campo, sem conferência.
 */
export function paginasDeOutraPessoa(lista: DivergenciaPagina[]): DivergenciaPagina[] {
  const porPagina = new Map<number, DivergenciaPagina>()
  for (const d of lista) {
    if (d.tipo !== "diferente") continue
    const atual = porPagina.get(d.pagina)
    if (!atual) {
      porPagina.set(d.pagina, d)
      continue
    }
    porPagina.set(d.pagina, {
      ...(d.campo === "cpf" ? d : atual),
      nome: atual.nome || d.nome,
    })
  }
  return Array.from(porPagina.values()).sort((a, b) => a.pagina - b.pagina)
}

/** Só o laudo sem nome (ausente): o selo que fica no próprio campo, sem conferência. */
export function divergenciasAusentes(lista: DivergenciaPagina[]): DivergenciaPagina[] {
  return lista.filter((d) => d.tipo === "ausente")
}

/** Os nomes lidos das outras pessoas, sem repetir. */
export function nomesLidos(paginas: DivergenciaPagina[]): string[] {
  return Array.from(new Set(paginas.map((d) => d.nome?.trim()).filter((n): n is string => Boolean(n))))
}

/** "pág. 13", "págs. 13 e 14", "págs. 3, 5 e 9". */
export function rotuloPaginas(paginas: number[]): string {
  const unicas = Array.from(new Set(paginas)).sort((a, b) => a - b)
  if (unicas.length === 1) return `pág. ${unicas[0]}`
  return `págs. ${unicas.slice(0, -1).join(", ")} e ${unicas[unicas.length - 1]}`
}

/**
 * O selo vermelho de divergência no campo da Checklist: "Laudo sem o nome · págs.
 * 3 e 4", "Dados de outra pessoa · pág. 5". Com `onPagina`, cada número leva o
 * documento à página. É o visual único dos alertas de CPF/nome (29/12/2026).
 */
export function SeloDivergencia({
  rotulo,
  paginas,
  onPagina,
}: {
  rotulo: string
  paginas: DivergenciaPagina[]
  onPagina?: (d: DivergenciaPagina) => void
}) {
  const unicas = paginas.filter((d, i) => paginas.findIndex((o) => o.pagina === d.pagina) === i)
  if (!unicas.length) return null
  return (
    <Badge variant="secondary" className="shrink-0 bg-red-100 text-red-800">
      {rotulo} · {unicas.length === 1 ? "pág." : "págs."}{" "}
      {unicas.map((d, j) => (
        <Fragment key={d.pagina}>
          {j > 0 && (j === unicas.length - 1 ? " e " : ", ")}
          {onPagina ? (
            <button
              type="button"
              className="rounded-sm font-semibold underline underline-offset-2 hover:text-red-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-400/50"
              onClick={(e) => {
                // Dentro do campo da Checklist, que tem clique próprio.
                e.stopPropagation()
                onPagina(d)
              }}
              aria-label={`Ver a página ${d.pagina} no documento`}
              title={`Ver a página ${d.pagina} no documento`}
            >
              {d.pagina}
            </button>
          ) : (
            d.pagina
          )}
        </Fragment>
      ))}
    </Badge>
  )
}

/** Um selo por frase do campo ("Laudo sem o nome", "CPF de outra pessoa"...). */
export function SelosDivergencia({
  grupos,
  onPagina,
}: {
  grupos: GrupoDivergencia[]
  onPagina?: (d: DivergenciaPagina) => void
}) {
  if (!grupos.length) return null
  return (
    <>
      {grupos.map((g) => (
        <SeloDivergencia key={g.frase} rotulo={g.frase} paginas={g.paginas} onPagina={onPagina} />
      ))}
    </>
  )
}

/**
 * O selo do campo "Nome do paciente" quando há página de outra pessoa: no lugar
 * do "Encontrado" verde, que dizia o contrário do aviso. "Dados de outra pessoa"
 * com o CPF dela, "Outro nome" só com o nome; os dois em vermelho. Depois da
 * conferência do revisor, "Conferido pelo revisor".
 */
export function SeloOutraPessoa({
  divergencias,
  conferido,
  onPagina,
}: {
  divergencias: DivergenciaPagina[]
  conferido: boolean
  /** Com ele, cada número leva o documento à página, como os da dica de antes. */
  onPagina?: (d: DivergenciaPagina) => void
}) {
  if (!divergencias.length) return null
  if (conferido) {
    return (
      <Badge variant="secondary" className="shrink-0 bg-sky-100 text-sky-800">
        Conferido pelo revisor
      </Badge>
    )
  }
  const cpf = divergencias.some((d) => d.campo === "cpf")
  return (
    <SeloDivergencia rotulo={cpf ? "Dados de outra pessoa" : "Outro nome"} paginas={divergencias} onPagina={onPagina} />
  )
}
