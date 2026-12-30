"use client"

import { useMemo, useState, type ReactNode } from "react"
import { Check, ChevronsUpDown, Search, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { cn } from "@/lib/utils"
import type { ClinicOption } from "@/hooks/use-clinic-options"

type ClinicFilterProps = {
  /** "all" (todas) ou os ids das clínicas separados por vírgula: ver `clinicasDoFiltro`. */
  value: string
  onChange: (value: string) => void
  options: ClinicOption[]
  loading?: boolean
  label?: string
  className?: string
  showActiveChip?: boolean
}

const ALL_CLINICS = "all"

/**
 * O filtro aceita mais de uma clínica (29/12/2026). O valor continua um texto só,
 * para as telas seguirem guardando e zerando o filtro como antes ("all"): com
 * clínicas escolhidas, os ids separados por vírgula (são UUIDs, sem vírgula).
 */
export function clinicasDoFiltro(value: string | null | undefined): string[] {
  if (!value || value === ALL_CLINICS) return []
  return value.split(",").map((id) => id.trim()).filter(Boolean)
}

export function filtroDasClinicas(ids: string[]): string {
  return ids.length ? ids.join(",") : ALL_CLINICS
}

function normalize(value: string) {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
}

export function ClinicFilter({
  value,
  onChange,
  options,
  loading = false,
  label = "Clínica",
  className,
  showActiveChip = false,
}: ClinicFilterProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const ids = clinicasDoFiltro(value)
  const selected = ids
    .map((id) => options.find((option) => option.id === id))
    .filter((option): option is ClinicOption => Boolean(option))
  const selectedLabel =
    ids.length === 0
      ? "Todas as clínicas"
      : ids.length === 1
        ? selected[0]?.name || "1 clínica"
        : `${ids.length} clínicas`
  const filteredOptions = useMemo(() => {
    const term = normalize(query.trim())
    if (!term) return options
    return options.filter((option) => normalize(option.name).includes(term))
  }, [options, query])

  // "Todas" limpa e fecha; uma clínica entra ou sai da seleção e a lista fica
  // aberta, para marcar outras.
  const selectAll = () => {
    onChange(ALL_CLINICS)
    setOpen(false)
    setQuery("")
  }
  const toggleClinic = (id: string) => {
    onChange(filtroDasClinicas(ids.includes(id) ? ids.filter((atual) => atual !== id) : [...ids, id]))
  }

  return (
    <div className={cn("flex flex-wrap items-end gap-2", className)}>
      <div className="w-full space-y-2 sm:w-56">
        <Label>{label}</Label>
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="outline"
              role="combobox"
              aria-expanded={open}
              disabled={loading}
              className="w-full justify-between gap-2 px-3 font-normal"
            >
              <span className="truncate">{loading ? "Carregando..." : selectedLabel}</span>
              <ChevronsUpDown className="size-4 shrink-0 opacity-50" />
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-72 p-0">
            <div className="border-b p-2">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Buscar clínica"
                  className="h-9 pl-9"
                />
              </div>
            </div>
            <div className="max-h-64 overflow-auto p-1">
              <ItemClinica marcado={ids.length === 0} onClick={selectAll}>
                Todas as clínicas
              </ItemClinica>
              {filteredOptions.length === 0 ? (
                <div className="px-3 py-6 text-center text-sm text-muted-foreground">Nenhuma clínica encontrada.</div>
              ) : (
                filteredOptions.map((option) => (
                  <ItemClinica key={option.id} marcado={ids.includes(option.id)} onClick={() => toggleClinic(option.id)}>
                    {option.name}
                  </ItemClinica>
                ))
              )}
            </div>
            {ids.length > 0 ? (
              <div className="flex items-center justify-between border-t px-3 py-2 text-xs text-muted-foreground">
                <span>
                  {ids.length} {ids.length === 1 ? "selecionada" : "selecionadas"}
                </span>
                <button type="button" className="font-medium text-foreground hover:underline" onClick={selectAll}>
                  Limpar
                </button>
              </div>
            ) : null}
          </PopoverContent>
        </Popover>
      </div>
      {showActiveChip ? (
        <ClinicasEscolhidas value={value} onChange={onChange} options={options} className="flex-1 basis-60" />
      ) : null}
    </div>
  )
}

/**
 * Os selos das clínicas marcadas, sempre em uma linha: sem espaço, o nome encurta.
 * O campo não pode sair do lugar enquanto a pessoa marca, porque a lista está aberta
 * nele. Onde não sobra espaço ao lado do campo, os selos vão em uma linha à parte.
 */
export function ClinicasEscolhidas({
  value,
  onChange,
  options,
  className,
}: Pick<ClinicFilterProps, "value" | "onChange" | "options" | "className">) {
  const ids = clinicasDoFiltro(value)
  const selected = ids
    .map((id) => options.find((option) => option.id === id))
    .filter((option): option is ClinicOption => Boolean(option))
  if (!selected.length) return null

  return (
    <div className={cn("flex h-9 min-w-0 items-center gap-1.5", className)}>
      {selected.slice(0, CHIPS_VISIVEIS).map((option) => (
        <span
          key={option.id}
          title={option.name}
          className="inline-flex h-7 min-w-0 items-center gap-1 rounded-full border bg-background pl-2.5 pr-1 text-xs text-foreground"
        >
          <span className="max-w-40 truncate">{option.name}</span>
          <button
            type="button"
            className="shrink-0 rounded-full p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
            onClick={() => onChange(filtroDasClinicas(ids.filter((id) => id !== option.id)))}
            aria-label={`Tirar ${option.name} do filtro`}
          >
            <X className="size-3" />
          </button>
        </span>
      ))}
      {selected.length > CHIPS_VISIVEIS ? (
        <span className="shrink-0 text-xs text-muted-foreground">+{selected.length - CHIPS_VISIVEIS}</span>
      ) : null}
      {selected.length > 1 ? (
        <button
          type="button"
          className="shrink-0 px-1 text-xs font-medium text-muted-foreground hover:text-foreground hover:underline"
          onClick={() => onChange(ALL_CLINICS)}
        >
          Limpar
        </button>
      ) : null}
    </div>
  )
}

// Fora do selo vira "+N": com muitas clínicas os selos empurravam os outros filtros.
const CHIPS_VISIVEIS = 3

// Linha da lista: caixa de seleção e o nome na cor do texto (o fundo colorido
// com texto claro sumia com várias marcadas).
function ItemClinica({ marcado, onClick, children }: { marcado: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      role="menuitemcheckbox"
      aria-checked={marcado}
      className="flex w-full items-center gap-2.5 rounded-sm px-2 py-2 text-left text-sm text-foreground hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
      onClick={onClick}
    >
      <span
        className={cn(
          "grid size-4 shrink-0 place-content-center rounded-[4px] border",
          marcado ? "border-primary bg-primary text-primary-foreground" : "border-muted-foreground/50 bg-background",
        )}
        aria-hidden
      >
        {marcado ? <Check className="size-3" strokeWidth={3} /> : null}
      </span>
      <span className={cn("truncate", marcado && "font-medium")}>{children}</span>
    </button>
  )
}
