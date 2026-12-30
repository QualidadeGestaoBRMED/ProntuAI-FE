/** Contas da tela de edição de páginas (STC-1411). As páginas são os números de antes da edição. */

/** `lista` com `pagina` levada para a posição `destino` (0 = primeira), contada na lista sem ela. */
export function moverPagina(lista: number[], pagina: number, destino: number): number[] {
  const semEla = lista.filter((p) => p !== pagina)
  const posicao = Math.max(0, Math.min(semEla.length, destino))
  return [...semEla.slice(0, posicao), pagina, ...semEla.slice(posicao)]
}

/**
 * As páginas que mudaram de lugar em relação às outras. Levar a última para o começo é uma mudança, não todas:
 * ficam de fora as da maior sequência que continua em ordem crescente.
 */
export function paginasMovidas(lista: number[]): Set<number> {
  const tamanho = lista.map(() => 1)
  const anterior = lista.map(() => -1)
  let fim = lista.length ? 0 : -1
  for (let i = 0; i < lista.length; i++) {
    for (let j = 0; j < i; j++) {
      if (lista[j] < lista[i] && tamanho[j] + 1 > tamanho[i]) {
        tamanho[i] = tamanho[j] + 1
        anterior[i] = j
      }
    }
    if (tamanho[i] > tamanho[fim]) fim = i
  }
  const paradas = new Set<number>()
  for (let i = fim; i >= 0; i = anterior[i]) paradas.add(lista[i])
  return new Set(lista.filter((p) => !paradas.has(p)))
}

export function plural(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`
}
