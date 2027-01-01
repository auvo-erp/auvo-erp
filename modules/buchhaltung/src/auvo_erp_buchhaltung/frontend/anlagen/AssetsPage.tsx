import { ChevronDown, ChevronRight, Download, Pencil, Plus, Trash2 } from "lucide-react";
import { Fragment, useState } from "react";

import {
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Link,
  query,
  saveBlob,
  Select,
  useCan,
  useDialog,
  useSearchParams,
} from "@auvo/core";

import { useYears } from "../eur/api";
import { type Asset, BASE, type Candidate, DISPOSALS, GROUPS, METHODS, type Register, useCandidates, useDeleteAsset, useRegister } from "./api";
import { AssetForm } from "./AssetForm";

const HEAD = "px-3 py-2.5 font-semibold";

function Schedule({ asset, year }: { asset: Asset; year: number }) {
  return (
    <table className="w-full max-w-3xl border-collapse text-[12.5px]">
      <thead>
        <tr className="text-left text-[11px] tracking-[0.06em] text-faint">
          <th className="py-1 pr-3 font-semibold">JAHR</th>
          <th className="py-1 pr-3 text-right font-semibold">BUCHWERT 1.1.</th>
          <th className="py-1 pr-3 text-right font-semibold">ZUGANG</th>
          <th className="py-1 pr-3 text-right font-semibold">AFA</th>
          <th className="py-1 pr-3 text-right font-semibold">SONDER-AFA</th>
          <th className="py-1 pr-3 text-right font-semibold">ABGANG</th>
          <th className="py-1 text-right font-semibold">BUCHWERT 31.12.</th>
        </tr>
      </thead>
      <tbody>
        {asset.schedule.map((v) => (
          <tr key={v.year} className={`border-t border-line-soft ${v.year === year ? "font-semibold" : ""}`}>
            <td className="py-1.5 pr-3">{v.year}</td>
            {[v.start, v.added, v.afa, v.special, v.disposed].map((n, i) => (
              <td key={i} className="py-1.5 pr-3 text-right whitespace-nowrap">
                {Number(n) ? formatMoney(n) : "–"}
              </td>
            ))}
            <td className="py-1.5 text-right whitespace-nowrap">{formatMoney(v.end)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Details({ asset, year }: { asset: Asset; year: number }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="text-[12.5px] text-muted">
        {METHODS[asset.method]}
        {asset.life_years && ` · ${asset.life_years} Jahre`}
        {asset.supplier && ` · ${asset.supplier}`}
        {asset.serial_number && ` · Nr. ${asset.serial_number}`}
        {asset.invoice_id && (
          <>
            {" · "}
            <Link to={`/eingangsrechnungen/${asset.invoice_id}`}>Eingangsrechnung</Link>
          </>
        )}
      </div>
      {asset.note && <div className="text-[12.5px] whitespace-pre-line text-muted">{asset.note}</div>}
      <Schedule asset={asset} year={year} />
    </div>
  );
}

function Assets({ data, canManage }: { data: Register; canManage: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const remove = useDeleteAsset();
  const dialog = useDialog();

  async function confirmDelete(a: Asset) {
    const ok = await dialog.confirm({
      title: "Anlagegut löschen?",
      message: `„${a.name}“ verschwindet aus allen Jahren. Nur für Fehleingaben: Bei Verkauf oder Entsorgung stattdessen einen Abgang eintragen.`,
      confirmLabel: "Löschen",
      danger: true,
    });
    if (ok) remove.mutate(a.id);
  }

  if (data.assets.length === 0) return <p className="m-0 px-5 pb-5 text-muted">Noch keine Anlagegüter.</p>;
  return (
    <table className="w-full min-w-[820px] border-collapse text-[13px]">
      <thead>
        <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
          <th className={HEAD}>BEZEICHNUNG</th>
          <th className={HEAD}>ANGESCHAFFT</th>
          <th className={`${HEAD} text-right`}>KAUFPREIS</th>
          <th className={`${HEAD} text-right`}>ABSCHREIBUNG {data.year}</th>
          <th className={`${HEAD} text-right`}>BUCHWERT 31.12.</th>
          <th className="w-20" />
        </tr>
      </thead>
      <tbody>
        {data.assets.map((a) => {
          const expanded = open === a.id;
          if (editing === a.id)
            return (
              <tr key={a.id} className="border-t border-line-soft">
                <td colSpan={6} className="p-3">
                  <AssetForm year={data.year} smallBusiness={data.small_business} asset={a} onDone={() => setEditing(null)} />
                </td>
              </tr>
            );
          return (
            <Fragment key={a.id}>
              <tr className={`border-t border-line-soft hover:bg-card-hover ${a.value ? "" : "text-muted"}`}>
                <td className="px-3 py-2">
                  <button
                    type="button"
                    className="inline-flex cursor-pointer items-start gap-1.5 border-0 bg-transparent p-0 text-left text-text"
                    aria-expanded={expanded}
                    onClick={() => setOpen(expanded ? null : a.id)}
                  >
                    {expanded ? (
                      <ChevronDown size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                    ) : (
                      <ChevronRight size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                    )}
                    {a.name}
                  </button>
                  <div className="pl-[21px] text-[12px] text-muted">
                    {GROUPS[a.group]}
                    {a.disposed_on && ` · ${a.disposal ? DISPOSALS[a.disposal] : "Abgang"} am ${formatDate(a.disposed_on)}`}
                  </div>
                </td>
                <td className="px-3 py-2 whitespace-nowrap">{formatDate(a.acquired_on)}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{formatMoney(a.cost)}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  {a.value ? formatMoney((Number(a.value.afa) + Number(a.value.special)).toFixed(2)) : "–"}
                </td>
                <td className="px-3 py-2 text-right whitespace-nowrap">{a.value ? formatMoney(a.value.end) : "–"}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  {canManage && (
                    <span className="inline-flex gap-1">
                      <IconButton label={`${a.name} bearbeiten`} onClick={() => setEditing(a.id)}>
                        <Pencil size={15} aria-hidden="true" />
                      </IconButton>
                      <IconButton label={`${a.name} löschen`} onClick={() => void confirmDelete(a)}>
                        <Trash2 size={15} aria-hidden="true" />
                      </IconButton>
                    </span>
                  )}
                </td>
              </tr>
              {expanded && (
                <tr>
                  <td colSpan={6} className="px-3 pt-1 pb-4 pl-[33px]">
                    <Details asset={a} year={data.year} />
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

/** Anlagenverzeichnis: Anlagegüter mit Abschreibung, Vorschläge aus Eingangsrechnungen (seit 0.64). */
export function AssetsPage() {
  const [params, setParams] = useSearchParams();
  const years = useYears().data;
  const year = Number(params.get("jahr")) || years?.current || new Date().getFullYear();
  const { data, error, isLoading } = useRegister(year);
  const candidates = useCandidates().data ?? [];
  const canManage = useCan("buchhaltung.eur.manage");
  const [adding, setAdding] = useState<Candidate | "new" | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  async function download() {
    setDownloadError(null);
    try {
      saveBlob(await http.blob(`${BASE}/register.csv${query({ year })}`), `Anlagenverzeichnis-${year}.csv`);
    } catch (e) {
      setDownloadError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Anlagenverzeichnis</h1>
          <p className="mt-1 mb-0 text-muted">Maschinen, Geräte und Software über 800 € netto; die Abschreibung steht automatisch in der EÜR</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Steuerjahr">
            {(id) => (
              <Select id={id} value={year} onChange={(e) => setParams({ jahr: e.target.value }, { replace: true })}>
                {[...new Set([...(years?.years ?? []), year])].map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Button onClick={() => void download()} disabled={!data?.assets.length}>
            <Download size={15} aria-hidden="true" /> CSV
          </Button>
          {canManage && (
            <Button variant="primary" onClick={() => setAdding("new")} disabled={!data}>
              <Plus size={15} aria-hidden="true" /> Anlagegut
            </Button>
          )}
        </div>
      </div>
      {downloadError && <ErrorBox message={downloadError} />}
      {error && <ErrorBox message={error.message} />}
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}

      {canManage && candidates.length > 0 && (
        <Card>
          <CardTitle title="Noch nicht aufgenommen" sub="Käufe aus Eingangsrechnungen auf Anlagekonten" />
          <ul className="mt-3 mb-0 flex list-none flex-col p-0">
            {candidates.map((c, i) => (
              <li key={`${c.invoice_id}-${i}`} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-2 first:border-t-0">
                <div className="min-w-0 flex-1">
                  <div>{c.name}</div>
                  <div className="text-[12px] text-muted">
                    <Link to={`/eingangsrechnungen/${c.invoice_id}`}>{c.invoice_ref}</Link>
                    {c.supplier && ` · ${c.supplier}`} · {formatDate(c.acquired_on)}
                  </div>
                </div>
                <span className="whitespace-nowrap">{formatMoney(c.cost)}</span>
                <Button onClick={() => setAdding(c)}>Aufnehmen</Button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {data && adding && (
        <AssetForm
          key={adding === "new" ? "new" : `${adding.invoice_id}-${adding.name}`}
          year={year}
          smallBusiness={data.small_business}
          candidate={adding === "new" ? undefined : adding}
          onDone={() => setAdding(null)}
        />
      )}

      {data && (
        <Card className="overflow-x-auto p-0">
          <div className="px-5 pt-4 pb-3">
            <CardTitle title={`Anlagegüter ${data.year}`} sub="Zeile anklicken für den Verlauf der Abschreibung" />
          </div>
          <Assets data={data} canManage={canManage} />
        </Card>
      )}
    </div>
  );
}
