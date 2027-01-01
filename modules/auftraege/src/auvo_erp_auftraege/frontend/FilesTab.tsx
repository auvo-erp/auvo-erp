import { Camera, Copy, Download, Eye, FileUp, Trash2 } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  http,
  Input,
  orNull,
  saveBlob,
  Select,
  useDialog,
  useQuery,
  useQueryClient,
} from "@auvo/core";

import {
  FILE_KINDS,
  type FileKind,
  fileSize,
  MAX_FILE_MB,
  type Order,
  type OrderFile,
  type PartyDetail,
  uploadOrderFile,
  useAuftraegeMutation,
  useOrderFiles,
} from "./api";
import { ApprovalsCard } from "./ApprovalsCard";

const KIND_LABEL = Object.fromEntries(FILE_KINDS) as Record<FileKind, string>;
const contentPath = (file: OrderFile) => `/api/auftraege/files/${file.id}/content`;
const showable = (file: OrderFile) => file.content_type === "application/pdf" || file.content_type.startsWith("image/");

/** Tab „Dateien“: Vorlagen, Freigaben und Fotos, dazu der Ordner auf dem Netzlaufwerk. */
export function FilesTab({ order, party, canWrite }: { order: Order; party?: PartyDetail; canWrite: boolean }) {
  const files = useOrderFiles(order.id);
  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-4">
        <CardTitle title="Dateien" sub="Nur intern, bis Sie eine Datei zur Freigabe senden. Werden mit dem Auftrag gelöscht." />
        {canWrite && <Upload orderId={order.id} />}
        <ErrorBox message={files.error?.message} />
        {files.data?.length === 0 && <p className="m-0 text-muted">Noch keine Dateien.</p>}
        {!!files.data?.length && (
          <ul className="m-0 flex list-none flex-col p-0">
            {files.data.map((f) => (
              <FileRow key={f.id} file={f} canWrite={canWrite} />
            ))}
          </ul>
        )}
      </Card>
      <ApprovalsCard order={order} party={party} files={files.data ?? []} canWrite={canWrite} />
      <Folder order={order} canWrite={canWrite} />
    </div>
  );
}

