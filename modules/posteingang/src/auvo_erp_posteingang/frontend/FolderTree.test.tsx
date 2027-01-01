import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Mailbox } from "./api";
import { FolderTree, buildFolderTree, folderDisplayName } from "./FolderTree";

const BOXES: Mailbox[] = [
  { id: "b1", parent_id: null, name: "Posteingang", role: "inbox", unread: 2 },
  { id: "b2", parent_id: "b1", name: "Rechnungen", role: "user", unread: 0 },
  { id: "b3", parent_id: null, name: "Archiv", role: "archive", unread: 0 },
];

describe("Ordnerbaum", () => {
  it("baut verschachtelte Ordner", () => {
    const roots = buildFolderTree(BOXES);
    expect(roots.map((r) => r.box.name)).toEqual(["Posteingang", "Archiv"]);
    expect(roots[0].children.map((c) => c.box.name)).toEqual(["Rechnungen"]);
  });

  it("zeigt Unterordner und meldet Auswahl und Ablage per Drag & Drop", () => {
    const onSelect = vi.fn();
    const onDropMessage = vi.fn();
    render(
      <FolderTree
        boxes={BOXES}
        selectedId={undefined}
        onSelect={onSelect}
        onDropMessage={onDropMessage}
        onCreate={vi.fn()}
        onRename={vi.fn()}
        onDelete={vi.fn()}
        onEmpty={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByText("Rechnungen"));
    expect(onSelect).toHaveBeenCalledWith("b2");

    const target = screen.getByText("Archiv").closest("div")!;
    fireEvent.dragOver(target);
    fireEvent.drop(target, { dataTransfer: { getData: () => "msg-9" } });
    expect(onDropMessage).toHaveBeenCalledWith("msg-9", "b3");
  });
  it("sortiert den Posteingang nach ganz oben", () => {
    const boxes: Mailbox[] = [
      { id: "x1", parent_id: null, name: "Papierkorb", role: "trash", unread: 0 },
      { id: "x2", parent_id: null, name: "Gesendet", role: "sent", unread: 0 },
      { id: "x3", parent_id: null, name: "INBOX", role: "inbox", unread: 0 },
      { id: "x4", parent_id: null, name: "Zoo", role: "user", unread: 0 },
    ];
    expect(buildFolderTree(boxes).map((r) => r.box.id)).toEqual(["x3", "x2", "x1", "x4"]);
  });

  it("mappt Ordnernamen auf Deutsch (Rolle zuerst, eigene Namen bleiben)", () => {
    expect(folderDisplayName({ name: "INBOX", role: "inbox" })).toBe("Posteingang");
    expect(folderDisplayName({ name: "Sent", role: "user" })).toBe("Gesendet");
    expect(folderDisplayName({ name: "Wichtig 2026", role: "user" })).toBe("Wichtig 2026");
    expect(folderDisplayName({ name: "Junk", role: "junk" })).toBe("Spam");
  });

});
