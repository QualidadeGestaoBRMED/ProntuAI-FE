/**
 * Aba "Ordem das páginas" do modal da Checagem visível ou oculta (29/12/2026).
 *
 * A reordenação do PDF no envio roda em produção, mas a aba que mostra o que mudou de lugar fica só na staging. O
 * revisor de produção recebe o PDF já na ordem nova, sem elemento novo na tela.
 *
 * Oculta por padrão: só aparece com `NEXT_PUBLIC_ORDEM_DAS_PAGINAS=true` nas variáveis do ambiente da Vercel
 * (staging). Como é `NEXT_PUBLIC_`, entra no build: mudar exige novo deploy.
 */
export const ORDEM_DAS_PAGINAS_VISIVEL =
  (process.env.NEXT_PUBLIC_ORDEM_DAS_PAGINAS ?? "").trim().toLowerCase() === "true"
