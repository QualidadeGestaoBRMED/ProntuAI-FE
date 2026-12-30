"use client"

import { useEffect, useMemo, useState } from "react"
import { format } from "date-fns"
import { ptBR } from "date-fns/locale"
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  Loader2Icon,
  Maximize2Icon,
  RotateCcwIcon,
  Trash2Icon,
  TriangleAlertIcon,
  Undo2Icon,
} from "lucide-react"
import { toast } from "sonner"

import { LARGURA_MINIATURA, Miniatura, ROTULO_TIPO, usePdfDasMiniaturas } from "@/components/ordem-das-paginas"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { authFetch } from "@/lib/auth-fetch"
import { API_ENDPOINTS } from "@/lib/config"
import { moverPagina, paginasMovidas, plural } from "@/lib/edicao-paginas"
import { cn } from "@/lib/utils"
import type { DocumentApi } from "@/types/document"
import type { EdicaoRegistrada, EdicaoSalva, PaginasDocumento } from "@/types/paginas"

const LARGURA_AMPLIADA = 760

/** As páginas que ficam, na ordem nova. O número é sempre o de antes da edição. */
type Ordem = number[]

const rotuloDoTipo = (tipo?: string) => ROTULO_TIPO[tipo ?? "outro"] ?? tipo ?? "Outro"

/** O veredito da IA, com o nome que a lista da Checagem usa. */
const rotuloDoStatus = (status: string | null) => (status === "validated" ? "Aprovado pela IA" : "Rejeitado pela IA")

/** A API manda a data em UTC sem o fuso. */
const dataLocal = (iso: string) => new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)

function LinhaDoHistorico({ edicao }: { edicao: EdicaoRegistrada }) {
  const movidas = paginasMovidas(edicao.ordem).size
  const partes = [
    edicao.excluidas.length > 0 &&
      `excluiu ${edicao.excluidas.map((p) => `a página ${p.pagina} (${rotuloDoTipo(p.tipo)})`).join(", ")}`,
    movidas > 0 && `mudou ${plural(movidas, "página", "páginas")} de lugar`,
  ].filter(Boolean)
  return (
    <li className="py-1.5">
      <span className="font-medium text-foreground">{edicao.editado_por_email ?? "Usuário removido"}</span>{" "}
      {partes.join(" e ")}
      <span className="text-muted-foreground">
        {" · "}
        {format(dataLocal(edicao.editado_em), "dd/MM/yyyy 'às' HH:mm", { locale: ptBR })}
      </span>
      {edicao.exames_sem_laudo.length > 0 && (
        <span className="block text-muted-foreground">Ficou sem laudo: {edicao.exames_sem_laudo.join(", ")}</span>
      )}
    </li>
  )
}

/**
 * Edição das páginas do PDF na Checagem (STC-1411): arrastar para mudar a ordem, excluir, desfazer e salvar. Nada muda
 * no documento até salvar. O arquivo guardado continua completo; a edição vale para o que se vê.
 */
