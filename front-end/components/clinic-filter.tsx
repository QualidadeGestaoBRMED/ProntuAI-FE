"use client"

import { useMemo, useState } from "react"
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
              <button
                type="button"
                className={cn(
                  "flex w-full items-center gap-2 rounded-sm px-2 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground",
                  ids.length === 0 && "bg-accent/10 text-accent-foreground",
                )}
                onClick={selectAll}
              >
                <Check className={cn("size-4", ids.length === 0 ? "opacity-100" : "opacity-0")} />
                <span>Todas as clínicas</span>
              </button>
              {filteredOptions.length === 0 ? (
                <div className="px-3 py-6 text-center text-sm text-muted-foreground">Nenhuma clínica encontrada.</div>
              ) : (
                filteredOptions.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    className={cn(
                      "flex w-full items-center gap-2 rounded-sm px-2 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground",
                      ids.includes(option.id) && "bg-accent/10 text-accent-foreground",
                    )}
                    onClick={() => toggleClinic(option.id)}
                    aria-pressed={ids.includes(option.id)}
                  >
                    <Check className={cn("size-4", ids.includes(option.id) ? "opacity-100" : "opacity-0")} />
                    <span className="truncate">{option.name}</span>
                  </button>
                ))
              )}
            </div>
          </PopoverContent>
        </Popover>
      </div>
      {showActiveChip
        ? selected.map((option) => (
            <Button
              key={option.id}
              type="button"
              variant="secondary"
              size="sm"
              className="mb-0.5 gap-1 rounded-full"
              onClick={() => toggleClinic(option.id)}
              aria-label={`Tirar ${option.name} do filtro`}
            >
              <span className="max-w-48 truncate">{option.name}</span>
              <X className="size-3.5" />
            </Button>
          ))
        : null}
      {showActiveChip && selected.length > 1 ? (
        <Button type="button" variant="ghost" size="sm" className="mb-0.5" onClick={selectAll}>
          Limpar
        </Button>
      ) : null}
    </div>
  )
}
