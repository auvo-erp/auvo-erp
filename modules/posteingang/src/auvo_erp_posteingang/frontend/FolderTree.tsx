import { useState, type DragEvent, type ReactNode } from "react";
import {
  Archive,
  ChevronDown,
  ChevronRight,
  Eraser,
  FilePen,
  Folder,
  Inbox,
  Pencil,
  Plus,
  Send,
  ShieldAlert,
  Trash2,
} from "lucide-react";

import type { Mailbox } from "./api";

export type FolderNode = { box: Mailbox; children: FolderNode[] };

const ROLE_LABELS: Record<string, string> = {
  inbox: "Posteingang",
  sent: "Gesendet",
  drafts: "Entwürfe",
  trash: "Papierkorb",
  archive: "Archiv",
  junk: "Spam",
  spam: "Spam",
  outbox: "Postausgang",
};
const NAME_LABELS: Record<string, string> = {
  inbox: "Posteingang",
  posteingang: "Posteingang",
  sent: "Gesendet",
  gesendet: "Gesendet",
  outbox: "Postausgang",
  postausgang: "Postausgang",
  drafts: "Entwürfe",
  entwürfe: "Entwürfe",
  entwuerfe: "Entwürfe",
  trash: "Papierkorb",
  papierkorb: "Papierkorb",
  junk: "Spam",
  spam: "Spam",
  archive: "Archiv",
  archiv: "Archiv",
};

/** Deutscher Anzeigename für einen Ordner (Rolle zuerst, sonst bekannte Namen; eigene Namen bleiben). */
export function folderDisplayName(box: Pick<Mailbox, "name" | "role">): string {
  if (box.role && box.role !== "user" && box.role !== "system") {
    return ROLE_LABELS[box.role] ?? box.name;
  }
  const key = box.name.trim().toLowerCase();
  return NAME_LABELS[key] ?? box.name;
}

const ROLE_ICONS: Record<string, { Icon: typeof Folder; color: string }> = {
  inbox: { Icon: Inbox, color: "#2563eb" },
  sent: { Icon: Send, color: "#7c3aed" },
  outbox: { Icon: Send, color: "#7c3aed" },
  drafts: { Icon: FilePen, color: "#d97706" },
  trash: { Icon: Trash2, color: "#dc2626" },
  junk: { Icon: ShieldAlert, color: "#ea580c" },
  spam: { Icon: ShieldAlert, color: "#ea580c" },
  archive: { Icon: Archive, color: "#6b7280" },
};
const NAME_ICONS: Record<string, string> = {
  inbox: "inbox",
  posteingang: "inbox",
  sent: "sent",
  gesendet: "sent",
  outbox: "sent",
  postausgang: "sent",
  drafts: "drafts",
  entwürfe: "drafts",
  trash: "trash",
  papierkorb: "trash",
  junk: "junk",
  spam: "junk",
  archive: "archive",
  archiv: "archive",
};

/** Symbol je Ordner (farbig nach Rolle; eigene Ordner neutral). */
export function FolderIcon({ box, selected }: { box: Mailbox; selected: boolean }) {
  const byRole = ROLE_ICONS[box.role] ?? ROLE_ICONS[NAME_ICONS[box.name.trim().toLowerCase()] ?? ""];
  const Icon = byRole?.Icon ?? Folder;
  return (
    <span className="shrink-0" style={selected ? undefined : { color: byRole?.color ?? "#64748b" }}>
      <Icon size={15} aria-hidden="true" />
    </span>
  );
}

const ROLE_ORDER: Record<string, number> = {
  Posteingang: 0,
  Entwürfe: 1,
  Gesendet: 2,
  Postausgang: 2,
  Archiv: 3,
  Spam: 4,
  Papierkorb: 5,
};

/** Flache Ordnerliste (mit parent_id) in einen Baum verwandeln; Waisen gelten als Wurzeln.
 *  Sortierung je Ebene: Posteingang zuerst, dann die Sonderordner, dann eigene alphabetisch. */
