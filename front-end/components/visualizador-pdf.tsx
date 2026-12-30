"use client"

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as PointerDown, type ReactNode } from "react"
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from "pdfjs-dist"
import {
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ChevronUpIcon,
  Loader2Icon,
  MinusIcon,
  PlusIcon,
  SearchIcon,
  XIcon,
} from "lucide-react"

import { Caixa, LinhaTexto, Localizacao } from "@/types/localizacao"

type Pdfjs = typeof import("pdfjs-dist")
let pdfjs: Promise<Pdfjs> | null = null

/**
 * O pdf.js só existe no browser e é carregado uma vez: o módulo é pesado e
 * depende de APIs do DOM que o render no servidor não tem. O worker sai do
 * próprio bundle (mesma origem), sem CDN.
 */
export function carregarPdfjs(): Promise<Pdfjs> {
  pdfjs ??= import("pdfjs-dist").then((lib) => {
    lib.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString()
    return lib
  })
  return pdfjs
}

/**
 * Trecho a destacar: cada caixa ganha o amarelo de marca-texto por cima do
 * texto. `chave` muda a cada clique, para repetir o mesmo destaque.
 */
export type Destaque = Localizacao & { chave: number }

/**
 * Um controle do botão flutuante, "‹ rótulo ›": passar entre as ocorrências do
 * trecho, ou de um exame (campo) para o seguinte.
 */
export type ControleNavegacao = {
  rotulo: string
  /** Tooltip do rótulo (o nome do exame ou campo). */
  dica?: string
  /** Para leitor de tela: "Ocorrência anterior" / "Próxima ocorrência". */
  rotuloAnterior: string
  rotuloProximo: string
  onAnterior: () => void
  onProximo: () => void
}

type Tamanho = { largura: number; altura: number }

// Folga do marca-texto em volta da caixa, em px: a caixa do Textract encosta no
// texto. Mais larga que alta, como o traço de uma caneta.
const FOLGA_X = 2
const FOLGA_Y = 1
// Acima disso a busca para de listar: termo curto demais casa o documento todo.
const MAX_RESULTADOS = 500

// Zoom sobre a largura do quadro: 1 = a página ocupa a largura toda. Os botões andam por estes passos; o Ctrl + rolar
// passa por qualquer valor entre o primeiro e o último.
const PASSOS_ZOOM = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4]
const ZOOM_MIN = PASSOS_ZOOM[0]
const ZOOM_MAX = PASSOS_ZOOM[PASSOS_ZOOM.length - 1]
// Teto de pixels de cada página desenhada (4 bytes por pixel): no zoom máximo, a página inteira passaria de 100 MB.
const MAX_PIXELS_PAGINA = 16_000_000

// ---------------------------------------------------------------------------
// Busca no texto
// ---------------------------------------------------------------------------

/** Minúsculas e sem acento, com o índice de cada caractere no texto original. */
function normalizarComMapa(texto: string): { texto: string; mapa: number[] } {
  let saida = ""
  const mapa: number[] = []
  for (let i = 0; i < texto.length; i++) {
    for (const c of texto[i].normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()) {
      saida += c
      mapa.push(i)
    }
  }
  return { texto: saida, mapa }
}

/**
 * Caixa do trecho [inicio, fim) da linha: a união das palavras que ele toca.
 * Sem as caixas das palavras (texto do próprio PDF), estima pela proporção de
 * caracteres. Mesma regra de `layout_ocr.caixa_do_trecho` no back-end.
 */
function caixaDoTrecho(linha: LinhaTexto, inicio: number, fim: number): Caixa {
  const tokens = [...linha.texto.matchAll(/\S+/g)].map((m) => [m.index ?? 0, (m.index ?? 0) + m[0].length])
  const palavras = linha.palavras ?? []
  if (tokens.length && tokens.length === palavras.length) {
    const tocadas = palavras.filter((_, i) => tokens[i][0] < fim && tokens[i][1] > inicio)
    if (tocadas.length) {
      const x0 = Math.min(...tocadas.map((p) => p[0]))
      const x1 = Math.max(...tocadas.map((p) => p[0] + p[1]))
      return { x: x0, y: linha.y, w: x1 - x0, h: linha.h }
    }
  }
  const n = Math.max(linha.texto.length, 1)
  return { x: linha.x + (linha.w * inicio) / n, y: linha.y, w: (linha.w * (fim - inicio)) / n, h: linha.h }
}