function Upload({ orderId }: { orderId: string }) {
  const client = useQueryClient();
  const [kind, setKind] = useState<FileKind>("print");
  const [progress, setProgress] = useState<string | null>(null);
  const [failed, setFailed] = useState<string[]>([]);
  const [over, setOver] = useState(false);
  const busy = progress !== null;

  /** Nacheinander hochladen; eine abgelehnte Datei hält die übrigen nicht auf. */
  async function add(list: File[], as: FileKind) {
    if (list.length === 0 || busy) return;
    const errors: string[] = [];
    setFailed([]);
    try {
      for (const [i, file] of list.entries()) {
        setProgress(list.length > 1 ? `Lädt hoch, ${i + 1} von ${list.length} …` : "Lädt hoch …");
        if (file.size > MAX_FILE_MB * 1024 * 1024) {
          errors.push(`${file.name}: ${fileSize(file.size)}, erlaubt sind ${MAX_FILE_MB} MB. Große Originale unten als Ordner eintragen.`);
          continue;
        }
        try {
          await uploadOrderFile(orderId, file, as);
        } catch (err) {
          errors.push(`${file.name}: ${err instanceof ApiError ? (err.fields.file ?? err.message) : "Hochladen fehlgeschlagen"}`);
        }
      }
    } finally {
      setProgress(null);
      setFailed(errors);
      await client.invalidateQueries({ queryKey: ["auftraege"] });
    }
  }

  const pick = (label: string, icon: ReactNode, camera: boolean) => (
    <label
      className={`cursor-pointer items-center justify-center gap-1.5 border border-info-line bg-info-bg px-3.5 py-2 text-[13px] font-semibold text-blue hover:bg-info-hover has-disabled:opacity-50 has-focus-visible:outline-2 has-focus-visible:outline-accent ${camera ? "inline-flex md:hidden" : "inline-flex"}`}
    >
      {icon} {label}
      <input
        type="file"
        className="sr-only"
        disabled={busy}
        {...(camera ? { accept: "image/*", capture: "environment" as const } : { multiple: true })}
        onChange={(e) => {
          const list = Array.from(e.target.files ?? []);
          e.target.value = "";
          void add(list, camera ? "photo" : kind);
        }}
      />
    </label>
  );

  return (
    <div className="flex flex-col gap-3">
      {/* Ablegen mit der Maus ist nur eine Abkürzung, die Knöpfe können dasselbe */}
      <div
        role="group"
        aria-label="Dateien hinzufügen"
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void add(Array.from(e.dataTransfer.files), kind);
        }}
        className={`flex flex-wrap items-center gap-3 border border-dashed p-4 ${over ? "border-accent bg-info-bg" : "border-line"}`}
      >
        <Select aria-label="Art der neuen Dateien" value={kind} onChange={(e) => setKind(e.target.value as FileKind)} className="w-auto!">
          {FILE_KINDS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
        {pick("Foto aufnehmen", <Camera size={15} aria-hidden="true" />, true)}
        {pick("Dateien wählen", <FileUp size={15} aria-hidden="true" />, false)}
        <span aria-live="polite" className="text-[12.5px] text-muted">
          {progress ?? (
            <>
              <span className="hidden md:inline">oder hierher ziehen, </span>bis {MAX_FILE_MB} MB je Datei
            </>
          )}
        </span>
      </div>
      {failed.length > 0 && (
        <ul role="alert" className="m-0 list-none border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          {failed.map((text) => (
            <li key={text} className="break-words">
              {text}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FileRow({ file, canWrite }: { file: OrderFile; canWrite: boolean }) {
  const dialog = useDialog();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState(file.note ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const change = useAuftraegeMutation((body: { kind?: FileKind; note?: string | null }) =>
    http.patch<OrderFile>(`/api/auftraege/files/${file.id}`, body),
  );
  const remove = useAuftraegeMutation(() => http.del(`/api/auftraege/files/${file.id}`));

  async function run(fn: () => Promise<unknown>) {
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-[1_1_220px]">
          <span className="font-semibold break-all">{file.filename}</span>
          <span className="block text-[12.5px] text-muted">
            {fileSize(file.size)} · {formatDate(file.created_at)}
          </span>
        </div>
        {canWrite ? (
          <>
            <Select
              aria-label={`Art von ${file.filename}`}
              value={file.kind}
              className="w-auto!"
              onChange={(e) => void run(() => change.mutateAsync({ kind: e.target.value as FileKind }))}
            >
              {FILE_KINDS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
            <div className="flex-[1_1_180px]">
              <Input
                aria-label={`Bemerkung zu ${file.filename}`}
                placeholder="Bemerkung"
                maxLength={500}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onBlur={() => {
                  if (orNull(note) !== file.note) void run(() => change.mutateAsync({ note: orNull(note) }));
                }}
                onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
              />
            </div>
          </>
        ) : (
          <>
            <Badge>{KIND_LABEL[file.kind]}</Badge>
            {file.note && <span className="break-words">{file.note}</span>}
          </>
        )}
        <div className="flex gap-1.5">
          {showable(file) && (
            <Button variant="ghost" aria-expanded={open} aria-label={`${file.filename} ansehen`} onClick={() => setOpen(!open)}>
              <Eye size={15} aria-hidden="true" />
            </Button>
          )}
          <Button
            variant="ghost"
            aria-label={`${file.filename} herunterladen`}
            onClick={() => void run(async () => saveBlob(await http.blob(contentPath(file)), file.filename))}
          >
            <Download size={15} aria-hidden="true" />
          </Button>
          {canWrite && (
            <Button
              variant="ghost"
              aria-label={`${file.filename} löschen`}
              disabled={remove.isPending}
              onClick={() =>
                void run(async () => {
                  if (await dialog.confirm({ title: `Datei „${file.filename}“ löschen?`, confirmLabel: "Löschen", danger: true }))
                    await remove.mutateAsync(undefined);
                })
              }
            >
              <Trash2 size={15} aria-hidden="true" />
            </Button>
          )}
        </div>
      </div>
      <ErrorBox message={message} />
      {open && <Preview file={file} />}
    </li>
  );
}

function Preview({ file }: { file: OrderFile }) {
  const blob = useQuery({
    queryKey: ["auftragsdatei", file.id],
    queryFn: () => http.blob(contentPath(file)),
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: 60_000,
  });
  // die API liefert alles als Download; angezeigt wird mit dem erkannten Typ
  const url = useMemo(
    () => (blob.data ? URL.createObjectURL(new Blob([blob.data], { type: file.content_type })) : null),
    [blob.data, file.content_type],
  );
  useEffect(() => () => (url ? URL.revokeObjectURL(url) : undefined), [url]);
  if (blob.isError) return <ErrorBox message={blob.error.message} />;
  if (!url) return <p className="m-0 text-muted">Lädt …</p>;
  if (file.content_type === "application/pdf")
    return <iframe title={`Vorschau ${file.filename}`} src={url} className="h-[75vh] w-full border border-line" />;
  return <img src={url} alt={file.note ?? file.filename} className="max-h-[75vh] max-w-full self-start border border-line object-contain" />;
}

function Folder({ order, canWrite }: { order: Order; canWrite: boolean }) {
  const [value, setValue] = useState(order.folder ?? "");
  const save = useAuftraegeMutation((folder: string | null) =>
    http.patch<Order>(`/api/auftraege/orders/${order.id}`, { folder }),
  );
  if (!canWrite && !order.folder) return null;
  const changed = orNull(value) !== order.folder;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Netzlaufwerk" sub="Für große Originale, die nicht hochgeladen werden." />
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (changed) save.mutate(orNull(value));
        }}
      >
        <Field label="Ordner" className="flex-[1_1_260px]">
          {(id) => (
            <Input id={id} value={value} readOnly={!canWrite} maxLength={500} placeholder="\\server\kunden\auftrag" onChange={(e) => setValue(e.target.value)} />
          )}
        </Field>
        {/* Browser öffnen keine Ordner, daher zum Einfügen im Explorer */}
        {order.folder && !changed && (
          <Button variant="ghost" onClick={() => void navigator.clipboard?.writeText(order.folder ?? "")}>
            <Copy size={15} aria-hidden="true" /> Pfad kopieren
          </Button>
        )}
        {canWrite && changed && (
          <Button type="submit" disabled={save.isPending}>
            Ordner speichern
          </Button>
        )}
      </form>
      <ErrorBox message={save.error?.message} />
    </Card>
  );
}