export function buildFolderTree(boxes: Mailbox[]): FolderNode[] {
  const byId = new Map<string, FolderNode>(boxes.map((b) => [b.id, { box: b, children: [] }]));
  const roots: FolderNode[] = [];
  for (const box of boxes) {
    const node = byId.get(box.id)!;
    const parent = box.parent_id ? byId.get(box.parent_id) : undefined;
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  const sortChildren = (nodes: FolderNode[]) => {
    nodes.sort((a, b) => {
      const pa = ROLE_ORDER[folderDisplayName(a.box)] ?? 6;
      const pb = ROLE_ORDER[folderDisplayName(b.box)] ?? 6;
      return pa - pb || folderDisplayName(a.box).localeCompare(folderDisplayName(b.box), "de");
    });
    for (const node of nodes) sortChildren(node.children);
  };
  sortChildren(roots);
  return roots;
}

type Props = {
  boxes: Mailbox[];
  selectedId: string | undefined;
  onSelect: (id: string | undefined) => void;
  onDropMessage: (messageId: string, boxId: string) => void;
  onCreate: (parentId: string | null) => void;
  onRename: (box: Mailbox) => void;
  onDelete: (box: Mailbox) => void;
  onEmpty: (box: Mailbox) => void;
};

/** Ordnerbaum mit Auswahl, Drag-&-Drop-Zielen und Aktionen je Ordner (anlegen, umbenennen, löschen). */
export function FolderTree({ boxes, selectedId, onSelect, onDropMessage, onCreate, onRename, onDelete, onEmpty }: Props) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const [hover, setHover] = useState<string | null>(null);

  const toggle = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const drop = (e: DragEvent, boxId: string) => {
    e.preventDefault();
    setHover(null);
    const messageId = e.dataTransfer.getData("text/plain");
    if (messageId) onDropMessage(messageId, boxId);
  };

  const renderNode = (node: FolderNode, depth: number): ReactNode => {
    const { box } = node;
    const isCollapsed = collapsed.has(box.id);
    const hasChildren = node.children.length > 0;
    return (
      <div key={box.id}>
        <div
          className={`flex items-center gap-1 px-1.5 py-1.5 ${
            selectedId === box.id ? "bg-accent text-accent-ink" : "hover:bg-card-hover"
          } ${hover === box.id ? "outline-2 outline-accent" : ""}`}
          style={{ marginLeft: depth * 14 }}
          onDragOver={(e) => {
            e.preventDefault();
            setHover(box.id);
          }}
          onDragLeave={() => setHover((h) => (h === box.id ? null : h))}
          onDrop={(e) => drop(e, box.id)}
        >
          {hasChildren ? (
            <button type="button" aria-label={isCollapsed ? "Ordner aufklappen" : "Ordner zuklappen"} onClick={() => toggle(box.id)} className="shrink-0">
              {isCollapsed ? <ChevronRight size={15} aria-hidden="true" /> : <ChevronDown size={15} aria-hidden="true" />}
            </button>
          ) : (
            <span className="w-[15px] shrink-0" />
          )}
          <FolderIcon box={box} selected={selectedId === box.id} />
          <button type="button" className="min-w-0 flex-1 truncate text-left" onClick={() => onSelect(box.id)}>
            {folderDisplayName(box)}
            {box.unread > 0 && <span className="ml-1.5 border border-current px-1.5 text-xs font-semibold tabular-nums">{box.unread}</span>}
          </button>
          <button type="button" aria-label={`Unterordner in ${folderDisplayName(box)} anlegen`} onClick={() => onCreate(box.id)} className="shrink-0">
            <Plus size={14} aria-hidden="true" />
          </button>
          <button type="button" aria-label={`${folderDisplayName(box)} umbenennen`} onClick={() => onRename(box)} className="shrink-0">
            <Pencil size={13} aria-hidden="true" />
          </button>
          {(box.role === "junk" || box.role === "trash") && (
            <button type="button" aria-label={`${folderDisplayName(box)} leeren`} title="Ordner leeren" onClick={() => onEmpty(box)} className="shrink-0">
              <Eraser size={13} aria-hidden="true" />
            </button>
          )}
          <button type="button" aria-label={`${folderDisplayName(box)} löschen`} onClick={() => onDelete(box)} className="shrink-0">
            <Trash2 size={13} aria-hidden="true" />
          </button>
        </div>
        {!isCollapsed && node.children.map((child) => renderNode(child, depth + 1))}
      </div>
    );
  };

  return (
    <div>
      <button
        type="button"
        className={`mb-1 flex w-full items-center px-1.5 py-1.5 text-left font-medium ${
          !selectedId ? "bg-accent text-accent-ink" : "hover:bg-card-hover"
        }`}
        onClick={() => onSelect(undefined)}
      >
        Alle Ordner
      </button>
      {buildFolderTree(boxes).map((node) => renderNode(node, 0))}
    </div>
  );
}