/** Texto do próprio PDF (documento digital), quando não há leitura do OCR gravada. */
async function textoDoPdf(documento: PDFDocumentProxy): Promise<LinhaTexto[]> {
  const lib = await carregarPdfjs()
  const linhas: LinhaTexto[] = []
  for (let n = 1; n <= documento.numPages; n++) {
    const pagina = await documento.getPage(n)
    const vp = pagina.getViewport({ scale: 1 })
    const conteudo = await pagina.getTextContent()
    for (const item of conteudo.items) {
      if (!("str" in item) || !item.str.trim()) continue
      const t = lib.Util.transform(vp.transform, item.transform)
      const altura = Math.hypot(t[2], t[3])
      linhas.push({
        pagina: n,
        texto: item.str,
        x: t[4] / vp.width,
        y: (t[5] - altura) / vp.height,
        w: item.width / vp.width,
        h: altura / vp.height,
      })
    }
  }
  return linhas
}

type Resultado = { pagina: number; caixa: Caixa }
/** O ponto da página (frações) que fica parado sob o ponto do quadro (px) quando o zoom muda. */
type Ancora = { pagina: number; fx: number; fy: number; x: number; y: number }
type EstadoTexto = "ocioso" | "carregando" | "pronto" | "indisponivel"

// ---------------------------------------------------------------------------

/**
 * Visualizador de PDF da checagem, no lugar do `<iframe>`: o leitor nativo do
 * navegador não deixa rolar até um ponto da página nem desenhar por cima, e é
 * isso que o atalho "clicar no exame e ver onde ele está" precisa.
 *
 * Mesmo visual do leitor de antes: o documento inteiro numa rolagem só, cada
 * página na largura toda, sobre o cinza-escuro do leitor. O trecho destacado
 * ganha amarelo de marca-texto.
 *
 * A busca fica recolhida numa lupa no canto: o clique na lupa ou o Ctrl+F
 * abre o campo "Buscar no documento", e o Ctrl+F de novo (ou o ✕) fecha e
 * limpa. Sempre aberta, ela confundia quem revisa. Procura no texto que o OCR
 * leu, que `carregarTexto` traz com a posição de cada linha: PDF escaneado não
 * tem texto próprio, e a busca do navegador não acha nada nele. Sem essa
 * leitura gravada (documento antigo), procura no texto do próprio PDF, quando
 * ele tem.
 *
 * Recebe os bytes (o `Blob` que a checagem já baixou) e não a URL `blob:`: o
 * pdf.js buscaria a URL com `fetch`, e o CSP de `connect-src` não libera `blob:`.
 * A URL fica para o fallback: se o pdf.js falhar (arquivo que não é PDF, PDF
 * corrompido), cai no `<iframe>` de antes — sem destaque, mas com o documento.
 *
 * Zoom pelos botões do canto ou por Ctrl + rolar sobre o documento, mantendo no lugar o ponto que se está lendo. Com a
 * página maior que o quadro, arrastar com o mouse passeia por ela.
 *
 * Só desenha as páginas perto da área visível e solta o canvas das que saem
 * dela: um prontuário escaneado de 20 páginas desenhado inteiro passaria de
 * 100 MB de memória.
 */
