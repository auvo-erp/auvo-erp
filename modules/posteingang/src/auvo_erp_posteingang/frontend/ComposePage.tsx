import { Card, ErrorBox, http, useNavigate, useQuery, useSearchParams } from "@auvo/core";

import { useAccount, useMessage } from "./api";
import { draftPreset, EMPTY, type Preset, signatureBlock } from "./compose";
import { Composer } from "./Composer";

type PartyMini = {
  display_name: string;
  email: string | null;
  invoice_email: string | null;
  contacts: { email: string | null; is_primary: boolean }[];
};

/** Neue Mail (auch aus der Kundenakte, `?party_id=`) oder ein Entwurf (`?entwurf=`). */
export function ComposePage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const partyId = params.get("party_id");
  const draftId = params.get("entwurf");
  const account = useAccount();
  const draft = useMessage(draftId ?? undefined);
  const party = useQuery({
    queryKey: ["posteingang", "party-for-mail", partyId],
    queryFn: () => http.get<PartyMini>(`/api/parties/${partyId}`),
    enabled: !!partyId,
  });

  const error = account.error ?? draft.error ?? party.error;
  if (error) return <ErrorBox message={error.message} />;
  // Formular erst mit geladenen Daten, damit die Vorbelegung ohne Effekt auskommt
  if (!account.data || (draftId && !draft.data) || (partyId && !party.data)) return <p className="text-muted">Lädt …</p>;

  const contacts = party.data?.contacts ?? [];
  const address =
    party.data?.invoice_email ??
    contacts.find((c) => c.is_primary && c.email)?.email ??
    contacts.find((c) => c.email)?.email ??
    party.data?.email;
  const tail = signatureBlock(account.data.signature);
  const preset: Preset = draft.data
    ? draftPreset(draft.data)
    : {
        ...EMPTY,
        to: params.get("to") ?? address ?? "",
        subject: params.get("subject") ?? "",
        body: tail,
        tail,
        partyId,
      };
  const back = partyId ? `/kunden/${partyId}?tab=correspondence` : "/posteingang";

  return (
    <div className="flex w-full flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">{draftId ? "Entwurf" : "Neue Mail"}</h1>
        <p className="mt-1 mb-0 text-muted">
          {[party.data && `An ${party.data.display_name}`, account.data.email_address && `von ${account.data.email_address}`]
            .filter(Boolean)
            .join(", ")}
        </p>
      </div>
      <Card>
        <Composer
          key={draftId ?? partyId ?? "neu"}
          preset={preset}
          onCancel={() => navigate(back)}
          onDone={(action, id) => navigate(action === "draft" && id ? `/posteingang/${id}` : back)}
        />
      </Card>
    </div>
  );
}
