import { useEffect, useMemo, useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  ErrorBox,
  Field,
  formatDate,
  ModuleSlot,
  PartyPicker,
  Select,
  useDialog,
  useNavigate,
  useParams,
} from "@auvo/core";

import {
  downloadUrl,
  useAssignParty,
  useDeleteMessage,
  useMailboxes,
  useMessage,
  useMoveMessage,
  usePatchFlags,
  useAccount,
} from "./api";
import { forwardPreset, hasOthers, type Preset, replyPreset } from "./compose";
import { Composer } from "./Composer";
import { folderDisplayName } from "./FolderTree";
import { hasExternalImages, prepareHtml } from "./html";
import { OrderLink } from "./OrderLink";
import { Thread } from "./Thread";

/** Eine Mail lesen, zuordnen, beantworten oder weiterleiten (z. B. an den Rechnungsimport). */
export function MessagePage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const dialog = useDialog();
  const { data, isLoading, error } = useMessage(id);
  const boxes = useMailboxes();
  const flags = usePatchFlags();
  const assign = useAssignParty();
  const move = useMoveMessage();
  const del = useDeleteMessage();
  const account = useAccount();
  const [compose, setCompose] = useState<Preset | null>(null);
  const [htmlChoice, setHtmlChoice] = useState<boolean | null>(null);
  const [allowExternal, setAllowExternal] = useState(false);
  useEffect(() => {
    setAllowExternal(false);
    setHtmlChoice(null);
    setCompose(null);
  }, [id]);
  const [targetBox, setTargetBox] = useState("");

  const inlineByCid = useMemo(() => {
    const map = new Map<string, string>();
    for (const f of data?.files ?? []) {
      if (f.cid && f.is_inline && ["image/png", "image/jpeg", "image/gif", "image/webp"].includes(f.content_type)) {
        map.set(f.cid, `/api/posteingang/messages/${data?.id}/attachments/${f.id}/inline`);
      }
    }
    return map;
  }, [data]);
  const preparedHtml = data?.body_html ? prepareHtml(data.body_html, inlineByCid, allowExternal, window.location.origin) : null;
  const externalImages = data?.body_html ? hasExternalImages(data.body_html) : false;
  // Standardansicht ist HTML, wenn die Mail einen HTML-Teil hat
  const showHtml = htmlChoice ?? !!data?.body_html;
  const setShowHtml = (v: boolean) => setHtmlChoice(v);

  if (isLoading) return <p className="text-muted">Lädt …</p>;
  if (!data) return <p className="text-warn-text">{error?.message ?? "Mail nicht gefunden"}</p>;

  const isDraft = data.mailbox_role === "drafts";

  const own = account.data?.email_address ?? data.my_email ?? "";
  const signature = account.data?.signature ?? null;

  const onDelete = async () => {
    if (
      await dialog.confirm({
        title: "Mail löschen?",
        message: "Die Mail wird in den Papierkorb deines Postfachs verschoben.",
        confirmLabel: "Löschen",
        danger: true,
      })
    ) {
      await del.mutateAsync(data.id);
      navigate("/posteingang");
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/posteingang", label: "Posteingang" }}
        title={data.subject || "(ohne Betreff)"}
        badges={
          <>
            {isDraft ? <Badge tone="info">Entwurf</Badge> : !data.seen && <Badge tone="accent">Neu</Badge>}
            {data.flagged && <Badge tone="warn">Wichtig</Badge>}
            {data.answered && <Badge tone="good">Beantwortet</Badge>}
          </>
        }
        figures={[
          { label: "Von", value: data.sender_name ? `${data.sender_name} <${data.sender_addr ?? ""}>` : (data.sender_addr ?? "–") },
          { label: "Datum", value: data.received_at ? formatDate(data.received_at) : "–" },
          ...(data.party_name ? [{ label: "Partei", value: data.party_name }] : []),
        ]}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => flags.mutate({ id: data.id, seen: !data.seen })}>
              {data.seen ? "Als ungelesen" : "Als gelesen"}
            </Button>
            <Button onClick={() => flags.mutate({ id: data.id, flagged: !data.flagged })}>
              {data.flagged ? "Wichtig weg" : "Wichtig"}
            </Button>
            {isDraft ? (
              <Button variant="primary" onClick={() => navigate(`/posteingang/neu?entwurf=${data.id}`)}>Weiterschreiben</Button>
            ) : compose ? null : ( // beim Schreiben ausgeblendet: Ein Wechsel würde den Text verwerfen
              <>
                <Button variant="primary" onClick={() => setCompose(replyPreset(data, own, signature, false))}>Antworten</Button>
                {hasOthers(data, own) && (
                  <Button onClick={() => setCompose(replyPreset(data, own, signature, true))}>Allen antworten</Button>
                )}
                <Button onClick={() => setCompose(forwardPreset(data, signature))}>Weiterleiten</Button>
              </>
            )}
            <Button variant="danger" onClick={onDelete}>Löschen</Button>
          </div>
        }
      />

      {compose && (
        <Card>
          <CardTitle title={compose.kind === "forward" ? "Weiterleiten" : "Antworten"} />
          <div className="mt-3">
            <Composer
              key={`${compose.kind}-${compose.to}-${compose.cc}`}
              preset={compose}
              onCancel={() => setCompose(null)}
              onDone={(action, id) => {
                setCompose(null);
                if (action === "draft" && id) navigate(`/posteingang/${id}`);
              }}
            />
          </div>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex min-w-0 flex-col gap-4">
        <Card>
          <CardTitle title="Nachricht" />
          <p className="mt-3 mb-1 text-sm text-muted">
            An: {data.to_addrs.join(", ")}
            {data.cc_addrs.length > 0 ? ` · Cc: ${data.cc_addrs.join(", ")}` : ""}
            {data.bcc_addrs.length > 0 ? ` · Bcc: ${data.bcc_addrs.join(", ")}` : ""}
          </p>
          {data.body_html && (
            <div className="mb-3 flex gap-2">
              <Button onClick={() => setShowHtml(false)} variant={showHtml ? "ghost" : "primary"}>Text</Button>
              <Button onClick={() => setShowHtml(true)} variant={showHtml ? "primary" : "ghost"}>HTML</Button>
              {externalImages && (
                <Button onClick={() => setAllowExternal((v) => !v)} variant="ghost">
                  {allowExternal ? "Externe Bilder ausblenden" : "Externe Bilder laden"}
                </Button>
              )}
            </div>
          )}
          {showHtml && data.body_html ? (
            <iframe
              title="Mail als HTML"
              sandbox=""
              srcDoc={preparedHtml ?? ""}
              className="h-[480px] w-full border border-line bg-white"
            />
          ) : (
            <div className="whitespace-pre-wrap text-[15px] leading-relaxed">{data.body_text || "(kein Text)"}</div>
          )}
          {data.files.length > 0 && (
            <div className="mt-5">
              <CardTitle title="Anhänge" />
              <ul className="mt-2 flex flex-col gap-1.5">
                {data.files.map((f) => (
                  <li key={f.id}>
                    <a href={downloadUrl(data.id, f.id)} className="text-accent underline">
                      {f.filename}
                    </a>{" "}
                    <span className="text-muted">({Math.round(f.size / 1024)} KB)</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-4 mb-0">
            <a href={downloadUrl(data.id)} className="text-accent underline">Rohmail (.eml) herunterladen</a>
          </p>
        </Card>
        {!isDraft && <Thread id={data.id} />}
        </div>

        <div className="flex flex-col gap-4">
          <ModuleSlot slot="posteingang.message" id={data.id} />
          <Card>
            <CardTitle title="Partei" />
            {!data.party_id && data.suggestion_party_id && (
              <div className="mt-3 flex flex-col gap-2">
                <p className="m-0 text-sm">
                  Vermutlich <strong>{data.suggestion_party_name}</strong> (Adresse bekannt).
                </p>
                <Button
                  variant="primary"
                  onClick={() => assign.mutate({ id: data.id, party_id: data.suggestion_party_id, accept_suggestion: true })}
                >
                  {data.suggestion_party_name} zuordnen
                </Button>
              </div>
            )}
            <div className="mt-3">
              <PartyPicker
                label="Kunde oder Lieferant"
                value={data.party_id ? { id: data.party_id, display_name: data.party_name ?? "" } : null}
                onChange={(party) => assign.mutate({ id: data.id, party_id: party?.id ?? null })}
              />
            </div>
            {data.party_id && (
              <Button className="mt-2" onClick={() => assign.mutate({ id: data.id, party_id: null })}>
                Zuordnung lösen
              </Button>
            )}
            {assign.isError && <ErrorBox message={assign.error.message} />}
          </Card>

          {!isDraft && <OrderLink messageId={data.id} partyId={data.party_id} />}

          <Card>
            <CardTitle title="Ordner und Status" />
            <div className="mt-3 flex flex-col gap-3">
              <Field label="In Ordner verschieben">
                {(fid) => (
                  <div className="flex gap-2">
                    <Select id={fid} value={targetBox} onChange={(e) => setTargetBox(e.target.value)}>
                      <option value="">Bitte wählen …</option>
                      {(boxes.data ?? []).map((b) => (
                        <option key={b.id} value={b.id}>{folderDisplayName(b)}</option>
                      ))}
                    </Select>
                    <Button
                      disabled={!targetBox}
                      onClick={() => targetBox && move.mutate({ id: data.id, mailbox_id: targetBox })}
                    >
                      Verschieben
                    </Button>
                  </div>
                )}
              </Field>
              <Field label="Status im ERP">
                {(fid) => (
                  <Select
                    id={fid}
                    value={data.status}
                    onChange={(e) => flags.mutate({ id: data.id, status: e.target.value })}
                  >
                    <option value="new">Neu</option>
                    <option value="read">Gelesen</option>
                    <option value="archived">Archiviert</option>
                    <option value="ignored">Ignoriert</option>
                  </Select>
                )}
              </Field>
            </div>
          </Card>
        </div>
      </div>

    </div>
  );
}
