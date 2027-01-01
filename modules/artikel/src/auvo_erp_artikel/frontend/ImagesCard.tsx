import { Star, Trash2, Upload } from "lucide-react";
import { useId, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, http, useDialog } from "@auvo/core";

import { type Item, type ItemImage, useArtikelMutation, useImageUrl } from "./api";

function Picture({ image, main }: { image: ItemImage; main: boolean }) {
  const url = useImageUrl(image.id, image.content_type).data;
  return (
    <div className="relative size-36 overflow-hidden border border-line bg-head">
      {url && <img src={url} alt={image.filename} className="size-full object-contain" />}
      {main && (
        <span className="absolute top-1.5 left-1.5 bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-ink">
          Hauptbild
        </span>
      )}
    </div>
  );
}

/** Bilder (PNG/JPEG, höchstens 10 MB); das erste ist das Hauptbild. */
export function ImagesCard({ item, readOnly }: { item: Item; readOnly: boolean }) {
  const inputId = useId();
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);
  const upload = useArtikelMutation((file: File) => {
    const form = new FormData();
    form.append("file", file);
    return http.upload<ItemImage>(`/api/artikel/items/${item.id}/images`, form);
  });
  const makeMain = useArtikelMutation((id: string) => http.post<Item>(`/api/artikel/images/${id}/main`));
  const remove = useArtikelMutation((id: string) => http.del(`/api/artikel/images/${id}`));

  async function add(files: File[]) {
    setMessage(null);
    for (const file of files) {
      try {
        await upload.mutateAsync(file);
      } catch (err) {
        if (!(err instanceof ApiError)) throw err;
        setMessage(`${file.name}: ${err.message}`);
        return;
      }
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        title="Bilder"
        sub={item.parent_id ? "Ohne eigenes Bild zeigt die Liste das Bild des Grundartikels." : "PNG oder JPEG, höchstens 10 MB."}
      />
      {item.images.length === 0 && <p className="m-0 text-muted">Noch keine Bilder.</p>}
      <div className="flex flex-wrap gap-4">
        {item.images.map((image, index) => (
          <figure key={image.id} className="m-0 flex flex-col gap-2">
            <Picture image={image} main={index === 0} />
            {!readOnly && (
              <div className="flex gap-1.5">
                {index > 0 && (
                  <Button
                    variant="ghost"
                    aria-label={`${image.filename} als Hauptbild`}
                    disabled={makeMain.isPending}
                    onClick={() => makeMain.mutate(image.id)}
                  >
                    <Star size={14} aria-hidden="true" />
                  </Button>
                )}
                <Button
                  variant="ghost"
                  aria-label={`${image.filename} löschen`}
                  disabled={remove.isPending}
                  onClick={async () => {
                    if (await dialog.confirm({ title: `Bild „${image.filename}“ löschen?`, confirmLabel: "Löschen", danger: true }))
                      remove.mutate(image.id);
                  }}
                >
                  <Trash2 size={14} aria-hidden="true" />
                </Button>
              </div>
            )}
          </figure>
        ))}
      </div>
      <ErrorBox message={message} />
      {!readOnly && (
        <div>
          <label
            htmlFor={inputId}
            className="inline-flex cursor-pointer items-center gap-1.5 border border-line px-3.5 py-2 text-[13px] font-semibold text-muted hover:text-text"
          >
            <Upload size={15} aria-hidden="true" /> {upload.isPending ? "Lädt hoch …" : "Bilder hinzufügen"}
          </label>
          <input
            id={inputId}
            type="file"
            accept="image/png,image/jpeg"
            multiple
            className="sr-only"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              void add(files);
            }}
          />
        </div>
      )}
    </Card>
  );
}