export function VisualizadorPdf({
  arquivo,
  url,
  titulo,
  destaque,
  navegacao,
  carregarTexto,
}: {
  arquivo: Blob | null
  url: string
  titulo: string
  destaque?: Destaque | null
  /** Controles do botão flutuante; vazio, o botão não aparece. */
  navegacao?: ControleNavegacao[]
  /** Texto do OCR com a posição de cada linha; null quando não há. */
  carregarTexto?: () => Promise<LinhaTexto[] | null>
}) {
  // Estado, e não ref: o observador de largura precisa saber quando a área
  // aparece (ela não existe enquanto o fallback do `<iframe>` está na tela).
  const [raiz, setRaiz] = useState<HTMLDivElement | null>(null)
  const [documento, setDocumento] = useState<PDFDocumentProxy | null>(null)
  const [paginas, setPaginas] = useState<Tamanho[]>([])
  const [largura, setLargura] = useState(0)
  const [falhou, setFalhou] = useState(false)
  const [zoom, setZoom] = useState(1)
  const ancora = useRef<Ancora | null>(null)

  const campoBusca = useRef<HTMLInputElement>(null)
  const carregarTextoRef = useRef(carregarTexto)
  carregarTextoRef.current = carregarTexto
  const [busca, setBusca] = useState("")
  const [buscaAberta, setBuscaAberta] = useState(false)
  // O atalho do teclado é registrado uma vez só; lê o estado por aqui.
  const buscaAbertaRef = useRef(buscaAberta)
  buscaAbertaRef.current = buscaAberta
  const [estadoTexto, setEstadoTexto] = useState<EstadoTexto>("ocioso")
  const [linhasTexto, setLinhasTexto] = useState<LinhaTexto[]>([])
  const [atual, setAtual] = useState(0)

  useEffect(() => {
    if (!arquivo) return
    let cancelado = false
    let tarefa: PDFDocumentLoadingTask | null = null
    setDocumento(null)
    setPaginas([])
    setFalhou(false)
    setZoom(1)
    setBusca("")
    setBuscaAberta(false)
    setEstadoTexto("ocioso")
    setLinhasTexto([])
    ;(async () => {
      try {
        const lib = await carregarPdfjs()
        const dados = new Uint8Array(await arquivo.arrayBuffer())
        if (cancelado) return
        // Sem `eval`: o CSP de produção não tem 'unsafe-eval'. `verbosity: 0`
        // cala os avisos de JPEG malformado, comuns em scan e inofensivos.
        tarefa = lib.getDocument({ data: dados, isEvalSupported: false, verbosity: 0 })
        const pdf = await tarefa.promise
        const tamanhos: Tamanho[] = []
        for (let n = 1; n <= pdf.numPages; n++) {
          const vp = (await pdf.getPage(n)).getViewport({ scale: 1 })
          tamanhos.push({ largura: vp.width, altura: vp.height })
        }
        if (cancelado) return
        setPaginas(tamanhos)
        setDocumento(pdf)
      } catch (erro) {
        const mensagem = erro instanceof Error ? erro.message : String(erro)
        // Em dev o StrictMode monta o efeito duas vezes, e o destroy da primeira
        // rejeita com "Loading aborted": cancelamento esperado, não falha.
        if (cancelado || /loading aborted/i.test(mensagem)) return
        console.error("[PDF] Falha ao abrir o documento no visualizador", erro)
        setFalhou(true)
      }
    })()
    return () => {
      cancelado = true
      void tarefa?.destroy()
    }
  }, [arquivo])

  useEffect(() => {
    if (!raiz) return
    const medir = () => setLargura(Math.max(320, raiz.clientWidth - 8))
    medir()
    const observador = new ResizeObserver(medir)
    observador.observe(raiz)
    return () => observador.disconnect()
  }, [raiz])

  // Uma escala para todas as páginas: sem zoom, a mais larga ocupa a largura toda.
  const escalaBase = useMemo(() => {
    const maisLarga = Math.max(0, ...paginas.map((p) => p.largura))
    return maisLarga && largura ? largura / maisLarga : 0
  }, [paginas, largura])
  const escala = escalaBase * zoom

  /** Muda o zoom sem tirar do lugar o ponto (x, y) do quadro; sem ponto, o meio do quadro. */
  const mudarZoom = useCallback(
    (novo: (atual: number) => number, x?: number, y?: number) => {
      if (!raiz) return
      const px = x ?? raiz.clientWidth / 2
      const py = y ?? raiz.clientHeight / 2
      const topo = raiz.scrollTop + py
      const folhas = [...raiz.querySelectorAll<HTMLElement>("[data-pagina]")]
      const folha = folhas.find((f) => f.offsetTop + f.offsetHeight >= topo) ?? folhas[folhas.length - 1]
      if (folha) {
        ancora.current = {
          pagina: Number(folha.dataset.pagina),
          fx: (raiz.scrollLeft + px - folha.offsetLeft) / folha.offsetWidth,
          fy: (topo - folha.offsetTop) / folha.offsetHeight,
          x: px,
          y: py,
        }
      }
      setZoom((atual) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, novo(atual))))
    },
    [raiz],
  )

  // Antes de pintar: a página já no tamanho novo, com o ponto lido no mesmo lugar.
  useLayoutEffect(() => {
    const a = ancora.current
    ancora.current = null
    const folha = a && raiz?.querySelector<HTMLElement>(`[data-pagina="${a.pagina}"]`)
    if (!a || !raiz || !folha) return
    raiz.scrollTo({
      left: folha.offsetLeft + a.fx * folha.offsetWidth - a.x,
      top: folha.offsetTop + a.fy * folha.offsetHeight - a.y,
      behavior: "instant",
    })
  }, [escala, raiz])

  // Ctrl + rolar (ou a pinça do touchpad) dá zoom no documento, e não no navegador. O `onWheel` do React é passivo e
  // não deixa cancelar o zoom do navegador.
  useEffect(() => {
    if (!raiz) return
    const aoRolar = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      const passo = e.deltaMode === WheelEvent.DOM_DELTA_LINE ? e.deltaY * 33 : e.deltaY
      const caixa = raiz.getBoundingClientRect()
      mudarZoom((z) => z * Math.exp(-passo / 500), e.clientX - caixa.left, e.clientY - caixa.top)
    }
    raiz.addEventListener("wheel", aoRolar, { passive: false })
    return () => raiz.removeEventListener("wheel", aoRolar)
  }, [raiz, mudarZoom])

  const ampliado = zoom > 1.001
  const aoArrastar = (inicio: PointerDown<HTMLDivElement>) => {
    if (!raiz || !ampliado || inicio.pointerType !== "mouse" || inicio.button !== 0) return
    // O clique na barra de rolagem também chega aqui: ele é do navegador.
    const caixa = raiz.getBoundingClientRect()
    if (inicio.clientX - caixa.left >= raiz.clientWidth || inicio.clientY - caixa.top >= raiz.clientHeight) return
    inicio.preventDefault()
    const { scrollLeft, scrollTop } = raiz
    raiz.setPointerCapture(inicio.pointerId)
    const mover = (e: PointerEvent) =>
      raiz.scrollTo({
        left: scrollLeft - (e.clientX - inicio.clientX),
        top: scrollTop - (e.clientY - inicio.clientY),
        behavior: "instant",
      })
    const soltar = () => {
      raiz.removeEventListener("pointermove", mover)
      raiz.removeEventListener("lostpointercapture", soltar)
    }
    raiz.addEventListener("pointermove", mover)
    raiz.addEventListener("lostpointercapture", soltar)
  }

  // Leva o ponto `y` (fração da página) ao terço de cima da área visível e, com zoom, a `caixa` ao meio. Salto
  // longo vai direto — rolar suave por várias páginas desenharia cada uma delas
  // no caminho e atrasaria a que importa.
  const rolarAte = useCallback(
    (numero: number, y: number, caixa?: Caixa) => {
      if (!raiz) return
      const pagina = raiz.querySelector<HTMLElement>(`[data-pagina="${numero}"]`)
      if (!pagina) return
      const top = Math.max(0, pagina.offsetTop + y * pagina.offsetHeight - raiz.clientHeight * 0.28)
      // Trecho mais largo que o quadro: vale o começo dele.
      const margem = Math.max(12, (raiz.clientWidth - (caixa?.w ?? 0) * pagina.offsetWidth) / 2)
      raiz.scrollTo({
        top,
        ...(caixa ? { left: pagina.offsetLeft + caixa.x * pagina.offsetWidth - margem } : {}),
        behavior: Math.abs(top - raiz.scrollTop) > raiz.clientHeight * 1.5 ? "instant" : "smooth",
      })
    },
    [raiz],
  )

  useEffect(() => {
    // `escalaBase`, e não `escala`: mudar o zoom não pode puxar a tela de volta para o destaque.
    if (!destaque || !documento || !escalaBase) return
    // Sem caixa (ir para a página inteira, pela aba Ordem das páginas): o topo da página.
    const [primeira] = [...destaque.caixas].sort((a, b) => a.y - b.y)
    rolarAte(destaque.pagina, primeira?.y ?? 0, primeira)
  }, [destaque, documento, escalaBase, rolarAte])

  // A leitura do OCR só é buscada quando o revisor começa a procurar.
  const prepararTexto = useCallback(async () => {
    if (estadoTexto !== "ocioso" || !documento) return
    setEstadoTexto("carregando")
    try {
      let linhas = (await carregarTextoRef.current?.().catch(() => null)) ?? null
      if (!linhas?.length) linhas = await textoDoPdf(documento)
      setLinhasTexto(linhas)
      setEstadoTexto(linhas.length ? "pronto" : "indisponivel")
    } catch (erro) {
      console.error("[PDF] Falha ao preparar a busca", erro)
      setEstadoTexto("indisponivel")
    }
  }, [estadoTexto, documento])

  const termo = useMemo(() => normalizarComMapa(busca.trim().replace(/\s+/g, " ")).texto, [busca])
  const resultados = useMemo<Resultado[]>(() => {
    if (termo.length < 2) return []
    const achados: Resultado[] = []
    for (const linha of linhasTexto) {
      const { texto, mapa } = normalizarComMapa(linha.texto)
      for (let i = texto.indexOf(termo); i >= 0 && achados.length < MAX_RESULTADOS; i = texto.indexOf(termo, i + 1)) {
        achados.push({ pagina: linha.pagina, caixa: caixaDoTrecho(linha, mapa[i], mapa[i + termo.length - 1] + 1) })
      }
    }
    // Ordem de leitura: página, depois de cima para baixo.
    return achados.sort((a, b) => a.pagina - b.pagina || a.caixa.y - b.caixa.y || a.caixa.x - b.caixa.x)
  }, [termo, linhasTexto])

  useEffect(() => setAtual(0), [resultados])

  const resultadoAtual = resultados[atual]
  useEffect(() => {
    if (!resultadoAtual || !escalaBase) return
    const { pagina, caixa } = resultadoAtual
    rolarAte(pagina, caixa.y, caixa)
  }, [resultadoAtual, escalaBase, rolarAte])

  const irPara = (delta: number) => {
    if (resultados.length) setAtual((i) => (i + delta + resultados.length) % resultados.length)
  }

  // Fechar limpa: as marcações da busca somem junto com o campo.
  const fecharBusca = () => {
    setBusca("")
    setBuscaAberta(false)
  }

  // Ao abrir, o cursor já vai para o campo.
  useEffect(() => {
    if (buscaAberta) campoBusca.current?.focus()
  }, [buscaAberta])

  // Ctrl+F abre e fecha esta busca: a do navegador não acha nada no PDF desenhado.
  useEffect(() => {
    const aoTeclar = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        e.preventDefault()
        if (buscaAbertaRef.current) {
          setBusca("")
          setBuscaAberta(false)
        } else {
          setBuscaAberta(true)
        }
      }
    }
    window.addEventListener("keydown", aoTeclar)
    return () => window.removeEventListener("keydown", aoTeclar)
  }, [])

  if (falhou || !arquivo) {
    return <iframe title={titulo} src={`${url}#toolbar=0&navpanes=0&scrollbar=0`} className="h-full w-full" />
  }

  const situacaoBusca =
    estadoTexto === "carregando"
      ? "Lendo…"
      : estadoTexto === "indisponivel"
        ? "Sem texto para buscar"
        : termo.length < 2
          ? ""
          : resultados.length
            ? `${atual + 1} de ${resultados.length}${resultados.length === MAX_RESULTADOS ? "+" : ""}`
            : "Nenhum resultado"

  // Os controles ficam fora da área que rola: com zoom ela rola também para o lado, e eles sairiam da tela.
  return (
    <div className="relative h-full bg-[#525659]">
      {documento && (
        <div className="pointer-events-none absolute left-2 right-5 top-2 z-30 flex flex-wrap items-center justify-end gap-2 [&>*]:pointer-events-auto">
          <div
            role="group"
            aria-label="Zoom do documento"
            className="flex h-8 items-center rounded-full border bg-white/95 px-1 text-xs text-muted-foreground shadow-md"
          >
            <button
              type="button"
              onClick={() => mudarZoom((z) => [...PASSOS_ZOOM].reverse().find((p) => p < z - 0.01) ?? ZOOM_MIN)}
              disabled={zoom <= ZOOM_MIN}
              title="Diminuir (Ctrl + rolar)"
              aria-label="Diminuir o zoom"
              className="rounded-full p-1 hover:bg-muted hover:text-foreground disabled:opacity-30"
            >
              <MinusIcon className="size-4" />
            </button>
            <button
              type="button"
              onClick={() => mudarZoom(() => 1)}
              title="Voltar à largura toda"
              aria-label={`Zoom em ${Math.round(zoom * 100)}%. Voltar a 100%`}
              className="w-11 rounded py-1 text-center tabular-nums hover:bg-muted hover:text-foreground"
            >
              {Math.round(zoom * 100)}%
            </button>
            <button
              type="button"
              onClick={() => mudarZoom((z) => PASSOS_ZOOM.find((p) => p > z + 0.01) ?? ZOOM_MAX)}
              disabled={zoom >= ZOOM_MAX}
              title="Aumentar (Ctrl + rolar)"
              aria-label="Aumentar o zoom"
              className="rounded-full p-1 hover:bg-muted hover:text-foreground disabled:opacity-30"
            >
              <PlusIcon className="size-4" />
            </button>
          </div>
          {!buscaAberta ? (
            <button
              type="button"
              onClick={() => setBuscaAberta(true)}
              title="Buscar no documento (Ctrl+F)"
              aria-label="Buscar no documento"
              className="grid size-8 place-items-center rounded-full border bg-white/95 text-muted-foreground shadow-md hover:text-foreground"
            >
              <SearchIcon className="size-4" />
            </button>
          ) : (
            <div className="flex items-center gap-1 rounded-md border bg-white/95 py-1 pl-2 pr-1 text-xs shadow-md">
              <SearchIcon className="size-3.5 shrink-0 text-muted-foreground" />
              <input
                ref={campoBusca}
                value={busca}
                onChange={(e) => {
                  setBusca(e.target.value)
                  void prepararTexto()
                }}
                onFocus={() => void prepararTexto()}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault()
                    irPara(e.shiftKey ? -1 : 1)
                  }
                }}
                placeholder="Buscar no documento"
                aria-label="Buscar no documento"
                className="w-40 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
              />
              {situacaoBusca && <span className="whitespace-nowrap px-1 tabular-nums text-muted-foreground">{situacaoBusca}</span>}
              <button
                type="button"
                onClick={() => irPara(-1)}
                disabled={!resultados.length}
                className="rounded p-0.5 hover:bg-muted disabled:opacity-30"
                aria-label="Resultado anterior"
              >
                <ChevronUpIcon className="size-4" />
              </button>
              <button
                type="button"
                onClick={() => irPara(1)}
                disabled={!resultados.length}
                className="rounded p-0.5 hover:bg-muted disabled:opacity-30"
                aria-label="Próximo resultado"
              >
                <ChevronDownIcon className="size-4" />
              </button>
              <button
                type="button"
                onClick={fecharBusca}
                title="Fechar busca (Ctrl+F)"
                className="rounded p-0.5 hover:bg-muted"
                aria-label="Fechar busca"
              >
                <XIcon className="size-4" />
              </button>
            </div>
          )}
        </div>
      )}
      <div
        ref={setRaiz}
        aria-label={titulo}
        onPointerDown={aoArrastar}
        className={`relative h-full overflow-auto [scrollbar-gutter:stable] ${ampliado ? "cursor-grab active:cursor-grabbing" : ""}`}
      >
        {!documento || !escala ? (
          <div className="grid h-full place-items-center text-sm text-white/80">
            <div className="flex items-center gap-2">
              <Loader2Icon className="size-4 animate-spin" />
              Carregando documento...
            </div>
          </div>
        ) : (
          // `w-max`: com zoom a coluna cresce junto, senão a parte esquerda da página ficaria fora do alcance da rolagem.
          <div className="flex w-max min-w-full flex-col items-center gap-1 py-1">
            {paginas.map((tamanho, i) => (
              <PaginaPdf key={i} documento={documento} numero={i + 1} escala={escala} tamanho={tamanho} raiz={raiz}>
                {destaque?.pagina === i + 1 &&
                  destaque.caixas.map((c, j) => (
                    <MarcaTexto key={`d-${destaque.chave}-${j}`} caixa={c} forte />
                  ))}
                {resultados.map((r, j) =>
                  r.pagina === i + 1 ? (
                    <MarcaTexto key={`b-${j}`} caixa={r.caixa} forte={j === atual} />
                  ) : null,
                )}
              </PaginaPdf>
            ))}
          </div>
        )}
      </div>
      {documento && !!navegacao?.length && (
        <div className="absolute bottom-3 left-1/2 z-30 flex w-max -translate-x-1/2 items-center gap-1 rounded-md bg-slate-900/85 p-1 text-xs tabular-nums text-white shadow-lg">
          {navegacao.map((controle, i) => (
            <div key={controle.rotuloProximo} className={`flex items-center gap-1 ${i ? "border-l border-white/20 pl-1" : ""}`}>
              <button
                type="button"
                onClick={controle.onAnterior}
                className="rounded p-1 hover:bg-white/15"
                aria-label={controle.rotuloAnterior}
              >
                <ChevronLeftIcon className="size-4" />
              </button>
              <span className="max-w-56 truncate px-2 text-center" title={controle.dica ?? controle.rotulo}>
                {controle.rotulo}
              </span>
              <button
                type="button"
                onClick={controle.onProximo}
                className="rounded p-1 hover:bg-white/15"
                aria-label={controle.rotuloProximo}
              >
                <ChevronRightIcon className="size-4" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * Amarelo de marca-texto sobre o trecho. O `mix-blend-multiply` tinge o papel
 * e deixa a tinta escura por baixo, como uma caneta — e não uma caixa por cima
 * do texto. `forte` para o trecho atual; o fraco marca os demais resultados da
 * busca.
 */
function MarcaTexto({ caixa, forte = false }: { caixa: Caixa; forte?: boolean }) {
  return (
    <div
      className={`pointer-events-none absolute rounded-[2px] mix-blend-multiply ${forte ? "bg-yellow-300/80" : "bg-yellow-200/50"}`}
      style={{
        top: `calc(${caixa.y * 100}% - ${FOLGA_Y}px)`,
        left: `calc(${caixa.x * 100}% - ${FOLGA_X}px)`,
        width: `calc(${caixa.w * 100}% + ${2 * FOLGA_X}px)`,
        height: `calc(${caixa.h * 100}% + ${2 * FOLGA_Y}px)`,
      }}
    />
  )
}

function PaginaPdf({
  documento,
  numero,
  escala,
  tamanho,
  raiz,
  children,
}: {
  documento: PDFDocumentProxy
  numero: number
  escala: number
  tamanho: Tamanho
  raiz: HTMLElement | null
  children?: ReactNode
}) {
  const moldura = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [perto, setPerto] = useState(false)

  useEffect(() => {
    const el = moldura.current
    if (!el || !raiz) return
    // "Perto" = até uma tela e meia acima ou abaixo da área visível.
    const observador = new IntersectionObserver(([e]) => setPerto(e.isIntersecting), {
      root: raiz,
      rootMargin: "150% 0px",
    })
    observador.observe(el)
    return () => observador.disconnect()
  }, [raiz])

  useEffect(() => {
    const c = canvas.current
    if (!c) return
    if (!perto) {
      // Solta a memória do bitmap.
      c.width = 0
      c.height = 0
      return
    }
    let ativo = true
    let tarefa: RenderTask | null = null
    let novo: HTMLCanvasElement | null = null
    const soltarNovo = () => {
      if (novo) novo.width = novo.height = 0
      novo = null
    }
    documento
      .getPage(numero)
      .then((pagina) => {
        if (!ativo) return
        const area = tamanho.largura * tamanho.altura * escala * escala
        const densidade = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(MAX_PIXELS_PAGINA / area))
        const vp = pagina.getViewport({ scale: escala * densidade })
        // Desenha à parte e troca no fim: até lá fica o desenho anterior esticado, sem piscar em branco a cada zoom.
        novo = document.createElement("canvas")
        novo.width = Math.floor(vp.width)
        novo.height = Math.floor(vp.height)
        const contexto = novo.getContext("2d")
        if (!contexto) return
        tarefa = pagina.render({ canvasContext: contexto, viewport: vp })
        return tarefa.promise.then(() => {
          if (!ativo || !novo) return
          c.width = novo.width
          c.height = novo.height
          c.getContext("2d")?.drawImage(novo, 0, 0)
          soltarNovo()
        })
      })
      .catch(() => {
        // Render cancelado (a página saiu da tela ou a largura mudou): nada a fazer.
      })
    return () => {
      ativo = false
      tarefa?.cancel()
      soltarNovo()
    }
  }, [documento, numero, escala, perto, tamanho])

  return (
    <div
      ref={moldura}
      data-pagina={numero}
      className="relative shrink-0 bg-white"
      style={{ width: tamanho.largura * escala, height: tamanho.altura * escala }}
    >
      <canvas ref={canvas} className="absolute inset-0 h-full w-full" />
      {children}
    </div>
  )
}