export function EditorPaginas({
  aberto,
  onFechar,
  documentoId,
  arquivo,
  nomeArquivo,
  onSalvo,
}: {
  aberto: boolean
  onFechar: () => void
  documentoId: string
  arquivo: Blob | null
  nomeArquivo: string
  onSalvo: (documento: DocumentApi) => void
}) {
  const { documento, falhou } = usePdfDasMiniaturas(aberto ? arquivo : null)
  const [dados, setDados] = useState<PaginasDocumento | null>(null)
  const [erro, setErro] = useState<string | null>(null)
  const [ordem, setOrdem] = useState<Ordem>([])
  const [passos, setPassos] = useState<Ordem[]>([])
  const [arrastando, setArrastando] = useState<number | null>(null)
  // Onde a página arrastada vai cair: antes da página desta posição (o total = depois da última).
  const [alvo, setAlvo] = useState<number | null>(null)
  const [ampliada, setAmpliada] = useState<number | null>(null)
  const [pergunta, setPergunta] = useState<"salvar" | "descartar" | null>(null)
  const [salvando, setSalvando] = useState(false)

  useEffect(() => {
    if (!aberto) return
    let ativo = true
    setDados(null)
    setErro(null)
    setOrdem([])
    setPassos([])
    setAmpliada(null)
    setPergunta(null)
    authFetch(API_ENDPOINTS.DOCUMENT_PAGINAS(documentoId))
      .then(async (resposta) => {
        if (!resposta.ok) throw new Error(String(resposta.status))
        const lido: PaginasDocumento = await resposta.json()
        if (!ativo) return
        setDados(lido)
        setOrdem(lido.tipos.map((_, i) => i + 1))
      })
      .catch(() => {
        if (ativo) setErro("Não foi possível abrir as páginas para edição.")
      })
    return () => {
      ativo = false
    }
  }, [aberto, documentoId])

  const total = dados?.tipos.length ?? 0
  const todas = useMemo(() => Array.from({ length: total }, (_, i) => i + 1), [total])
  const excluidas = todas.filter((p) => !ordem.includes(p))
  const movidas = useMemo(() => paginasMovidas(ordem), [ordem])
  const mudou = excluidas.length > 0 || movidas.size > 0
  const examesDa = (pagina: number) => dados?.exames_por_pagina[String(pagina)] ?? []
  const examesExcluidos = [...new Set(excluidas.flatMap(examesDa))]
  const impedimento =
    erro ??
    dados?.bloqueio ??
    (falhou ? "Não foi possível abrir o PDF." : null) ??
    (documento && dados && documento.numPages !== total ? "O PDF e a leitura têm números de página diferentes." : null)

  const aplicar = (nova: Ordem) => {
    if (salvando || nova.join() === ordem.join()) return
    setPassos((p) => [...p, ordem])
    setOrdem(nova)
  }
  const desfazer = () => {
    if (!passos.length || salvando) return
    setOrdem(passos[passos.length - 1])
    setPassos(passos.slice(0, -1))
  }
  const excluir = (pagina: number) => ordem.length > 1 && aplicar(ordem.filter((p) => p !== pagina))
  // A página volta para depois da que vinha antes dela no documento.
  const devolver = (pagina: number) => {
    const anterior = Math.max(-1, ...ordem.map((p, i) => (p < pagina ? i : -1)))
    aplicar(moverPagina(ordem, pagina, anterior + 1))
  }
  const soltar = () => {
    if (arrastando !== null && alvo !== null) {
      const origem = ordem.indexOf(arrastando)
      aplicar(moverPagina(ordem, arrastando, alvo > origem ? alvo - 1 : alvo))
    }
    setArrastando(null)
    setAlvo(null)
  }
  const pedirFechamento = () => {
    if (salvando) return
    if (mudou) setPergunta("descartar")
    else onFechar()
  }

  const salvar = async () => {
    if (!dados || salvando) return
    setPergunta(null)
    setSalvando(true)
    try {
      const resposta = await authFetch(API_ENDPOINTS.DOCUMENT_PAGINAS(documentoId), {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ordem, versao: dados.versao }),
      })
      if (!resposta.ok) {
        const corpo = await resposta.json().catch(() => null)
        throw new Error(typeof corpo?.detail === "string" ? corpo.detail : "Não foi possível salvar a edição.")
      }
      const salvo: EdicaoSalva = await resposta.json()
      onFechar()
      onSalvo(salvo.documento)
      const avisos = [
        salvo.exames_sem_laudo.length > 0 && `Ficou sem laudo: ${salvo.exames_sem_laudo.join(", ")}.`,
        salvo.status_antes !== salvo.status_depois &&
          `O documento passou de "${rotuloDoStatus(salvo.status_antes)}" para "${rotuloDoStatus(salvo.status_depois)}". A decisão continua sendo sua.`,
      ].filter(Boolean)
      if (avisos.length) {
        toast.warning("Páginas salvas", {
          description: avisos.join(" "),
          duration: 12000,
          // No canto de sempre ele cobriria o Aprovar e o Rejeitar.
          position: "top-center",
        })
      } else {
        toast.success("Páginas salvas.")
      }
    } catch (e) {
      toast.error(e instanceof Error && e.message ? e.message : "Não foi possível salvar a edição.")
    } finally {
      setSalvando(false)
    }
  }

  const resumo = [
    movidas.size > 0 && plural(movidas.size, "página mudou de lugar", "páginas mudaram de lugar"),
    excluidas.length > 0 && plural(excluidas.length, "página será excluída", "páginas serão excluídas"),
  ].filter(Boolean)

  return (
    <>
      <Dialog open={aberto} onOpenChange={(abrir) => !abrir && pedirFechamento()}>
        <DialogContent className="!flex !h-[90svh] !w-[min(1200px,94vw)] !max-w-[94vw] flex-col gap-3 p-4">
          <DialogHeader className="pr-8">
            <DialogTitle>Editar páginas</DialogTitle>
            <DialogDescription className="truncate">{nomeArquivo}</DialogDescription>
          </DialogHeader>

          {impedimento ? (
            <p className="flex flex-1 items-center justify-center gap-2 text-sm text-muted-foreground">
              <TriangleAlertIcon className="size-4 shrink-0" />
              {impedimento}
            </p>
          ) : !documento || !dados ? (
            <p className="flex flex-1 items-center justify-center gap-2 text-sm text-muted-foreground">
              <Loader2Icon className="size-4 animate-spin" />
              Carregando páginas...
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm text-muted-foreground">Arraste uma página para mudar a ordem.</p>
                <div className="flex gap-1">
                  <Button variant="ghost" size="sm" onClick={desfazer} disabled={!passos.length || salvando}>
                    <Undo2Icon className="mr-1.5 size-4" />
                    Desfazer
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => aplicar(todas)} disabled={!mudou || salvando}>
                    <RotateCcwIcon className="mr-1.5 size-4" />
                    Voltar ao início
                  </Button>
                </div>
              </div>

              <div className="min-h-0 flex-1 overflow-auto rounded-md border bg-muted/20 p-3">
                <ol
                  className="grid gap-3"
                  style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${LARGURA_MINIATURA + 24}px, 1fr))` }}
                  onDragOver={(e) => arrastando !== null && e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault()
                    soltar()
                  }}
                >
                  {ordem.map((pagina, i) => (
                    <li
                      key={pagina}
                      draggable={!salvando}
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move"
                        // O Firefox só começa a arrastar com algum dado.
                        e.dataTransfer.setData("text/plain", String(pagina))
                        setArrastando(pagina)
                      }}
                      onDragEnd={() => {
                        setArrastando(null)
                        setAlvo(null)
                      }}
                      onDragOver={(e) => {
                        if (arrastando === null) return
                        e.preventDefault()
                        const caixa = e.currentTarget.getBoundingClientRect()
                        setAlvo(e.clientX > caixa.left + caixa.width / 2 ? i + 1 : i)
                      }}
                      className={cn(
                        "relative flex cursor-grab flex-col items-center gap-1.5 rounded-md border bg-white p-2",
                        arrastando === pagina && "opacity-40",
                      )}
                    >
                      {arrastando !== null && (alvo === i || (alvo === i + 1 && i === ordem.length - 1)) && (
                        <span
                          aria-hidden
                          className={cn("absolute inset-y-0 w-1 rounded bg-[#0f2a44]", alvo === i ? "-left-2" : "-right-2")}
                        />
                      )}
                      <button
                        type="button"
                        onClick={() => setAmpliada(pagina)}
                        title="Ampliar a página"
                        className="group relative overflow-hidden rounded-sm border shadow-sm"
                      >
                        <Miniatura documento={documento} numero={pagina} />
                        <span className="absolute right-1 top-1 rounded bg-white/90 p-1 opacity-0 shadow group-hover:opacity-100 group-focus-visible:opacity-100">
                          <Maximize2Icon className="size-3.5" />
                        </span>
                      </button>
                      <span className="w-full text-xs font-medium">
                        {i + 1}. {rotuloDoTipo(dados.tipos[pagina - 1])}
                      </span>
                      {pagina !== i + 1 && <span className="w-full text-[11px] text-gray-500">era a página {pagina}</span>}
                      <div className="mt-auto flex w-full items-center justify-between">
                        <div className="flex">
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7"
                            aria-label={`Mover a página ${i + 1} para antes`}
                            disabled={i === 0 || salvando}
                            onClick={() => aplicar(moverPagina(ordem, pagina, i - 1))}
                          >
                            <ArrowLeftIcon className="size-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7"
                            aria-label={`Mover a página ${i + 1} para depois`}
                            disabled={i === ordem.length - 1 || salvando}
                            onClick={() => aplicar(moverPagina(ordem, pagina, i + 1))}
                          >
                            <ArrowRightIcon className="size-4" />
                          </Button>
                        </div>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="size-7 text-red-600 hover:bg-red-50 hover:text-red-700"
                          aria-label={`Excluir a página ${i + 1}`}
                          title={ordem.length === 1 ? "O documento precisa de pelo menos uma página" : "Excluir a página"}
                          disabled={ordem.length === 1 || salvando}
                          onClick={() => excluir(pagina)}
                        >
                          <Trash2Icon className="size-4" />
                        </Button>
                      </div>
                    </li>
                  ))}
                </ol>

                {excluidas.length > 0 && (
                  <section className="mt-4 border-t pt-3">
                    <h4 className="mb-2 text-sm font-semibold text-red-700">Serão excluídas ao salvar</h4>
                    <ul className="flex flex-wrap gap-3">
                      {excluidas.map((pagina) => (
                        <li
                          key={pagina}
                          className="flex flex-col items-center gap-1.5 rounded-md border border-red-200 bg-red-50/50 p-2"
                          style={{ width: LARGURA_MINIATURA + 18 }}
                        >
                          <button
                            type="button"
                            onClick={() => setAmpliada(pagina)}
                            title="Ampliar a página"
                            className="overflow-hidden rounded-sm border opacity-60"
                          >
                            <Miniatura documento={documento} numero={pagina} />
                          </button>
                          <span className="w-full text-xs">
                            Página {pagina} · {rotuloDoTipo(dados.tipos[pagina - 1])}
                          </span>
                          <Button variant="outline" size="sm" className="h-7 w-full" onClick={() => devolver(pagina)} disabled={salvando}>
                            Devolver
                          </Button>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}
              </div>

              {dados.historico.length > 0 && (
                <details className="text-xs">
                  <summary className="cursor-pointer text-muted-foreground">
                    Histórico de edições ({dados.historico.length})
                  </summary>
                  <ul className="mt-1 max-h-32 divide-y overflow-auto">
                    {dados.historico.map((edicao) => (
                      <LinhaDoHistorico key={edicao.versao} edicao={edicao} />
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}

          <div className="flex items-center justify-between gap-3 border-t pt-3">
            <p className="text-sm" aria-live="polite">
              {mudou ? `${resumo.join(" · ")}.` : ""}
            </p>
            <div className="flex gap-2">
              <Button variant="ghost" onClick={pedirFechamento} disabled={salvando}>
                {mudou ? "Cancelar" : "Fechar"}
              </Button>
              {!impedimento && (
                <Button onClick={() => (excluidas.length ? setPergunta("salvar") : void salvar())} disabled={!mudou || salvando}>
                  {salvando && <Loader2Icon className="mr-2 size-4 animate-spin" />}
                  {salvando ? "Salvando..." : "Salvar"}
                </Button>
              )}
            </div>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={aberto && ampliada !== null} onOpenChange={(abrir) => !abrir && setAmpliada(null)}>
        <DialogContent className="!w-auto !max-w-[94vw] gap-3 p-4">
          <DialogHeader className="pr-8">
            <DialogTitle className="text-base">
              Página {ampliada} · {rotuloDoTipo(dados?.tipos[(ampliada ?? 1) - 1])}
            </DialogTitle>
            <DialogDescription className="sr-only">Página ampliada</DialogDescription>
          </DialogHeader>
          <div className="max-h-[80svh] overflow-auto rounded border">
            {documento && ampliada !== null && (
              <Miniatura documento={documento} numero={ampliada} largura={LARGURA_AMPLIADA} />
            )}
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog open={aberto && pergunta !== null} onOpenChange={(abrir) => !abrir && setPergunta(null)}>
        <AlertDialogContent className="sm:!max-w-md">
          <AlertDialogHeader>
            <AlertDialogTitle>
              {pergunta === "salvar"
                ? `Excluir ${plural(excluidas.length, "página", "páginas")}?`
                : "Descartar as alterações?"}
            </AlertDialogTitle>
            <AlertDialogDescription asChild>
              {pergunta === "salvar" ? (
                <div className="space-y-2">
                  <p>
                    {excluidas.length === 1 ? "Ela sai" : "Elas saem"} do documento, e a análise é refeita. A edição fica
                    registrada com o seu nome.
                  </p>
                  {examesExcluidos.length > 0 && (
                    <p className="text-red-700">
                      {excluidas.length === 1 ? "Ela tem" : "Elas têm"} o laudo de: {examesExcluidos.join(", ")}.
                    </p>
                  )}
                </div>
              ) : (
                <p>A nova ordem e as exclusões ainda não foram salvas.</p>
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Voltar</AlertDialogCancel>
            <AlertDialogAction
              className="bg-red-600 text-white hover:bg-red-700"
              onClick={() => (pergunta === "salvar" ? void salvar() : onFechar())}
            >
              {pergunta === "salvar" ? "Excluir e salvar" : "Descartar"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
