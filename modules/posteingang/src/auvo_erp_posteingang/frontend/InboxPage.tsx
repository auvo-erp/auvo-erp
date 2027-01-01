import { Paperclip, Plus, ShieldAlert } from "lucide-react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  FilterChips,
  type FilterOption,
  formatDate,
  Link,
  Pagination,
  SearchBar,
  useDialog,
  useListParams,
  useNavigate,
} from "@auvo/core";

import {
  useCreateMailbox,
  useEmptyMailbox,
  useDeleteMailbox,
  useFetchAccount,
  useMailboxes,
  useMessages,
  useMarkSpam,
  useMoveMessage,
  useRenameMailbox,
  type Mailbox,
} from "./api";
import { FolderTree, folderDisplayName } from "./FolderTree";

const PAGE = 50;
const FILTERS: FilterOption<string>[] = [
  { value: undefined, label: "Alle" },
  { value: "new", label: "Neu" },
  { value: "read", label: "Gelesen" },
  { value: "archived", label: "Archiviert" },
  { value: "ignored", label: "Ignoriert" },
];

/** Eigenes Postfach: Ordnerbaum links, Nachrichten-Spiegel rechts; Mails per Drag & Drop in Ordner. */
export function InboxPage() {
  const list = useListParams();
  const dialog = useDialog();
  const q = list.get("q") ?? "";
  const status = list.get("status");
  const mailbox = list.get("ordner");
  const boxes = useMailboxes();
  // Standard: Posteingang (Rolle inbox) ist vorausgewählt, bis der Benutzer
  // einen anderen Ordner oder ausdrücklich „Alle Ordner“ (ordner=alle) wählt.
  const inboxId = boxes.data?.find((b) => b.role === "inbox")?.id;
  const effectiveMailbox = mailbox && mailbox !== "alle" ? mailbox : mailbox === "alle" ? undefined : inboxId;
  const data = useMessages({ mailbox: effectiveMailbox, status, q: q || undefined, offset: list.offset });
  const fetchNow = useFetchAccount();
  const navigate = useNavigate();
  const createBox = useCreateMailbox();
  const renameBox = useRenameMailbox();
  const deleteBox = useDeleteMailbox();
  const move = useMoveMessage();
  const markSpam = useMarkSpam();
  const emptyBox = useEmptyMailbox();

  const createFolder = async (parentId: string | null) => {
    const parent = parentId ? boxes.data?.find((b) => b.id === parentId) : undefined;
    const name = await dialog.prompt({
      title: parent ? `Unterordner in „${parent.name}“` : "Neuer Ordner",
      label: "Name des Ordners",
      minLength: 1,
    });
    if (name) {
      try {
        await createBox.mutateAsync({ name, parent_id: parentId });
      } catch {
        /* Fehler steht unten am Baum */
      }
    }
  };

  const renameFolder = async (box: Mailbox) => {
    const name = await dialog.prompt({
      title: `${box.name} umbenennen`,
      label: "Neuer Name",
      minLength: 1,
    });
    if (name && name !== box.name) {
      try {
        await renameBox.mutateAsync({ id: box.id, name });
      } catch {
        /* Fehler steht unten am Baum */
      }
    }
  };

  const deleteFolder = async (box: Mailbox) => {
    if (
      await dialog.confirm({
        title: `Ordner „${box.name}“ löschen?`,
        message: "Der Ordner wird auf dem Server gelöscht. Er muss leer sein.",
        confirmLabel: "Löschen",
        danger: true,
      })
    ) {
      try {
        await deleteBox.mutateAsync(box.id);
        if (mailbox === box.id) list.set({ ordner: undefined });
      } catch {
        /* Fehler steht unten am Baum */
      }
    }
  };

  const emptyFolder = async (box: Mailbox) => {
    const label = folderDisplayName(box);
    if (
      await dialog.confirm({
        title: `„${label}“ leeren?`,
        message: "Alle Mails in diesem Ordner werden endgültig gelöscht — auf dem Server und im ERP.",
        confirmLabel: "Leeren",
        danger: true,
      })
    ) {
      try {
        await emptyBox.mutateAsync(box.id);
      } catch {
        /* Fehler steht unten am Baum */
      }
    }
  };

  const folderError = createBox.error ?? renameBox.error ?? deleteBox.error ?? emptyBox.error ?? move.error ?? markSpam.error;
  const boxList = boxes.data ?? [];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Posteingang</h1>
          <p className="mt-1 mb-0 text-muted">
            {data.data ? `${data.data.total} Mails, ${data.data.unread} ungelesen` : "…"}
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="primary" onClick={() => navigate("/posteingang/neu")}>
            <Plus size={15} aria-hidden="true" /> Neue Mail
          </Button>
          <Button onClick={() => fetchNow.mutate()} disabled={fetchNow.isPending}>
            {fetchNow.isPending ? "Holt ab …" : "Jetzt abholen"}
          </Button>
        </div>
      </div>
      {fetchNow.isError && <p className="m-0 text-warn-text">{fetchNow.error.message}</p>}

      <div className="grid items-start gap-4 lg:grid-cols-[260px_1fr]">
        <Card>
          <div className="flex items-center justify-between">
            <CardTitle title="Ordner" />
            <Button onClick={() => void createFolder(null)}>
              <Plus size={15} aria-hidden="true" /> Neuer Ordner
            </Button>
          </div>
          <div className="mt-2">
            <FolderTree
              boxes={boxList}
              selectedId={mailbox === "alle" ? undefined : effectiveMailbox}
              onSelect={(id) => list.set({ ordner: id ?? "alle" })}
              onDropMessage={(messageId, boxId) => {
                if (boxId !== mailbox) move.mutate({ id: messageId, mailbox_id: boxId });
              }}
              onCreate={(parentId) => void createFolder(parentId)}
              onRename={(box) => void renameFolder(box)}
              onDelete={(box) => void deleteFolder(box)}
              onEmpty={(box) => void emptyFolder(box)}
            />
          </div>
          {folderError && <p className="mt-3 mb-0 text-sm text-warn-text">{folderError.message}</p>}
          <p className="mt-3 mb-0 text-sm text-muted">
            Mails lassen sich per Drag &amp; Drop in einen Ordner ziehen.
          </p>
        </Card>

        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2.5">
            <SearchBar value={q} onSearch={(v) => list.set({ q: v })} label="Mails durchsuchen" placeholder="Betreff, Absender …" />
            <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => list.set({ status: v })} />
          </div>

          <Card className="overflow-x-auto p-0">
            {data.isError && <p className="m-5 text-warn-text">{data.error.message}</p>}
            {data.data && data.data.items.length === 0 && (
              <p className="m-5 text-muted">Keine Mails. Richte dein Postfach unter „Mein Konto“ ein und hole Mails ab.</p>
            )}
            {data.data && data.data.items.length > 0 && (
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-line text-muted">
                    <th className="px-4 py-2.5 font-medium">Absender</th>
                    <th className="px-4 py-2.5 font-medium">Betreff</th>
                    <th className="px-4 py-2.5 font-medium">Partei</th>
                    <th className="px-4 py-2.5 font-medium">Datum</th>
                    <th className="px-4 py-2.5 font-medium">Anhänge</th>
                    <th className="px-4 py-2.5 font-medium"><span className="sr-only">Aktion</span></th>
                  </tr>
                </thead>
                <tbody>
                  {data.data.items.map((m) => (
                    <tr
                      key={m.id}
                      className="cursor-grab border-b border-line last:border-0 active:cursor-grabbing"
                      draggable
                      onDragStart={(e) => {
                        e.dataTransfer.setData("text/plain", m.id);
                        e.dataTransfer.effectAllowed = "move";
                      }}
                    >
                      <td className="px-4 py-2.5">
                        <Link to={`/posteingang/${m.id}`} className={m.seen ? "" : "font-semibold"}>
                          {m.sender_name || m.sender_addr || "Unbekannt"}
                        </Link>
                        {m.flagged && <Badge tone="warn">Wichtig</Badge>}
                      </td>
                      <td className="px-4 py-2.5">
                        <Link to={`/posteingang/${m.id}`} className={m.seen ? "" : "font-semibold"}>
                          {m.subject || "(ohne Betreff)"}
                        </Link>
                      </td>
                      <td className="px-4 py-2.5 text-muted">
                        {m.party_name ?? (m.suggestion_party_name ? `Vorschlag: ${m.suggestion_party_name}` : "–")}
                      </td>
                      <td className="px-4 py-2.5 text-muted">{m.received_at ? formatDate(m.received_at) : ""}</td>
                      <td className="px-4 py-2.5 text-muted">
                        {m.attachments > 0 && (
                          <span className="inline-flex items-center gap-1">
                            <Paperclip size={14} aria-hidden="true" /> {m.attachments}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        {m.mailbox_role !== "junk" && (
                          <button
                            type="button"
                            aria-label="Als Spam markieren"
                            title="Als Spam markieren"
                            className="text-muted hover:text-text"
                            onClick={async () => {
                              if (
                                await dialog.confirm({
                                  title: "Als Spam markieren?",
                                  message: "Die Mail wird in den Ordner Spam verschoben.",
                                  confirmLabel: "Als Spam",
                                })
                              ) {
                                markSpam.mutate(m.id);
                              }
                            }}
                          >
                            <ShieldAlert size={16} aria-hidden="true" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
          <Pagination offset={list.offset} limit={PAGE} total={data.data?.total ?? 0} onChange={list.setOffset} />
        </div>
      </div>
    </div>
  );
}
