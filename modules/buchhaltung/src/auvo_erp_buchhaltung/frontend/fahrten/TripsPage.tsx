import { Download, Pencil, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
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
import { BASE, formatKm, type Trip, type Trips, useDeleteTrip, usePlaces, useTrips } from "./api";
import { TripForm } from "./TripForm";

/** Fahrtenliste: betriebliche Fahrten mit dem privaten Auto, 0,30 € je Kilometer (seit 0.67). */
export function TripsPage() {
  const [params, setParams] = useSearchParams();
  const years = useYears().data;
  const year = Number(params.get("jahr")) || years?.current || new Date().getFullYear();
  const { data, error, isLoading } = useTrips(year);
  const places = usePlaces().data ?? [];
  const canManage = useCan("buchhaltung.eur.manage");
  const [editing, setEditing] = useState<Trip | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  async function download(kind: "pdf" | "csv") {
    setDownloadError(null);
    try {
      saveBlob(await http.blob(`${BASE}/liste.${kind}${query({ year })}`), `Fahrtenliste-${year}.${kind}`);
    } catch (e) {
      setDownloadError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Fahrten</h1>
          <p className="mt-1 mb-0 text-muted">
            {data ? `${year}: ${formatKm(data.km)}, ${formatMoney(data.amount)} (0,30 € je km). ` : ""}
            Steht automatisch in der{" "}
            <Link to={`/buchhaltung?jahr=${year}`} className="text-blue">
              EÜR
            </Link>
            .
          </p>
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
          <Button onClick={() => void download("pdf")} disabled={!data?.trips.length}>
            <Download size={15} aria-hidden="true" /> PDF
          </Button>
          <Button onClick={() => void download("csv")} disabled={!data?.trips.length}>
            <Download size={15} aria-hidden="true" /> CSV
          </Button>
        </div>
      </div>
      <ErrorBox message={downloadError ?? error?.message} />
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      <div className={`grid grid-cols-1 items-start gap-4 ${canManage ? "lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]" : ""}`}>
        {canManage &&
          (editing ? (
            <TripForm key={editing.id} trip={editing} places={places} onDone={() => setEditing(null)} />
          ) : (
            <TripForm key="neu" places={places} />
          ))}
        {data && <TripList data={data} canManage={canManage} editing={editing?.id} onEdit={setEditing} />}
      </div>
    </div>
  );
}

function TripList({
  data,
  canManage,
  editing,
  onEdit,
}: {
  data: Trips;
  canManage: boolean;
  editing: string | undefined;
  onEdit: (t: Trip | null) => void;
}) {
  const remove = useDeleteTrip();
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);

  async function confirmDelete(t: Trip) {
    setMessage(null);
    const ok = await dialog.confirm({
      title: "Fahrt löschen?",
      message:
        `${formatDate(t.day)}, ${t.destination}, ${formatKm(t.km)}.` +
        (data.closed ? ` Die EÜR ${data.year} ist abgeschlossen, danach weicht sie von der abgegebenen ab.` : ""),
      confirmLabel: "Löschen",
      danger: true,
    });
    if (!ok) return;
    try {
      await remove.mutateAsync({ id: t.id, confirm: data.closed });
      if (editing === t.id) onEdit(null);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <Card>
      <CardTitle
        title={`Fahrten ${data.year}`}
        sub={data.closed ? "Die EÜR dieses Jahres ist abgeschlossen." : `${data.trips.length} eingetragen`}
      />
      <ErrorBox message={message} />
      {data.trips.length === 0 && <p className="mt-3 mb-0 text-muted">Noch keine Fahrten.</p>}
      <ul className="mt-3 mb-0 flex list-none flex-col p-0">
        {data.trips.map((t) => (
          <li
            key={t.id}
            className={`flex items-start gap-2 border-t border-line-soft py-2.5 text-[13px] ${editing === t.id ? "bg-card-hover" : ""}`}
          >
            <div className="min-w-0 flex-1">
              <div className="font-semibold break-words">{t.destination}</div>
              <div className="break-words text-muted">
                {formatDate(t.day)} · {t.purpose}
              </div>
              {t.party_id && (
                <Link to={`/kunden/${t.party_id}`} className="text-[12.5px] text-blue">
                  {t.party_name}
                </Link>
              )}
            </div>
            <div className="shrink-0 text-right tabular-nums">
              <div className="font-semibold">{formatMoney(t.amount)}</div>
              <div className="text-muted">{formatKm(t.km)}</div>
            </div>
            {canManage && (
              <div className="flex shrink-0">
                <IconButton
                  label={`Fahrt ${formatDate(t.day)} ${t.destination} bearbeiten`}
                  onClick={() => {
                    onEdit(t);
                    window.scrollTo?.({ top: 0 });
                  }}
                >
                  <Pencil size={15} aria-hidden="true" />
                </IconButton>
                <IconButton label={`Fahrt ${formatDate(t.day)} ${t.destination} löschen`} onClick={() => void confirmDelete(t)}>
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
